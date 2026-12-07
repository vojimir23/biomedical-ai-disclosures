"""Analyse AI-use disclosures in the raw screening workbook.

Annotate author-use mentions with usage categories, tool families, human
oversight, access dates and prompt reporting. Aggregate results by article,
publication year and journal stratum, including use scope and reporting
completeness.

Detailed purpose cues are used internally; only the six usage categories are
reported. The supplementary named-tool pass uses cached XML and writes a
separate integrated workbook.

Run python analysis.py after scraper.py. The --original-only option generates
the baseline analysis workbook without supplementary screening.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date

import pandas as pd
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from categories import (
    CATEGORY_BY_CODE,
    CATEGORY_ORDER,
    USAGE_CATEGORIES,
    categories_for,
    category_label,
    has_category_cue,
)
from config import ANALYSIS_FILE, JOURNALS, MAX_ARTICLES_PER_YEAR
from config import OUTPUT_FILE, SECTIONS_TO_SCREEN, YEARS
from helpers import compile_pattern, shorten, unique, yes_no
from report import (
    MENTION_GROUPS,
    READ_ME_HEADER,
    SECTION_LABEL,
    SECTION_LIGHT,
    TEXT_COLUMN_RE,
    article_group,
    column_guide,
    colour_sections,
    group_lookup,
    order_article_columns,
    write_sheet,
)
from screening import (
    TOOL_BY_CODE,
    blank_ignored,
    clause_bounds,
    counts_as_use,
    find_hits,
    mask_hits,
    merge_versions,
    tool_key,
    affirmed_limit,
)
from postprocess_classification import reclassify_workbook
from table import (
    ACCESS_DATE,
    DECLARATION_STATUS,
    DEFAULT_PURPOSE,
    GENERIC,
    MERGE_INTO,
    OVERSIGHT,
    OVERSIGHT_CONTEXT,
    PROMPTS_REPORTED,
    PURPOSES,
    UNSPECIFIED_PURPOSES,
)

try:  # Heading for rescued disclosure statements.
    from screening import RESCUE_HEADING
except ImportError:  # Compatibility with earlier screening modules.
    RESCUE_HEADING = "Found outside the screened sections"

OVERSIGHT_BY_CODE = {code.code: code for code in OVERSIGHT}
# Detailed purpose cues used for category assignment, not workbook output.
PURPOSE_CUES = {c.code: compile_pattern(c.cues) for c in PURPOSES if c.cues}
OVERSIGHT_CUES = {
    c.code: compile_pattern(c.cues) for c in OVERSIGHT if c.cues
}
OVERSIGHT_CONTEXT_RE = compile_pattern(OVERSIGHT_CONTEXT)
PROMPTS_REPORTED_RE = compile_pattern(PROMPTS_REPORTED)
ACCESS_DATE_RE = compile_pattern(ACCESS_DATE)

# Exclude prompts described as missing, unrecorded or available only on
# request.
PROMPTS_NOT_GIVEN_RE = compile_pattern(
    r"\bprompts?\b[^.;]{0,80}\b(?:not|n['\u2019]t|never|unavailable"
    r"|(?:up)?on\s+(?:reasonable\s+)?request|will\s+be"
    r"|can\s+be\s+(?:obtained|requested))\b"
    r"|\b(?:no|without)\s+(?:the\s+)?prompts?\b"
)
# Exclude checking or editing performed by the AI itself from human-oversight
# coding.
AI_ACTION_LEAD_RE = compile_pattern(
    r"^\W*(?:\([^)]{0,80}\)\W*)?(?:(?:also|then)\s+)?(?:verified|checked"
    r"|validated|confirmed|reviewed|edited|corrected|proofread|revised"
    r"|refined|modified|polished)\b"
)
AI_ACTION_PURPOSE_RE = compile_pattern(
    r"\bto\s+(?:help\s+(?:with\s+)?|assist\s+(?:with|in)\s+)?"
    r"(?:verify|fact[- ]?check|double[- ]check|cross[- ]check|check"
    r"|validate|confirm|review|edit|correct|proofread|revise|refine"
    r"|modify|polish)\b"
    r"|\bfor\s+(?:verifying|fact[- ]?checking|checking|validating"
    r"|confirming|reviewing|editing|correcting|proofreading|revising"
    r"|refining|modifying|polishing)\b"
)
# Recognise preceding descriptions of human review of the tool's output.
CHECK_BEFORE_TOOL_RE = compile_pattern(
    r"\b(?:review|edit|verif|check|correct|revis|validat|proofread)\w*\b"
    r"[^.;]{0,60}\b(?:outputs?|suggestions?|responses?|content|text"
    r"|results?|translations?|transcripts?|transcriptions?|code|changes"
    r"|edits)\s+(?:that\s+(?:was|were)\s+)?(?:generated|produced"
    r"|suggested|provided|created|made|returned|proposed)\s+(?:by|with"
    r"|using|from|in)\s+(?:the\s+)?$"
)
# Look-back window for human checks described before a tool mention.
CHECK_BEFORE_WINDOW = 200


# =============================================================================
# JOURNAL GROUPS
# =============================================================================
# Prespecified journal strata used in grouped summaries.
STRATUM_ORDER = [
    "Clinical medicine",
    "Biomedical/translational medicine",
    "Biology/multidisciplinary science",
]
JOURNAL_STRATA = {
    "BMJ": "Clinical medicine",
    "JAMA Network Open": "Clinical medicine",
    "PLOS Medicine": "Clinical medicine",
    "BMC Medicine": "Clinical medicine",
    "BMJ Open": "Clinical medicine",
    "Nature Medicine": "Biomedical/translational medicine",
    "Signal Transduction and Targeted Therapy":
        "Biomedical/translational medicine",
    "Nature": "Biology/multidisciplinary science",
    "Nature Communications": "Biology/multidisciplinary science",
    "Communications Biology": "Biology/multidisciplinary science",
}
UNASSIGNED_STRATUM = "Unassigned"
ALL_JOURNALS = "All journals"


def stratum_of(journal_label) -> str:
    return JOURNAL_STRATA.get(str(journal_label), UNASSIGNED_STRATUM)


# =============================================================================
# TOOL FAMILIES
# =============================================================================
# Consolidate related model versions into product families. Distinct products
# from the same vendor remain separate; vendor-level counts are reported
# separately. Generic AI terms share the unnamed-tool family.
NOT_NAMED_FAMILY = "AI, tool not named"
NOT_NAMED_VENDOR = "Not named (generic term)"
TOOL_FAMILY = {
    "T01": "ChatGPT / GPT models (OpenAI)",      # ChatGPT product
    "T02": "ChatGPT / GPT models (OpenAI)",      # GPT and o-series models
    "T04": "Gemini / Google",       # Gemini and Bard
    "T16": "Gemini / Google",       # PaLM and LaMDA
    "T05": "Claude (Anthropic)",
    "T10": "Llama (Meta)",
    "T98": NOT_NAMED_FAMILY,        # Company-only model reference
}


def family_of(tool_code) -> str:
    """Return the reporting family for a tool code."""
    if tool_code in TOOL_FAMILY:
        return TOOL_FAMILY[tool_code]
    tool = TOOL_BY_CODE.get(tool_code)
    if tool is None:
        return str(tool_code)
    return NOT_NAMED_FAMILY if tool.category == GENERIC else tool.name


# =============================================================================
# SCOPE OF USE AND REPORTING COMPLETENESS
# =============================================================================
# Writing = categories 1 and 2; research process = categories 3, 4 and 5.
WRITING_CATEGORIES = {"U1", "U2"}
RESEARCH_CATEGORIES = {"U3", "U4", "U5"}
SCOPE_WRITING = "Writing only"
SCOPE_RESEARCH = "Research process only"
SCOPE_BOTH = "Writing and research process"
SCOPE_OTHER = "Other or not stated"
USE_SCOPES = [SCOPE_WRITING, SCOPE_RESEARCH, SCOPE_BOTH, SCOPE_OTHER]
SCOPE_COLUMNS = {
    SCOPE_WRITING: "writing_only",
    SCOPE_RESEARCH: "research_process_only",
    SCOPE_BOTH: "writing_and_research",
    SCOPE_OTHER: "other_or_not_stated",
}


def use_scope(categories) -> str:
    """Writing only, research process only, both, or other / not stated."""
    found = set(categories)
    writing = bool(found & WRITING_CATEGORIES)
    research = bool(found & RESEARCH_CATEGORIES)
    if writing and research:
        return SCOPE_BOTH
    if writing:
        return SCOPE_WRITING
    if research:
        return SCOPE_RESEARCH
    return SCOPE_OTHER


# Four reporting items form the 0-4 completeness score; prompt reporting is
# separate.
COMPLETENESS_ITEMS = [
    ("regex_report_tool_named", "tool_named", "Tool identified"),
    ("regex_report_version_named", "version_named",
     "Model/version identified"),
    ("regex_report_purpose_described", "purpose_described",
     "Purpose described"),
    ("regex_report_human_check_described", "human_check_described",
     "Human verification described"),
]
PROMPTS_ITEM = ("regex_report_prompts_provided", "prompts_provided",
                "Prompts provided")
SCORE_COLUMN = "regex_report_completeness_score"

# Distinguish dedicated AI declaration sections from statements rescued from
# other sections.
SOURCE_SECTION = "AI statement section"
SOURCE_OUTSIDE = RESCUE_HEADING
SOURCE_BOTH = "AI statement section + found outside"
# Explicit human verification excludes responsibility alone (H2).
# Responsibility remains part of the broader oversight flag.
VERIFICATION_CODES = {"H1", "H3", "H4", "H5"}
EMPTY_VERSIONS = {"", "nan", "none", "null", "n/a"}


# =============================================================================
# LABELS
# =============================================================================
def oversight_label(code: str) -> str:
    return f"{code} {OVERSIGHT_BY_CODE[code].name}"


def tool_label(mention: dict) -> str:
    return TOOL_BY_CODE[mention["tool_code"]].name


def is_specific(mention: dict) -> bool:
    return TOOL_BY_CODE[mention["tool_code"]].category != GENERIC


def usage_text(categories) -> str:
    """Format numbered usage-category labels; return an empty string for unstated
    purpose.
    """
    return "; ".join(category_label(c) for c in categories)


# =============================================================================
# CODING ONE MENTION
# =============================================================================
def classify_purposes(text: str) -> list[str]:
    return [code for code, cue in PURPOSE_CUES.items() if cue.search(text)]


def final_purposes(purposes) -> list[str]:
    """Specific purposes first; "unspecified" codes only as a fallback."""
    specific = [p for p in purposes if p not in UNSPECIFIED_PURPOSES]
    return unique(specific or list(purposes) or [DEFAULT_PURPOSE])


def locate_tool(sentence: str, section: str, tool_code: str,
                occurrence: int = 0):
    """Locate the requested occurrence of a tool in its evidence sentence.

    Return the cleaned sentence, raw hits, merged hits and the selected hit
    index (None if absent).
    """
    clean = blank_ignored(sentence)
    hits = find_hits(clean, section)
    merged = merge_versions(clean, list(hits))
    positions = [index for index, hit in enumerate(merged)
                 if hit.tool.code == tool_code]
    if not positions:
        return clean, hits, merged, None
    return clean, hits, merged, positions[occurrence % len(positions)]


def purpose_window(clean, hits, merged, position,
                   limit: int | None = None) -> tuple[str, str]:
    """Return the tool-specific window and full sentence with tool names masked.
    Exclude text at or beyond a subsequent denial boundary.
    """
    whole = mask_hits(clean, hits, 0, limit)
    if position is None:
        return whole, whole
    start = merged[position - 1].end if position else 0
    next_start = (merged[position + 1].start
                  if position + 1 < len(merged) else None)
    ends = [end for end in (next_start, limit) if end is not None]
    return mask_hits(clean, hits, start, min(ends) if ends else None), whole


def purpose_texts(clean, hits, merged, position,
                  limit: int | None = None) -> list[str]:
    """Return candidate purpose contexts in order of specificity: the tool's
    portion of its clause, the full clause, the tool's portion of the sentence
    and the full sentence.

    Mask tool names and exclude text after a limiting denial.
    """
    whole = mask_hits(clean, hits, 0, limit)
    if position is None:
        return [whole]
    end_of_text = len(clean) if limit is None else limit
    hit = merged[position]
    start = merged[position - 1].end if position else 0
    next_start = (merged[position + 1].start
                  if position + 1 < len(merged) else len(clean))
    window_end = min(next_start, end_of_text)
    clause_start, clause_end = clause_bounds(clean, hit.start)
    clause_end = min(clause_end, end_of_text)
    return [
        mask_hits(clean, hits, max(start, clause_start),
                  min(window_end, clause_end)),
        mask_hits(clean, hits, clause_start, clause_end),
        mask_hits(clean, hits, start, window_end),
        whole,
    ]


def purpose_text(clean, hits, merged, position,
                 limit: int | None = None) -> str:
    """Select the narrowest context containing a purpose cue, falling back to the
    full sentence.
    """
    texts = purpose_texts(clean, hits, merged, position, limit)
    for candidate in texts:
        if classify_purposes(candidate) or has_category_cue(candidate):
            return candidate
    return texts[-1]


def purposes_near_tool(clean, hits, merged, position,
                       limit: int | None = None) -> list[str]:
    """Identify detailed purpose cues in the tool-specific contexts."""
    for candidate in purpose_texts(clean, hits, merged, position, limit):
        found = classify_purposes(candidate)
        if found:
            return found
    return []


def follow_up_sentences(context: list[str], section: str,
                        tool_code: str) -> list[str]:
    """Select follow-up sentences relevant to human oversight.

    Use the complete AI declaration; elsewhere retain references to the tool or
    its output until a different tool is mentioned. Tool identity follows the
    screening merge rules.
    """
    if section == "declarations":
        return context
    key = tool_key(tool_code)
    same_tool = {code for code in TOOL_BY_CODE if tool_key(code) == key}
    later = []
    for sentence in context:
        codes = {hit.tool.code
                 for hit in find_hits(blank_ignored(sentence), section)}
        other_tools = {
            code for code in codes - same_tool
            if TOOL_BY_CODE[code].category != GENERIC
        }
        if other_tools:
            break
        if codes or OVERSIGHT_CONTEXT_RE.search(sentence):
            later.append(sentence)
    return later


def without_ai_actions(text: str, lead: bool = False) -> str:
    """Remove actions performed by AI before searching for human oversight cues.

    With lead=True, also remove an action verb immediately following the tool
    name.
    """
    if lead:
        text = AI_ACTION_LEAD_RE.sub(" ", text, count=1)
    return AI_ACTION_PURPOSE_RE.sub(" ", text)


def prompts_given(text: str) -> bool:
    """Identify affirmative prompt reporting, excluding unavailable prompts."""
    return bool(PROMPTS_REPORTED_RE.search(text)
                and not PROMPTS_NOT_GIVEN_RE.search(text))


def code_mention(mention: dict) -> dict:
    """Annotate a mention with usage categories, oversight, access date and prompt
    reporting.

    Requires section, tool code, role, tense and evidence; context and
    occurrence are optional.
    """
    sentence = str(mention.get("evidence", ""))
    section = mention["section"]
    occurrence = int(mention.get("occurrence", 0) or 0)
    clean, hits, merged, position = locate_tool(sentence, section,
                                                mention["tool_code"],
                                                occurrence)
    access = ACCESS_DATE_RE.search(clean)
    coded = {
        **mention,
        "purposes": [],
        "categories": [],
        "oversight": [],
        "oversight_evidence": "",
        "prompts_reported": False,
        "access_date": access.group("date") if access else "",
    }
    if not counts_as_use(mention):
        return coded

    # Use detailed purpose cues internally; exclude activities explicitly
    # denied after an affirmed use.
    limit = (affirmed_limit(clean, hits, merged[position], section)
             if position is not None else None)
    cue_text = purpose_text(clean, hits, merged, position, limit)
    coded["purposes"] = final_purposes(classify_purposes(cue_text))
    coded["categories"] = categories_for(coded["purposes"], cue_text)

    # Search text following the tool for oversight, excluding AI actions.
    # Preceding text counts only when it describes human review of the tool's
    # output.
    if position is not None:
        tail = clean[merged[position].end:]
        head = clean[:merged[position].start]
    else:
        tail, head = clean, ""
    searched_parts = [(without_ai_actions(tail, lead=True), sentence)]
    if head and CHECK_BEFORE_TOOL_RE.search(head[-CHECK_BEFORE_WINDOW:]):
        searched_parts.append((head, sentence))
    context = [line for line in str(mention.get("context", "")).split("\n")
               if line.strip()]
    later = follow_up_sentences(context, section, mention["tool_code"])

    codes, evidence = [], []
    for searched, shown in searched_parts + [
        (without_ai_actions(s), s) for s in later
    ]:
        found = [code for code, cue in OVERSIGHT_CUES.items()
                 if cue.search(searched)]
        if found:
            codes.extend(found)
            evidence.append(shown)
    coded["oversight"] = unique(codes)
    coded["oversight_evidence"] = " || ".join(
        shorten(s) for s in unique(evidence)
    )
    coded["prompts_reported"] = any(
        prompts_given(s) for s in [sentence, *later]
    )
    return coded


def add_occurrences(mentions: list[dict]) -> list[dict]:
    """Number repeated tool mentions within each evidence sentence to retain
    occurrence-specific purpose and oversight coding.
    """
    seen = defaultdict(int)
    for mention in mentions:
        key = (str(mention.get("pmcid", "")), str(mention.get("section", "")),
               str(mention.get("evidence", "")),
               str(mention.get("tool_code", "")))
        mention["occurrence"] = seen[key]
        seen[key] += 1
    return mentions


def version_given(value) -> bool:
    """Test whether a nonempty model version is recorded."""
    return str(value if value is not None else "").strip().lower() \
        not in EMPTY_VERSIONS


def analysis_summary(mentions: list[dict], prefix: str = "regex") -> dict:
    """Article-level analysis columns from coded mentions."""
    used = [m for m in mentions if counts_as_use(m)]
    categories_by_tool = defaultdict(list)
    for mention in used:
        categories_by_tool[tool_label(mention)].extend(
            mention["categories"]
        )
    categories = [c for c in CATEGORY_ORDER
                  if any(c in m["categories"] for m in used)]
    oversight = unique(c for m in used for c in m["oversight"])
    verification = [c for c in oversight if c in VERIFICATION_CODES]
    specific = [m for m in used if is_specific(m)]
    families = unique(family_of(m["tool_code"]) for m in used)
    named = [family for family in families if family != NOT_NAMED_FAMILY]

    def flag(value) -> str:
        """Return Yes/No for articles with author use; otherwise return an empty
        value.
        """
        return yes_no(value) if used else ""

    def tool_categories(codes) -> str:
        wanted = set(codes)
        numbers = [str(CATEGORY_BY_CODE[c].number) for c in CATEGORY_ORDER
                   if c in wanted]
        return ", ".join(numbers) or "-"

    version_named = any(version_given(m.get("model_version", ""))
                        for m in specific)
    prompts = any(m["prompts_reported"] for m in used)
    items = [bool(named), version_named, bool(categories),
             bool(verification)]

    statement = [m for m in mentions if m.get("section") == "declarations"]
    outside = [m for m in statement
               if m.get("section_heading") == RESCUE_HEADING]
    if not statement:
        source = ""
    elif len(outside) == len(statement):
        source = SOURCE_OUTSIDE
    elif outside:
        source = SOURCE_BOTH
    else:
        source = SOURCE_SECTION

    return {
        f"{prefix}_usage_categories": usage_text(categories),
        f"{prefix}_tool_usage_categories": " | ".join(
            f"{tool}: {tool_categories(codes)}"
            for tool, codes in categories_by_tool.items()
        ),
        f"{prefix}_tool_families_used": "; ".join(families),
        f"{prefix}_use_scope": use_scope(categories) if used else "",
        f"{prefix}_ai_statement_source": source,
        f"{prefix}_negative_declaration_only": yes_no(
            not used and any(m.get("role") == "R6" for m in mentions)
        ),
        f"{prefix}_human_oversight": flag(oversight),
        f"{prefix}_human_verification": flag(verification),
        f"{prefix}_oversight_types": "; ".join(
            oversight_label(code) for code in oversight
        ),
        f"{prefix}_oversight_evidence": " || ".join(unique(
            m["oversight_evidence"] for m in used if m["oversight_evidence"]
        )),
        f"{prefix}_version_reported": flag(version_named),
        f"{prefix}_access_date_reported": flag(
            any(m["access_date"] for m in used)
        ),
        f"{prefix}_prompts_reported": flag(prompts),
        f"{prefix}_report_tool_named": flag(items[0]),
        f"{prefix}_report_version_named": flag(items[1]),
        f"{prefix}_report_purpose_described": flag(items[2]),
        f"{prefix}_report_human_check_described": flag(items[3]),
        f"{prefix}_report_prompts_provided": flag(prompts),
        f"{prefix}_report_completeness_score": sum(items) if used else "",
    }


# =============================================================================
# READING AND ENRICHING THE WORKBOOK
# =============================================================================
def read_sheet(name: str, banner: bool = True,
               skip_text: bool = False) -> pd.DataFrame:
    """Read a raw-workbook sheet as text. With skip_text, omit the full
    section-text columns from the analysis frame.
    """
    usecols = ((lambda column: not TEXT_COLUMN_RE.match(str(column)))
               if skip_text else None)
    frame = pd.read_excel(OUTPUT_FILE, sheet_name=name,
                          header=1 if banner else 0, usecols=usecols)
    for column in frame.columns:
        if frame[column].isna().all():
            frame[column] = ""
        elif frame[column].dtype == object:
            frame[column] = frame[column].fillna("")
    for column in ("pmid", "pmcid"):
        if column in frame:
            frame[column] = frame[column].astype(str)
    return frame


def code_mentions(mentions: pd.DataFrame):
    """Annotate the mention frame and return the internal coded mentions."""
    records = add_occurrences([
        {
            "pmcid": record["pmcid"],
            "section": record["section"],
            "section_heading": record.get("section_heading", ""),
            "tool_code": record["tool_code"],
            "role": record["role_code"],
            "tense": record["tense_code"],
            "model_version": record["model_version"],
            "evidence": record["evidence"],
            "context": record["context"],
        }
        for record in mentions.to_dict("records")
    ])
    coded_list, columns = [], defaultdict(list)
    for record in records:
        coded = code_mention(record)
        coded_list.append(coded)
        used = counts_as_use(coded)
        columns["tool_family"].append(family_of(record["tool_code"]))
        columns["usage_categories"].append(
            usage_text(coded["categories"]) if used else ""
        )
        columns["oversight_codes"].append("; ".join(coded["oversight"]))
        columns["human_oversight"].append(
            "; ".join(oversight_label(c) for c in coded["oversight"])
            if used else ""
        )
        columns["oversight_evidence"].append(coded["oversight_evidence"])
        columns["access_date"].append(coded["access_date"])
        columns["prompts_reported"].append(
            yes_no(coded["prompts_reported"]) if used else ""
        )
    mentions = mentions.copy()
    for name in ("tool_family", "usage_categories", "oversight_codes",
                 "human_oversight", "oversight_evidence", "access_date",
                 "prompts_reported"):
        mentions[name] = columns[name]
    if "journal_label" in mentions:
        mentions["journal_stratum"] = mentions["journal_label"].map(
            stratum_of
        )
    return mentions, coded_list


MENTION_ORDER = [
    "query_year", "journal_label", "journal_stratum", "pmid", "pmcid",
    "title", "article_type", "in_main_analysis", "section",
    "section_heading", "tool_code", "tool_name", "tool_family",
    "tool_as_written", "model_version", "vendor", "category", "access",
    "generative_ai", "role_code", "role", "tense_code", "tense",
    "counts_as_use", "usage_categories",
    "oversight_codes", "human_oversight", "oversight_evidence",
    "access_date", "prompts_reported", "evidence", "context", "pmc_url",
]


def add_article_analysis(articles: pd.DataFrame, coded: list[dict]):
    """Add the article-level analysis columns."""
    by_article = defaultdict(list)
    for mention in coded:
        by_article[mention["pmcid"]].append(mention)
    rows = [analysis_summary(by_article.get(pmcid, []))
            for pmcid in articles["pmcid"]]
    summary = pd.DataFrame(rows, index=articles.index)
    articles = articles.copy()
    for column in summary.columns:
        articles[column] = summary[column]
    articles["journal_stratum"] = articles["journal_label"].map(stratum_of)
    return order_article_columns(articles)


# =============================================================================
# SUMMARY TABLES
# =============================================================================
def ratio(part: int, whole: int):
    """Return a proportion for Excel formatting, or None for a zero denominator."""
    return round(part / whole, 4) if whole else None


def wilson(successes: int, total: int, z: float = 1.96):
    """Calculate a 95% Wilson confidence interval for a proportion."""
    if not total:
        return None, None
    share = successes / total
    denominator = 1 + z * z / total
    centre = (share + z * z / (2 * total)) / denominator
    half = (z * math.sqrt(share * (1 - share) / total
                          + z * z / (4 * total * total)) / denominator)
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half),
                                                    4)


def count_yes(frame: pd.DataFrame, column: str) -> int:
    return int((frame[column] == "Yes").sum())


def count_yes_if(frame: pd.DataFrame, column: str) -> int:
    """Count affirmative values, returning zero for absent columns."""
    return count_yes(frame, column) if column in frame else 0


def count_value(frame: pd.DataFrame, column: str, value: str) -> int:
    """Rows whose column equals value; 0 when the column is missing."""
    if column not in frame:
        return 0
    return int((frame[column].astype(str) == value).sum())


def count_listed(frame: pd.DataFrame, column: str, value: str) -> int:
    """Rows whose "; "-separated list in column contains value."""
    if column not in frame or frame.empty:
        return 0
    lists = frame[column].astype(str).str.split("; ")
    return int(lists.apply(lambda items: value in items).sum())


def count_blank(frame: pd.DataFrame, column: str) -> int:
    """Rows whose column is empty; 0 when the column is missing."""
    if column not in frame or frame.empty:
        return 0
    return int((frame[column].astype(str).str.strip() == "").sum())


def count_status(frame: pd.DataFrame, code: str) -> int:
    """Rows whose declaration status starts with code (e.g. 'DS3')."""
    if "regex_declaration_status" not in frame or frame.empty:
        return 0
    return int(frame["regex_declaration_status"].astype(str)
               .str.startswith(code).sum())


def scores_of(frame: pd.DataFrame) -> pd.Series:
    """Completeness scores (0-4) of articles with use."""
    if SCORE_COLUMN not in frame or frame.empty:
        return pd.Series(dtype=float)
    return pd.to_numeric(frame[SCORE_COLUMN], errors="coerce").dropna()


def top_tools(frame: pd.DataFrame, number: int = 3) -> str:
    tools = frame["regex_tools_used"].astype(str).str.split("; ").explode()
    tools = tools[tools.str.len() > 0]
    counts = tools.value_counts().head(number)
    return "; ".join(f"{name} ({count})" for name, count in counts.items())


# Values of the article columns made by screening.py.
USE_WHERE_VALUES = {
    "use_in_disclosure_only": "Disclosure sections only",
    "use_in_methods_only": "Methods only",
    "use_in_disclosure_and_methods": "Disclosure sections + Methods",
    "use_in_other_only": "Other sections only",
}
AI_STATEMENT_VALUES = {
    "ai_statement_declares_use": "Declares use",
    "ai_statement_declares_nonuse": "Declares non-use",
    "ai_statement_empty": "Empty (None / Not applicable)",
    "ai_statement_ai_unclear": "AI mentioned, use unclear",
    "ai_statement_no_ai_term": "Present, no AI term found",
}
NO_AI_STATEMENT = "No AI statement section"
# Totals columns for the usage categories (articles with use).
CATEGORY_COLUMNS = {
    f"use_cat{category.number}_{category.short}": category_label(
        category.code
    )
    for category in USAGE_CATEGORIES
}
TOTALS_SCOPE_COLUMNS = {
    scope: f"use_scope_{column}" for scope, column in SCOPE_COLUMNS.items()
}
TOTALS_REPORT_COLUMNS = {
    column: f"report_{short}"
    for column, short, _ in [*COMPLETENESS_ITEMS, PROMPTS_ITEM]
}


def section_columns() -> list[str]:
    """Per-section Totals columns, in the order of SECTIONS_TO_SCREEN."""
    return [
        f"{key}_{suffix}" for key in SECTIONS_TO_SCREEN
        for suffix in ("section_present", "ai_found", "author_use")
    ]


def totals_row(results, counts, year, journal) -> dict:
    """One row of the Totals sheet."""
    full = results[results["pmc_full_text"] == "Yes"]
    base = full[full["in_main_analysis"] == "Yes"]
    use = base[base["regex_author_use"] == "Yes"]
    status = base["regex_declaration_status"].astype(str)
    all_count = int(counts["pubmed_count_all"].sum())
    oa_count = int(counts["pubmed_count_open_access"].sum())
    mentioned = count_yes(base, "regex_ai_mentioned")
    checked = count_yes(use, "regex_human_oversight")
    verified = count_yes_if(use, "regex_human_verification")

    row = {
        "year": str(year),
        "journal": journal,
        "pubmed_all_articles": all_count,
        "pubmed_open_access": oa_count,
        "open_access_percent": ratio(oa_count, all_count),
        "screened_articles": len(results),
        "with_full_text": len(full),
        "research_articles_with_full_text": len(base),
        "ai_mentioned_any_article_type": count_yes(full,
                                                   "regex_ai_mentioned"),
        "ai_mentioned": mentioned,
        "ai_mentioned_percent": ratio(mentioned, len(base)),
        "ai_main_topic": count_yes(base, "ai_main_topic"),
        "author_use": len(use),
        "author_use_percent": ratio(len(use), len(base)),
        "declared_use": int(status.str.startswith("DS1").sum()),
        "declared_nonuse": int(status.str.startswith("DS2").sum()),
        "empty_ai_statement": int(status.str.startswith("DS3").sum()),
        "no_ai_statement": int(status.str.startswith("DS4").sum()),
        "conflicting_statement": int(status.str.startswith("DS5").sum()),
        "human_oversight_reported": checked,
        "human_oversight_percent": ratio(checked, len(use)),
        "human_verification_reported": verified,
        "human_verification_percent": ratio(verified, len(use)),
        "version_reported": count_yes(use, "regex_version_reported"),
        "prompts_reported": count_yes(use, "regex_prompts_reported"),
        "most_used_tools": top_tools(use),
    }

    # Where the authors' use was found (disclosure sections and/or Methods).
    for column, value in USE_WHERE_VALUES.items():
        row[column] = count_value(base, "regex_author_use_where", value)

    # Report dedicated AI declaration status separately from statements rescued
    # from outside the original screening sections.
    outside_only = count_value(base, "regex_ai_statement_source",
                               SOURCE_OUTSIDE)
    if "regex_ai_statement" in base:
        row["ai_statement_present"] = int(
            (base["regex_ai_statement"].astype(str) != NO_AI_STATEMENT)
            .sum()
        ) - outside_only
    else:
        row["ai_statement_present"] = 0
    row["statement_found_outside_sections"] = outside_only + count_value(
        base, "regex_ai_statement_source", SOURCE_BOTH
    )
    for column, value in AI_STATEMENT_VALUES.items():
        row[column] = count_value(base, "regex_ai_statement", value)

    # Every screened section on its own.
    for key in SECTIONS_TO_SCREEN:
        row[f"{key}_section_present"] = count_yes_if(base, f"{key}_present")
        row[f"{key}_ai_found"] = count_yes_if(base, f"{key}_ai_found")
        row[f"{key}_author_use"] = count_yes_if(base, f"{key}_author_use")

    # Usage categories are nonexclusive; unstated purpose is reported
    # separately from the six categories.
    for column, label in CATEGORY_COLUMNS.items():
        row[column] = count_listed(use, "regex_usage_categories", label)
    row["use_purpose_not_stated"] = count_blank(use,
                                                "regex_usage_categories")

    # Statements that no AI was used, in articles without any use.
    row["negative_declaration_only"] = count_yes_if(
        base, "regex_negative_declaration_only"
    )
    # Scope of use (articles with use).
    for scope, column in TOTALS_SCOPE_COLUMNS.items():
        row[column] = count_value(use, "regex_use_scope", scope)
    # Reporting completeness (articles with use).
    for article_column, column in TOTALS_REPORT_COLUMNS.items():
        row[column] = count_yes_if(use, article_column)
    scores = scores_of(use)
    row["completeness_median"] = (float(scores.median())
                                  if len(scores) else None)
    return row


def totals_table(results, journal_counts) -> pd.DataFrame:
    """Totals per year (all journals and each journal) and overall."""
    rows = []
    for year in YEARS:
        year_results = results[results["query_year"] == year]
        year_counts = journal_counts[journal_counts["query_year"] == year]
        rows.append(totals_row(year_results, year_counts, year,
                               "All journals"))
        for label in JOURNALS:
            rows.append(totals_row(
                year_results[year_results["journal_label"] == label],
                year_counts[year_counts["journal_label"] == label],
                year, label,
            ))
    rows.append(totals_row(results, journal_counts, "All years",
                           "All journals"))
    return pd.DataFrame(rows)


def eligible(articles: pd.DataFrame) -> pd.DataFrame:
    """Select research articles with retrieved full text for the baseline analysis."""
    return articles[(articles["pmc_full_text"] == "Yes")
                    & (articles["in_main_analysis"] == "Yes")]


def eligible_use(mentions: pd.DataFrame) -> pd.DataFrame:
    """Select author-use mentions in articles eligible for the baseline research
    analysis.
    """
    used = mentions[mentions["counts_as_use"] == "Yes"]
    if "in_main_analysis" in used:
        used = used[used["in_main_analysis"] == "Yes"]
    return used


def stratum_parts(frame: pd.DataFrame):
    """All journals, then each journal group."""
    yield ALL_JOURNALS, frame
    for stratum in STRATUM_ORDER:
        yield stratum, frame[frame["journal_stratum"] == stratum]


def year_parts(frame: pd.DataFrame):
    """Each year, then all years."""
    for year in YEARS:
        yield str(year), frame[frame["query_year"] == year]
    yield "All years", frame


def strata_by_year(articles: pd.DataFrame) -> pd.DataFrame:
    """Summarise positive disclosures and explicit non-use by journal stratum and
    year, with 95% Wilson intervals. Empty AI declarations are reported
    separately.
    """
    rows = []
    for stratum, part in stratum_parts(eligible(articles)):
        for year, cell in year_parts(part):
            total = len(cell)
            positive = count_yes(cell, "regex_author_use")
            negative = count_yes_if(cell, "regex_negative_declaration_only")
            empty = count_status(cell, "DS3")
            pos_low, pos_high = wilson(positive, total)
            neg_low, neg_high = wilson(negative, total)
            emp_low, emp_high = wilson(empty, total)
            rows.append({
                "stratum": stratum,
                "year": year,
                "eligible_articles": total,
                "positive_disclosure": positive,
                "positive_percent": ratio(positive, total),
                "positive_ci_low_percent": pos_low,
                "positive_ci_high_percent": pos_high,
                "negative_declaration_only": negative,
                "negative_percent": ratio(negative, total),
                "negative_ci_low_percent": neg_low,
                "negative_ci_high_percent": neg_high,
                "empty_statement_only": empty,
                "empty_percent": ratio(empty, total),
                "empty_ci_low_percent": emp_low,
                "empty_ci_high_percent": emp_high,
            })
    return pd.DataFrame(rows)


def use_scope_by_year(articles: pd.DataFrame) -> pd.DataFrame:
    """Summarise use scope by journal stratum and year.

    Scope percentages use articles with assignable scope as the denominator;
    other or unstated scope uses all articles with author use.
    """
    rows = []
    for stratum, part in stratum_parts(eligible(articles)):
        for year, cell in year_parts(part):
            use = cell[cell["regex_author_use"] == "Yes"]
            counts = {scope: count_value(use, "regex_use_scope", scope)
                      for scope in USE_SCOPES}
            classified = sum(counts[s] for s in USE_SCOPES[:3])
            row = {"stratum": stratum, "year": year,
                   "articles_with_use": len(use),
                   "articles_with_scope": classified}
            for scope in USE_SCOPES[:3]:
                column = SCOPE_COLUMNS[scope]
                row[column] = counts[scope]
                row[f"{column}_percent"] = ratio(counts[scope], classified)
            row["other_or_not_stated"] = counts[SCOPE_OTHER]
            row["other_or_not_stated_percent"] = ratio(counts[SCOPE_OTHER],
                                                       len(use))
            rows.append(row)
    return pd.DataFrame(rows)


def categories_by_stratum(articles: pd.DataFrame) -> pd.DataFrame:
    """Usage categories per journal group and year (articles with use)."""
    rows = []
    for stratum, part in stratum_parts(eligible(articles)):
        for year, cell in year_parts(part):
            use = cell[cell["regex_author_use"] == "Yes"]
            row = {"stratum": stratum, "year": year,
                   "articles_with_use": len(use)}
            for column, label in CATEGORY_COLUMNS.items():
                count = count_listed(use, "regex_usage_categories", label)
                row[column] = count
                row[f"{column}_percent"] = ratio(count, len(use))
            not_stated = count_blank(use, "regex_usage_categories")
            row["purpose_not_stated"] = not_stated
            row["purpose_not_stated_percent"] = ratio(not_stated, len(use))
            rows.append(row)
    return pd.DataFrame(rows)


def completeness_by_year(articles: pd.DataFrame) -> pd.DataFrame:
    """Reporting completeness per journal group and year."""
    rows = []
    for stratum, part in stratum_parts(eligible(articles)):
        for year, cell in year_parts(part):
            use = cell[cell["regex_author_use"] == "Yes"]
            row = {"stratum": stratum, "year": year,
                   "articles_with_use": len(use)}
            for column, short, _ in [*COMPLETENESS_ITEMS, PROMPTS_ITEM]:
                count = count_yes_if(use, column)
                row[short] = count
                row[f"{short}_percent"] = ratio(count, len(use))
            scores = scores_of(use)
            row["completeness_median"] = (float(scores.median())
                                          if len(scores) else None)
            row["completeness_mean"] = (round(float(scores.mean()), 2)
                                        if len(scores) else None)
            for score in range(len(COMPLETENESS_ITEMS) + 1):
                row[f"score_{score}_of_{len(COMPLETENESS_ITEMS)}"] = int(
                    (scores == score).sum()
                )
            rows.append(row)
    return pd.DataFrame(rows)


LIST_COLUMNS = ("usage_categories",)
# =============================================================================
# FLOW: FROM PUBMED TO THE AUTHORS' USE
# =============================================================================
# Flow-stage colours; section-specific rows use the corresponding section
# colour.
FLOW_STAGES = {
    "1 PubMed": ("EDEDED", "404040"),
    "2 Full text": ("DDEBF7", "1F4E78"),
    "3 AI mentioned": ("E2EFDA", "375623"),
    "4 Authors' use": ("FCE4D6", "C55A11"),
    "5 Where the use was found": ("E4DFEC", "7030A0"),
}
FLOW_YEAR_LABELS = [str(year) for year in YEARS] + ["All years"]
FLOW_GROUPS = [
    ("STEP", "1F4E78", ["stage", "step", "section"]),
    ("NUMBER OF ARTICLES", "375623", FLOW_YEAR_LABELS),
    ("PERCENT OF THE BASE", "C55A11",
     [f"{label}_percent" for label in FLOW_YEAR_LABELS] + ["percent_of"]),
]


def flow_table(articles: pd.DataFrame, journals: pd.DataFrame):
    """Summarise article counts and proportions at each screening stage by year
    and overall.

    The percent_of field identifies the denominator. Section counts are
    nonexclusive.
    """
    parts = [(str(year), articles[articles["query_year"] == year],
              journals[journals["query_year"] == year]) for year in YEARS]
    parts.append(("All years", articles, journals))

    def full(frame):
        return frame[frame["pmc_full_text"] == "Yes"]

    def use(frame):
        base = eligible(frame)
        return base[base["regex_author_use"] == "Yes"]

    def pubmed_all(arts, jour):
        return int(jour["pubmed_count_all"].sum())

    def pubmed_open(arts, jour):
        return int(jour["pubmed_count_open_access"].sum())

    def screened(arts, jour):
        return len(arts)

    def with_full_text(arts, jour):
        return len(full(arts))

    def with_body(arts, jour):
        return count_yes_if(full(arts), "pmc_has_body")

    def research(arts, jour):
        return len(eligible(arts))

    def ai_mentioned(arts, jour):
        return count_yes_if(eligible(arts), "regex_ai_mentioned")

    def author_use(arts, jour):
        return len(use(arts))

    def found_outside(arts, jour):
        used = use(arts)
        return (count_value(used, "regex_ai_statement_source",
                            SOURCE_OUTSIDE)
                + count_value(used, "regex_ai_statement_source",
                              SOURCE_BOTH))

    # (stage, step, section key, counter, base name, base counter)
    steps = [
        ("1 PubMed", "All articles in PubMed", "", pubmed_all, "", None),
        ("1 PubMed", "Free in PubMed Central (Open Access Subset)", "",
         pubmed_open, "all articles in PubMed", pubmed_all),
        ("1 PubMed", "Screened in this study", "", screened,
         "open-access articles", pubmed_open),
        ("2 Full text", "With PMC full text", "", with_full_text,
         "screened articles", screened),
        ("2 Full text", "With an article body", "", with_body,
         "articles with full text", with_full_text),
        ("2 Full text", "Research articles with full text (main analysis)",
         "", research, "articles with full text", with_full_text),
        ("3 AI mentioned", "AI mentioned in any screened section", "",
         ai_mentioned, "research articles", research),
    ]
    for key in SECTIONS_TO_SCREEN:
        steps.append((
            "3 AI mentioned", f"AI mentioned in {SECTION_LABEL.get(key, key)}",
            key,
            lambda arts, jour, key=key: count_yes_if(eligible(arts),
                                                     f"{key}_ai_found"),
            "research articles", research,
        ))
    steps.append(("4 Authors' use", "Authors used AI (any screened section)",
                  "", author_use, "research articles", research))
    for key in SECTIONS_TO_SCREEN:
        steps.append((
            "4 Authors' use",
            f"Authors' use found in {SECTION_LABEL.get(key, key)}", key,
            lambda arts, jour, key=key: count_yes_if(eligible(arts),
                                                     f"{key}_author_use"),
            "articles with authors' use", author_use,
        ))
    steps.append(("4 Authors' use",
                  "AI statement found outside the screened sections", "",
                  found_outside, "articles with authors' use", author_use))
    for value in USE_WHERE_VALUES.values():
        steps.append((
            "5 Where the use was found", value, "",
            lambda arts, jour, value=value: count_value(
                use(arts), "regex_author_use_where", value),
            "articles with authors' use", author_use,
        ))

    rows = []
    for stage, step, key, count, base_name, base in steps:
        row = {"stage": stage, "step": step,
               "section": SECTION_LABEL.get(key, key) if key else ""}
        for label, arts, jour in parts:
            row[label] = count(arts, jour)
        for label, arts, jour in parts:
            row[f"{label}_percent"] = (ratio(row[label], base(arts, jour))
                                       if base else None)
        row["percent_of"] = base_name
        rows.append(row)
    return pd.DataFrame(rows)


def colour_flow_sheet(sheet, frame: pd.DataFrame, header_row: int) -> None:
    """Colour every row by its stage, and section rows by their section."""
    width = len(frame.columns)
    section_column = list(frame.columns).index("section") + 1
    key_by_label = {label: key for key, label in SECTION_LABEL.items()}
    for offset, (stage, section) in enumerate(zip(frame["stage"],
                                                  frame["section"])):
        row = header_row + 1 + offset
        fill_colour, ink = FLOW_STAGES.get(stage, ("FFFFFF", "000000"))
        fill = PatternFill("solid", fgColor=fill_colour)
        for column in range(1, width + 1):
            sheet.cell(row, column).fill = fill
        sheet.cell(row, 1).font = Font(bold=True, color=ink)
        sheet.cell(row, 2).font = Font(bold=not section, color=ink)
        key = key_by_label.get(section)
        if key in SECTION_LIGHT:
            sheet.cell(row, section_column).fill = PatternFill(
                "solid", fgColor=SECTION_LIGHT[key])
    sheet.column_dimensions["A"].width = 26
    sheet.column_dimensions["B"].width = 56
    sheet.column_dimensions[get_column_letter(section_column)].width = 26
    sheet.column_dimensions[get_column_letter(width)].width = 30

def articles_per_value(mentions: pd.DataFrame, column: str) -> pd.DataFrame:
    """Number of research articles per tool, family, category, and year."""
    used = eligible_use(mentions)
    if column in LIST_COLUMNS:
        used = used.assign(
            **{column: used[column].str.split("; ")}
        ).explode(column)
        used = used[used[column].astype(str).str.len() > 0]
    if used.empty:
        return pd.DataFrame(columns=[column, *map(str, YEARS), "total"])

    counts = (
        used.groupby([column, "query_year"])["pmcid"].nunique()
        .unstack("query_year", fill_value=0)
        .reindex(columns=YEARS, fill_value=0)
    )
    counts["total"] = used.groupby(column)["pmcid"].nunique()
    counts.columns = [str(name) for name in counts.columns]
    counts = counts.reset_index()
    if column == "usage_categories":
        return counts.sort_values(column)        # categories 1, 2, ..., 6
    return counts.sort_values("total", ascending=False)


def tool_by_category(mentions: pd.DataFrame,
                     row: str = "tool_name") -> pd.DataFrame:
    """Research articles per tool or tool family and usage category."""
    column = "usage_categories"
    used = eligible_use(mentions)
    used = used.assign(
        **{column: used[column].str.split("; ")}
    ).explode(column)
    used = used[used[column].astype(str).str.len() > 0]
    if used.empty:
        return pd.DataFrame(columns=[row])
    table = (
        used.groupby([row, column])["pmcid"].nunique()
        .unstack(column, fill_value=0)
    )
    table = table[sorted(table.columns)]           # categories 1, 2, ..., 6
    return table.reset_index()


def tool_human_check(mentions: pd.DataFrame) -> pd.DataFrame:
    """Per tool: research articles using it, and how many report a check."""
    columns = ["tool_name", "articles_using_tool", "with_human_check",
               "human_check_percent"]
    used = eligible_use(mentions)
    if used.empty:
        return pd.DataFrame(columns=columns)
    per_article = used.groupby(["tool_name", "pmcid"]).agg(
        checked=("oversight_codes",
                 lambda values: any(bool(value) for value in values))
    ).reset_index()
    table = per_article.groupby("tool_name").agg(
        articles_using_tool=("checked", "size"),
        with_human_check=("checked", "sum"),
    ).reset_index()
    table["with_human_check"] = table["with_human_check"].astype(int)
    table["human_check_percent"] = (
        table["with_human_check"] / table["articles_using_tool"]
    ).round(4)
    return table[columns].sort_values("articles_using_tool",
                                      ascending=False)


def yearly_summary(results: pd.DataFrame) -> pd.DataFrame:
    """Counts per year, among research articles with full text."""
    rows = []
    for year in YEARS:
        part = results[results["query_year"] == year]
        main = part[(part["in_main_analysis"] == "Yes")
                    & (part["pmc_full_text"] == "Yes")]
        row = {
            "year": year,
            "articles_selected": len(part),
            "with_full_text": int((part["pmc_full_text"] == "Yes").sum()),
            "main_analysis_with_full_text": len(main),
            "ai_main_topic": int((main["ai_main_topic"] == "Yes").sum()),
            "regex: author use": int(
                (main["regex_author_use"] == "Yes").sum()
            ),
        }
        status = main["regex_declaration_status"]
        for code, name in DECLARATION_STATUS.items():
            row[f"regex: {code} {name}"] = int(
                status.str.startswith(code).sum()
            )
        row["year_complete"] = yes_no(year < date.today().year)
        rows.append(row)
    return pd.DataFrame(rows)


# =============================================================================
# EXCEL
# =============================================================================
TOTALS_GROUPS = [
    ("YEAR / JOURNAL", "1F4E78", ["year", "journal"]),
    ("PUBMED - ALL ARTICLES", "404040",
     ["pubmed_all_articles", "pubmed_open_access", "open_access_percent"]),
    ("SCREENED", "595959",
     ["screened_articles", "with_full_text",
      "research_articles_with_full_text"]),
    ("AI MENTIONS AND USE (RESEARCH ARTICLES WITH FULL TEXT)", "375623",
     ["ai_mentioned_any_article_type", "ai_mentioned",
      "ai_mentioned_percent", "ai_main_topic", "author_use",
      "author_use_percent"]),
    ("AI STATEMENTS", "7030A0",
     ["declared_use", "declared_nonuse", "empty_ai_statement",
      "no_ai_statement", "conflicting_statement"]),
    ("HUMAN CHECK AND TRANSPARENCY (ARTICLES WITH USE)", "C55A11",
     ["human_oversight_reported", "human_oversight_percent",
      "human_verification_reported", "human_verification_percent",
      "version_reported", "prompts_reported"]),
    ("TOOLS", "806000", ["most_used_tools"]),
    ("WHERE THE AUTHORS' USE WAS FOUND", "548235",
     list(USE_WHERE_VALUES)),
    ("AI STATEMENT SECTION (WHAT IT SAYS)", "4B2A7B",
     ["ai_statement_present", "statement_found_outside_sections",
      *AI_STATEMENT_VALUES]),
    ("PER SECTION: SECTION PRESENT / AI FOUND / AUTHOR USE", "1F6F8B",
     section_columns()),
    ("USAGE CATEGORY (ARTICLES WITH USE)", "833C0B",
     [*CATEGORY_COLUMNS, "use_purpose_not_stated"]),
    ("'NO AI WAS USED' (ARTICLES WITHOUT USE)", "7F6000",
     ["negative_declaration_only"]),
    ("SCOPE OF USE (ARTICLES WITH USE)", "2E5E4E",
     list(TOTALS_SCOPE_COLUMNS.values())),
    ("REPORTING COMPLETENESS (ARTICLES WITH USE)", "1F3864",
     [*TOTALS_REPORT_COLUMNS.values(), "completeness_median"]),
]


def read_me() -> pd.DataFrame:
    sample = (
        f"at most {MAX_ARTICLES_PER_YEAR} articles per year were screened "
        "(a random sample)" if MAX_ARTICLES_PER_YEAR
        else "all open-access articles were screened"
    )
    strata = [
        f"{stratum}: " + ", ".join(
            journal for journal, group in JOURNAL_STRATA.items()
            if group == stratum
        )
        for stratum in STRATUM_ORDER
    ]
    lines = [
        "AI-use screen - analysis (made by analysis.py from the "
        "raw-findings workbook of scraper.py)",
        "",
        "SHEETS",
        "Flow_by_year - from all PubMed articles to open access, full "
        "text, research articles, AI mentioned (overall and per section) "
        "and the authors' use (overall, per section and where it was "
        "found), per year. On the right the same as a share of the base "
        "named in percent_of. Colours: grey = PubMed, blue = full text, "
        "green = AI mentioned, orange = authors' use, purple = where the "
        "use was found; section names have their section colour. An "
        "article can be counted in several sections, so section rows do "
        "not add up to the total above them.",
        "Totals - articles per year and journal, and how many mention or "
        "use AI, for what (usage categories), and with a human check. "
        "Start here.",
        "Articles - one row per article, with usage categories, tool "
        "families, scope of use, human checks and reporting completeness "
        "added (green banner). The full section text is in the "
        "raw-findings workbook.",
        "Mentions - one row per AI mention, with tool family, usage "
        "category and human check.",
        "Strata_by_year - positive AI-use disclosures, 'no AI was "
        "used' statements and empty AI statements per journal group and "
        "year, with 95% confidence intervals.",
        "Use_scope_by_year - writing only / research process only / both, "
        "per journal group and year.",
        "Categories_by_stratum - usage categories per journal group and "
        "year.",
        "Completeness_by_year - reporting completeness per journal group "
        "and year.",
        "Tools_by_year, Tool_human_check - number of articles in which the "
        "authors used a tool.",
        "Tool_families_by_year, Tool_family_x_category - the same with all "
        "versions of a tool under one name (ChatGPT / OpenAI, Claude, "
        "Gemini / Google, Llama, ...).",
        "Tool_vendors_by_year - the same per company (OpenAI, Google, "
        "Anthropic, ...): all products of a company together.",
        "Categories_by_year, Tool_x_category - number of articles per "
        "usage category (1-6) and year, and per tool and category.",
        "Summary_by_year, Journals - additional summary tables.",
        "Reclassification_log - every mention whose tool, role, tense or "
        "author use changed when the saved sentences were screened again "
        "with the current rules (old and new value and the reason). The "
        "raw-findings workbook is never changed.",
        "",
        "FILTERING",
        "Every sheet has filter buttons in the header row. For text "
        "columns use Text Filters > Contains, e.g. 'ChatGPT' in "
        "regex_tools_used. Cells that say Yes are green.",
        "One section: filter <section>_ai_found or <section>_author_use "
        "= Yes (e.g. coi_ai_found). <section>_present says whether the "
        "article has that section at all.",
        "Combinations of sections: regex_ai_found_in and "
        "regex_author_use_in (e.g. 'AI declaration + Methods'); "
        "regex_author_use_where gives 'Disclosure sections only', "
        "'Methods only', 'Disclosure sections + Methods' or 'Other "
        "sections only'.",
        "AI statement section alone: regex_ai_statement ('Declares use', "
        "'Declares non-use', 'Empty', ...).",
        "Usage category: regex_usage_categories (Articles) or "
        "usage_categories (Mentions), Text Filters > Contains '1 ', "
        "'2 ', ... '6 '. Empty = AI was used, but the article does not "
        "say for what.",
        "Journal group: journal_stratum. Tool family: tool_family "
        "(Mentions) or regex_tool_families_used (Articles).",
        "",
        "JOURNAL GROUPS",
        *strata,
        "",
        "POSITIVE AND NEGATIVE AI STATEMENTS",
        "Positive disclosure = the authors report using AI "
        "(regex_author_use = Yes).",
        "Negative declaration = the article says AI was not used and no "
        "use was found (regex_negative_declaration_only = Yes). Counted "
        "separately, because such statements often come from the "
        "journal's submission system rather than from the authors.",
        "Empty AI statement = an AI statement that only says 'None' or "
        "'Not applicable' (declaration status DS3). Shown in its own "
        "columns of Strata_by_year; not counted as a negative "
        "declaration.",
        "",
        "AI STATEMENTS FOUND OUTSIDE THE SCREENED SECTIONS",
        "A clear AI-use statement in the unscreened parts (e.g. JAMA's "
        "'Additional Information', the end of the Discussion) is moved to "
        "the AI declaration and marked 'Found outside the screened "
        "sections' (section_heading in Mentions). regex_ai_statement_source "
        "tells where an article's AI statement came from. In Totals, "
        "ai_statement_present counts only real AI statement sections, and "
        "statement_found_outside_sections counts the moved ones.",
        "",
        "USAGE CATEGORIES",
        "1 Language editing and refinement - grammar, spelling, "
        "proofreading, clarity, readability, translation and language "
        "polishing.",
        "2 Manuscript drafting and content development - writing or "
        "rewriting manuscript sections, developing manuscript outlines, "
        "summarising text for manuscript preparation.",
        "3 Literature searching and reference management - finding "
        "scientific publications, literature screening, evidence "
        "extraction, summarising published studies, managing references.",
        "4 Research planning, data analysis and interpretation - "
        "brainstorming research hypotheses, experimental design, planning "
        "analyses, statistical analysis, coding, programming, data "
        "processing and interpreting results.",
        "5 Visual content generation - creating or editing images, "
        "figures, illustrations, diagrams and graphical abstracts.",
        "6 Other - uses that do not fit the categories above.",
        "use_purpose_not_stated (Totals) - articles with use that do not "
        "say what AI was used for; this is a count, not a category.",
        "",
        "SCOPE OF USE (regex_use_scope)",
        "Writing only = categories 1 and/or 2. Research process only = "
        "categories 3, 4 and/or 5. Writing and research process = at "
        "least one of each. Other or not stated = only category 6, or no "
        "purpose given (left out of the scope percentages).",
        "",
        "REPORTING COMPLETENESS (articles with use)",
        "Score 0-4 (regex_report_completeness_score) = number of these "
        "items reported: tool identified (a named product, not only "
        "'AI'), model/version identified, purpose described, human "
        "verification described. Prompts provided is reported separately "
        "and is not part of the score. 'Human verification described' "
        "needs a review, edit, verification, independent check or "
        "human final decision (H1, H3, H4, H5); 'the authors take full "
        "responsibility' (H2) alone does not count, but it is still shown "
        "in regex_human_oversight.",
        "Prompts provided = the paper says the prompts are given (in the "
        "text, a table or the supplement). 'Not provided', 'available on "
        "request' or 'will be shared' does not count.",
        "",
        "HUMAN CHECK",
        "regex_human_oversight = any human-check statement (H1-H5), "
        "including 'the authors take full responsibility'. "
        "regex_human_verification = an actual check of the AI's work "
        "(H1, H3, H4, H5). What the AI itself did ('ChatGPT was used to "
        "verify the references') is never a human check.",
        "",
        "TOOL FAMILIES",
        "ChatGPT / OpenAI = ChatGPT and the GPT and o-series models. "
        "Gemini / Google = Gemini, Bard, PaLM and LaMDA. Claude "
        "(Anthropic) = all Claude models. Llama (Meta) = all Llama "
        "models. AI, tool not named = general terms such as 'generative "
        "AI'. Other tools keep their own name, including other products "
        "of the same company (Whisper, OpenAI images and video, Google "
        "images and video). Company-level counts: Tool_vendors_by_year.",
        "",
        "DEFINITIONS",
        "Author use = role R1 (authors used it) and tense E1 (done) or E5 "
        "(exception to a 'not used' statement).",
        "Usage category = decided from cue words around the tool in its "
        "sentence (categories.py).",
        "Human check = the paper says people reviewed, edited, verified or "
        "took responsibility for the AI's work (codes H1-H5).",
        "Disclosure sections = AI declaration, Acknowledgements, Competing "
        "interests, Author contributions, Funding and Data availability.",
        "Percentages in Totals are of research articles with full text; "
        "human check, version, prompts, usage categories, scope and "
        "completeness are of articles with author use.",
        "All summary tables (Totals, strata, tools, families, vendors, "
        "categories, human check) count research articles with full text "
        "only (in_main_analysis = Yes). The Mentions sheet lists all "
        "article types.",
        f"Sampling: {sample}.",
        "",
        "IMPORTANT",
        "Automatic first-pass analysis. Check the evidence sentences "
        "before the final classification.",
    ]
    return pd.DataFrame({READ_ME_HEADER: lines})


def write_analysis(articles, mentions, journals, totals,
                   change_log=None, *, output_path=None,
                   extra_sheets=None, extra_readme=None) -> None:
    totals_groups = group_lookup(TOTALS_GROUPS)
    mention_groups = group_lookup(MENTION_GROUPS)
    guide = column_guide([
        ("Totals", totals, totals_groups),
        ("Articles", articles, article_group),
        ("Mentions", mentions, mention_groups),
    ])
    target = ANALYSIS_FILE if output_path is None else output_path
    instructions = read_me()
    if extra_readme:
        instructions = pd.concat([instructions, pd.DataFrame(
            {READ_ME_HEADER: extra_readme})], ignore_index=True)
    with pd.ExcelWriter(target, engine="openpyxl") as writer:
        write_sheet(writer, "Read_me", instructions, tab_color="000000")
        flow = flow_table(articles, journals)
        flow_sheet = write_sheet(writer, "Flow_by_year", flow,
                                 group_lookup(FLOW_GROUPS),
                                 freeze_column="D", percent_format=True,
                                 tab_color="375623")
        colour_flow_sheet(flow_sheet, flow, header_row=2)
        write_sheet(writer, "Totals", totals, totals_groups,
                    freeze_column="C", percent_format=True,
                    tab_color="375623")
        write_sheet(writer, "Articles", articles, article_group,
                    freeze_column="D")
        sheet = write_sheet(writer, "Mentions", mentions, mention_groups,
                            freeze_column="E", tab_color="7030A0")
        colour_sections(sheet, mentions, header_row=2)
        if change_log is not None:
            write_sheet(writer, "Reclassification_log", change_log,
                        tab_color="C00000")
        write_sheet(writer, "Strata_by_year", strata_by_year(articles),
                    percent_format=True, tab_color="1F4E78")
        write_sheet(writer, "Use_scope_by_year", use_scope_by_year(articles),
                    percent_format=True, tab_color="1F4E78")
        write_sheet(writer, "Categories_by_stratum",
                    categories_by_stratum(articles), percent_format=True,
                    tab_color="1F4E78")
        write_sheet(writer, "Completeness_by_year",
                    completeness_by_year(articles), percent_format=True,
                    tab_color="1F4E78")
        write_sheet(writer, "Tools_by_year",
                    articles_per_value(mentions, "tool_name"),
                    tab_color="806000")
        write_sheet(writer, "Tool_families_by_year",
                    articles_per_value(mentions, "tool_family"),
                    tab_color="806000")
        if "vendor" in mentions:
            vendors = mentions.assign(
                vendor=mentions["vendor"].astype(str).str.strip()
                .replace("", NOT_NAMED_VENDOR)
            )
            write_sheet(writer, "Tool_vendors_by_year",
                        articles_per_value(vendors, "vendor"),
                        tab_color="806000")
        write_sheet(writer, "Categories_by_year",
                    articles_per_value(mentions, "usage_categories"),
                    tab_color="833C0B")
        write_sheet(writer, "Tool_x_category", tool_by_category(mentions),
                    tab_color="833C0B")
        write_sheet(writer, "Tool_family_x_category",
                    tool_by_category(mentions, "tool_family"),
                    tab_color="833C0B")
        write_sheet(writer, "Tool_human_check", tool_human_check(mentions),
                    percent_format=True, tab_color="C55A11")
        write_sheet(writer, "Summary_by_year", yearly_summary(articles),
                    tab_color="595959")
        write_sheet(writer, "Journals", journals, tab_color="595959")
        write_sheet(writer, "Column_guide", guide, tab_color="000000")
        for name, frame in (extra_sheets or {}).items():
            write_sheet(writer, name, frame, tab_color="595959")
    print(f"\nExcel saved to: {target.resolve()}")


def main() -> None:
    if not OUTPUT_FILE.exists():
        raise SystemExit(f"{OUTPUT_FILE} not found. Run scraper.py first.")
    print(f"Reading {OUTPUT_FILE.name} ...")
    articles = read_sheet("Articles", skip_text=True)
    mentions = read_sheet("Mentions")
    journals = read_sheet("Journals", banner=False)

    # Reclassify saved evidence offline without modifying the raw workbook.
    print(f"Re-classifying {len(mentions):,} saved mentions with the "
          "current rules (offline) ...")
    mentions, articles, change_log = reclassify_workbook(articles, mentions)
    print(f"   {len(change_log):,} mention change(s); see the "
          "Reclassification_log sheet")

    print(f"Coding {len(mentions):,} mentions ...")
    mentions, coded = code_mentions(mentions)
    mentions = mentions[[c for c in MENTION_ORDER if c in mentions]]
    articles = add_article_analysis(articles, coded)
    totals = totals_table(articles, journals)

    overview = totals[totals["journal"] == "All journals"]
    print(overview[[
        "year", "research_articles_with_full_text", "author_use",
        "human_oversight_reported",
    ]].to_string(index=False))
    print("\nUsage categories (articles with use):")
    print(overview[[
        "year", *CATEGORY_COLUMNS, "use_purpose_not_stated",
    ]].to_string(index=False))
    strata = strata_by_year(articles)
    print("\nPositive AI-use disclosures per journal group:")
    print(strata[["stratum", "year", "eligible_articles",
                  "positive_disclosure", "negative_declaration_only"]]
          .to_string(index=False))
    write_analysis(articles, mentions, journals, totals, change_log)


if __name__ == "__main__":
    # Import by module name for multiprocessing spawn compatibility.
    from expanded_screening import integrated_main
    integrated_main()