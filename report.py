"""Raw screening tables, Excel report generation and shared workbook formatting
for analysis.py.
"""

from __future__ import annotations

import platform
import re
from datetime import date

import openpyxl
import pandas as pd
import requests
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from config import (
    EXCEL_CELL_LIMIT,
    JOURNALS,
    MAX_ARTICLES_PER_YEAR,
    OA_FILTER,
    OUTPUT_FILE,
    OVERSIGHT_WINDOW_SENTENCES,
    PUBMED_ENTRY_DATE_CUTOFF,
    RANDOM_SEED,
    SECTIONS_TO_SCREEN,
    YEARS,
)
from helpers import ACTIVE_TOOLS, code_signature, yes_no
from screening import MENTION_COLUMNS, article_columns
from table import (
    ARTICLE_TYPES,
    DECLARATION_STATUS,
    OVERSIGHT,
    PURPOSES,
    ROLES,
    SECTION_KEYS,
    SECTIONS,
    TENSES,
    TOOLS,
)


# =============================================================================
# ARTICLE TYPE
# =============================================================================
CORRECTION_PMC_TYPES = {
    "correction", "retraction", "expression-of-concern", "addendum",
}
CORRECTION_PUBMED_TYPES = {
    "Published Erratum", "Retraction of Publication",
    "Expression of Concern",
}
OPINION_PMC_TYPES = {
    "editorial", "letter", "reply", "news", "book-review", "obituary",
    "announcement", "commentary", "article-commentary", "discussion",
}
OPINION_PUBMED_TYPES = {
    "Editorial", "Comment", "Letter", "News", "Newspaper Article",
    "Biography", "Interview", "Congress", "Personal Narrative", "Lecture",
    "Introductory Journal Article", "Portrait",
}
OTHER_PUBMED_TYPES = {
    "Case Reports", "Practice Guideline", "Guideline",
    "Consensus Development Conference",
}
PROTOCOL_TITLE_RE = re.compile(
    r"\bprotocol\s+for\s+an?\b|\b(?:study|trial|review|research)\s+"
    r"protocol\b|:\s*(?:a\s+)?protocol\b",
    re.IGNORECASE,
)


def article_type(row) -> str:
    """Article type code (A1-A8) from PubMed and PMC article types."""
    pubmed = set(str(row["publication_types"]).split("; "))
    pmc = str(row["pmc_article_type"])
    research = pmc == "research-article"

    if pmc in CORRECTION_PMC_TYPES or pubmed & CORRECTION_PUBMED_TYPES:
        return "A7"
    if pmc in OPINION_PMC_TYPES or (not research
                                    and pubmed & OPINION_PUBMED_TYPES):
        return "A6"
    if (PROTOCOL_TITLE_RE.search(str(row["title"]))
            or "Clinical Trial Protocol" in pubmed):
        return "A4"
    if pmc == "systematic-review" or pubmed & {"Systematic Review",
                                               "Meta-Analysis"}:
        return "A2"
    if pmc in {"brief-report", "rapid-communication", "research-letter"}:
        return "A3"
    if pmc == "review-article" or "Review" in pubmed:
        return "A5"
    if pmc in {"case-report", "guideline", "practice-guideline"} or (
        pubmed & OTHER_PUBMED_TYPES
    ):
        return "A8"
    return "A1" if pmc in ("research-article", "") else "A8"


# =============================================================================
# FINAL ARTICLE AND MENTION TABLES
# =============================================================================
def finish_article_table(results: pd.DataFrame) -> pd.DataFrame:
    results = results.copy()
    for column in article_columns():
        if column not in results:
            results[column] = ""
    for column in results.columns:
        if results[column].dtype == object:
            results[column] = results[column].fillna("")
    results["pmc_full_text"] = results["pmc_full_text"].replace("", "No")

    codes = results.apply(article_type, axis=1)
    results["article_type"] = codes.map(
        lambda code: f"{code} {ARTICLE_TYPES[code][0]}"
    )
    results["in_main_analysis"] = codes.map(
        lambda code: yes_no(ARTICLE_TYPES[code][1])
    )
    results["is_retracted"] = results["publication_types"].map(
        lambda value: yes_no("Retracted Publication" in value)
    )
    results["journal_match_ok"] = (
        results["nlm_journal_ta"].str.lower()
        == results["journal_abbr_query"].str.lower()
    ).map(yes_no)
    results["pubmed_url"] = (
        "https://pubmed.ncbi.nlm.nih.gov/" + results["pmid"] + "/"
    )
    results["pmc_url"] = results["pmcid"].map(
        lambda x: f"https://pmc.ncbi.nlm.nih.gov/articles/{x}/" if x else ""
    )
    results["doi_url"] = results["doi"].map(
        lambda x: f"https://doi.org/{x}" if x else ""
    )
    return results.sort_values(
        ["query_year", "journal_label", "pmid"]
    ).reset_index(drop=True)


