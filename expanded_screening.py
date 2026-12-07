"""Supplementary screening of cached PMC full text.

The positive-use pass screens abstract and other text for all six usage
categories, with restricted tool eligibility. A separate non-use pass covers
all ten section groups using the original non-use rules. Original mentions and
manual reviews are retained; XML exclusions remain in effect.

Run python expanded_screening.py for a standalone audit workbook, or python
analysis.py for integrated results. Use --baseline PATH to specify the original
analysis workbook.

No network requests are made. Only trusted local pickle caches should be used.
Output is a new workbook of automated candidates, not manually verified
disclosures.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import replace
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import analysis
import report
import config
import screening
import table
from helpers import stable_signature, unique, yes_no, shorten
from categories import category_codes_in, categories_for
from postprocess_classification import _vendor, CLAUDE_CODE_AS_CLAUDE, CLAUDE_CODE_RE
from pubmed import (assign_single_year, limit_per_year, normalize_pmcid,
                    pmc_ids, selection_signature)
from sections import collect_sections, remove_elements

EXTRA = ("abstract", "other")
NONUSE_SECTIONS = tuple(config.SECTIONS_TO_SCREEN) + EXTRA
# Exclusions are restricted to the supplementary pass; the original
# eight-section screen remains unchanged.
EXCLUDED_EXTRA_NAMES = frozenset({
    "AI (bare term)", "AI image generation (generic)", "Chatbot (generic)",
    "Generative AI (generic)", "Google Translate",
    "Large language model (generic)", "LLM platforms and frameworks",
})
ORIGINAL_FIND_HITS = screening.find_hits
ORIGINAL_IS_NEGATED = screening.is_negated
ORIGINAL_ACTIVE_TOOLS = tuple(screening.ACTIVE_TOOLS)
# Exclude generic terms, company references and financial ties from the
# supplementary positive-use pass.
EXTRA_TOOLS = tuple(t for t in ORIGINAL_ACTIVE_TOOLS
                    if t.name not in EXCLUDED_EXTRA_NAMES
                    and t.category not in (table.GENERIC, table.COMPANY)
                    and t.code != "T98"
                    and (not t.sections or set(EXTRA) & set(t.sections)))
EXTRA_CODES = frozenset(t.code for t in EXTRA_TOOLS)
# Extend the original non-financial tool patterns to all screened sections for
# the non-use pass only.
NONUSE_TOOLS = tuple(replace(t, sections=tuple(unique((*t.sections, *NONUSE_SECTIONS))))
                     if t.sections else t for t in ORIGINAL_ACTIVE_TOOLS
                     if t.category != table.COMPANY)
NONUSE_REASON = "New explicit non-use passage"
NONUSE_CODES = frozenset(t.code for t in NONUSE_TOOLS)
ORIGINAL_ANALYSIS_FIND_HITS = analysis.find_hits
ORIGINAL_NAMED_SECTIONS = tuple(screening.NAMED_SECTIONS)
ORIGINAL_STUDY_PARTS = tuple(screening.STUDY_PARTS)
# Process-local state initialised for multiprocessing, including Windows spawn.
WANTED = set()
STUDIED = {}
TITLES = {}
# Recognise explicit non-use declarations regardless of purpose.
EXTRA_DENIAL = re.compile(
    r"\bno\s+\[AI\](?:\s+(?:tools?|technolog(?:y|ies)|systems?|models?))?"
    r"\s+(?:was|were|has\s+been|have\s+been)\s+"
    r"(?:used|utili[sz]ed|employed|applied|involved)\b"
    r"|\b(?:we|the\s+authors?|authors)\s+(?:did\s+not|have\s+not|had\s+not|never)"
    r"\s+(?:use[sd]?|utili[sz]e[sd]?|employ(?:ed)?|appl(?:y|ied))\s+"
    r"(?:any\s+|an?\s+|the\s+)?\[AI\]", re.IGNORECASE)
# Recognise explicit author-use and passive-use constructions for named tools,
# subject to the existing ambiguity and context restrictions.
EXTRA_NAMED_USE = re.compile(
    r"\b(?:we|the\s+authors?|authors)\s+(?:also\s+|have\s+)?"
    r"(?:used|utili[sz]ed|employed|applied|leveraged)\s+"
    r"(?:the\s+)?\[AI\]\s+(?:for|to)\b"
    r"|\[AI\]\s+(?:was|were|has\s+been|have\s+been)\s+"
    r"(?:also\s+|only\s+)?(?:used|utili[sz]ed|employed|applied)\s+(?:for|to)\b",
    re.IGNORECASE)


def normal_text(value):
    return " ".join(str(value or "").split())


def positive(value):
    return str(value or "").strip().casefold() == "yes"


def evidence_key(row):
    """Identify evidence by article, tool family and normalised sentence,
    independent of section.

    Rescued disclosures and their original locations share a key. The audit
    retains individual locations for review.
    """
    return (normalize_pmcid(row.get("pmcid", "")),
            screening.tool_key(str(row.get("tool_code", ""))),
            normal_text(row.get("evidence", "")).casefold())


def denial_key(row):
    # Match rescued denials against the same text in its original location.
    return (normalize_pmcid(row.get("pmcid", "")),
            normal_text(row.get("evidence", "")).casefold())


def read_selected(path, sheet_name, required, optional=()):
    """Read selected fields, accounting for the workbook's banner row."""
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet_name not in book.sheetnames:
            raise ValueError(f"{path.name} has no {sheet_name!r} sheet.")
        rows = book[sheet_name].iter_rows(values_only=True)
        wanted = set(required) | set(optional)
        for row in rows:
            names = [str(x).strip() if x is not None else "" for x in row]
            if set(required).issubset(names):
                indices = {n: i for i, n in enumerate(names) if n in wanted}
                break
        else:
            raise ValueError(f"Cannot find the required columns in {sheet_name}: "
                             + ", ".join(required))
        for row in rows:
            if not any(x is not None for x in row):
                continue
            yield {name: str(row[i]).strip() if i < len(row) and row[i] is not None
                   else "" for name, i in indices.items()}
    finally:
        book.close()


def read_baseline(path):
    required = ("pmid", "pmcid", "query_year", "journal_label", "title",
                "pmc_full_text", "in_main_analysis", "regex_ai_mentioned",
                "regex_author_use")
    all_articles = {}
    eligible = {}
    for row in read_selected(path, "Articles", required,
                             ("human_reviewed", "human_ai_used", "human_sample", "regex_negative_declaration_only")):
        pmid = row["pmid"]
        if not pmid:
            continue
        if pmid in all_articles:
            raise ValueError(f"Duplicate PMID in baseline: {pmid}")
        row["pmcid"] = normalize_pmcid(row["pmcid"])
        all_articles[pmid] = row
        if positive(row["pmc_full_text"]) and positive(row["in_main_analysis"]):
            if not row["pmcid"]:
                raise ValueError(f"Eligible PMID {pmid} has no PMCID.")
            eligible[pmid] = row
    if not eligible:
        raise ValueError("No eligible research articles with full text in baseline.")
    wanted = {r["pmcid"] for r in eligible.values()}
    old_uses, studied, old_denials = set(), defaultdict(set), set()
    for row in read_selected(path, "Mentions", ("pmcid", "tool_code",
                                               "evidence", "role_code", "counts_as_use")):
        pmcid = normalize_pmcid(row["pmcid"])
        if pmcid not in wanted:
            continue
        if positive(row["counts_as_use"]):
            old_uses.add(evidence_key(row))
        if row["role_code"] == "R6":
            old_denials.add(denial_key(row))
        if row["role_code"] in screening.STUDY_ROLES:
            studied[pmcid].add(screening.tool_key(row["tool_code"]))
    expected = {r["pmcid"] for r in eligible.values()
                if positive(r["regex_author_use"])}
    actual = {k[0] for k in old_uses}
    if expected != actual:
        print(f"WARNING: {len(expected ^ actual)} PMCIDs have inconsistent "
              "author-use flags between baseline Articles and Mentions. "
              "Article counts will use Articles; inspect those differences.", flush=True)
    return all_articles, eligible, old_uses, dict(studied), old_denials


