"""Reclassify saved AI mentions using the current screening rules.

Re-screen stored evidence, apply article-level study-tool demotion and rebuild
classification-dependent article fields. Return a change log comparing the
original and revised classifications.

The procedure reads the raw workbook without downloading articles or modifying
the input file.
"""

from __future__ import annotations

import re
from collections import defaultdict

import pandas as pd

from config import OUTPUT_FILE
from helpers import yes_no
from screening import (
    AI_REFERENCE_RE,
    MENTION_COLUMNS,
    TOOL_BY_CODE,
    counts_as_use,
    demote_study_tools,
    mention_row,
    screen_sentence,
    section_summary,
    title_tools,
    use_summary,
)

# Claude Code defaults to T72 (coding agents), with Anthropic as its vendor.
# True maps it to T05 (Claude).
CLAUDE_CODE_AS_CLAUDE = False
CLAUDE_CODE_RE = re.compile(r"\bclaude\s+code\b", re.IGNORECASE)

# Resolve the vendor for individual products grouped under T72.
PRODUCT_VENDORS = {
    "T72": [
        (re.compile(r"\bclaude\s+code\b", re.IGNORECASE), "Anthropic"),
        (re.compile(r"\bcodex\b", re.IGNORECASE), "OpenAI"),
        (re.compile(r"\bgemini\s+cli\b", re.IGNORECASE), "Google"),
        (re.compile(r"\bdevin\b|\bswe-1", re.IGNORECASE), "Cognition"),
    ],
}

STATEMENT_TEXT_RE = re.compile(r"^declarations_text(?:_(\d+))?$")
MISSING_STATEMENT = "(AI statement text not saved in the raw workbook)"
TEXT_BASED_STATUS = ("DS3", "DS4")
STUDY_ROLES = ("R2", "R3", "R4")

LOG_COLUMNS = [
    "pmcid", "query_year", "journal_label", "section", "section_heading",
    "evidence", "tool_as_written", "old_tool", "new_tool", "old_role",
    "new_role", "old_tense", "new_tense", "old_author_use",
    "new_author_use", "reason",
]