def finish_mention_table(mentions, results) -> pd.DataFrame:
    article_info = [
        "pmcid", "pmid", "query_year", "journal_label", "title",
        "article_type", "in_main_analysis", "pmc_url",
    ]
    table = mentions.merge(results[article_info], on="pmcid", how="left")
    front = ["query_year", "journal_label", "pmid", "pmcid", "title",
             "article_type", "in_main_analysis"]
    rest = [c for c in MENTION_COLUMNS if c != "pmcid"]
    table = table[front + rest + ["pmc_url"]]
    return table.sort_values(
        ["query_year", "journal_label", "pmid"]
    ).reset_index(drop=True)


def journal_table(journal_counts, results) -> pd.DataFrame:
    screened = results.groupby(["query_year", "journal_label"]).agg(
        articles_screened=("pmid", "nunique"),
        with_full_text=("pmc_full_text", lambda s: int((s == "Yes").sum())),
    ).reset_index()
    table = journal_counts.merge(
        screened, on=["query_year", "journal_label"], how="left"
    )
    table[["articles_screened", "with_full_text"]] = table[
        ["articles_screened", "with_full_text"]
    ].fillna(0).astype(int)
    all_count = table["pubmed_count_all"].where(
        table["pubmed_count_all"] > 0
    )
    table["open_access_percent"] = (
        100 * table["pubmed_count_open_access"] / all_count
    ).round(1)
    return table


def run_info(search_date: date) -> pd.DataFrame:
    switched_off = [t.name for t in TOOLS if t not in ACTIVE_TOOLS]
    rows = [
        ("Run date", date.today().isoformat()),
        ("First PubMed search", search_date.isoformat()),
        ("PubMed entry-date cutoff",
         PUBMED_ENTRY_DATE_CUTOFF or "none (live PubMed)"),
        ("Publication years", ", ".join(map(str, YEARS))),
        ("Journals", "; ".join(JOURNALS)),
        ("Open-access filter", OA_FILTER or "none"),
        ("Articles per year", MAX_ARTICLES_PER_YEAR or "all"),
        ("Random seed", RANDOM_SEED),
        ("Sections screened", ", ".join(SECTIONS_TO_SCREEN)),
        ("Tools searched", f"{len(ACTIVE_TOOLS)} of {len(TOOLS)}"),
        ("Tools switched off", "; ".join(switched_off) or "none"),
        ("Sentences of context saved after each mention",
         OVERSIGHT_WINDOW_SENTENCES),
        ("Code signature", code_signature()),
        ("Python", platform.python_version()),
        ("pandas / requests / openpyxl",
         f"{pd.__version__} / {requests.__version__} / "
         f"{openpyxl.__version__}"),
        ("Counting rule",
         "An article uses a tool when at least one mention has role R1 "
         "(authors used it) and tense E1 (done) or E5 (exception to a "
         "non-use statement)."),
        ("Note",
         "Automatic first-pass screen. Check the evidence and the PMC link "
         "before final classification."),
    ]
    return pd.DataFrame(rows, columns=["Setting", "Value"])