def locate_xml(cache, all_articles, explicit=None):
    """Locate the existing PMC download cache without contacting NCBI."""
    if explicit:
        folder = Path(explicit).expanduser().resolve()
    else:
        root = cache / "pmc_xml"
        # Reproduce the scraper cache fingerprint using the original selection
        # order and baseline identifiers.
        selection_file = cache / "selection" / selection_signature() / "selection.pkl.gz"
        folder = None
        if selection_file.is_file():
            selected = assign_single_year(pd.read_pickle(selection_file))
            selected = limit_per_year(selected, config.MAX_ARTICLES_PER_YEAR)
            ids = [str(pmid) for pmid in selected["pmid"]]
            if set(ids) == set(all_articles):
                pmcids = unique(all_articles[p]["pmcid"] for p in ids
                                if all_articles[p]["pmcid"])
                candidate = root / stable_signature(pmcids)
                if candidate.is_dir():
                    folder = candidate
        if folder is None:
            folders = sorted(p for p in root.glob("*") if p.is_dir()
                             and any(p.glob("batch_*.pkl.gz")))
            if len(folders) == 1:
                folder = folders[0]
                print("Using the only PMC XML cache found. All eligible "
                      "PMCIDs will be checked against the baseline.", flush=True)
            else:
                raise ValueError("Could not identify the original PMC cache. "
                                 "Specify its folder with --xml-dir PATH. "
                                 "Available folders: " + ", ".join(str(p) for p in folders))
    paths = sorted(folder.glob("batch_*.pkl.gz"))
    if not paths:
        raise FileNotFoundError(f"No downloaded PMC batches in {folder}")
    return folder, paths


def expanded_is_negated(masked, section):
    return ORIGINAL_IS_NEGATED(masked, section) or (
        section in EXTRA and bool(EXTRA_DENIAL.search(masked)))


def expanded_find_hits(sentence, section):
    """Match eligible tool names using the existing ambiguity safeguards."""
    if section not in EXTRA:
        return ORIGINAL_FIND_HITS(sentence, section)
    # Exclude ineligible tools before matching to prevent interference with
    # overlap resolution.
    previous = screening.ACTIVE_TOOLS
    try:
        screening.ACTIVE_TOOLS = EXTRA_TOOLS
        hits = ORIGINAL_FIND_HITS(sentence, section)
    finally:
        screening.ACTIVE_TOOLS = previous
    # Extend explicit named-tool use to concrete non-writing purposes in the
    # supplementary sections.
    for tool in EXTRA_TOOLS:
        if tool.named_needs_ai or tool.code not in screening.NAMED_REGEX:
            continue
        if tool.sections and section not in tool.sections:
            continue
        if tool.code in screening.CONTEXT_REGEX and not screening.CONTEXT_REGEX[tool.code].search(sentence):
            continue
        if tool.code in screening.EXCLUDE_REGEX and screening.EXCLUDE_REGEX[tool.code].search(sentence):
            continue
        for match in screening.NAMED_REGEX[tool.code].finditer(sentence):
            if screening.name_excluded(tool, sentence, match.start(), match.end()):
                continue
            candidate = screening.Hit(match.start(), match.end(), tool, match.group())
            if screening.overlaps(candidate, hits):
                continue
            lo, hi = screening.clause_bounds(sentence, candidate.start)
            masked = screening.mask_hits(sentence, [candidate], lo, hi)
            if (EXTRA_NAMED_USE.search(masked) and
                    categories_for(screening.classify_purposes(masked), masked)):
                hits.append(candidate)
    return screening.keep_longest(hits)


def setup_worker(wanted, studied, titles):
    global WANTED, STUDIED, TITLES
    WANTED, STUDIED, TITLES = wanted, studied, titles
    screening.NAMED_SECTIONS = tuple(unique((*ORIGINAL_NAMED_SECTIONS, *EXTRA)))
    screening.STUDY_PARTS = tuple(unique((*ORIGINAL_STUDY_PARTS, *EXTRA)))
    screening.find_hits = expanded_find_hits
    screening.is_negated = expanded_is_negated
    analysis.find_hits = expanded_find_hits


def restore_original_rules():
    """Restore the original rules after temporary worker-local modifications."""
    screening.NAMED_SECTIONS = ORIGINAL_NAMED_SECTIONS
    screening.STUDY_PARTS = ORIGINAL_STUDY_PARTS
    screening.find_hits = ORIGINAL_FIND_HITS
    screening.is_negated = ORIGINAL_IS_NEGATED
    analysis.find_hits = ORIGINAL_ANALYSIS_FIND_HITS


def screen_extra_nonuse(sections, pmcid):
    """Screen all eligible sections for explicit non-use using the original
    classifier and extended tool eligibility.

    Retain the original role, tense and exception rules. Suppress isolated
    denials when the sentence also contains an affirmed use; this pass adds no
    positive mentions.
    """
    previous_tools = screening.ACTIVE_TOOLS
    previous_find = screening.find_hits
    previous_negated = screening.is_negated
    output = []
    try:
        screening.ACTIVE_TOOLS = NONUSE_TOOLS
        screening.find_hits = ORIGINAL_FIND_HITS
# Combine supplementary explicit-denial patterns with section-specific negation
# rules.
        screening.is_negated = lambda masked, section: (
            ORIGINAL_IS_NEGATED(masked, section) or bool(EXTRA_DENIAL.search(masked)))
        for section in NONUSE_SECTIONS:
            for block in sections.get(section, []):
                headings = screening.block_headings(block)
                sentences = [sentence for line in screening.content_lines(block)
                             for sentence in screening.split_sentences(line)]
                for i, sentence in enumerate(sentences):
                    # Prefilter sentences using the original negation
                    # vocabulary.
                    if not screening.NEGATION_WORD_RE.search(sentence):
                        continue
                    found = screening.screen_sentence(sentence, section)
                    if any(screening.counts_as_use(m) for m in found):
                        continue
                    for m in found:
                        if m["role"] != "R6" or m["tense"] != "E4":
                            continue
                        m["section_heading"] = headings[0] if headings else ""
                        m["context"] = screening.context_for(sentences, i, section)
                        row = screening.mention_row(m, pmcid)
                        row.update(vendor=_vendor(m), tool_family=analysis.family_of(m["tool_code"]),
                                   before_study_tool_filter="No", usage_categories="",
                                   oversight_codes="", human_oversight="", oversight_evidence="",
                                   access_date="", prompts_reported="", nonuse_pass="Yes")
                        output.append(row)
    finally:
        screening.ACTIVE_TOOLS = previous_tools
        screening.find_hits = previous_find
        screening.is_negated = previous_negated
    return output


