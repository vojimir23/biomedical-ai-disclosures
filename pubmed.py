"""PubMed search, article selection, metadata retrieval and PMC full-text
downloads via NCBI E-utilities.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock, local

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import (
    JOURNALS,
    NCBI_API_KEY,
    NCBI_EMAIL,
    NCBI_TOOL,
    OA_FILTER,
    PMC_MAX_WORKERS,
    PUBMED_BATCH_SIZE,
    PUBMED_ENTRY_DATE_CUTOFF,
    RANDOM_SEED,
    YEARS,
)
from helpers import (
    batch_path,
    batches,
    checkpoint_folder,
    save_pickle_atomic,
    stable_signature,
    text,
    unique,
)


# =============================================================================
# CONNECTION
# =============================================================================
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
DELAY = 0.11 if NCBI_API_KEY else 0.34

THREAD_LOCAL = local()
RATE_LOCK = Lock()
NEXT_REQUEST_TIME = 0.0


def make_session() -> requests.Session:
    """Create a session that retries on rate limits and server errors."""
    session = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers.update({"User-Agent": f"{NCBI_TOOL}/1.0 ({NCBI_EMAIL})"})
    return session


def get_session() -> requests.Session:
    """Return a thread-local HTTP session."""
    session = getattr(THREAD_LOCAL, "session", None)
    if session is None:
        session = make_session()
        THREAD_LOCAL.session = session
    return session


def wait_for_ncbi_slot() -> None:
    """Enforce the minimum interval between request starts across threads."""
    global NEXT_REQUEST_TIME

    with RATE_LOCK:
        wait_seconds = max(0.0, NEXT_REQUEST_TIME - time.monotonic())
        if wait_seconds:
            time.sleep(wait_seconds)
        NEXT_REQUEST_TIME = max(time.monotonic(), NEXT_REQUEST_TIME) + DELAY


def ncbi_params() -> dict[str, str]:
    params = {"tool": NCBI_TOOL, "email": NCBI_EMAIL}
    if NCBI_API_KEY:
        params["api_key"] = NCBI_API_KEY
    return params


def ncbi_request(endpoint: str, *, params=None, data=None):
    """Send a GET or POST request to NCBI E-utilities.

    Retry interrupted response transfers separately from urllib3's HTTP status
    retries.
    """
    max_attempts = 6
    for attempt in range(1, max_attempts + 1):
        try:
            wait_for_ncbi_slot()
            session = get_session()
            if params is not None:
                response = session.get(
                    f"{EUTILS}/{endpoint}",
                    params={**ncbi_params(), **params},
                    timeout=120,
                )
            else:
                response = session.post(
                    f"{EUTILS}/{endpoint}",
                    data={**ncbi_params(), **data},
                    timeout=180,
                )
            response.raise_for_status()
            _ = response.content  # Read the body within the retry block.
            return response
        except (
            requests.exceptions.ChunkedEncodingError,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
        ) as error:
            if attempt == max_attempts:
                raise
            wait_seconds = min(30, 2 ** (attempt - 1))
            print(
                f"Temporary NCBI error ({type(error).__name__}), retrying "
                f"in {wait_seconds} s ({attempt + 1}/{max_attempts})..."
            )
            time.sleep(wait_seconds)
    raise RuntimeError("NCBI request failed after all retry attempts.")


# =============================================================================
# PUBMED SEARCH
# =============================================================================
ESEARCH_LIMIT = 10_000
FIRST_ENTRY_DATE = date(1900, 1, 1)


def year_query(year: int, open_access: bool = True) -> str:
    parts = [f"{year}/01/01:{year}/12/31[dp]"]
    if open_access and OA_FILTER:
        parts.append(OA_FILTER)
    return " AND ".join(parts)


def journal_query(year: int, abbreviation: str, open_access=True) -> str:
    return f'({year_query(year, open_access)}) AND "{abbreviation}"[ta]'


def entry_date_window(start: date, end: date) -> dict[str, str]:
    """ESearch parameters that limit a query to a range of Entry Dates."""
    return {
        "datetype": "edat",
        "mindate": start.strftime("%Y/%m/%d"),
        "maxdate": end.strftime("%Y/%m/%d"),
    }


def last_entry_date() -> date:
    if PUBMED_ENTRY_DATE_CUTOFF:
        return datetime.strptime(PUBMED_ENTRY_DATE_CUTOFF, "%Y/%m/%d").date()
    # Allow a seven-day buffer for entry dates and time-zone differences.
    return date.today() + timedelta(days=7)


def cutoff_window() -> dict[str, str] | None:
    if not PUBMED_ENTRY_DATE_CUTOFF:
        return None
    return entry_date_window(FIRST_ENTRY_DATE, last_entry_date())


def check_esearch_result(query: str, result: dict) -> None:
    """Reject ESearch errors and unrecognised query terms to avoid unintended
    search results.
    """
    if not result:
        raise RuntimeError(f"Unexpected ESearch response for {query!r}.")
    if "ERROR" in result:
        raise RuntimeError(f"PubMed error for {query!r}: {result['ERROR']}")

    problems = []
    for block_name in ("errorlist", "warninglist"):
        block = result.get(block_name) or {}
        for key in ("phrasesnotfound", "quotedphrasesnotfound",
                    "fieldsnotfound"):
            values = [value for value in block.get(key, []) if value]
            if values:
                problems.append(f"{key}: {', '.join(values)}")
    if problems:
        raise RuntimeError(
            f"PubMed did not understand part of {query!r} "
            f"({'; '.join(problems)})."
        )


def esearch(query: str, *, retmax: int = 0, date_window=None) -> dict:
    params = {
        "db": "pubmed",
        "term": query,
        "retmode": "json",
        "retmax": retmax,
        **(date_window or {}),
    }
    response = ncbi_request("esearch.fcgi", params=params)
    result = response.json().get("esearchresult", {})
    check_esearch_result(query, result)
    return result


def count_pubmed(query: str, *, date_window=None) -> int:
    return int(esearch(query, date_window=date_window)["count"])


def search_pmids(query: str, *, date_window=None) -> list[str]:
    result = esearch(query, retmax=ESEARCH_LIMIT, date_window=date_window)
    return result["idlist"]


def get_journal_pmids(year: int, abbreviation: str, count: int) -> list[str]:
    """Retrieve all PMIDs for a journal and publication year, splitting by entry
    date when the ESearch 10,000-record limit is exceeded.
    """
    base_query = journal_query(year, abbreviation)
    pmids: list[str] = []

    def retrieve_interval(start_date: date, end_date: date) -> None:
        window = entry_date_window(start_date, end_date)
        interval_count = count_pubmed(base_query, date_window=window)
        if interval_count == 0:
            return
        if interval_count <= ESEARCH_LIMIT:
            found = search_pmids(base_query, date_window=window)
            if len(found) != interval_count:
                raise RuntimeError(
                    f"PubMed returned {len(found):,} instead of "
                    f"{interval_count:,} PMIDs for {abbreviation} "
                    f"({window['mindate']} to {window['maxdate']})."
                )
            pmids.extend(found)
            return
        if start_date == end_date:
            raise RuntimeError(
                f"More than 10,000 records share one Entry Date for "
                f"{abbreviation} ({window['mindate']})."
            )
        midpoint = start_date + (end_date - start_date) // 2
        retrieve_interval(start_date, midpoint)
        retrieve_interval(midpoint + timedelta(days=1), end_date)

    if count <= ESEARCH_LIMIT:
        pmids.extend(search_pmids(base_query, date_window=cutoff_window()))
    else:
        retrieve_interval(FIRST_ENTRY_DATE, last_entry_date())

    unique_pmids = unique(pmids)
    if len(unique_pmids) != count:
        raise RuntimeError(
            f"PMID count mismatch for {abbreviation}, {year}: PubMed said "
            f"{count:,}, retrieved {len(unique_pmids):,}. PubMed may have "
            "been updated during the run; running again usually fixes it."
        )
    return unique_pmids


# =============================================================================
# ARTICLE SELECTION
# =============================================================================
def selection_signature() -> str:
    """Compute the article-selection cache fingerprint."""
    return stable_signature([
        OA_FILTER,
        f"cutoff={PUBMED_ENTRY_DATE_CUTOFF}",
        *YEARS,
        *(f"{label}|{abbr}" for label, abbr in JOURNALS.items()),
    ])


def record_search_date(folder: Path) -> date:
    """Date of the first PubMed search for this selection."""
    marker = folder / "search_date.txt"
    if marker.exists():
        return date.fromisoformat(marker.read_text("utf-8").strip())
    marker.write_text(date.today().isoformat(), "utf-8")
    return date.today()


def select_journal_articles(folder: Path):
    """Collect PMIDs per journal and year, resuming after interruptions."""
    selection_path = folder / "selection.pkl.gz"
    counts_path = folder / "journal_counts.pkl.gz"
    done_flag = folder / "complete.flag"

    if done_flag.exists():
        print("   [checkpoint]")
        return pd.read_pickle(selection_path), pd.read_pickle(counts_path)

    selected = (
        pd.read_pickle(selection_path).to_dict("records")
        if selection_path.exists() else []
    )
    counts = (
        pd.read_pickle(counts_path).to_dict("records")
        if counts_path.exists() else []
    )
    finished = {(row["query_year"], row["journal_label"]) for row in counts}

    for year in YEARS:
        for label, abbreviation in JOURNALS.items():
            if (year, label) in finished:
                continue
            query = journal_query(year, abbreviation)
            count_oa = count_pubmed(query, date_window=cutoff_window())
            count_all = count_pubmed(
                journal_query(year, abbreviation, open_access=False),
                date_window=cutoff_window(),
            )
            pmids = get_journal_pmids(year, abbreviation, count_oa)
            print(f"   {year} | {label}: {count_oa:,} of {count_all:,}")

            counts.append({
                "query_year": year,
                "journal_label": label,
                "journal_abbr": abbreviation,
                "pubmed_count_all": count_all,
                "pubmed_count_open_access": count_oa,
                "query": query,
            })
            selected.extend(
                {
                    "query_year": year,
                    "journal_label": label,
                    "journal_abbr_query": abbreviation,
                    "pmid": pmid,
                }
                for pmid in pmids
            )
            # Save selection before counts; an interruption between writes
            # triggers a repeat retrieval and deduplication.
            save_pickle_atomic(
                pd.DataFrame(selected).drop_duplicates(), selection_path
            )
            save_pickle_atomic(pd.DataFrame(counts), counts_path)

    selection = pd.DataFrame(selected).drop_duplicates()
    save_pickle_atomic(selection, selection_path)
    done_flag.write_text("complete", "utf-8")
    return selection, pd.DataFrame(counts)


def assign_single_year(selection: pd.DataFrame) -> pd.DataFrame:
    """Assign each PMID to the earliest publication year matched by the query,
    avoiding duplicate online and print publication records.
    """
    selection = selection.sort_values("query_year", kind="stable")
    years = selection.groupby("pmid")["query_year"].agg(
        lambda values: "; ".join(str(v) for v in sorted(set(values)))
    )
    assigned = selection.drop_duplicates("pmid", keep="first").copy()
    assigned["matched_query_years"] = assigned["pmid"].map(years)
    return assigned.reset_index(drop=True)


def limit_per_year(selection: pd.DataFrame, limit) -> pd.DataFrame:
    """Sample up to limit articles per year across journals.

    Sort records before seeded shuffling for reproducibility, then select in
    round-robin journal order.
    """
    if limit is None:
        return selection
    ordered = selection.sort_values(
        ["query_year", "journal_label", "pmid"]
    ).reset_index(drop=True)
    shuffled = ordered.sample(frac=1, random_state=RANDOM_SEED)
    shuffled["turn"] = shuffled.groupby(
        ["query_year", "journal_label"]
    ).cumcount()
    shuffled = shuffled.sort_values(["query_year", "turn", "journal_label"])
    limited = shuffled.groupby("query_year").head(limit)
    return limited.drop(columns="turn").reset_index(drop=True)


# =============================================================================
# PUBMED RECORDS
# =============================================================================
def pub_date(element: ET.Element | None) -> str:
    if element is None:
        return ""
    medline = element.findtext("MedlineDate", "").strip()
    if medline:
        return medline
    parts = [element.findtext(name, "").strip()
             for name in ("Year", "Month", "Day")]
    return "-".join(part for part in parts if part)


def parse_pubmed(article: ET.Element) -> dict:
    """Flatten a PubmedArticle XML record into a metadata dictionary."""
    citation = article.find("MedlineCitation")
    data = article.find("PubmedData")
    node = citation.find("Article")
    journal = node.find("Journal")

    ids = {
        item.attrib.get("IdType", "").lower(): text(item)
        for item in data.findall("ArticleIdList/ArticleId")
    }
    authors = []
    for author in node.findall("AuthorList/Author"):
        name = text(author.find("CollectiveName")) or " ".join(
            part for part in (text(author.find("LastName")),
                              text(author.find("ForeName"))) if part
        )
        if name:
            authors.append(name)

    return {
        "pmid": text(citation.find("PMID")),
        "pmcid": ids.get("pmc", "") or ids.get("pmcid", ""),
        "doi": ids.get("doi", ""),
        "title": text(node.find("ArticleTitle")),
        "abstract": " ".join(
            text(item) for item in node.findall("Abstract/AbstractText")
        ),
        "authors": "; ".join(authors),
        "journal": text(journal.find("Title")),
        "nlm_journal_ta": text(citation.find("MedlineJournalInfo/MedlineTA")),
        "publication_date": pub_date(journal.find("JournalIssue/PubDate")),
        "publication_types": "; ".join(unique(
            text(item)
            for item in node.findall("PublicationTypeList/PublicationType")
        )),
        "mesh_terms": "; ".join(
            text(item.find("DescriptorName"))
            for item in citation.findall("MeshHeadingList/MeshHeading")
        ),
        "keywords": "; ".join(
            text(item) for item in citation.findall("KeywordList/Keyword")
        ),
    }


def fetch_pubmed_metadata(pmids: list[str]) -> pd.DataFrame:
    """Retrieve or reuse cached PubMed metadata and parse the XML."""
    chunks = list(batches(pmids, PUBMED_BATCH_SIZE))
    folder = checkpoint_folder("pubmed_xml", stable_signature(pmids))
    rows = []

    for number, chunk in enumerate(chunks, 1):
        path = batch_path(folder, number)
        if path.exists():
            payload = pd.read_pickle(path)
        else:
            response = ncbi_request(
                "efetch.fcgi",
                data={"db": "pubmed", "id": ",".join(chunk),
                      "retmode": "xml"},
            )
            payload = response.content
            save_pickle_atomic(payload, path)
        print(f"   PubMed records {number}/{len(chunks)}")
        root = ET.fromstring(payload)
        rows.extend(parse_pubmed(item) for item in root.iter("PubmedArticle"))

    if not rows:
        raise RuntimeError("PubMed returned no records for these PMIDs.")
    return pd.DataFrame(rows)


# =============================================================================
# PMC FULL TEXT
# =============================================================================
PMCID_RE = re.compile(r"^(?:pmc)?(\d+)", re.IGNORECASE)


def normalize_pmcid(value) -> str:
    """Return 'PMC1234567' for '1234567', 'PMC1234567' or 'PMC1234567.1'."""
    match = PMCID_RE.match(str(value).strip())
    return f"PMC{match.group(1)}" if match else ""


def pmc_ids(article: ET.Element) -> list[str]:
    """Extract PMC identifiers from pmcid, pmc and pmcaid article-id types."""
    by_type = {}
    for item in article.findall("front/article-meta/article-id"):
        id_type = item.attrib.get("pub-id-type", "").lower()
        value = normalize_pmcid(text(item))
        if value:
            by_type.setdefault(id_type, value)
    return unique(
        by_type[id_type] for id_type in ("pmcid", "pmc", "pmcaid")
        if id_type in by_type
    )


def efetch_pmc(pmcids: list[str]) -> bytes:
    numeric_ids = [pmcid.removeprefix("PMC") for pmcid in pmcids]
    response = ncbi_request(
        "efetch.fcgi",
        data={"db": "pmc", "id": ",".join(numeric_ids), "retmode": "xml"},
    )
    return response.content


MISSING_RETRIES = 3


def returned_pmcids(payload: bytes) -> set[str]:
    """PMCIDs of the articles in one PMC response."""
    found: set[str] = set()
    for article in ET.fromstring(payload).iter("article"):
        found.update(pmc_ids(article))
    return found


def download_pmc_batch(chunk: list[str]) -> list[bytes]:
    """Download a PMC batch and retry retrieval of omitted articles."""
    responses, missing = [], list(chunk)
    for _ in range(1 + MISSING_RETRIES):
        payload = efetch_pmc(missing)
        responses.append(payload)
        found = returned_pmcids(payload)
        missing = [pmcid for pmcid in missing if pmcid not in found]
        if not missing:
            break
    if missing:
        print(f"   Note: no PMC full text for {', '.join(missing)}")
    return responses


def download_pmc_xml(chunks: list[list[str]], folder: Path) -> None:
    """Download uncached PMC batches concurrently."""
    pending = [
        (number, chunk) for number, chunk in enumerate(chunks, 1)
        if not batch_path(folder, number).exists()
    ]
    print(f"   {len(chunks) - len(pending):,} of {len(chunks):,} PMC "
          "batches already downloaded")
    if not pending:
        return

    failed = []
    with ThreadPoolExecutor(max_workers=PMC_MAX_WORKERS) as executor:
        futures = {
            executor.submit(download_pmc_batch, chunk): number
            for number, chunk in pending
        }
        for future in as_completed(futures):
            number = futures[future]
            try:
                save_pickle_atomic(future.result(),
                                   batch_path(folder, number))
            except Exception as error:  # Allow remaining downloads to finish.
                failed.append(number)
                print(f"   Warning: PMC batch {number} failed: "
                      f"{type(error).__name__}: {error}")
            else:
                print(f"   PMC full text {number}/{len(chunks)}")

    if failed:
        raise RuntimeError(
            f"{len(failed)} PMC batch(es) failed. Run the script again; "
            "finished batches are cached and will be skipped."
        )