def _text(value) -> str:
    """Convert a value to text, treating None and NaN as empty."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value)


def _vendor(mention: dict) -> str:
    tool = TOOL_BY_CODE[mention["tool_code"]]
    for pattern, vendor in PRODUCT_VENDORS.get(tool.code, []):
        if pattern.search(str(mention.get("tool_raw", ""))):
            return vendor
    return tool.vendor


def _uses_implied_tool(rows) -> bool:
    """Identify saved references to an unnamed tool in an AI declaration."""
    return any(
        _text(row.get("tool_code")) == "T93"
        and AI_REFERENCE_RE.fullmatch(
            _text(row.get("tool_as_written")).strip())
        for row in rows
    )


def rescreen_sentence(evidence: str, section: str, rows) -> list[dict]:
    """Reclassify one stored evidence sentence using the current rules."""
    found = screen_sentence(evidence, section)
    if not found and section == "declarations" and _uses_implied_tool(rows):
        found = screen_sentence(evidence, section, implied=True)
    if CLAUDE_CODE_AS_CLAUDE:
        for mention in found:
            if (mention["tool_code"] == "T72"
                    and CLAUDE_CODE_RE.search(mention["tool_raw"])):
                mention["tool_code"] = "T05"
    return found


# =============================================================================
# CHANGE LOG
# =============================================================================
def _pair(rows, found):
    """Pair previous and revised mentions, prioritising matching tool codes."""
    new = list(found)
    pairs, unmatched = [], []
    for row in rows:
        code = _text(row.get("tool_code"))
        index = next((i for i, m in enumerate(new)
                      if m["tool_code"] == code), None)
        if index is None:
            unmatched.append(row)
        else:
            pairs.append((row, new.pop(index)))
    while unmatched and new:          # Pair remaining tool substitutions.
        pairs.append((unmatched.pop(0), new.pop(0)))
    pairs += [(row, None) for row in unmatched]
    pairs += [(None, mention) for mention in new]
    return pairs


def _reason(old, new) -> str:
    if old is None:
        return "new: tool found in the saved sentence by the current rules"
    if new is None:
        return ("dropped: not found by the current rules (ignored name, "
                "look-alike, institution, grant or initials)")
    changes = []
    old_code = _text(old.get("tool_code"))
    if old_code != new["tool_code"]:
        changes.append(f"tool {old_code} -> {new['tool_code']}")
    old_role = _text(old.get("role_code"))
    if old_role != new["role"]:
        changes.append(f"role {old_role} -> {new['role']}")
    old_tense = _text(old.get("tense_code"))
    if old_tense != new["tense"]:
        changes.append(f"tense {old_tense} -> {new['tense']}")
    old_use = _text(old.get("counts_as_use")) == "Yes"
    if old_use != counts_as_use(new):
        changes.append(f"author use {yes_no(old_use)} -> "
                       f"{yes_no(counts_as_use(new))}")
    return "; ".join(changes)


def _log_row(key, template, old, new, reason) -> dict:
    pmcid, section, heading, evidence = key
    return {
        "pmcid": pmcid,
        "query_year": template.get("query_year", ""),
        "journal_label": template.get("journal_label", ""),
        "section": section,
        "section_heading": heading,
        "evidence": evidence,
        "tool_as_written": (new["tool_raw"] if new
                            else _text(old.get("tool_as_written"))),
        "old_tool": _text(old.get("tool_name")) if old else "",
        "new_tool": TOOL_BY_CODE[new["tool_code"]].name if new else "",
        "old_role": _text(old.get("role_code")) if old else "",
        "new_role": new["role"] if new else "",
        "old_tense": _text(old.get("tense_code")) if old else "",
        "new_tense": new["tense"] if new else "",
        "old_author_use": _text(old.get("counts_as_use")) if old else "",
        "new_author_use": yes_no(counts_as_use(new)) if new else "",
        "reason": reason,
    }


# =============================================================================
# MENTIONS
# =============================================================================
def reclassify_mentions(mentions: pd.DataFrame, titles=None):
    """Re-screen distinct evidence sentences within each article and section.

    Return the revised Mentions frame, internal mentions grouped by PMCID, and
    the classification change log.
    """
    titles = titles or {}
    columns = list(mentions.columns) + [
        c for c in MENTION_COLUMNS if c not in mentions.columns
    ]
    groups: dict[tuple, list[dict]] = {}
    for row in mentions.to_dict("records"):
        key = (_text(row.get("pmcid")), _text(row.get("section")),
               _text(row.get("section_heading")), _text(row.get("evidence")))
        groups.setdefault(key, []).append(row)

    by_article = defaultdict(list)
    for key, rows in groups.items():
        pmcid, section, heading, evidence = key
        found = rescreen_sentence(evidence, section, rows) if evidence else []
        context = _text(rows[0].get("context"))
        for mention in found:
            mention["section_heading"] = heading
            mention["context"] = context
        by_article[pmcid].append((key, rows, found))

    new_rows, log_rows, internal = [], [], {}
    for pmcid, items in by_article.items():
        article_mentions = [m for _, _, found in items for m in found]
        demote_study_tools(
            article_mentions,
            title_tools({"title": [titles.get(pmcid, "")]}),
        )
        internal[pmcid] = article_mentions
        for key, rows, found in items:
            template = {k: v for k, v in rows[0].items()
                        if k not in MENTION_COLUMNS}
            for mention in found:
                row = {**template, **mention_row(mention, pmcid)}
                row["vendor"] = _vendor(mention)
                new_rows.append(row)
            for old, new in _pair(rows, found):
                reason = _reason(old, new)
                if reason:
                    log_rows.append(_log_row(key, template, old, new,
                                             reason))

    return (pd.DataFrame(new_rows, columns=columns), internal,
            pd.DataFrame(log_rows, columns=LOG_COLUMNS))


# =============================================================================
# ARTICLES
# =============================================================================
def read_statement_text(path=OUTPUT_FILE) -> dict[str, list[str]]:
    """Read saved AI declaration text by PMCID."""
    try:
        frame = pd.read_excel(
            path, sheet_name="Articles", header=1, dtype=str,
            usecols=lambda c: (str(c) == "pmcid"
                               or bool(STATEMENT_TEXT_RE.match(str(c)))),
        )
    except (FileNotFoundError, ValueError):
        return {}
    parts = sorted(
        (c for c in frame.columns if STATEMENT_TEXT_RE.match(str(c))),
        key=lambda c: int(STATEMENT_TEXT_RE.match(str(c)).group(1) or 1),
    )
    statements = {}
    for row in frame.to_dict("records"):
        text = "".join(_text(row.get(c)) for c in parts)
        if text.strip():
            statements[_text(row.get("pmcid"))] = [
                block for block in text.split("\n\n") if block.strip()
            ]
    return statements


def _statement_sections(row, blocks):
    """Return the section text and whether the declaration text is available."""
    if blocks:
        return {"declarations": blocks}, True
    if _text(row.get("declarations_present")) == "Yes":
        return {"declarations": [MISSING_STATEMENT]}, False
    return {}, True


def _keep_text_based(values: dict, row) -> None:
    """Preserve text-dependent classifications when declaration text is unavailable."""
    old_status = _text(row.get("regex_declaration_status"))
    new_status = values.get("regex_declaration_status", "")
    if (new_status[:3] in TEXT_BASED_STATUS
            and old_status[:3] in TEXT_BASED_STATUS):
        values["regex_declaration_status"] = old_status
    old_statement = _text(row.get("regex_ai_statement"))
    if (values.get("regex_ai_statement") == "Present, no AI term found"
            and old_statement == "Empty (None / Not applicable)"):
        values["regex_ai_statement"] = old_statement


def rebuild_articles(articles: pd.DataFrame, internal: dict,
                     statements=None) -> pd.DataFrame:
    """Rebuild classification-dependent fields for articles with mentions."""
    statements = statements or {}
    articles = articles.copy()
    updates = {}
    for index, pmcid in articles["pmcid"].astype(str).items():
        if pmcid not in internal:
            continue
        row = articles.loc[index]
        mentions = internal[pmcid]
        sections, have_text = _statement_sections(row,
                                                  statements.get(pmcid))
        values = use_summary(mentions, sections)
        values.update({
            key: value
            for key, value in section_summary(mentions, {}).items()
            if not key.endswith("_present")      # Preserve the original presence flag.
        })
        if not have_text:
            _keep_text_based(values, row)
        values["ai_main_topic"] = yes_no(
            _text(row.get("ai_in_title")) == "Yes"
            or any(m["role"] in STUDY_ROLES for m in mentions)
        )
        updates[index] = values
    if not updates:
        return articles
    frame = pd.DataFrame.from_dict(updates, orient="index")
    for column in frame.columns:
        if column in articles.columns:
            articles[column] = articles[column].astype(object)
            articles.loc[frame.index, column] = frame[column]
    return articles


def check_consistency(articles: pd.DataFrame,
                      mentions: pd.DataFrame) -> list[str]:
    """Return PMCIDs with inconsistent article and mention author-use flags."""
    used = set(mentions.loc[mentions["counts_as_use"] == "Yes", "pmcid"]
               .astype(str))
    flagged = set(articles.loc[articles["regex_author_use"] == "Yes",
                               "pmcid"].astype(str))
    return sorted(used ^ flagged)


def reclassify_workbook(articles: pd.DataFrame, mentions: pd.DataFrame,
                        statements=None):
    """Return revised mentions, articles and the classification change log."""
    titles = {}
    if "title" in articles:
        titles = dict(zip(articles["pmcid"].astype(str),
                          articles["title"].map(_text)))
    new_mentions, internal, log = reclassify_mentions(mentions, titles)
    if statements is None:
        statements = read_statement_text()
    new_articles = rebuild_articles(articles, internal, statements)
    mismatches = check_consistency(new_articles, new_mentions)
    if mismatches:
        print(f"   WARNING: Articles and Mentions disagree for "
              f"{len(mismatches)} article(s), e.g. {mismatches[:5]}")
    return new_mentions, new_articles, log