# =============================================================================
# CODEBOOK SHEETS
# =============================================================================
def codebook_tools() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "code": tool.code,
            "name": tool.name,
            "searched_in_this_run": yes_no(tool in ACTIVE_TOOLS),
            "vendor": tool.vendor,
            "category": tool.category,
            "access": tool.access,
            "generative_ai": yes_no(tool.generative),
            "case_sensitive": yes_no(tool.case_sensitive),
            "only_in_sections": ", ".join(tool.sections) or "all",
            "pattern": tool.pattern,
            "relaxed": tool.relaxed,
            "note": tool.note,
        }
        for tool in TOOLS
    ])


def codebook_codes() -> pd.DataFrame:
    rows = []
    for group, codes in (("Role", ROLES), ("Tense", TENSES),
                         ("Purpose", PURPOSES), ("Human check", OVERSIGHT)):
        rows.extend(
            {"group": group, "code": c.code, "name": c.name,
             "definition": c.definition, "cue_pattern": c.cues}
            for c in codes
        )
    rows.extend(
        {"group": "Declaration status", "code": code, "name": name,
         "definition": "", "cue_pattern": ""}
        for code, name in DECLARATION_STATUS.items()
    )
    rows.extend(
        {"group": "Article type", "code": code, "name": name,
         "definition": "In main analysis" if main else "Excluded",
         "cue_pattern": ""}
        for code, (name, main) in ARTICLE_TYPES.items()
    )
    return pd.DataFrame(rows)


def codebook_sections() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "key": section.key,
            "code": section.code,
            "label": section.label,
            "tier": section.tier,
            "screened_in_this_run": yes_no(
                section.key in SECTIONS_TO_SCREEN
            ),
            "heading_pattern": section.heading,
            "jats_type_pattern": section.jats_type,
        }
        for section in SECTIONS
    ])


# =============================================================================
# COLUMN GROUPS AND COLOURS
# =============================================================================
# Match only section text columns, excluding similarly named metadata such as
# pmc_full_text.
TEXT_COLUMN_RE = re.compile(
    r"^(?:" + "|".join(SECTION_KEYS) + r")_text(?:_\d+)?$"
)
ARTICLE_FRONT_COLUMNS = [
    "query_year", "journal_label", "pmid", "pmcid", "title",
    "article_type", "in_main_analysis", "pmc_full_text", "ai_main_topic",
    "ai_in_title",
]
LINK_COLUMNS = ["pubmed_url", "pmc_url", "doi_url"]
SECTION_LABEL = {section.key: section.label for section in SECTIONS}

DEFAULT_COLOR = "1F4E78"
SECTION_COLORS = {
    "methods": "2F5597",
    "declarations": "7030A0",
    "coi": "C55A11",
    "acknowledgements": "00807F",
    "author_contributions": "806000",
    "funding": "843C0C",
    "data_availability": "385723",
    "figure_legends": "7F6000",
    "abstract": "525252",
    "title": "3A3838",
    "other": "595959",
}
# Section-specific background colours for the Mentions sheet.
SECTION_LIGHT = {
    "methods": "DDEBF7",
    "declarations": "E4DFEC",
    "coi": "FCE4D6",
    "acknowledgements": "DDF3F2",
    "author_contributions": "FFF2CC",
    "funding": "F8CBAD",
    "data_availability": "E2EFDA",
    "figure_legends": "FFF2CC",
    "abstract": "EDEDED",
    "title": "EDEDED",
    "other": "F2F2F2",
}
YES_FILL = PatternFill(start_color="C6EFCE", end_color="C6EFCE",
                       fill_type="solid")
YES_FONT = Font(color="006100")

# Column groups shared by the raw and analysis workbooks.
MENTION_GROUPS = [
    ("ARTICLE", "1F4E78",
     ["query_year", "journal_label", "pmid", "pmcid", "title",
      "article_type", "in_main_analysis"]),
    ("WHERE", "595959", ["section"]),
    ("AI TOOL", "375623",
     ["tool_code", "tool_name", "tool_as_written", "model_version",
      "vendor", "category", "access", "generative_ai"]),
    ("WHO USED IT", "7030A0",
     ["role_code", "role", "tense_code", "tense", "counts_as_use"]),
    ("PURPOSE", "2F5597", ["purpose_codes", "purposes"]),
    ("HUMAN CHECK AND DETAILS", "C55A11",
     ["oversight_codes", "human_oversight", "oversight_evidence",
      "access_date", "prompts_reported"]),
    ("EVIDENCE", "404040", ["evidence", "context", "pmc_url"]),
]


