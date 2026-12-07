"""Retrieve PubMed records and screen PMC full text for reported AI use.

Run python scraper.py to generate the raw findings workbook. Subsequent
analysis is performed by analysis.py or screen_full_text.py.

Downloads and completed screening batches are cached in CHECKPOINT_DIR.
Screening uses multiple processes and can resume after interruption. Changes to
screening settings or rules invalidate screening checkpoints without
invalidating cached downloads.

NCBI credentials are configured through NCBI_EMAIL and NCBI_API_KEY.
"""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd

from config import (
    EXCEL_CELL_LIMIT,
    JOURNALS,
    MAX_ARTICLES_PER_YEAR,
    NCBI_EMAIL,
    OVERSIGHT_WINDOW_SENTENCES,
    PMC_BATCH_SIZE,
    SAVE_SECTION_TEXT,
    SECTIONS_TO_SCREEN,
    TOOLS_TO_SEARCH,
    YEARS,
)
from helpers import (
    batch_path,
    batches,
    checkpoint_folder,
    code_signature,
    save_pickle_atomic,
    stable_signature,
    unique,
)
from pubmed import (
    assign_single_year,
    download_pmc_xml,
    fetch_pubmed_metadata,
    limit_per_year,
    normalize_pmcid,
    record_search_date,
    select_journal_articles,
    selection_signature,
)
from report import finish_article_table, finish_mention_table, write_excel
from screening import MENTION_COLUMNS, screen_pmc_batch
from table import SECTION_KEYS, SECTIONS, TOOLS

TEXT_OPTIONS = ("all", "with_hits", "sections_with_hits", "none")
SECTION_LABELS = {section.key: section.label for section in SECTIONS}

# Default to the logical CPU count, or one worker if unavailable.

SCREEN_WORKERS = os.cpu_count() or 1

def check_settings() -> None:
    """Validate configured sections, tools and screening limits."""
    unknown = sorted(set(SECTIONS_TO_SCREEN) - set(SECTION_KEYS))
    if unknown:
        raise ValueError(
            f"Unknown section(s) in SECTIONS_TO_SCREEN: {', '.join(unknown)}."
            f" Choose from: {', '.join(SECTION_KEYS)}."
        )
    known_tools = {tool.name for tool in TOOLS}
    unknown_tools = [name for name in TOOLS_TO_SEARCH
                     if name not in known_tools]
    if unknown_tools:
        raise ValueError(
            "Unknown tool(s) in TOOLS_TO_SEARCH: "
            f"{'; '.join(unknown_tools)}. The names must match the tool "
            "names in table.py."
        )
    if not TOOLS_TO_SEARCH:
        raise ValueError("TOOLS_TO_SEARCH is empty; switch on at least one "
                         "tool.")
    if SAVE_SECTION_TEXT not in TEXT_OPTIONS:
        raise ValueError(f"SAVE_SECTION_TEXT must be one of {TEXT_OPTIONS}.")
    if MAX_ARTICLES_PER_YEAR is not None and MAX_ARTICLES_PER_YEAR < 1:
        raise ValueError("MAX_ARTICLES_PER_YEAR must be None or at least 1.")
    if not 1 <= EXCEL_CELL_LIMIT <= 32_700:
        raise ValueError("EXCEL_CELL_LIMIT must be between 1 and 32,700.")
    if OVERSIGHT_WINDOW_SENTENCES < 0:
        raise ValueError("OVERSIGHT_WINDOW_SENTENCES must be 0 or more.")
    codes = [tool.code for tool in TOOLS]
    if len(codes) != len(set(codes)):
        raise ValueError("Every tool in table.py needs a unique code.")
    names = [tool.name for tool in TOOLS]
    if len(names) != len(set(names)):
        raise ValueError("Every tool in table.py needs a unique name.")


def screen_saved_batch(task) -> int:
    """Screen a cached XML batch and persist its results.

    The task contains the batch number, PMCIDs, XML path and result path.
    """
    number, chunk, xml_path, result_path = task
    responses = pd.read_pickle(xml_path)
    result = screen_pmc_batch(chunk, responses)
    save_pickle_atomic(result, result_path)
    return number


def screen_pending_batches(pending, total: int, done_before: int) -> None:
    """Process uncached screening batches, using parallel workers when available."""
    workers = max(1, min(SCREEN_WORKERS, len(pending)))
    print(f"   {done_before:,} of {total:,} batches already screened; "
          f"screening {len(pending):,} on {workers} CPU core(s)")

    def report_progress(count: int) -> None:
        if count % 50 == 0 or count == len(pending):
            print(f"   Screened batch {done_before + count}/{total}")

    if workers == 1:
        for count, task in enumerate(pending, 1):
            screen_saved_batch(task)
            report_progress(count)
        return

    failed = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(screen_saved_batch, task): task[0]
                   for task in pending}
        for count, future in enumerate(as_completed(futures), 1):
            number = futures[future]
            try:
                future.result()
            except Exception as error:  # Allow remaining batches to finish.
                failed.append(number)
                print(f"   Warning: screening of batch {number} failed: "
                      f"{type(error).__name__}: {error}")
            report_progress(count)

    if failed:
        raise RuntimeError(
            f"{len(failed)} batch(es) could not be screened (first: batch "
            f"{min(failed)}). Run the script again; finished batches are "
            "saved and will be skipped."
        )