def screen_article_extra(article, pmcid):
    # Retain XML exclusions and omit keyword groups from abstract screening.
    remove_elements(article, {"kwd-group"})
    sections = collect_sections(article)
    present = {section: any(
        line.strip() for block in sections.get(section, [])
        for line in screening.content_lines(block)) for section in EXTRA}
    mentions = []
    for section in EXTRA:
        for block in sections.get(section, []):
            mentions.extend(screening.screen_block(block, section))
    if CLAUDE_CODE_AS_CLAUDE:
        for m in mentions:
            if m["tool_code"] == "T72" and CLAUDE_CODE_RE.search(m["tool_raw"]):
                m["tool_code"] = "T05"
    assert all(m["tool_code"] in EXTRA_CODES for m in mentions)
    # Retain pre-demotion positive cues for the sensitivity audit.
    prior = [screening.counts_as_use(m) for m in mentions]
    studied = set(STUDIED.get(pmcid, ()))
    studied.update(screening.title_tools({"title": [TITLES.get(pmcid, "")]}))
    screening.demote_study_tools(mentions, studied)
    output = []
    for m in mentions:
        m["pmcid"] = pmcid
    for before, m in zip(prior, analysis.add_occurrences(mentions)):
        row = screening.mention_row(m, pmcid)
        row["vendor"] = _vendor(m)
        row["tool_family"] = analysis.family_of(m["tool_code"])
        row["before_study_tool_filter"] = "Yes" if before else "No"
        # Annotate borderline candidates with purpose and oversight without
        # changing their final role or use flag.
        code_input = dict(m)
        if before and not screening.counts_as_use(m):
            code_input["role"] = "R1"
        coded = analysis.code_mention(code_input)
        # The original U6 pattern cannot consume the bracketed [AI] marker.
        # Extend the fallback only for explicit, otherwise uncategorised
        # activities in the supplementary pass; retain U1-U5 and
        # unspecified-purpose decisions.
        if screening.counts_as_use(code_input) and not coded["categories"]:
            clean, hits, merged, pos = analysis.locate_tool(
                code_input["evidence"], section=m["section"],
                tool_code=m["tool_code"], occurrence=m.get("occurrence", 0))
            limit = (analysis.affirmed_limit(clean, hits, merged[pos], m["section"])
                     if pos is not None else None)
            cue = analysis.purpose_text(clean, hits, merged, pos, limit)
            if categories_for(analysis.classify_purposes(cue), cue.replace("[AI]", "tool")) == ["U6"]:
                coded["categories"] = ["U6"]
        row["usage_categories"] = analysis.usage_text(coded["categories"])
        row["oversight_codes"] = "; ".join(coded["oversight"])
        row["human_oversight"] = "; ".join(analysis.oversight_label(c)
                                          for c in coded["oversight"])
        row["oversight_evidence"] = coded["oversight_evidence"]
        row["access_date"] = coded["access_date"]
        row["prompts_reported"] = ("Yes" if coded["prompts_reported"] else "No") \
            if before or screening.counts_as_use(m) else ""
        output.append(row)
    output.extend(screen_extra_nonuse(sections, pmcid))
    return output, present


def scan_batch(path):
    """Screen one cached download batch without network access or writes."""
    results = {}
    responses = pd.read_pickle(path)
    for payload in responses:
        root = ET.fromstring(payload)
        for article in list(root.iter("article")):
            ids = [p for p in pmc_ids(article) if p in WANTED]
            if not ids:
                continue
            pmcid = ids[0]
            if pmcid in results:
                continue
            results[pmcid] = screen_article_extra(article, pmcid)
    return results


def run_scan(paths, eligible, studied, workers):
    titles = {r["pmcid"]: r["title"] for r in eligible.values()}
    wanted = set(titles)
    collected, presence = {}, {}
    initargs = (wanted, studied, titles)
    if workers == 1:
        setup_worker(*initargs)
        iterator = map(scan_batch, paths)
        pool = None
    else:
        pool = ProcessPoolExecutor(max_workers=workers, initializer=setup_worker,
                                   initargs=initargs)
        iterator = pool.map(scan_batch, paths, chunksize=4)
    try:
        for i, results in enumerate(iterator, 1):
            for pmcid, (rows, present) in results.items():
                collected.setdefault(pmcid, rows)
                presence.setdefault(pmcid, present)
            if i % 50 == 0 or i == len(paths):
                print(f"  {i:,}/{len(paths):,} batches; "
                      f"{len(collected):,}/{len(wanted):,} eligible PMCIDs screened", flush=True)
    finally:
        if pool is not None:
            pool.shutdown()
        else:
            restore_original_rules()
    missing = wanted - set(collected)
    if missing:
        examples = ", ".join(sorted(missing)[:10])
        raise RuntimeError(f"Cache is incomplete for this baseline: {len(missing):,} "
                           f"eligible PMCIDs missing (e.g. {examples}). "
                           "No comparison workbook was written. Select the original "
                           "full cache with --xml-dir.")
    return collected, presence


def make_tables(eligible, old_uses, collected, old_denials=()):
    articles, all_rows, queue = [], [], []
    for pmid, a in eligible.items():
        old = positive(a["regex_author_use"])
        rows = collected[a["pmcid"]]
        new_positive = False
        additional = False
        borderline = False
        seen_extra = set()
        seen_denials = set()
        new_denial = False
        for hit in rows:
            row = {"pmid": pmid, "pmcid": a["pmcid"], "year": a["query_year"],
                   "journal": a["journal_label"], "title": a["title"],
                   "original_candidate": "Yes" if old else "No",
                   "original_manual_reviewed": a.get("human_reviewed", ""),
                   "original_manual_ai_used": a.get("human_ai_used", ""),
                   **hit}
            same = evidence_key(row) in old_uses
            used = positive(row["counts_as_use"])
            before = positive(row["before_study_tool_filter"])
            row["same_positive_sentence_in_baseline"] = "Yes" if same else "No"
            identity = (evidence_key(row), row["tool_code"],
                        normal_text(row["model_version"]).casefold(),
                        row["usage_categories"], row["oversight_codes"],
                        row["prompts_reported"], row["access_date"])
            if positive(row.get("nonuse_pass")):
                dkey = denial_key(row)
                if dkey in old_denials:
                    label = "Already detected non-use sentence"
                elif (dkey, row["tool_code"]) in seen_denials:
                    label = "Repeated extra non-use sentence"
                else:
                    label = NONUSE_REASON
                    new_denial = True
                    seen_denials.add((dkey, row["tool_code"]))
            elif used:
                new_positive = True
                if same:
                    label = "Already detected positive sentence"
                elif identity in seen_extra:
                    label = "Repeated extra positive sentence"
                elif old:
                    label = "Additional passage in original candidate"
                    additional = True
                else:
                    label = "New candidate article"
                    additional = True
                seen_extra.add(identity)
            elif before and not same:
                label = "Borderline: author-use cue, demoted as study tool"
                borderline = True
            else:
                label = "Other AI mention (not positive)"
            row["review_reason"] = label
            row["pmc_url"] = f"https://pmc.ncbi.nlm.nih.gov/articles/{a['pmcid']}/"
            all_rows.append(row)
            if label in {"New candidate article", "Additional passage in original candidate",
                         "Borderline: author-use cue, demoted as study tool", NONUSE_REASON}:
                queue.append(row)
        articles.append({"pmid": pmid, "pmcid": a["pmcid"],
                         "year": a["query_year"], "journal": a["journal_label"],
                         "title": a["title"],
                         "original_AI_mentioned": positive(a["regex_ai_mentioned"]),
                         "original_candidate": old,
                         "extra_AI_mentioned": any(not positive(r.get("nonuse_pass")) for r in rows),
                         "new_nonuse_passage": new_denial,
                         "original_negative_only": positive(a.get("regex_negative_declaration_only")),
                         "new_negative_only_candidate": new_denial and not old and not new_positive and not positive(a.get("regex_negative_declaration_only")),
                         "extra_candidate": new_positive,
                         "new_candidate_article": new_positive and not old,
                         "new_positive_passage": additional,
                         "borderline_study_tool": borderline,
                         "combined_automated_candidate": old or new_positive,
                         "original_manual_reviewed": a.get("human_reviewed", ""),
                         "original_manual_ai_used": a.get("human_ai_used", ""),
                         "pmc_url": f"https://pmc.ncbi.nlm.nih.gov/articles/{a['pmcid']}/"})
    a = pd.DataFrame(articles)
    rows = []
    for year, part in [("All years", a), *list(a.groupby("year", sort=True))]:
        rows.append({"year": year, "eligible_research_articles": len(part),
                     "original_AI_mentioned": int(part.original_AI_mentioned.sum()),
                     "original_candidates": int(part.original_candidate.sum()),
                     "articles_with_AI_mentions_in_extra_sections": int(part.extra_AI_mentioned.sum()),
                     "articles_with_positive_use_in_extra_sections": int(part.extra_candidate.sum()),
                     "new_candidate_articles": int(part.new_candidate_article.sum()),
                     "original_candidates_with_additional_positive_passages": int((part.original_candidate & part.new_positive_passage).sum()),
                     "articles_with_borderline_study_tool_passages": int(part.borderline_study_tool.sum()),
                     "combined_automated_candidates": int(part.combined_automated_candidate.sum()),
                     "articles_with_new_nonuse_passages": int(part.new_nonuse_passage.sum()),
                     "new_negative_only_candidates": int(part.new_negative_only_candidate.sum())})
    fields = ["review_reason", "pmid", "pmcid", "year", "journal", "title",
              "section", "section_heading", "tool_name", "tool_as_written", "model_version", "tool_family",
              "role_code", "role", "tense_code", "tense", "counts_as_use", "before_study_tool_filter",
              "usage_categories", "oversight_codes", "human_oversight", "evidence", "context", "oversight_evidence",
              "access_date", "prompts_reported", "original_candidate", "original_manual_reviewed",
              "original_manual_ai_used", "same_positive_sentence_in_baseline", "pmc_url", "tool_code",
              "vendor", "category", "access", "generative_ai", "nonuse_pass"]
    q = pd.DataFrame(queue, columns=fields)
    m = pd.DataFrame(all_rows, columns=fields)
    if not q.empty:
        priorities = {"New candidate article": 0, "Additional passage in original candidate": 1,
                      "Borderline: author-use cue, demoted as study tool": 2, NONUSE_REASON: 3}
        q = q.assign(_priority=q.review_reason.map(priorities)).sort_values(
            ["_priority", "year", "journal", "pmid", "section"]).drop(columns="_priority")
    flags = [c for c in a.columns if a[c].dtype == bool]
    a[flags] = a[flags].replace({True: "Yes", False: "No"})
    return pd.DataFrame(rows), q, m, a