def section_of(column: str) -> str | None:
    """Return the section key associated with a column name."""
    for key in sorted(SECTION_KEYS, key=len, reverse=True):
        if column.startswith(f"{key}_"):
            return key
    return None


def article_group(column: str) -> tuple[str, str]:
    """Return the banner label and colour for an Articles column."""
    if column in ARTICLE_FRONT_COLUMNS:
        return "ARTICLE", DEFAULT_COLOR
    if column.startswith("regex_"):
        return "AI USE - ALL SCREENED SECTIONS", "375623"
    key = section_of(column)
    if key in SECTIONS_TO_SCREEN:
        label = SECTION_LABEL[key].upper()
        if TEXT_COLUMN_RE.match(column):
            label = f"{label} - FULL TEXT"
        return label, SECTION_COLORS.get(key, "595959")
    if column in LINK_COLUMNS:
        return "LINKS", "404040"
    return "PUBMED / PMC DETAILS", "7F7F7F"


def group_lookup(spec):
    """Build a column-to-group lookup from the workbook grouping definitions."""
    mapping = {
        column: (label, color)
        for label, color, columns in spec
        for column in columns
    }
    return lambda column: mapping.get(column, ("OTHER", "7F7F7F"))


# =============================================================================
# COLUMN GUIDE AND READ ME
# =============================================================================
COLUMN_HELP = {
    "query_year": "Publication year ([dp]); each article is counted once, "
                  "in its earliest year.",
    "journal_label": "Journal, as named in config.py.",
    "pmid": "PubMed ID.",
    "pmcid": "PubMed Central ID.",
    "title": "Article title.",
    "article_type": "Article type A1-A8 (see Codebook_codes).",
    "in_main_analysis": "Yes for original research, systematic reviews "
                        "and research letters (A1-A3).",
    "pmc_full_text": "Yes when the PMC full text was downloaded.",
    "ai_main_topic": "Yes when AI is named in the title or is studied, "
                     "given to participants or developed (roles R2-R4).",
    "ai_in_title": "Yes when an AI tool or 'artificial intelligence' is "
                   "in the title.",
    "regex_ai_mentioned": "Yes when any AI term was found in the screened "
                          "sections, whatever its role.",
    "regex_declaration_status": "AI statement: DS1 declared use, DS2 "
                                "declared non-use, DS3 empty statement, "
                                "DS4 no statement, DS5 conflict.",
    "regex_author_use": "Yes when the authors used at least one AI tool "
                        "(role R1, tense E1 or E5).",
    "regex_tools_used": "Named AI tools the authors used.",
    "regex_generic_terms_used": "Use described only generically, e.g. "
                                "'generative AI' or 'an LLM'.",
    "regex_purposes": "What the tools were used for (codes W1-O99).",
    "regex_purpose_groups": "Purpose groups: Writing, Literature, Data "
                            "and analysis, Visual, Other.",
    "regex_tool_purposes": "Each tool with its purpose codes, e.g. "
                           "'ChatGPT: W1, W2'.",
    "regex_human_oversight": "Yes when the paper says people checked the "
                             "AI's work; empty when there is no use.",
    "regex_oversight_types": "Kind of human check (H1-H5).",
    "regex_oversight_evidence": "Sentences describing the human check.",
    "regex_version_reported": "Yes when a model version is given.",
    "regex_access_date_reported": "Yes when the date of use is given.",
    "regex_prompts_reported": "Yes when the paper says the prompts are "
                              "provided.",
    "regex_all_tools_any_role": "All AI tools and terms found, including "
                                "non-use, study objects and COI.",
    "pubmed_url": "Link to PubMed.",
    "pmc_url": "Link to the full text in PMC.",
    "doi_url": "Link to the publisher.",
    "section": "Section in which the mention was found.",
    "tool_code": "Tool code from table.py.",
    "tool_name": "Tool name from table.py (a tool family, all versions).",
    "tool_as_written": "Tool name as written in the paper.",
    "model_version": "Model or version, if given.",
    "access_date": "Date of use, if given.",
    "role_code": "R1 authors used it, R2 study object, R3 intervention, "
                 "R4 developed, R5 background, R6 non-use, R7 financial, "
                 "R9 unclear.",
    "tense_code": "E1 done, E2 planned, E3 hypothetical, E4 negated, "
                  "E5 exception, E6 general statement.",
    "purpose_codes": "Purpose codes (only for the authors' own use).",
    "counts_as_use": "Yes when this mention counts as the authors' use.",
    "oversight_codes": "Human-check codes H1-H5.",
    "human_oversight": "Human-check codes with names.",
    "prompts_reported": "Yes when the prompts are said to be provided.",
    "evidence": "Sentence in which the tool was found.",
    "context": "Sentences after the evidence sentence (the whole "
               "statement for AI declarations), used for the human check.",
    "oversight_evidence": "Sentences describing the human check.",
    "year": "Publication year, or 'All years'.",
    "journal": "Journal, or 'All journals'.",
    "pubmed_all_articles": "All articles of the journal(s) in PubMed for "
                           "that year (no open-access filter).",
    "pubmed_open_access": "Articles in the PMC Open Access subset.",
    "screened_articles": "Articles screened (fewer than the open-access "
                         "count when MAX_ARTICLES_PER_YEAR is set).",
    "research_articles_with_full_text": "Base for the AI percentages.",
    "ai_mentioned_any_article_type": "Articles of any type with an AI "
                                     "term in the screened sections.",
    "ai_mentioned": "Research articles with an AI term.",
    "author_use": "Research articles in which the authors used AI.",
    "human_oversight_reported": "Articles with use that report a human "
                                "check.",
    "most_used_tools": "Most used tools, with number of articles.",
}
SECTION_COLUMN_HELP = {
    "ai_found": "Yes when an AI term was found in the {section} section.",
    "author_use": "Yes when the authors' own AI use was found in the "
                  "{section} section.",
    "tools": "AI tools and terms found in the {section} section.",
    "evidence": "Sentences from the {section} section with AI terms.",
}
READ_ME_HEADER = "How to use this workbook"