def screen_pmc_articles(pmcids: list[str]):
    """Retrieve or reuse cached PMC XML and screen each batch."""
    chunks = list(batches(pmcids, PMC_BATCH_SIZE))
    xml_folder = checkpoint_folder("pmc_xml", stable_signature(pmcids))
    screen_folder = checkpoint_folder(
        "screening", stable_signature([code_signature(), *pmcids])
    )
    download_pmc_xml(chunks, xml_folder)

    pending = [
        (number, chunk, batch_path(xml_folder, number),
         batch_path(screen_folder, number))
        for number, chunk in enumerate(chunks, 1)
        if not batch_path(screen_folder, number).exists()
    ]
    if pending:
        screen_pending_batches(pending, len(chunks),
                               len(chunks) - len(pending))
    else:
        print(f"   All {len(chunks):,} batches already screened")

    articles, mentions = [], []
    for number in range(1, len(chunks) + 1):
        batch_articles, batch_mentions = pd.read_pickle(
            batch_path(screen_folder, number)
        )
        articles.append(batch_articles)
        mentions.append(batch_mentions)

    if not articles:
        return (pd.DataFrame(columns=["pmcid", "pmc_full_text",
                                      "pmc_article_type"]),
                pd.DataFrame(columns=MENTION_COLUMNS))
    return (pd.concat(articles, ignore_index=True),
            pd.concat(mentions, ignore_index=True))


def count_yes(frame: pd.DataFrame, column: str) -> int:
    if column not in frame:
        return 0
    return int((frame[column] == "Yes").sum())


def print_overview(results: pd.DataFrame) -> None:
    """Print screening counts by year, section and use location."""
    rows = []
    for year in YEARS:
        part = results[results["query_year"] == year]
        research = part[(part["pmc_full_text"] == "Yes")
                        & (part["in_main_analysis"] == "Yes")]
        rows.append({
            "year": year,
            "articles": len(part),
            "research_with_full_text": len(research),
            "ai_mentioned": int((research["regex_ai_mentioned"]
                                 == "Yes").sum()),
            "author_use": int((research["regex_author_use"] == "Yes")
                              .sum()),
        })
    print(pd.DataFrame(rows).to_string(index=False))

    research = results[(results["pmc_full_text"] == "Yes")
                       & (results["in_main_analysis"] == "Yes")]
    with_pmcid = int((results["pmcid"].fillna("") != "").sum())
    print(
        f"\n   Download check: {len(results):,} PubMed records, "
        f"{with_pmcid:,} with a PMCID, "
        f"{count_yes(results, 'pmc_full_text'):,} with PMC full text, "
        f"{count_yes(results, 'pmc_has_body'):,} with an article body, "
        f"{len(research):,} research articles with full text."
    )

    print("\n   Per section (research articles with full text)")
    section_rows = [{
        "section": SECTION_LABELS.get(key, key),
        "articles_with_section": count_yes(research, f"{key}_present"),
        "ai_found": count_yes(research, f"{key}_ai_found"),
        "author_use": count_yes(research, f"{key}_author_use"),
    } for key in SECTIONS_TO_SCREEN]
    print(pd.DataFrame(section_rows).to_string(index=False))

    for column, title in (
        ("regex_author_use_where", "Where the authors' use was found"),
        ("regex_ai_statement", "What the AI statement section says"),
        ("regex_author_use_in", "Sections with the authors' use "
                                "(most common combinations)"),
    ):
        if column not in research:
            continue
        counts = (research[column].fillna("").replace("", "(none)")
                  .value_counts().head(15))
        print(f"\n   {title}")
        print(counts.to_string())


def main() -> None:
    check_settings()
    if NCBI_EMAIL == "your.email@example.com":
        print("WARNING: set NCBI_EMAIL to your real email address.")

    folder = checkpoint_folder("selection", selection_signature())
    search_date = record_search_date(folder)

    print(f"\n1) Finding open-access articles in {len(JOURNALS)} journals")
    selection, journal_counts = select_journal_articles(folder)
    if selection.empty:
        raise RuntimeError("No articles found.")
    selection = assign_single_year(selection)
    selection = limit_per_year(selection, MAX_ARTICLES_PER_YEAR)

    pmids = selection["pmid"].tolist()
    print(f"\n2) Downloading PubMed records for {len(pmids):,} articles")
    metadata = fetch_pubmed_metadata(pmids)
    results = selection.merge(metadata, on="pmid", how="left")
    results["pmcid"] = results["pmcid"].fillna("").map(normalize_pmcid)

    pmcids = unique(value for value in results["pmcid"] if value)
    print(f"\n3) Screening the full text of {len(pmcids):,} articles "
          f"(sections: {', '.join(SECTIONS_TO_SCREEN)}; "
          f"{len(TOOLS_TO_SEARCH)} tools)")
    articles, mentions = screen_pmc_articles(pmcids)

    results = finish_article_table(
        results.merge(articles, on="pmcid", how="left")
    )
    mentions = finish_mention_table(mentions, results)

    print("\n4) Overview")
    print_overview(results)
    write_excel(results, mentions, journal_counts, search_date)
    print("Next step: python analysis.py")


if __name__ == "__main__":
    main()