def safe_text(value):
    if not isinstance(value, str):
        return value
    value = ILLEGAL_CHARACTERS_RE.sub("", value)
    # Store article excerpts as literal text, not Excel formulas.
    if value.startswith(("=", "+", "-", "@")):
        value = "'" + value
    return value[:32000]


def next_output(requested):
    path = Path(requested).expanduser().resolve()
    if path.suffix.lower() != ".xlsx":
        raise ValueError("The output filename must end in .xlsx.")
    if not path.exists():
        return path
    for n in range(2, 10000):
        candidate = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError("Could not find an unused output filename.")


def write_report(path, baseline, xml_folder, summary, queue, mentions, articles):
    info = pd.DataFrame({"How to use this workbook": [
        "Additional automated screening only; not a new manually verified dataset.",
        f"Baseline: {baseline}", f"PMC XML cache: {xml_folder}",
        "The eligible research population is taken from the baseline Articles sheet.",
        "Abstract and remaining unclassified text (other) are screened for all six purposes.",
        "Original screening rows and manual annotations are unchanged. New R6/E4 evidence can update the automated negative flags in any of the ten section groups.",
        "Nonuse_review_queue contains only new explicit non-use passages, including generic AI terms; positive restrictions remain unchanged.",
        "References, supplementary files and the original XML exclusions are retained; keywords are excluded.",
"The supplementary pass excludes seven tool entries and retains existing restrictions on generic and company-only terms.",
        "Review_queue: first inspect new candidate articles, then new passages in previously flagged articles, then borderline study-tool cases.",
        "All_extra_mentions: inspect any AI mentions, including those not classified as author use. This can reveal unusual expressions missed by the contextual rules.",
        "Already detected positive sentence means the same normalised sentence and tool family appeared in the original Mentions sheet. Repeated wording can also occur in different locations.",
        "The original study-tool demotion is applied only to extra mentions. Borderline rows retain their pre-demotion author-use signal for review.",
        "The section_heading is the first heading of the extracted text block, when available. It is not necessarily an exact subsection label.",
        "Combined automated candidates = union of original positive candidates and additional positive candidates, not a confirmed disclosure rate.",
"New passages require manual verification before inclusion in the confirmed dataset.",
        "Article_comparison contains one row per eligible PMID; mention sheets may contain several rows per article.",
    ]})
    # Write to a temporary workbook before publishing the completed report.
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.stem + ".writing.xlsx")
    try:
        with pd.ExcelWriter(temp, engine="openpyxl") as writer:
            for name, df in [("Read_me", info), ("Summary", summary), ("Review_queue", queue[queue["review_reason"] != NONUSE_REASON]),
                             ("Nonuse_review_queue", queue[queue["review_reason"] == NONUSE_REASON]),
                             ("All_extra_mentions", mentions), ("Article_comparison", articles)]:
                clean = df.copy()
                for col in clean.select_dtypes(include="object").columns:
                    clean[col] = clean[col].map(safe_text)
                clean.to_excel(writer, sheet_name=name, index=False)
                ws = writer.sheets[name]
                ws.freeze_panes = "B2" if name != "Read_me" else "A2"
                if name != "Read_me":
                    ws.auto_filter.ref = ws.dimensions
                for cell in ws[1]:
                    cell.fill = PatternFill("solid", fgColor="245B66")
                    cell.font = Font(name="Arial", bold=True, color="FFFFFF")
                    cell.alignment = Alignment(wrap_text=True, vertical="center")
                ws.row_dimensions[1].height = 42
                for i, col in enumerate(df.columns, 1):
                    width = 25
                    if col in {"evidence", "context", "oversight_evidence", "title"}:
                        width = 65
                    elif col in {"review_reason", "usage_categories", "human_oversight", "section_heading"}:
                        width = 42
                    elif name == "Read_me":
                        width = 120
                    elif col in {"pmid", "pmcid", "year", "tool_code"}:
                        width = 15
                    ws.column_dimensions[get_column_letter(i)].width = width
        if path.exists():
            raise FileExistsError(f"Output unexpectedly exists: {path}")
        temp.rename(path)
    finally:
        if temp.exists():
            temp.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline", type=Path, default=config.ANALYSIS_FILE,
                        help="Original analysis workbook (Articles and Mentions sheets).")
    parser.add_argument("--cache", type=Path, default=config.CHECKPOINT_DIR,
                        help="Original pubmed_ai_checkpoints folder.")
    parser.add_argument("--xml-dir", type=Path,
                        help="Specify the exact PMC XML cache subfolder if autodetection fails.")
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).resolve().parent / "expanded_screening_audit.xlsx")
    parser.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 1)),
                        help="Number of CPU workers; use 1 for lower memory use.")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    baseline = args.baseline.expanduser().resolve()
    if not baseline.is_file():
        parser.error(f"Baseline not found: {baseline}. Use --baseline with your existing analysis workbook.")
    if set(EXTRA) & set(config.SECTIONS_TO_SCREEN):
        parser.error("This audit expects your ORIGINAL eight-section config.py, not an already expanded one.")
    output = next_output(args.output)
    print(f"Reading baseline: {baseline}", flush=True)
    all_articles, eligible, old_uses, studied, old_denials = read_baseline(baseline)
    print(f"Eligible research articles: {len(eligible):,}; original positive candidates: "
          f"{sum(positive(r['regex_author_use']) for r in eligible.values()):,}", flush=True)
    folder, paths = locate_xml(args.cache.expanduser().resolve(), all_articles, args.xml_dir)
    print(f"Using cached PMC XML: {folder}\nScreening {len(paths):,} batches; no downloads.", flush=True)
    collected, _ = run_scan(paths, eligible, studied, args.workers)
    summary, queue, mentions, articles = make_tables(eligible, old_uses, collected, old_denials)
    write_report(output, baseline, folder, summary, queue, mentions, articles)
    print("\nComparison:\n" + summary.to_string(index=False), flush=True)
    print(f"\nReview queue: {len(queue):,} passage/tool rows.\nSaved: {output}\n"
          "These are AUTOMATED candidates. Keep the original manual reviews unchanged.", flush=True)


# =============================================================================
# INTEGRATION WITH analysis.py (append-only supplementary screening)
# =============================================================================
# Integrate against the original analysis workbook, not the raw output.
# Reclassification of combined rows could alter baseline decisions or remove
# supplementary tool matches.
NEW_REASONS = ("New candidate article", "Additional passage in original candidate")
EXPECTED_MAIN = ("declarations", "acknowledgements", "coi", "methods",
                 "author_contributions", "funding", "data_availability",
                 "figure_legends")