def describe(column: str) -> str:
    if column in COLUMN_HELP:
        return COLUMN_HELP[column]
    key = section_of(column)
    if key:
        label = SECTION_LABEL[key]
        if TEXT_COLUMN_RE.match(column):
            return (f"Full text of the {label} section; headings start "
                    "with '# '. Long text continues in the next column "
                    "(_2, _3, ...).")
        template = SECTION_COLUMN_HELP.get(column[len(key) + 1:])
        if template:
            return template.format(section=label)
    return ""


def column_guide(sheets) -> pd.DataFrame:
    """Build a data dictionary for the main workbook sheets."""
    rows = []
    for sheet_name, frame, group_of in sheets:
        for column in frame.columns:
            rows.append({
                "sheet": sheet_name,
                "column": column,
                "group": group_of(column)[0] if group_of else "",
                "description": describe(column),
            })
    return pd.DataFrame(rows)


def read_me() -> pd.DataFrame:
    sample = (
        f"at most {MAX_ARTICLES_PER_YEAR} articles per year were screened "
        "(a random sample)" if MAX_ARTICLES_PER_YEAR
        else "all open-access articles were screened"
    )
    lines = [
        "AI-use screen of PubMed Central open-access articles - raw "
        "findings (made by scraper.py)",
        "",
        "This workbook holds what was found: which AI tools, where in the "
        "article, and whether the authors used them. Run analysis.py to "
        "add purposes, human checks and summary tables; it writes a "
        "second workbook (ai_use_analysis_...xlsx).",
        "",
        "SHEETS",
        "Articles - one row per article. Coloured banners group the "
        "columns: green = AI use overall, other colours = one section "
        "each (Methods, AI declaration, ...).",
        "Mentions - one row per AI mention: tool, version, role, tense, "
        "the sentence it was found in and the sentences after it.",
        "Journals - number of articles per journal and year, and the "
        "open-access share.",
        "Column_guide - what every column means.",
        "Run_info, Codebook_tools, Codebook_codes, Codebook_sections - "
        "settings and the full codebook (including which tools were "
        "searched).",
        "",
        "FILTERING",
        "Every sheet has filter buttons in the header row: click one, "
        "untick (Select All) and tick the values you want.",
        "For text columns use Text Filters > Contains, e.g. 'ChatGPT' in "
        "regex_tools_used.",
        "Cells that say Yes are green.",
        "",
        "DEFINITIONS",
        "Author use = at least one mention with role R1 (authors used it) "
        "and tense E1 (done) or E5 (exception to a 'not used' statement).",
        "Research articles = types A1-A3 (original research, systematic "
        "reviews, research letters).",
        f"Sampling: {sample}.",
        "",
        "IMPORTANT",
        "This is an automatic first-pass screen. Check the evidence "
        "sentence and the PMC link before the final classification.",
        "Headings in the section text start with '# '.",
    ]
    return pd.DataFrame({READ_ME_HEADER: lines})


