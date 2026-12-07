"""Run the study's final automated full-text screening without a review database.

Requires the raw workbook and PMC XML cache produced by scraper.py.
Reclassifies saved evidence and applies the original supplementary passes in
order, producing a standalone Excel workbook. Does not download articles,
access MySQL, use manual decisions or modify the input files.

Exact historical counts require comparison with the archived study data.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import tempfile
from collections import defaultdict
from pathlib import Path

import pandas as pd

import analysis
import config
import expanded_screening as es
import fullscope_update as fs
import report
import screening
from helpers import code_signature, shorten, unique, yes_no
from postprocess_classification import reclassify_workbook
from pubmed import normalize_pmcid


def load_and_classify():
    # Use the same initial classification as analysis.main().
    a = analysis.read_sheet("Articles", skip_text=True)
    m = analysis.read_sheet("Mentions")
    journals = analysis.read_sheet("Journals", banner=False)
    m, a, log = reclassify_workbook(a, m)
    m, coded = analysis.code_mentions(m)
    m = m[[c for c in analysis.MENTION_ORDER if c in m]]
    a = analysis.add_article_analysis(a, coded)
    for frame in (a, m):
        frame["pmid"] = frame["pmid"].astype(str)
        frame["pmcid"] = frame["pmcid"].map(normalize_pmcid)
        frame["query_year"] = pd.to_numeric(frame["query_year"], errors="raise").astype(int)
    if a.pmid.duplicated().any() or (a.pmid == "").any():
        raise ValueError("Articles must have unique, nonempty PMIDs.")
    return a.fillna(""), m.fillna(""), journals, log


def check_consistency(a, m):
    if not set(m.pmid) <= set(a.pmid):
        raise ValueError("Mentions contain unknown PMIDs.")
    used = set(m.loc[m.counts_as_use.eq("Yes"), "pmid"])
    flagged = set(a.loc[a.regex_author_use.eq("Yes"), "pmid"])
    if used != flagged:
        raise ValueError(f"Article/mention use flags differ for {len(used ^ flagged)} PMIDs.")
    if (a.pmc_full_text.eq("Yes") & a.pmcid.eq("")).any():
        raise ValueError("A full-text article has no PMCID.")
    if not flagged <= set(a.loc[a.pmc_full_text.eq("Yes"), "pmid"]):
        raise ValueError("A flagged article has no retrieved full text.")


def run_full_scope(a, m, paths, workers, excluded):
    # Retain baseline evidence and named-tool additions for eligible research
    # articles before full-scope deduplication and study-tool filtering.
    if (a.pmc_full_text.eq("Yes") & a.in_main_analysis.eq("Yes")).any():
        _, eligible, uses, studied, denials = es.baseline_index(a, m)
        collected, presence = es.run_scan(paths, eligible, studied, workers)
        _, queue, _, comparison = es.make_tables(eligible, uses, collected, denials)
        updated, combined, before, _ = es.integrate_frames(
            a, m, eligible, presence, comparison, queue)
        a, m, _, _ = es.integrate_nonuse(a, updated, combined, queue, before)
    check_consistency(a, m)
    # Build full-scope indices directly from workbook data rather than the
    # review database.
    articles = {r["pmid"]: r for r in a.to_dict("records")}
    eligible = {p: r for p, r in articles.items() if r["pmc_full_text"] == "Yes"}
    if not eligible:
        raise ValueError("No full text was retrieved; there is nothing to screen.")
    old_mentions = m.to_dict("records")
    _, uses, denials, studied = fs.build_indices({"articles": articles, "mentions": old_mentions})
    # Rescan cached XML on each invocation. Validation-sample retention affects
    # audit rows only, not positive or non-use additions.
    collected, _ = fs.run_scan(paths, eligible, studied, excluded, (), workers, True)
    missing = {r["pmcid"] for r in eligible.values()} - set(collected)
    if missing:
        raise RuntimeError(f"Incomplete XML cache: {len(missing)} PMCIDs missing; "
                           f"examples {', '.join(sorted(missing)[:5])}.")
    fresh, borderline, _, _ = fs.classify(eligible, collected, uses, denials)
    old_by = defaultdict(list)
    new_by = defaultdict(list)
    for row in old_mentions:
        old_by[row["pmid"]].append(row)
    for row in fresh:
        new_by[row["pmid"]].append(row)
    a = a.copy().set_index("pmid", drop=False)
    # Reuse the database import's article-level aggregation rules.
    for p, old in eligible.items():
        for field, value in (fs.article_changes(old, old_by[p], new_by[p]).items()
                             if p in new_by else []):
            if field not in a:
                a[field] = ""
            a.at[p, field] = "" if value is None else value
    new_rows = []
    for row in fresh:
        old = articles[row["pmid"]]
        new_rows.append({**row, **{c: old.get(c, "") for c in (
            "query_year", "journal_label", "journal_stratum", "title", "article_type",
            "in_main_analysis", "pmc_url")}})
    # Retain the workbook mention schema without database-specific identifiers.
    m = pd.concat([m, pd.DataFrame(new_rows).reindex(columns=m.columns)], ignore_index=True).fillna("")
    # Populate supplementary section fields from all retained evidence,
    # including baseline mentions.
    final_by = defaultdict(list)
    for row in m.to_dict("records"):
        final_by[row["pmid"]].append(row)
    for section in fs.EXTRA:
        for suffix in ("present", "ai_found", "author_use", "tools", "evidence"):
            if f"{section}_{suffix}" not in a:
                a[f"{section}_{suffix}"] = ""
        for p, old in eligible.items():
            here = [r for r in final_by[p] if r["section"] == section]
            a.at[p, f"{section}_present"] = yes_no(collected[old["pmcid"]]["present"].get(section))
            a.at[p, f"{section}_ai_found"] = yes_no(here)
            a.at[p, f"{section}_author_use"] = yes_no(any(r["counts_as_use"] == "Yes" for r in here))
            a.at[p, f"{section}_tools"] = "; ".join(unique(r["tool_name"] for r in here))
            a.at[p, f"{section}_evidence"] = " || ".join(unique(shorten(r["evidence"]) for r in here))
    a = a.reset_index(drop=True)
    # Define full-text eligibility separately from the historical research
    # article-type flag.
    a["in_analysis_scope"] = a.pmc_full_text.map(lambda v: yes_no(v == "Yes"))
    a = a.drop(columns=[c for c in a if c.startswith("expanded_")])
    m = m.drop(columns=[c for c in m if c.startswith("expanded_")])
    check_consistency(a, m)
    return a, m, pd.DataFrame(borderline)


def screening_counts(a):
    # Count articles rather than individual mentions across all retrieved
    # article types.
    groups = [("All years", "All journals", a)]
    groups += [(year, "All journals", part) for year, part in a.groupby("query_year", sort=True)]
    groups += [(year, journal, part) for (year, journal), part in a.groupby(["query_year", "journal_label"], sort=True)]
    rows = []
    for year, journal, part in groups:
        base = part[part.pmc_full_text.eq("Yes")]
        use = base.regex_author_use.eq("Yes")
        neg = base.regex_negative_declaration_only.eq("Yes") & ~use
        rows.append({"year": year, "journal": journal, "selected_records": len(part),
                     "screened_full_texts": len(base), "possible_AI_use": int(use.sum()),
                     "possible_nonuse_only": int(neg.sum()), "flagged_articles": int((use | neg).sum()),
                     "not_flagged": int((~(use | neg)).sum())})
    return pd.DataFrame(rows)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_workbook(output, a, m, journals, log, border, folder, excluded):
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}. Choose --output or rename it.")
    output.parent.mkdir(parents=True, exist_ok=True)
    eligible = a.pmc_full_text.eq("Yes")
    use = a.regex_author_use.eq("Yes")
    neg = a.regex_negative_declaration_only.eq("Yes") & ~use
    fields = [c for c in ("query_year", "journal_label", "pmid", "pmcid", "title", "article_type",
                          "regex_author_use_in", "regex_ai_found_in", "regex_tools_used",
                          "regex_generic_terms_used", "regex_nonuse_statement", "pmc_url") if c in a]
    queue = a.loc[eligible & (use | neg), fields].copy()
    queue.insert(0, "candidate_type", use[queue.index].map({True: "Possible AI use", False: "Possible non-use only"}))
    notes = ["AUTOMATED SCREENING ONLY: no manual verification has been performed.",
             "Candidates: one row per flagged article. Mentions: retained automated evidence, including non-use and other roles.",
             "Articles: one row per selected PMID. in_analysis_scope=Yes includes all article types with retrieved PMC full text.",
             "in_main_analysis is the historic A1-A3 article-type flag, not the scope of this workbook.",
             "A positive candidate has at least one accepted author-use mention; a non-use-only candidate has a detected denial and no positive use.",
             "No flag does not establish non-use. Limited denials and all other classifications need human assessment.",
             "Mentions is not a comprehensive list of every AI-related word in the full text. Borderline cases are audit-only.",
             "The human_oversight column is an automated classification of reported oversight, not a human review.",
             "The built-in completeness score is 0-4; it is not the manuscript's manual completeness measure.",
             "The Journals sheet records search counts, which may include duplicates across years; Screening_counts uses unique selected PMIDs.",
             "The raw screening workbook contains saved section text and the original run settings."]
    run = pd.read_excel(config.OUTPUT_FILE, sheet_name="Run_info", keep_default_na=False)
    extra = pd.DataFrame([("Public runner", Path(__file__).name),
                          ("Final disclosure screening groups", ", ".join(fs.ALL_SECTIONS)),
                          ("Analysis scope", "All article types with retrieved PMC full text"),
                          ("Positive abstract/other vocabulary", "All enabled non-company entries, except: " + ("; ".join(excluded) or "none")),
                          ("Non-use vocabulary", "All enabled non-company entries across ten groups"),
                          ("PMC XML cache", str(folder)),
                          ("Current base screening signature", code_signature()),
                          ("Raw workbook SHA-256", sha256_file(config.OUTPUT_FILE))], columns=["Setting", "Value"])
    run = pd.concat([run, extra], ignore_index=True)
    report.SECTIONS_TO_SCREEN = list(fs.ALL_SECTIONS)
    report.COLUMN_HELP["in_analysis_scope"] = "Yes for any article type with retrieved PMC full text."
    a = report.order_article_columns(a)
    groups = report.group_lookup(report.MENTION_GROUPS)
    guide = report.column_guide([("Articles", a, report.article_group), ("Mentions", m, groups)])
    with tempfile.TemporaryDirectory(dir=output.parent) as td:
        temporary = Path(td) / output.name
        with pd.ExcelWriter(temporary, engine="openpyxl") as writer:
            report.write_sheet(writer, "Read_me", pd.DataFrame({report.READ_ME_HEADER: notes}))
            report.write_sheet(writer, "Candidates", queue)
            report.write_sheet(writer, "Screening_counts", screening_counts(a))
            report.write_sheet(writer, "Articles", a, report.article_group, freeze_column="D")
            sheet = report.write_sheet(writer, "Mentions", m, groups, freeze_column="E")
            report.colour_sections(sheet, m, header_row=2)
            report.write_sheet(writer, "Journals", journals)
            report.write_sheet(writer, "Column_guide", guide)
            report.write_sheet(writer, "Run_info", run)
            tools = report.codebook_tools()
            final_codes = {t.code for t in fs.full_extra_tools(excluded)}
            tools["positive_abstract_other_enabled"] = tools.code.map(lambda c: yes_no(c in final_codes))
            tools["nonuse_all_ten_enabled"] = tools.code.map(lambda c: yes_no(c in es.NONUSE_CODES))
            report.write_sheet(writer, "Codebook_tools", tools)
            report.write_sheet(writer, "Codebook_codes", report.codebook_codes())
            report.write_sheet(writer, "Codebook_sections", report.codebook_sections())
            report.write_sheet(writer, "Reclassification_log", log)
            if not border.empty:
                report.write_sheet(writer, "Borderline_audit", border)
        # Publish without overwriting a previous output.
        with output.open("xb"):
            pass
        try:
            os.replace(temporary, output)
        except BaseException:
            output.unlink(missing_ok=True)
            raise
    print(f"\nSaved {output}\n{len(queue):,} flagged articles (not manually confirmed).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 1)))
    parser.add_argument("--xml-dir", type=Path, help="Exact cached PMC XML batch directory, if auto-detection is ambiguous.")
    parser.add_argument("--output", type=Path, default=config.PROJECT_DIR / f"ai_use_fullscope_{min(config.YEARS)}_{max(config.YEARS)}.xlsx")
    parser.add_argument("--exclude-positive", action="append", default=[], help="Optional tool entry to exclude from the final positive abstract/other scan. Do not use for default screening.")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1.")
    es.require_original_config()
    if not config.OUTPUT_FILE.is_file():
        parser.error(f"{config.OUTPUT_FILE} not found. Run scraper.py first.")
    if args.output.exists():
        parser.error(f"{args.output} already exists. Rename it or choose another --output.")
    excluded = fs.check_excluded(args.exclude_positive)
    a, m, journals, log = load_and_classify()
    check_consistency(a, m)
    all_articles = {r["pmid"]: {"pmcid": r["pmcid"]} for r in a.to_dict("records")}
    folder, paths = es.locate_xml(config.CHECKPOINT_DIR.resolve(), all_articles, args.xml_dir)
    a, m, border = run_full_scope(a, m, paths, args.workers, excluded)
    write_workbook(args.output.resolve(), a, m, journals, log, border, folder, excluded)


if __name__ == "__main__":
    main()