def require_original_config():
    if tuple(config.SECTIONS_TO_SCREEN) != EXPECTED_MAIN:
        raise ValueError("The expanded pass requires your original eight-section "
                         "config.py. Do not add abstract/other to that list.")
    unknown = EXCLUDED_EXTRA_NAMES - {t.name for t in table.TOOLS}
    if unknown:
        raise ValueError("Unknown excluded tool entries: " + ", ".join(sorted(unknown)))


def read_original_frames(path):
    """Read baseline decisions and annotations without reclassifying the evidence."""
    with pd.ExcelFile(path, engine="openpyxl") as book:
        if "Expanded_summary" in book.sheet_names or "expanded_original_candidate" in pd.read_excel(
                book, sheet_name="Articles", header=1, nrows=0).columns:
            raise ValueError("This is already an expanded workbook. Use the original, "
                             "unexpanded analysis workbook as --baseline.")
        def read(name, header):
            return pd.read_excel(book, sheet_name=name, header=header,
                                 dtype={"pmid": str, "pmcid": str},
                                 keep_default_na=False)
        articles = read("Articles", 1)
        mentions = read("Mentions", 1)
        journals = read("Journals", 0)
        log = read("Reclassification_log", 0) if "Reclassification_log" in book.sheet_names else None
    if not {"pmid", "pmcid", "query_year", "journal_label", "title",
            "pmc_full_text", "in_main_analysis", "regex_ai_mentioned",
            "regex_author_use", "regex_ai_statement", "regex_declaration_status"} <= set(articles):
        raise ValueError("Articles is missing original analysis fields. Use the analysis workbook, not the scraper workbook.")
    required = {"pmid", "pmcid", "tool_code", "evidence", "role_code", "tense_code",
                "section", "section_heading", "counts_as_use", "usage_categories",
                "oversight_codes", "model_version", "oversight_evidence", "access_date",
                "prompts_reported", "tool_family", "tool_name"}
    if not required <= set(mentions):
        raise ValueError("Mentions missing original analysis columns: " + ", ".join(sorted(required-set(mentions))))
    if any(c.startswith("expanded_") for c in articles):
        raise ValueError("Use the original, unexpanded analysis workbook.")
    if articles["pmid"].duplicated().any() or (articles["pmid"] == "").any():
        raise ValueError("Original Articles must contain one unique, non-empty PMID per row.")
    # Keep query_year numeric for the original summary functions.
    for frame in (articles, mentions, journals):
        frame["query_year"] = pd.to_numeric(frame["query_year"], errors="raise").astype(int)
    if not set(mentions["pmid"]) <= set(articles["pmid"]):
        raise ValueError("Original Mentions contains PMIDs not present in Articles.")
    # Reject pre-existing article/mention inconsistencies rather than changing
    # baseline decisions.
    old_positive = set(articles.loc[articles["regex_author_use"] == "Yes", "pmid"])
    old_mentions = set(mentions.loc[mentions["counts_as_use"] == "Yes", "pmid"])
    if old_positive != old_mentions:
        raise ValueError(f"Original Articles/Mentions disagree on author use for "
                         f"{len(old_positive ^ old_mentions)} PMIDs. Resolve the "
                         "baseline mismatch before integration. No files written.")
    return articles, mentions, journals, log


def baseline_index(articles, mentions):
    keys = ["pmid", "pmcid", "query_year", "journal_label", "title",
            "pmc_full_text", "in_main_analysis", "regex_ai_mentioned", "regex_author_use"]
    keys += [c for c in ("human_reviewed", "human_ai_used", "human_sample", "regex_negative_declaration_only") if c in articles]
    all_articles, eligible = {}, {}
    for row in articles[keys].to_dict("records"):
        row = {k: str(v) for k, v in row.items()}
        row["pmcid"] = normalize_pmcid(row["pmcid"])
        all_articles[row["pmid"]] = row
        if positive(row["pmc_full_text"]) and positive(row["in_main_analysis"]):
            if not row["pmcid"]:
                raise ValueError(f"Eligible PMID {row['pmid']} has no PMCID.")
            eligible[row["pmid"]] = row
    if not eligible:
        raise ValueError("No eligible research articles with full text.")
    wanted = {r["pmcid"] for r in eligible.values()}
    old_uses, studied, old_denials = set(), defaultdict(set), set()
    for row in mentions[["pmcid", "tool_code", "evidence", "role_code", "counts_as_use"]].to_dict("records"):
        pmcid = normalize_pmcid(row["pmcid"])
        if pmcid not in wanted:
            continue
        if positive(row["counts_as_use"]):
            old_uses.add(evidence_key(row))
        if row["role_code"] == "R6":
            old_denials.add(denial_key(row))
        if row["role_code"] in screening.STUDY_ROLES:
            studied[pmcid].add(screening.tool_key(row["tool_code"]))
    return all_articles, eligible, old_uses, dict(studied), old_denials


def coded_from_saved(row):
    """Convert stored annotations to the analysis_summary input format without
    reclassification.
    """
    return {
        "pmcid": row["pmcid"], "section": row["section"],
        "section_heading": row.get("section_heading", ""),
        "tool_code": row["tool_code"], "role": row["role_code"],
        "tense": row["tense_code"], "evidence": row.get("evidence", ""),
        "context": row.get("context", ""), "model_version": row.get("model_version", ""),
        "categories": category_codes_in(row.get("usage_categories", "")),
        "oversight": [s.strip() for s in str(row.get("oversight_codes", "")).split(";")
                      if s.strip()],
        "oversight_evidence": row.get("oversight_evidence", ""),
        "access_date": row.get("access_date", ""),
        "prompts_reported": positive(row.get("prompts_reported", "")),
    }


def union_text(old, new, separator="; "):
    """Append unique values while preserving existing order and spelling."""
    before = [x for x in str(old or "").split(separator) if x]
    return separator.join(unique([*before, *[x for x in new if x]]))


def add_where(old, original_used):
    """Extend use-location summaries without changing baseline location semantics."""
    if not original_used or old == "Other sections only":
        return "Other sections only"
    return {
        "Disclosure sections only": "Disclosure sections + additional sections",
        "Methods only": "Methods + additional sections",
        "Disclosure sections + Methods": "Disclosure sections + Methods + additional sections",
    }.get(old, "Other sections only")