# =============================================================================
# EXCEL WRITING
# =============================================================================
def split_long_text(frame: pd.DataFrame, column: str) -> pd.DataFrame:
    """Split long section text across numbered columns at EXCEL_CELL_LIMIT
    characters to preserve all text within Excel's cell limit.
    """
    values = frame[column].fillna("").astype(str).map(
        lambda value: ILLEGAL_CHARACTERS_RE.sub("", value)
    )
    pieces = values.map(
        lambda value: [value[i:i + EXCEL_CELL_LIMIT]
                       for i in range(0, len(value), EXCEL_CELL_LIMIT)]
    )
    count = max(1, int(pieces.map(len).max())) if len(frame) else 1
    position = frame.columns.get_loc(column)
    frame = frame.drop(columns=column)
    for number in range(count):
        name = column if number == 0 else f"{column}_{number + 1}"
        frame.insert(
            position + number, name,
            pieces.map(lambda p, n=number: p[n] if n < len(p) else ""),
        )
    return frame


def order_article_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Identity first, then results, sections, links, metadata, text."""
    text_columns = [c for c in frame if TEXT_COLUMN_RE.match(c)]
    ordered = [c for c in ARTICLE_FRONT_COLUMNS if c in frame]
    prefixes = ["regex_"] + [f"{key}_" for key in SECTIONS_TO_SCREEN]
    for prefix in prefixes:
        ordered += [
            c for c in frame
            if c.startswith(prefix) and c not in ordered
            and c not in text_columns
        ]
    ordered += [c for c in LINK_COLUMNS if c in frame and c not in ordered]
    ordered += [c for c in frame
                if c not in ordered and c not in text_columns]
    return frame[ordered + text_columns]


def excel_safe(value):
    """Normalise values for safe Excel storage."""
    if not isinstance(value, str):
        return value
    value = ILLEGAL_CHARACTERS_RE.sub("", value)
    if len(value) > EXCEL_CELL_LIMIT:
        value = value[:EXCEL_CELL_LIMIT] + " ... [TRUNCATED]"
    # Prevent article excerpts from being interpreted as formulas.
    return " " + value if value.startswith("=") else value


def prepare_for_excel(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    for column in frame.columns:
        if frame[column].dtype == object:
            frame[column] = frame[column].map(excel_safe)
    return frame


def column_width(name: str) -> int:
    if name == READ_ME_HEADER:
        return 130
    if name == "description":
        return 100
    if TEXT_COLUMN_RE.match(name) or name.endswith(("evidence", "context")):
        return 70
    if name in ("title", "abstract", "pattern", "relaxed", "cue_pattern",
                "most_used_tools"):
        return 60
    if name.endswith(("tool_purposes", "purposes", "definition", "note",
                      "oversight_types", "human_oversight")):
        return 45
    return max(12, min(30, len(name) + 2))


def draw_banner(sheet, columns: list[str], group_of) -> None:
    """Merge and colour the first-row banner for each column group."""
    start = 1
    for index in range(2, len(columns) + 2):
        previous = group_of(columns[start - 1])
        current = group_of(columns[index - 1]) if index <= len(
            columns) else None
        if current == previous:
            continue
        cell = sheet.cell(1, start, previous[0])
        cell.fill = PatternFill("solid", fgColor=previous[1])
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        if index - 1 > start:
            sheet.merge_cells(start_row=1, start_column=start,
                              end_row=1, end_column=index - 1)
        start = index


def colour_sections(sheet, frame: pd.DataFrame, header_row: int) -> None:
    """Apply section-specific colours to the Mentions sheet."""
    if "section" not in frame.columns or frame.empty:
        return
    letter = get_column_letter(list(frame.columns).index("section") + 1)
    cells = f"{letter}{header_row + 1}:{letter}{header_row + len(frame)}"
    for key, color in SECTION_LIGHT.items():
        fill = PatternFill(start_color=color, end_color=color,
                           fill_type="solid")
        sheet.conditional_formatting.add(
            cells, CellIsRule(operator="equal", formula=[f'"{key}"'],
                              fill=fill)
        )


def write_sheet(writer, name, frame, group_of=None, freeze_column="A",
                percent_format=False, tab_color=DEFAULT_COLOR):
    """Write one sheet with coloured headers, filters and frozen panes."""
    frame = prepare_for_excel(frame)
    header_row = 2 if group_of else 1
    frame.to_excel(writer, sheet_name=name, index=False,
                   startrow=header_row - 1)
    sheet = writer.book[name]
    columns = [str(column) for column in frame.columns]

    for index, column in enumerate(columns, 1):
        color = group_of(column)[1] if group_of else DEFAULT_COLOR
        cell = sheet.cell(header_row, index)
        cell.fill = PatternFill("solid", fgColor=color)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.column_dimensions[get_column_letter(index)].width = (
            column_width(column)
        )
    sheet.row_dimensions[header_row].height = 32
    if group_of and columns:
        draw_banner(sheet, columns, group_of)
    sheet.freeze_panes = f"{freeze_column}{header_row + 1}"
    sheet.sheet_properties.tabColor = tab_color

    if not columns or frame.empty:
        return sheet
    last_column = get_column_letter(len(columns))
    last_row = header_row + len(frame)
    sheet.auto_filter.ref = f"A{header_row}:{last_column}{last_row}"
    sheet.conditional_formatting.add(
        f"A{header_row + 1}:{last_column}{last_row}",
        CellIsRule(operator="equal", formula=['"Yes"'], fill=YES_FILL,
                   font=YES_FONT),
    )
    if percent_format:
        for index, column in enumerate(columns, 1):
            if column.endswith("_percent"):
                for row in range(header_row + 1, last_row + 1):
                    sheet.cell(row, index).number_format = "0.0%"
    return sheet


def write_excel(results, mentions, journal_counts, search_date) -> None:
    """Write the raw-findings workbook of scraper.py."""
    articles = results.copy()
    for key in SECTIONS_TO_SCREEN:
        if f"{key}_text" in articles:
            articles = split_long_text(articles, f"{key}_text")
    articles = order_article_columns(articles)
    mention_groups = group_lookup(MENTION_GROUPS)
    guide = column_guide([
        ("Articles", articles, article_group),
        ("Mentions", mentions, mention_groups),
    ])

    with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
        write_sheet(writer, "Read_me", read_me(), tab_color="000000")
        write_sheet(writer, "Articles", articles, article_group,
                    freeze_column="D")
        sheet = write_sheet(writer, "Mentions", mentions, mention_groups,
                            freeze_column="E", tab_color="7030A0")
        colour_sections(sheet, mentions, header_row=2)
        write_sheet(writer, "Journals",
                    journal_table(journal_counts, results),
                    tab_color="595959")
        write_sheet(writer, "Column_guide", guide, tab_color="000000")
        write_sheet(writer, "Run_info", run_info(search_date),
                    tab_color="7F7F7F")
        write_sheet(writer, "Codebook_tools", codebook_tools(),
                    tab_color="7F7F7F")
        write_sheet(writer, "Codebook_codes", codebook_codes(),
                    tab_color="7F7F7F")
        write_sheet(writer, "Codebook_sections", codebook_sections(),
                    tab_color="7F7F7F")
    print(f"\nExcel saved to: {OUTPUT_FILE.resolve()}")