def integrate_frames(original_articles, original_mentions, eligible, presence,
                     comparison, queue):
    """Append previously unseen positive evidence and retain all baseline mention
    rows.

    Recompute automated article summaries only for affected articles. Preserve
    existing manual values without treating them as reviews of new passages.
    """
    articles = original_articles.copy(deep=True)
    old_columns = list(original_mentions.columns)
    old_mentions = original_mentions.copy(deep=True)
    add_queue = queue[queue["review_reason"].isin(NEW_REASONS)].copy()
    metadata = original_articles.set_index("pmid", drop=False)
    new_rows = []
    for hit in add_queue.to_dict("records"):
        pmid = hit["pmid"]
        article = metadata.loc[pmid]
        if not positive(hit["counts_as_use"]) or hit["tool_code"] not in EXTRA_CODES:
            raise RuntimeError("Invalid supplementary positive row; no output written.")
        row = {**hit, "query_year": int(article["query_year"]),
               "journal_label": article["journal_label"],
               "journal_stratum": article.get("journal_stratum", analysis.stratum_of(article["journal_label"])),
               "article_type": article["article_type"],
               "in_main_analysis": article["in_main_analysis"],
               "pmcid": article["pmcid"], "pmc_url": article.get("pmc_url", hit["pmc_url"])}
        # Leave manual review fields empty for supplementary mentions.
        new_rows.append({k: row.get(k, "") if not k.startswith("human_") or k == "human_oversight" else ""
                         for k in old_columns})
    new = pd.DataFrame(new_rows, columns=old_columns)
    mentions = pd.concat([old_mentions, new], ignore_index=True)
    mentions["expanded_screening_pass"] = ["Original"] * len(old_mentions) + ["Additional"] * len(new)
    mentions["expanded_review_reason"] = [""] * len(old_mentions) + add_queue["review_reason"].tolist()
    pd.testing.assert_frame_equal(mentions.iloc[:len(old_mentions)][old_columns].reset_index(drop=True),
                                  old_mentions.reset_index(drop=True), check_dtype=False)
    by_new = defaultdict(list)
    for row in new.to_dict("records"):
        by_new[row["pmid"]].append(row)
    by_old = defaultdict(list)
    if by_new:
        for row in original_mentions[original_mentions["pmid"].isin(by_new)].to_dict("records"):
            by_old[row["pmid"]].append(row)
    flags = comparison.set_index("pmid")
    indexes = dict(zip(articles["pmid"], articles.index))
    # Record section presence for all eligible articles, including those
    # without matches.
    for section in EXTRA:
        articles[f"{section}_present"] = articles["pmid"].map(
            {p: yes_no(presence[a["pmcid"]][section]) for p, a in eligible.items()}).fillna("")
        for suffix in ("ai_found", "author_use"):
            articles[f"{section}_{suffix}"] = articles["pmid"].map(
                {p: "No" for p in eligible}).fillna("")
        for suffix in ("tools", "evidence"):
            articles[f"{section}_{suffix}"] = ""
    articles["expanded_original_candidate"] = original_articles["regex_author_use"]
    articles["expanded_original_ai_mentioned"] = original_articles["regex_ai_mentioned"]
    for name, source in (("expanded_any_mention", "extra_AI_mentioned"),
                         ("expanded_new_candidate", "new_candidate_article"),
                         ("expanded_borderline_study_tool", "borderline_study_tool")):
        articles[name] = articles["pmid"].map(flags[source]).fillna("")
    articles["expanded_additional_passage"] = articles["pmid"].map({
        p: yes_no(p in by_new and positive(a["regex_author_use"])) for p, a in eligible.items()}).fillna("")
    articles["expanded_review_required"] = articles["pmid"].map({
        p: yes_no(p in by_new) for p in eligible}).fillna("")
    # Retain pre-update article summaries for auditing.
    prior_rows = original_articles[original_articles["pmid"].isin(by_new)].copy()
    for pmid, fresh in by_new.items():
        i = indexes[pmid]
        old = original_articles.loc[i]
        combined = [coded_from_saved(r) for r in [*by_old[pmid], *fresh]]
        # Validate baseline role and tense without re-screening the original
        # evidence.
        for raw, coded in zip([*by_old[pmid], *fresh], combined):
            if screening.counts_as_use(coded) != positive(raw["counts_as_use"]):
                raise ValueError(f"Inconsistent saved role/tense for PMID {pmid}. "
                                 "Original workbook not changed.")
        changes = analysis.analysis_summary(combined)
        # Dedicated declaration fields retain their original section meaning.
        changes.pop("regex_ai_statement_source", None)
        # Update summaries for new positive evidence while retaining prior
        # non-use and other roles.
        changes.update({
            "regex_ai_mentioned": "Yes", "regex_author_use": "Yes",
            "regex_declaration_status": screening.declaration_status(combined, {}),
            "regex_tools_used": union_text(old["regex_tools_used"], [r["tool_name"] for r in fresh]),
            "regex_all_tools_any_role": union_text(old["regex_all_tools_any_role"], [r["tool_name"] for r in fresh]),
            "regex_author_use_in": union_text(old["regex_author_use_in"],
                [screening.SECTION_LABELS[s] for s in EXTRA if any(r["section"] == s for r in fresh)], " + "),
            "regex_ai_found_in": union_text(old["regex_ai_found_in"],
                [screening.SECTION_LABELS[s] for s in EXTRA if any(r["section"] == s for r in fresh)], " + "),
            "regex_author_use_where": add_where(old["regex_author_use_where"], positive(old["regex_author_use"])),
        })
        # Require updated category, tool-family and oversight summaries to
        # include all baseline values.
        for field in ("regex_usage_categories", "regex_tool_families_used", "regex_oversight_types"):
            previous = {x for x in str(old[field]).split("; ") if x}
            after = {x for x in str(changes[field]).split("; ") if x}
            if not previous <= after:
                raise ValueError(f"PMID {pmid}: current code would lose saved {field}. "
                                 "Check project versions; original data is untouched.")
        for field in ("regex_human_oversight", "regex_human_verification", "regex_version_reported",
                      "regex_access_date_reported", "regex_prompts_reported", "regex_report_tool_named",
                      "regex_report_version_named", "regex_report_purpose_described",
                      "regex_report_human_check_described", "regex_report_prompts_provided"):
            if positive(old[field]) and not positive(changes[field]):
                raise ValueError(f"PMID {pmid}: current code would lose saved {field}. "
                                 "Check project versions; original data is untouched.")
        # Combine original and supplementary human-oversight evidence.
        changes["regex_oversight_evidence"] = union_text(old["regex_oversight_evidence"],
            [r["oversight_evidence"] for r in fresh if r["oversight_evidence"]], " || ")
        for field, value in changes.items():
            if field not in articles:
                raise ValueError(f"Missing original analysis column: {field}")
            articles.at[i, field] = value
        for section in EXTRA:
            here = [r for r in fresh if r["section"] == section]
            if not here:
                continue
            articles.at[i, f"{section}_ai_found"] = "Yes"
            articles.at[i, f"{section}_author_use"] = "Yes"
            articles.at[i, f"{section}_tools"] = "; ".join(unique(r["tool_name"] for r in here))
            articles.at[i, f"{section}_evidence"] = " || ".join(unique(shorten(r["evidence"]) for r in here))
    # Verify population, baseline positives, unaffected article fields, manual
    # values and article/mention consistency.
    assert len(articles) == len(original_articles)
    assert articles["pmid"].equals(original_articles["pmid"])
    unaffected = ~original_articles["pmid"].isin(by_new)
    pd.testing.assert_frame_equal(articles.loc[unaffected, original_articles.columns],
                                  original_articles.loc[unaffected], check_dtype=False)
    unchanged = [c for c in original_articles if not c.startswith("regex_")]
    pd.testing.assert_frame_equal(articles[unchanged], original_articles[unchanged], check_dtype=False)
    original_yes = set(original_articles.loc[original_articles["regex_author_use"] == "Yes", "pmid"])
    final_yes = set(articles.loc[articles["regex_author_use"] == "Yes", "pmid"])
    assert final_yes == original_yes | set(by_new)
    assert final_yes == set(mentions.loc[mentions["counts_as_use"] == "Yes", "pmid"])
    assert len(mentions) == len(original_mentions) + len(add_queue)
    return articles, mentions, prior_rows, add_queue


def integrate_nonuse(original_articles, articles, mentions, queue, before):
    """Append new explicit non-use mentions (R6/E4) after positive integration."""
    review = queue[queue["review_reason"] == NONUSE_REASON].copy()
    metadata = articles.set_index("pmid", drop=False)
    rows = []
    for hit in review.to_dict("records"):
        if (hit["role_code"] != "R6" or hit["tense_code"] != "E4"
                or positive(hit["counts_as_use"]) or hit["tool_code"] not in NONUSE_CODES):
            raise RuntimeError("Invalid supplementary non-use row.")
        a = metadata.loc[hit["pmid"]]
        row = {**hit, "query_year": int(a["query_year"]),
               "journal_label": a["journal_label"], "journal_stratum": a.get("journal_stratum", analysis.stratum_of(a["journal_label"])),
               "article_type": a["article_type"], "in_main_analysis": a["in_main_analysis"],
               "pmcid": a["pmcid"], "pmc_url": a.get("pmc_url", hit["pmc_url"]),
               "expanded_screening_pass": "Additional", "expanded_review_reason": NONUSE_REASON}
        rows.append({k: row.get(k, "") if not k.startswith("human_") or k == "human_oversight" else "" for k in mentions.columns})
    new = pd.DataFrame(rows, columns=mentions.columns)
    combined = pd.concat([mentions, new], ignore_index=True)
    pd.testing.assert_frame_equal(combined.iloc[:len(mentions)].reset_index(drop=True), mentions.reset_index(drop=True), check_dtype=False)
    affected = set(new["pmid"])
    by_article = {p: part.to_dict("records") for p, part in combined[combined["pmid"].isin(affected)].groupby("pmid", sort=False)}
    by_new = {p: part.to_dict("records") for p, part in new.groupby("pmid", sort=False)}
    original_flags = articles["regex_author_use"].copy()
    old_negative = original_articles["regex_negative_declaration_only"]
    articles["expanded_original_negative_only"] = old_negative
    articles["expanded_nonuse_review_required"] = articles["pmid"].map(lambda p: yes_no(p in affected))
    articles["expanded_new_negative_only"] = "No"
    for i, a in articles[articles["pmid"].isin(affected)].iterrows():
        p = a["pmid"]
        fresh = by_new[p]
        coded = [coded_from_saved(r) for r in by_article[p]]
        used = positive(a["regex_author_use"])
        articles.at[i, "regex_ai_mentioned"] = "Yes"
        articles.at[i, "regex_nonuse_statement"] = "Yes"
        # Retain the original negative-only definition and DS1-DS5 rules.
        articles.at[i, "regex_negative_declaration_only"] = yes_no(not used)
        status = screening.declaration_status(coded, {})
        # Preserve text-based status when a partial denial does not qualify as
        # a full denial.
        if not (status.startswith("DS4") and str(a["regex_declaration_status"]).startswith("DS3")):
            articles.at[i, "regex_declaration_status"] = status
        articles.at[i, "regex_all_tools_any_role"] = union_text(a["regex_all_tools_any_role"], [r["tool_name"] for r in fresh])
        articles.at[i, "regex_ai_found_in"] = union_text(a["regex_ai_found_in"], [screening.SECTION_LABELS[s] for s in NONUSE_SECTIONS if any(r["section"] == s for r in fresh)], " + ")
        # Update dedicated declaration status only for denials found in that
        # section. Preserve positive statements and the distinction between
        # dedicated and rescued disclosures.
        if any(r["section"] == "declarations" for r in fresh):
            if a["regex_ai_statement"] != "Declares use":
                articles.at[i, "regex_ai_statement"] = "Declares non-use"
            articles.at[i, "regex_ai_statement_source"] = analysis.analysis_summary(coded)["regex_ai_statement_source"]
        articles.at[i, "expanded_new_negative_only"] = yes_no(not used and not positive(old_negative.loc[i]))
        for section in NONUSE_SECTIONS:
            here = [r for r in fresh if r["section"] == section]
            if here:
                articles.at[i, f"{section}_ai_found"] = "Yes"
                articles.at[i, f"{section}_tools"] = union_text(a[f"{section}_tools"], [r["tool_name"] for r in here])
                articles.at[i, f"{section}_evidence"] = union_text(a[f"{section}_evidence"], [shorten(r["evidence"]) for r in here], " || ")
    prior = original_articles[original_articles["pmid"].isin(affected | set(before["pmid"]))].copy()
    assert articles["regex_author_use"].equals(original_flags)
    assert set(combined.loc[combined["counts_as_use"] == "Yes", "pmid"]) == set(articles.loc[articles["regex_author_use"] == "Yes", "pmid"])
    assert len(combined) == len(mentions) + len(review)
    # Update only section-level detection fields for new negative evidence;
    # preserve positive flags, presence, metadata and manual values.
    allowed = {f"{s}_{suffix}" for s in NONUSE_SECTIONS
               for suffix in ("ai_found", "tools", "evidence")}
    unchanged = [c for c in original_articles if not c.startswith("regex_") and c not in allowed]
    pd.testing.assert_frame_equal(articles[unchanged], original_articles[unchanged], check_dtype=False)
    unaffected = ~original_articles["pmid"].isin(affected | set(before["pmid"]))
    pd.testing.assert_frame_equal(articles.loc[unaffected, original_articles.columns],
                                  original_articles.loc[unaffected], check_dtype=False)
    # Distinguish limited denials in positive articles from newly negative-only
    # articles in the review queue.
    status_by_pmid = articles.set_index("pmid")
    review["original_negative_only"] = review["pmid"].map(status_by_pmid["expanded_original_negative_only"])
    review["combined_automated_author_use"] = review["pmid"].map(status_by_pmid["regex_author_use"])
    review["new_negative_only_candidate"] = review["pmid"].map(status_by_pmid["expanded_new_negative_only"])
    return articles, combined, prior, review


def extend_summary_sections():
    """Extend reporting sections without changing the original screening
    configuration.
    """
    analysis.SECTIONS_TO_SCREEN = list(EXPECTED_MAIN + EXTRA)
    report.SECTIONS_TO_SCREEN = list(EXPECTED_MAIN + EXTRA)
    for key, label in (("use_in_disclosure_and_additional", "Disclosure sections + additional sections"),
                       ("use_in_methods_and_additional", "Methods + additional sections"),
                       ("use_in_disclosure_methods_and_additional", "Disclosure sections + Methods + additional sections")):
        analysis.USE_WHERE_VALUES[key] = label
    analysis.TOTALS_GROUPS = [
        (label, colour, analysis.section_columns() if label.startswith("PER SECTION:") else
         list(analysis.USE_WHERE_VALUES) if label == "WHERE THE AUTHORS' USE WAS FOUND" else cols)
        for label, colour, cols in analysis.TOTALS_GROUPS]


EXPANDED_TOTAL_FIELDS = ["expanded_original_candidates", "expanded_new_candidates",
                         "expanded_original_candidates_with_new_passages",
                         "expanded_review_required_articles", "expanded_any_named_tool_mention",
                         "expanded_combined_any_detected_AI_mention",
                         "expanded_borderline_articles", "expanded_original_negative_only",
                         "expanded_new_nonuse_review_articles", "expanded_new_negative_only_articles",
                         "expanded_combined_negative_only_articles"]


def append_totals_audit(totals, articles):
    """Append supplementary audit counts to the existing Totals schema."""
    base = analysis.eligible(articles)
    results = []
    for row in totals.to_dict("records"):
        part = base if row["year"] == "All years" else base[base["query_year"] == int(row["year"])]
        if row["journal"] != "All journals":
            part = part[part["journal_label"] == row["journal"]]
        results.append([
            int((part["expanded_original_candidate"] == "Yes").sum()),
            int((part["expanded_new_candidate"] == "Yes").sum()),
            int((part["expanded_additional_passage"] == "Yes").sum()),
            int((part["expanded_review_required"] == "Yes").sum()),
            int((part["expanded_any_mention"] == "Yes").sum()),
            int(((part["expanded_original_ai_mentioned"] == "Yes") |
                 (part["expanded_any_mention"] == "Yes") |
                 (part["expanded_nonuse_review_required"] == "Yes")).sum()),
            int((part["expanded_borderline_study_tool"] == "Yes").sum()),
            int((part["expanded_original_negative_only"] == "Yes").sum()),
            int((part["expanded_nonuse_review_required"] == "Yes").sum()),
            int((part["expanded_new_negative_only"] == "Yes").sum()),
            int((part["regex_negative_declaration_only"] == "Yes").sum()),
        ])
    analysis.TOTALS_GROUPS.append(("ADDITIONAL SCREENING AUDIT", "595959", EXPANDED_TOTAL_FIELDS))
    return pd.concat([totals, pd.DataFrame(results, index=totals.index, columns=EXPANDED_TOTAL_FIELDS)], axis=1)


def integrated_main():
    """Run integrated supplementary screening and workbook generation."""
    parser = argparse.ArgumentParser(description="Append named-tool disclosures from abstracts and other article text to a frozen original analysis workbook. No downloads and no overwrites.")
    parser.add_argument("--baseline", type=Path, default=config.ANALYSIS_FILE,
                        help="Original analysis workbook (NOT an already expanded one).")
    parser.add_argument("--cache", type=Path, default=config.CHECKPOINT_DIR)
    parser.add_argument("--xml-dir", type=Path, help="Exact original pmc_xml cache subfolder if autodetection fails.")
    parser.add_argument("--output", type=Path,
                        default=config.ANALYSIS_FILE.with_name(config.ANALYSIS_FILE.stem + "_expanded.xlsx"))
    parser.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 1)))
    parser.add_argument("--original-only", action="store_true", help="Create the original analysis from the raw workbook, only if the original output does not already exist.")
    args = parser.parse_args()
    try:
        require_original_config()
        if args.workers < 1:
            raise ValueError("--workers must be at least 1.")
        if args.original_only:
            if config.ANALYSIS_FILE.exists():
                raise FileExistsError(f"Original output already exists: {config.ANALYSIS_FILE}. Refusing to overwrite.")
            analysis.main()
            return
        baseline = args.baseline.expanduser().resolve()
        if not baseline.is_file():
            raise FileNotFoundError(f"Original analysis workbook not found: {baseline}. "
                                    "Use --baseline PATH to your existing original workbook. "
                                    "For a genuinely fresh project, first run analysis.py --original-only.")
        output_requested = args.output.expanduser().resolve()
        if output_requested in {baseline, config.OUTPUT_FILE.resolve(), config.ANALYSIS_FILE.resolve()}:
            raise ValueError("Output must be a NEW filename, not the original workbook or raw findings.")
        output = next_output(output_requested)
        print(f"Reading frozen original analysis: {baseline}", flush=True)
        articles, mentions, journals, log = read_original_frames(baseline)
        all_articles, eligible, old_uses, studied, old_denials = baseline_index(articles, mentions)
        old_count = sum(positive(r["regex_author_use"]) for r in eligible.values())
        print(f"Eligible: {len(eligible):,}; original candidates: {old_count:,}.\n"
              f"Excluded from the extra pass: {', '.join(sorted(EXCLUDED_EXTRA_NAMES))}.\n"
              f"Enabled named-tool entries in the extra pass: {len(EXTRA_TOOLS)}.", flush=True)
        folder, paths = locate_xml(args.cache.expanduser().resolve(), all_articles, args.xml_dir)
        print(f"Scanning cached XML: {folder}\n{len(paths):,} batches, no downloads.", flush=True)
        collected, presence = run_scan(paths, eligible, studied, args.workers)
        summary, queue, audit, comparison = make_tables(eligible, old_uses, collected, old_denials)
        updated, combined, before, review = integrate_frames(articles, mentions, eligible, presence,
                                                             comparison, queue)
        updated, combined, before, negative_review = integrate_nonuse(articles, updated, combined, queue, before)
        extend_summary_sections()
        totals = append_totals_audit(analysis.totals_table(updated, journals), updated)
        final = analysis.eligible(updated)
        new_count = int((final["expanded_new_candidate"] == "Yes").sum())
        more_count = int((final["expanded_additional_passage"] == "Yes").sum())
        combined_count = int((final["regex_author_use"] == "Yes").sum())
        assert combined_count == old_count + new_count
        assert int((final["expanded_review_required"] == "Yes").sum()) == new_count + more_count
        # Distinguish all supplementary matches from qualifying positive
        # additions.
        print("\nComparison:\n" + summary.to_string(index=False), flush=True)
        print(f"\nOriginal candidates: {old_count:,}\nNew candidates: {new_count:,}\n"
              f"Original candidates with additional passages: {more_count:,}\n"
              f"Combined automated candidates: {combined_count:,}\n"
              f"Review queue: {len(review):,} unique passage/tool records.\n"
              f"New non-use review articles: {(final['expanded_nonuse_review_required'] == 'Yes').sum():,}\n"
              f"New negative-only candidates: {(final['expanded_new_negative_only'] == 'Yes').sum():,}\n"
              f"Combined automated negative-only: {(final['regex_negative_declaration_only'] == 'Yes').sum():,}\n"
              "All existing manual answers remain historical; review the new passages before final statistics.", flush=True)
        # Retain report structure and add provenance and audit sheets; manual
        # summary sheets remain in the baseline.
        info = ["", "ADDITIONAL SCREENING (named tools, append-only)",
                f"Baseline: {baseline.name}",
                f"Source of XML: {folder}",
                "Original Mentions rows and positive decisions are unchanged. Abstract and other unclassified text screened for all six positive-use purposes with original role/tense rules and additional context-qualified names. A separate non-use pass searches all ten groups.",
                "Excluded from additional POSITIVE screening only: " + "; ".join(sorted(EXCLUDED_EXTRA_NAMES)),
                "Other generic/company-only terms retain their original positive-screening restrictions. References, supplements, keywords, table bodies, images and original XML exclusions are not searched.",
                "NEW qualifying positive passages are appended to Mentions. Same normalized sentence/tool family already positive in baseline is excluded; repeated extra positives with identical tool/model/purpose/check information are deduplicated. All raw extra hits are visible in All_extra_mentions.",
                "Section flags for abstract and other in the main report represent retained positive and non-use additions; the extra presence flag covers the full eligible population. The main AI-mentioned count is original mentions plus added positives and non-use, not all extra AI mentions. For the union of ALL detected named-tool hits in the extra sections, original hits and newly detected non-use passages, use expanded_combined_any_detected_AI_mention in Totals or combined_any_detected_AI_mention in Expanded_summary.",
                "Original automatic summaries are updated only for articles with additions. Before_added_articles preserves the original rows for these articles.",
                "Review_queue contains the two original positive groups only. Borderline and other non-positive cases are audit-only, not counted as new positive candidates.",
                "Nonuse_review_queue contains new R6/E4 non-use passages from all ten section groups. The generic terms are allowed in this separate pass using original tool patterns, negation, role, tense and exception rules plus the existing explicit author/passive non-use pattern. Original positive records and all previous manual answers are unchanged. Same-sentence use/exception cases are not appended as isolated denials. Original negative-only definition (R6 and no positive use) is retained; specific/limited denials require manual assessment. The negative-only count can decrease if a previously negative-only article gains a positive disclosure. No prior manual answer is changed.",
                "A section_heading is the first heading of the extracted block, not necessarily the exact subsection. Repeated wording can occur at distinct locations.",
                "Any original human_* columns (except automated human_oversight) are historical values copied unchanged. New mention rows have blank human answers. Original manual summary/detail sheets remain in the baseline workbook; do not treat old human decisions as review of new passages.",
                "The output is automated, not the final manually verified dataset. The original workbook, raw workbook, original code and downloaded XML are not modified by the run."]
        audit_summary = summary.copy()
        # Report the union of baseline mentions, supplementary named-tool
        # matches and new non-use evidence.
        audit_summary["combined_any_detected_AI_mention"] = [int(((part["original_AI_mentioned"] == "Yes") |
            (part["extra_AI_mentioned"] == "Yes") | (part["new_nonuse_passage"] == "Yes")).sum()) for _, part in [("All years", comparison), *list(comparison.groupby("year", sort=True))]]
        extra_sheets = {"Expanded_summary": audit_summary, "Review_queue": review,
                        "All_extra_mentions": audit, "Before_added_articles": before,
                        "Nonuse_review_queue": negative_review}
        import tempfile
        output.parent.mkdir(parents=True, exist_ok=True)
        # Publish only after workbook generation succeeds.
        with tempfile.TemporaryDirectory(prefix="expanded_write_", dir=output.parent) as temp:
            temporary = Path(temp) / output.name
            analysis.write_analysis(updated, combined, journals, totals, log,
                                    output_path=temporary, extra_sheets=extra_sheets,
                                    extra_readme=info)
            if output.exists():
                raise FileExistsError(f"Refusing to overwrite {output}.")
            # Atomically publish the workbook using a hard link without
            # overwriting an existing file.
            try:
                os.link(temporary, output)
            except OSError:
                # On filesystems without hard-link support, reserve the
                # destination exclusively before atomic replacement.
                with output.open("xb"):
                    pass
                try:
                    os.replace(temporary, output)
                except BaseException:
                    output.unlink(missing_ok=True)
                    raise
        print(f"\nCombined analysis saved: {output}\nOriginal analysis remains: {baseline}", flush=True)
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, FileNotFoundError, RuntimeError) as error:
        sys.exit(f"ERROR: {error}")
