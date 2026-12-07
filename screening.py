"""Rule-based detection of AI disclosures in extracted article sections.

Identify tool mentions and classify their role, tense and negation at clause
level. Retain evidence sentences and context for subsequent usage-category and
human-oversight coding. Ambiguous product names require explicit usage or
contextual evidence under the named-use rules in table.py.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import pandas as pd

from config import (
    OVERSIGHT_WINDOW_SENTENCES,
    SAVE_SECTION_TEXT,
    SECTIONS_TO_SCREEN,
)
from helpers import (
    ACTIVE_TOOLS,
    combined_pattern,
    compile_pattern,
    flagged,
    shorten,
    split_sentences,
    text,
    unique,
    yes_no,
)
from pubmed import pmc_ids
from sections import (
    HEADING_PREFIX,
    STATEMENT_TOOL_RE,
    block_headings,
    classify_section,
    collect_sections,
    content_lines,
)
from table import (
    AI_CONTEXT,
    AI_REFERENCE,
    API_CREDITS,
    BARE_AI_SECTIONS,
    COMPANY,
    COMPLETED_USE,
    DECLARATION_STATUS,
    DISCLOSURE_SECTIONS,
    EMPTY_STATEMENT,
    EXCEPTION_LINK,
    EXCEPTION_WORDS,
    FINANCIAL_SECTIONS,
    GENERIC,
    IGNORE_PATTERNS,
    LIMITED_DENIAL,
    MERGE_DISTANCE,
    MERGE_INTO,
    MERGE_ONLY_IF,
    NAMED_SECTIONS,
    NEGATION_AFTER,
    NEGATION_BEFORE,
    NEGATION_CONTEXT,
    NEGATION_WORDS,
    PARTIAL_DENIAL,
    PURPOSE_HINT,
    PURPOSES,
    RELAXED_SECTIONS,
    RESCUE_STATEMENT,
    ROLES,
    SECTIONS,
    STATEMENT_SECTIONS,
    STRONG_USE_CONSTRUCT,
    TENSES,
    TOOLS,
    UNSPECIFIED_PURPOSES,
    USE_CONSTRUCT,
    USE_TENSES,
    USE_NOUN,
    USE_VERBS,
    VERSION_BEFORE,
    VERSION_NEAR,
    WEAK_EXCEPTION_WORDS,
    AFFIRMED_USE,
        ACCESS_ONLY,
    AI_ORGANISATION,
    ORG_SUPPORT,
    FUNDING_CONTEXT,
    Tool,
)


# =============================================================================
# COMPILED PATTERNS
# =============================================================================
# Include all codebook tools for lookup of stored mentions.
TOOL_BY_CODE = {tool.code: tool for tool in TOOLS}
# Compile patterns for enabled tools only.
TOOL_REGEX = {
    tool.code: compile_pattern(tool.pattern, tool.case_sensitive)
    for tool in ACTIVE_TOOLS
}
RELAXED_REGEX = {
    tool.code: compile_pattern(tool.relaxed, tool.case_sensitive)
    for tool in ACTIVE_TOOLS if tool.relaxed
}
# Apply sentence-level exclusion patterns and required context patterns.
EXCLUDE_REGEX = {
    tool.code: compile_pattern(tool.exclude, tool.case_sensitive)
    for tool in ACTIVE_TOOLS if tool.exclude
}
CONTEXT_REGEX = {
    tool.code: compile_pattern(tool.context, tool.case_sensitive)
    for tool in ACTIVE_TOOLS if tool.context
}
# Bare product names (named-use rules) and their look-alikes.
NAMED_REGEX = {
    tool.code: compile_pattern(tool.named, tool.case_sensitive)
    for tool in ACTIVE_TOOLS if tool.named
}
NAME_EXCLUDE_REGEX = {
    tool.code: compile_pattern(tool.name_exclude, tool.case_sensitive)
    for tool in ACTIVE_TOOLS if tool.name_exclude
}
NAMED_CONTEXT_REGEX = {
    tool.code: compile_pattern(tool.named_context, tool.case_sensitive)
    for tool in ACTIVE_TOOLS if tool.named_context
}
# Preliminary match across strict and relaxed tool patterns.
ANY_TOOL_RE = combined_pattern(ACTIVE_TOOLS, include_relaxed=True)
# Separate prefilter for bare product names.
NAMED_ANY_RE = re.compile(
    "|".join(flagged(tool.named, tool.case_sensitive)
             for tool in ACTIVE_TOOLS if tool.named) or r"(?!)"
)
# Strict tool patterns for identifying AI-related sentences.
STRICT_TOOL_RE = combined_pattern(ACTIVE_TOOLS)
# Exclude ambiguous bare AI terms, company references and context-dependent
# tools from title matching.
TITLE_TOOL_RE = combined_pattern([
    tool for tool in ACTIVE_TOOLS
    if tool.sections != BARE_AI_SECTIONS and tool.category != COMPANY
    and not tool.context
])
ARTIFICIAL_INTELLIGENCE_RE = re.compile(
    r"\bartificial\s+intelligence\b", re.IGNORECASE
)
# Map unnamed references in AI declarations (e.g. "this tool") to T93.
IMPLIED_TOOL = next(
    (tool for tool in ACTIVE_TOOLS if tool.code == "T93"), None
)
AI_REFERENCE_RE = compile_pattern(AI_REFERENCE)

ROLE_BY_CODE = {code.code: code for code in ROLES}
TENSE_BY_CODE = {code.code: code for code in TENSES}
ROLE_CUES = {c.code: compile_pattern(c.cues) for c in ROLES if c.cues}
TENSE_CUES = {c.code: compile_pattern(c.cues) for c in TENSES if c.cues}
# Use purpose cues to distinguish author use from study objects; analysis.py
# assigns the reported categories.
PURPOSE_CUES = {c.code: compile_pattern(c.cues) for c in PURPOSES if c.cues}

IGNORE_RE = compile_pattern("|".join(IGNORE_PATTERNS))
NEGATION_BEFORE_RE = compile_pattern(NEGATION_BEFORE)
NEGATION_AFTER_RE = compile_pattern(NEGATION_AFTER)
NEGATION_CONTEXT_RE = compile_pattern(NEGATION_CONTEXT)
NEGATION_WORD_RE = compile_pattern(NEGATION_WORDS)
USE_VERB_RE = compile_pattern(USE_VERBS)
STRONG_EXCEPTION_RE = compile_pattern(EXCEPTION_WORDS)
WEAK_EXCEPTION_RE = compile_pattern(WEAK_EXCEPTION_WORDS)
EXCEPTION_LINK_RE = compile_pattern(EXCEPTION_LINK)
EMPTY_STATEMENT_RE = compile_pattern(EMPTY_STATEMENT)
API_CREDITS_RE = compile_pattern(API_CREDITS)
USE_NOUN_RE = compile_pattern(USE_NOUN)
PARTIAL_DENIAL_RE = compile_pattern(PARTIAL_DENIAL)
LIMITED_DENIAL_RE = compile_pattern(LIMITED_DENIAL)
COMPLETED_USE_RE = compile_pattern(COMPLETED_USE)
AFFIRMED_USE_RE = compile_pattern(AFFIRMED_USE)
FUNDING_CONTEXT_RE = compile_pattern(FUNDING_CONTEXT)
ORG_SUPPORT_RE = compile_pattern(ORG_SUPPORT)
ACCESS_ONLY_RE = compile_pattern(ACCESS_ONLY)
AI_ORGANISATION_RE = compile_pattern(AI_ORGANISATION)
# Sections subject to financial, organisational and access-only exclusions.
SUPPORT_SECTIONS = ("acknowledgements", "author_contributions")
VERSION_NEAR_RE = compile_pattern(VERSION_NEAR)
VERSION_BEFORE_RE = compile_pattern(VERSION_BEFORE)
USE_CONSTRUCT_RE = compile_pattern(USE_CONSTRUCT)
STRONG_USE_RE = compile_pattern(STRONG_USE_CONSTRUCT)
RESCUE_RE = compile_pattern(RESCUE_STATEMENT)
# Prefilter unscreened text using terms required by RESCUE_STATEMENT.
RESCUE_HINT_RE = re.compile(
    r"manuscript|preprint|english|grammar|spelling|typo"
    r"|authors?['\u2019]?\s+content",
    re.IGNORECASE,
)
# Section groups eligible for rescued disclosure statements.
RESCUE_PARTS = ("other",)
# Mark rescued disclosures separately from dedicated AI declaration sections.
RESCUE_HEADING = "Found outside the screened sections"
MERGE_ONLY_IF_RE = {
    code: compile_pattern(pattern) for code, pattern in MERGE_ONLY_IF.items()
}
AI_CONTEXT_RE = compile_pattern(AI_CONTEXT)
PURPOSE_HINT_RE = compile_pattern(PURPOSE_HINT)
# Restrict a pre-negation exception to the tool immediately following the
# exception phrase.
LEADING_EXCEPTION_GAP_RE = re.compile(
    r"\s*(?:for\s+)?(?:the\s+)?(?:use\s+of\s+)?(?:the\s+)?",
    re.IGNORECASE,
)

# Recognised separators and connectors between listed AI tools.
LIST_GAP_RE = re.compile(
    r"(?:\s|,|;|/|&|\(|\)|\band\b|\bor\b|\bas\s+well\s+as\b|\bversus\b"
    r"|\bvs\.?|\bsuch\s+as\b|\bincluding\b|\be\.g\.,?|\bnamely\b"
    r"|\blike\b)*",
    re.IGNORECASE,
)
LIST_GAP_LENGTH = 40
# Context window for bare-name exclusions, in characters.
NAME_WINDOW = 40
# Context window for explicit named-tool use, in characters.
USE_WINDOW_BEFORE = 90
USE_WINDOW_AFTER = 110
# Classify role, tense and negation at clause boundaries outside brackets.
CLAUSE_BREAK_RE = re.compile(
    r";|\s+(?:whereas|while)\s+"
    r"|,\s+but\s+(?=(?:we|i|our|the\s+authors?)\b)",
    re.IGNORECASE,
)

SECTION_LABELS = {section.key: section.label for section in SECTIONS}


# =============================================================================
# MENTIONS
# =============================================================================
def make_mention(section, tool_code, tool_raw, model_version, role, tense,
                 evidence, context="", heading=""):
    """Construct a coded tool mention."""
    return {
        "section": section,
        "section_heading": heading,
        "tool_code": tool_code,
        "tool_raw": tool_raw,
        "model_version": model_version,
        "role": role,
        "tense": tense,
        "evidence": evidence,
        "context": context,
    }


def counts_as_use(mention: dict) -> bool:
    tool = TOOL_BY_CODE[mention["tool_code"]]
    return (
        mention["role"] == "R1"
        and mention["tense"] in USE_TENSES
        and tool.category != COMPANY
    )


def tool_label(mention: dict) -> str:
    return TOOL_BY_CODE[mention["tool_code"]].name


def is_specific(mention: dict) -> bool:
    return TOOL_BY_CODE[mention["tool_code"]].category != GENERIC


# =============================================================================
# FINDING TOOLS IN A SENTENCE
# =============================================================================
@dataclass
class Hit:
    """Tool match and its position in the evidence sentence."""

    start: int
    end: int
    tool: Tool
    raw: str
    version: str = ""


def blank_ignored(sentence: str) -> str:
    """Mask ignored text without changing character offsets."""
    return IGNORE_RE.sub(lambda match: " " * len(match.group()), sentence)


def keep_longest(hits: list[Hit]) -> list[Hit]:
    """Resolve overlapping matches by retaining the longest hit."""
    hits = sorted(hits, key=lambda hit: (hit.start, hit.start - hit.end))
    kept: list[Hit] = []
    for hit in hits:
        if not kept or hit.start >= kept[-1].end:
            kept.append(hit)
    return kept


def name_excluded(tool: Tool, sentence: str, start: int, end: int) -> bool:
    """Check nearby text for ambiguous non-AI uses of a product name."""
    regex = NAME_EXCLUDE_REGEX.get(tool.code)
    if regex is None:
        return False
    window = sentence[max(0, start - NAME_WINDOW):end + NAME_WINDOW]
    return bool(regex.search(window))


def overlaps(hit: Hit, others: list[Hit]) -> bool:
    return any(hit.start < other.end and other.start < hit.end
               for other in others)


def listed_with(sentence: str, candidate: Hit, anchors: list[Hit]) -> bool:
    """Check whether a bare name is listed with a recognised AI tool."""
    for anchor in anchors:
        if anchor.end <= candidate.start:
            gap = sentence[anchor.end:candidate.start]
        elif candidate.end <= anchor.start:
            gap = sentence[candidate.end:anchor.start]
        else:
            continue
        if len(gap) <= LIST_GAP_LENGTH and LIST_GAP_RE.fullmatch(gap):
            return True
    return False


def used_as_tool(sentence: str, candidate: Hit) -> bool:
    """Identify explicit tool use of an otherwise ambiguous product name.

    Require a local use construction and AI terminology, product-specific
    context or a clear writing or literature purpose. Strong use constructions
    suffice unless named_needs_ai requires AI or product-specific context.
    """
    tool = candidate.tool
    test = sentence[:candidate.start] + "[AI]" + sentence[candidate.end:]
    window = test[max(0, candidate.start - USE_WINDOW_BEFORE):
                  candidate.start + 4 + USE_WINDOW_AFTER]
    if not USE_CONSTRUCT_RE.search(window):
        return False
    blanked = (sentence[:candidate.start]
               + " " * (candidate.end - candidate.start)
               + sentence[candidate.end:])
    if AI_CONTEXT_RE.search(blanked):
        return True
    context = NAMED_CONTEXT_REGEX.get(tool.code)
    if context is not None and context.search(blanked):
        return True
    if tool.named_needs_ai:
        return False
    if STRONG_USE_RE.search(window):
        return True
    return bool(PURPOSE_HINT_RE.search(window))


def accept_named(sentence: str, hits: list[Hit],
                 candidates: list[Hit]) -> list[Hit]:
    """Apply the named-tool context and exclusion rules."""
    accepted: list[Hit] = []
    pending = [c for c in candidates if not overlaps(c, hits)]
    changed = True
    while changed and pending:
        changed = False
        for candidate in list(pending):
            if overlaps(candidate, accepted):
                pending.remove(candidate)
                continue
            if (listed_with(sentence, candidate, hits + accepted)
                    or used_as_tool(sentence, candidate)):
                accepted.append(candidate)
                pending.remove(candidate)
                changed = True
    return accepted


def find_hits(sentence: str, section: str) -> list[Hit]:
    """Find tool mentions and resolve overlapping matches.

    Within NAMED_SECTIONS, accept bare product names only when supported by
    named-use rules.
    """
    hits, candidates = [], []
    for tool in ACTIVE_TOOLS:
        if tool.sections and section not in tool.sections:
            continue
        if (tool.code in CONTEXT_REGEX
                and not CONTEXT_REGEX[tool.code].search(sentence)):
            continue
        if (tool.code in EXCLUDE_REGEX
                and EXCLUDE_REGEX[tool.code].search(sentence)):
            continue
        patterns = [(TOOL_REGEX[tool.code], False)]
        if section in RELAXED_SECTIONS and tool.code in RELAXED_REGEX:
            patterns.append((RELAXED_REGEX[tool.code], True))
        for pattern, loose in patterns:
            for match in pattern.finditer(sentence):
                if not match.group().strip():
                    continue
                if loose and name_excluded(tool, sentence, match.start(),
                                           match.end()):
                    continue
                hits.append(Hit(match.start(), match.end(), tool,
                                match.group().strip()))
        if section in NAMED_SECTIONS and tool.code in NAMED_REGEX:
            for match in NAMED_REGEX[tool.code].finditer(sentence):
                if match.group().strip() and not name_excluded(
                    tool, sentence, match.start(), match.end()
                ):
                    candidates.append(Hit(match.start(), match.end(), tool,
                                          match.group().strip()))

    kept = keep_longest(hits)
    if candidates:
        kept = keep_longest(kept + accept_named(sentence, kept, candidates))
    return kept


def implied_hits(sentence: str) -> list[Hit]:
    """Match indirect references to AI in a dedicated declaration."""
    if IMPLIED_TOOL is None:
        return []
    return [
        Hit(match.start(), match.end(), IMPLIED_TOOL, match.group().strip())
        for match in AI_REFERENCE_RE.finditer(sentence)
        if match.group().strip()
    ]


def gap_between(first: Hit, second: Hit) -> int:
    """Characters between two hits (negative when they overlap)."""
    return max(first.start, second.start) - min(first.end, second.end)


def merge_versions(sentence: str, hits: list[Hit]) -> list[Hit]:
    """Merge adjacent product and model mentions and extract version information.

    Only merge compatible hits within MERGE_DISTANCE. Versions may appear in
    the matched name, an adjacent model name or surrounding version text.
    """
    merged = []
    for hit in hits:
        target_code = MERGE_INTO.get(hit.tool.code, "")
        condition = MERGE_ONLY_IF_RE.get(hit.tool.code)
        if condition is not None and not condition.search(hit.raw):
            target_code = ""          # Keep distinct products separate.
        targets = [other for other in hits
                   if other.tool.code == target_code]
        if targets:
            nearest = min(targets, key=lambda other: gap_between(hit, other))
            if gap_between(hit, nearest) <= MERGE_DISTANCE:
                nearest.version = nearest.version or hit.raw
                continue
        merged.append(hit)

    for hit in merged:
        if hit.version or hit.tool.category == GENERIC:
            continue
        if re.search(r"\d", hit.raw):
            hit.version = hit.raw
            continue
        near = VERSION_NEAR_RE.match(sentence, hit.end)
        if near:
            hit.version = next(group for group in near.groups() if group)
            continue
        before = VERSION_BEFORE_RE.search(
            sentence[max(0, hit.start - 60):hit.start]
        )
        if before:
            hit.version = before.group("version")
    return merged


def mask_hits(sentence: str, hits: list[Hit], start: int = 0,
              end: int | None = None) -> str:
    """Mask tool names as [AI] within the specified text span to prevent product
    wording from matching purpose cues.
    """
    end = len(sentence) if end is None else end
    parts, position = [], start
    for hit in hits:
        if hit.start < start or hit.end > end:
            continue
        parts.append(sentence[position:hit.start])
        parts.append(" [AI] ")
        position = hit.end
    parts.append(sentence[position:end])
    return "".join(parts)


def clause_bounds(sentence: str, position: int) -> tuple[int, int]:
    """Start and end of the clause that contains `position`."""
    start, end = 0, len(sentence)
    for match in CLAUSE_BREAK_RE.finditer(sentence):
        before = sentence[:match.start()]
        if before.count("(") > before.count(")"):
            continue                       # Ignore boundaries within brackets.
        if match.end() <= position:
            start = match.end()
        elif match.start() >= position:
            end = match.start()
            break
    return start, end


# =============================================================================
# ROLE AND TENSE
# =============================================================================
def classify_purposes(masked: str) -> list[str]:
    """Find purpose cues used for role classification."""
    return [
        code for code, pattern in PURPOSE_CUES.items()
        if pattern.search(masked)
    ]


def is_negated(masked: str, section: str) -> bool:
    """Identify negated AI use under the section-specific rules."""
    if NEGATION_AFTER_RE.search(masked):
        return True
    if section not in DISCLOSURE_SECTIONS and not NEGATION_CONTEXT_RE.search(
        masked
    ):
        return False
    return bool(NEGATION_BEFORE_RE.search(masked)
                and USE_VERB_RE.search(masked))


def affirmed_limit(clean: str, hits: list[Hit], hit: Hit,
                   section: str) -> int | None:
    """Return the first negation offset when a subsequent denial limits an
    affirmed use of this tool; otherwise return None.

    Mask only the current tool to avoid transferring an affirmed use to a
    different, explicitly denied tool.
    """
    start, end = clause_bounds(clean, hit.start)
    if not is_negated(mask_hits(clean, hits, start, end), section):
        return None
    negation = NEGATION_WORD_RE.search(clean, start, end)
    if negation is None or negation.start() < hit.end:
        return None
    own_use = mask_hits(clean, [hit], start, negation.start())
    return negation.start() if AFFIRMED_USE_RE.search(own_use) else None


def find_exception(sentence: str):
    """Identify exceptions to a non-use statement.

    Return (match, strong, limit). For an exception following negation, limit
    is None; strong distinguishes explicit exceptions from weaker connectors.
    If no following exception exists, a strong preceding exception may qualify
    the immediately following tool, with the negation offset as its limit.
    """
    negation = NEGATION_WORD_RE.search(sentence)
    if negation is None:
        return None, False, None
    strong = STRONG_EXCEPTION_RE.search(sentence, negation.end())
    weak = WEAK_EXCEPTION_RE.search(sentence, negation.end())
    found = [match for match in (strong, weak) if match is not None]
    if found:
        first = min(found, key=lambda match: match.start())
        return first, first is strong, None
    leading = None
    for match in STRONG_EXCEPTION_RE.finditer(sentence, 0,
                                              negation.start()):
        leading = match
    if leading is not None:
        return leading, True, negation.start()
    return None, False, None


def classify_tense(sentence, masked, negated, exception, strong, hit,
                   hits, limit=None) -> str:
    """Assign a tense code (E1-E6) to a tool mention.

    Completed use takes precedence over subsequent planning or general cues and
    over possibility cues when completed-use wording is present.
    """
    if negated:
        if exception is None:
            return "E4"
        if limit is not None:
            # A preceding exception applies only to the adjacent tool.
            between = sentence[exception.end():hit.start]
            if (exception.end() <= hit.start < limit
                    and LEADING_EXCEPTION_GAP_RE.fullmatch(between)):
                return "E5"
            return "E4"
        if hit.start > exception.start():
            return "E5"  # Explicit exception to non-use.
        if any(other.start > exception.start() for other in hits):
            return "E4"  # Exception applies to a different tool.
        # A limited denial can still affirm use for a different purpose.
        clause = sentence[exception.end():]
        linked = strong or EXCEPTION_LINK_RE.search(clause)
        return "E5" if linked and classify_purposes(clause) else "E4"
    completed = COMPLETED_USE_RE.search(masked)
    for code in ("E2", "E3", "E6"):
        if code not in TENSE_CUES:
            continue
        cue = TENSE_CUES[code].search(masked)
        if not cue:
            continue
        # Prioritise completed use over later planning or general cues, and
        # over possibility cues anywhere in the clause.
        if completed and (completed.start() < cue.start() or code == "E3"):
            continue
        return code
    return "E1"


def classify_role(masked, section, tense, purposes,
                  generic: bool = False) -> str:
    """Role code (R1-R9), following the order of the codebook."""
    if tense == "E4":
        return "R6"
    if tense == "E5":
        return "R1"
    if API_CREDITS_RE.search(masked) or (
        section in FINANCIAL_SECTIONS and ROLE_CUES["R7"].search(masked)
    ):
        return "R7"

    author_use = bool(ROLE_CUES["R1"].search(masked))
    specific = [p for p in purposes if p not in UNSPECIFIED_PURPOSES]

    # Financial support, institutional references and access alone do not
    # establish author use in acknowledgement or contribution sections.
    if section in SUPPORT_SECTIONS and not author_use and not specific:
        if ORG_SUPPORT_RE.search(masked) or ACCESS_ONLY_RE.search(masked):
            return "R7"
        if (generic and FUNDING_CONTEXT_RE.search(masked)
                and not USE_NOUN_RE.search(masked)):
            return "R7"
        if AI_ORGANISATION_RE.search(masked):
            return "R9"

    # Dedicated declarations accept explicit use verbs; elsewhere study cues
    # take precedence unless a concrete purpose is identified.
    disclosed = author_use and section in DISCLOSURE_SECTIONS
    if ROLE_CUES["R2"].search(masked) and not (
        disclosed or (author_use and specific)
    ):
        return "R2"
    # Writing-related use in a disclosure is not a study intervention or
    # model-development activity.
    if not disclosed:
        for code in ("R3", "R4"):
            if ROLE_CUES[code].search(masked):
                return code
    if author_use:
        return "R1"
    if tense == "E6" or ROLE_CUES["R5"].search(masked):
        return "R5"
    if section == "declarations":
        # Headings without use verbs or purpose cues are not disclosures.
        if USE_VERB_RE.search(masked) or purposes:
            return "R1"
        return "R9"
    if section in DISCLOSURE_SECTIONS and (
        not generic or USE_NOUN_RE.search(masked)
    ):
        return "R1"
    return "R9"


def screen_sentence(sentence: str, section: str,
                    implied: bool = False) -> list[dict]:
    """Classify each tool occurrence in an evidence sentence.

    Named products supersede generic terms describing them. Role, tense and
    negation are evaluated in the tool's clause; repeated mentions retain
    separate records.

    With implied=True, indirect references in AI declarations are coded as the
    unnamed AI tool.
    """
    clean = blank_ignored(sentence)
    if implied:
        hits = implied_hits(clean)
    else:
        if not (ANY_TOOL_RE.search(clean) or NAMED_ANY_RE.search(clean)):
            return []
        hits = find_hits(clean, section)
    if not hits:
        return []

    masked = mask_hits(clean, hits)
    negated = is_negated(masked, section)
    exception, strong, limit = (find_exception(clean) if negated
                                else (None, False, None))
    sentence_purposes = classify_purposes(masked)
    merged = merge_versions(clean, hits)
    names_product = any(
        hit.tool.category not in (GENERIC, COMPANY) for hit in merged
    )

    mentions = []
    for index, hit in enumerate(merged):
        if names_product and hit.tool.category == GENERIC:
            continue
        start = merged[index - 1].end if index else 0
        end = merged[index + 1].start if index + 1 < len(merged) else None
        purposes = (
            classify_purposes(mask_hits(clean, hits, start, end))
            or sentence_purposes
        )
        clause_start, clause_end = clause_bounds(clean, hit.start)
        whole = clause_start == 0 and clause_end == len(clean)
        clause = masked if whole else mask_hits(clean, hits, clause_start,
                                                clause_end)
        hit_negated = negated
        use_end = (affirmed_limit(clean, hits, hit, section)
                   if negated else None)
        if use_end is not None:
            # Retain affirmed use when a later denial limits its purpose.
            hit_negated = False
            clause = mask_hits(clean, hits, clause_start, use_end)
        elif (negated and not whole and not is_negated(clause, section)
                and (COMPLETED_USE_RE.search(clause)
                     or ROLE_CUES["R1"].search(clause))):
            # Negation in a separate clause does not deny the current tool.
            hit_negated = False
        if hit_negated:
            tense = classify_tense(clean, masked, True, exception, strong,
                                   hit, hits, limit)
        else:
            tense = classify_tense(clean, clause, False, None, False, hit,
                                   hits)
        generic = hit.tool.category == GENERIC
        role = classify_role(clause, section, tense, purposes, generic)
        if role == "R9" and not whole:
            role = classify_role(masked, section, tense, purposes, generic)
        mentions.append(make_mention(
            section, hit.tool.code, hit.raw, hit.version, role, tense,
            sentence,
        ))
    return mentions


def context_for(sentences: list[str], index: int, section: str) -> str:
    """Return context for human-oversight coding: the full AI declaration or the
    next OVERSIGHT_WINDOW_SENTENCES sentences elsewhere.
    """
    if section == "declarations":
        others = [s for i, s in enumerate(sentences) if i != index]
    else:
        others = sentences[index + 1:index + 1 + OVERSIGHT_WINDOW_SENTENCES]
    return "\n".join(others)


def screen_sentences(sentences: list[str], section: str,
                     implied: bool = False) -> list[dict]:
    mentions = []
    for index, sentence in enumerate(sentences):
        found = screen_sentence(sentence, section, implied)
        if found:
            context = context_for(sentences, index, section)
            for mention in found:
                mention["context"] = context
        mentions.extend(found)
    return mentions


def screen_block(block: str, section: str) -> list[dict]:
    """Screen a section block sentence by sentence, retrying dedicated AI
    declarations with indirect tool references when no explicit tool is found.
    """
    headings = block_headings(block)
    sentences = [
        sentence
        for line in content_lines(block)
        for sentence in split_sentences(line)
    ]
    mentions = screen_sentences(sentences, section)
    if (
        not mentions
        and section == "declarations"
        and IMPLIED_TOOL is not None
        and any(classify_section(h) == "declarations" for h in headings)
    ):
        mentions = screen_sentences(sentences, section, implied=True)
    heading = headings[0] if headings else ""
    for mention in mentions:
        mention["section_heading"] = heading
    return mentions


# In study-related sections, mentions of tools identified as study objects
# (R2-R4 or title matches) are demoted unless a clear writing or literature
# purpose is present. Apply the same rule to declarations inferred from
# unlabelled notes, but preserve dedicated AI declarations, acknowledgements
# and author contributions.
STUDY_PARTS = ("methods", "figure_legends", "data_availability")
STUDY_ROLES = ("R2", "R3", "R4")
LANGUAGE_MODEL_RE = re.compile(r"\blanguage\s+models?\b", re.IGNORECASE)


def tool_key(code: str) -> str:
    """Return the canonical tool key used for study-tool matching."""
    if code in MERGE_ONLY_IF_RE:
        return code
    return MERGE_INTO.get(code, code)


def title_tools(sections: dict[str, list[str]]) -> set[str]:
    """Identify tools in the article title for study-object classification."""
    keys = set()
    for title in sections.get("title", []):
        clean = blank_ignored(title)
        keys |= {tool_key(hit.tool.code) for hit in find_hits(clean,
                                                              "title")}
    return keys


def demote_study_tools(mentions: list[dict], studied_extra=()) -> list[dict]:
    """Demote study-related author-use candidates when the tool is itself under
    evaluation.
    """
    studied = {tool_key(m["tool_code"]) for m in mentions
               if m["role"] in STUDY_ROLES} | set(studied_extra)
    if not studied:
        return mentions
    for mention in mentions:
        if (mention["role"] != "R1"
                or tool_key(mention["tool_code"]) not in studied):
            continue
        evidence = LANGUAGE_MODEL_RE.sub(" ", str(mention["evidence"]))
        if PURPOSE_HINT_RE.search(evidence):
            continue
        inferred_statement = (
            mention["section"] == "declarations"
            and classify_section(mention.get("section_heading", ""))
            != "declarations"
        )
        if mention["section"] in STUDY_PARTS or inferred_statement:
            mention["role"] = "R2"
    return mentions


def rescue_statements(sections: dict[str, list[str]]) -> None:
    """Extract manuscript-writing or language-editing disclosures from unscreened
    sections using RESCUE_STATEMENT.

    Retain the evidence in a separately labelled AI declaration block for
    review.
    """
    if "declarations" not in SECTIONS_TO_SCREEN:
        return
    found = []
    for key in RESCUE_PARTS:
        if key in SECTIONS_TO_SCREEN:
            continue
        for block in sections.get(key, []):
            if not RESCUE_HINT_RE.search(block):
                continue
            if not STATEMENT_TOOL_RE.search(block):
                continue
            for line in content_lines(block):
                for sentence in split_sentences(line):
                    clean = blank_ignored(sentence)
                    if (STATEMENT_TOOL_RE.search(clean)
                            and RESCUE_RE.search(clean)):
                        found.append(sentence)
    if found:
        sections.setdefault("declarations", []).append(
            "\n".join([HEADING_PREFIX + RESCUE_HEADING, *unique(found)])
        )


def regex_screen(sections: dict[str, list[str]]) -> list[dict]:
    rescue_statements(sections)
    mentions = []
    for key in SECTIONS_TO_SCREEN:
        for block in sections.get(key, []):
            mentions.extend(screen_block(block, key))
    return demote_study_tools(mentions, title_tools(sections))


# =============================================================================
# ARTICLE SUMMARY
# =============================================================================
def declaration_status(mentions: list[dict], sections) -> str:
    """Determine article-level AI declaration status (DS1-DS5).

    DS1 reflects author use in any screened section; regex_ai_statement
    describes the declaration section itself. Exceptions, purpose-limited
    denials and denials accompanying use in the same sentence do not establish
    a contradiction (DS5).
    """
    used = any(counts_as_use(m) for m in mentions)
    exception_sentences = {
        m["evidence"] for m in mentions if m["tense"] == "E5"
    }
    use_sentences = {m["evidence"] for m in mentions if counts_as_use(m)}
    denials = [
        m for m in mentions
        if m["role"] == "R6"
        and m["evidence"] not in exception_sentences
        and not PARTIAL_DENIAL_RE.search(m["evidence"])
    ]
    denied = bool(denials)
    conflict = used and any(
        m["evidence"] not in use_sentences
        and not LIMITED_DENIAL_RE.search(m["evidence"])
        for m in denials
    )
    bodies = [
        " ".join(content_lines(block))
        for block in sections.get("declarations", [])
    ]
    empty = any(
        len(body) < 300 and EMPTY_STATEMENT_RE.match(body.strip())
        for body in bodies
    )
    if conflict:
        code = "DS5"
    elif used:
        code = "DS1"
    elif denied:
        code = "DS2"
    elif empty:
        code = "DS3"
    else:
        code = "DS4"
    return f"{code} {DECLARATION_STATUS[code]}"


def ai_statement_status(mentions: list[dict], sections) -> str:
    """Determine the status of the AI declaration section alone."""
    blocks = sections.get("declarations", [])
    if not blocks:
        return "No AI statement section"
    here = [m for m in mentions if m["section"] == "declarations"]
    if any(counts_as_use(m) for m in here):
        return "Declares use"
    if any(m["role"] == "R6" for m in here):
        return "Declares non-use"
    bodies = [" ".join(content_lines(block)).strip() for block in blocks]
    if all(
        not body or (len(body) < 300 and EMPTY_STATEMENT_RE.match(body))
        for body in bodies
    ):
        return "Empty (None / Not applicable)"
    if here:
        return "AI mentioned, use unclear"
    return "Present, no AI term found"


def sections_label(keys) -> str:
    """Format section labels in codebook order."""
    found = set(keys)
    return " + ".join(
        SECTION_LABELS.get(key, key) for key in SECTIONS_TO_SCREEN
        if key in found
    )


def use_where(used_sections) -> str:
    """Disclosure sections, Methods, both, or other sections only."""
    used_sections = set(used_sections)
    statement = bool(used_sections & set(STATEMENT_SECTIONS))
    methods = "methods" in used_sections
    if statement and methods:
        return "Disclosure sections + Methods"
    if statement:
        return "Disclosure sections only"
    if methods:
        return "Methods only"
    if used_sections:
        return "Other sections only"
    return ""


def use_summary(mentions: list[dict], sections, prefix: str = "regex"):
    """Article-level columns about AI use."""
    used = [m for m in mentions if counts_as_use(m)]
    roles = {m["role"] for m in mentions}
    return {
        f"{prefix}_ai_mentioned": yes_no(mentions),
        f"{prefix}_declaration_status": declaration_status(mentions,
                                                           sections),
        f"{prefix}_author_use": yes_no(used),
        f"{prefix}_tools_used": "; ".join(
            unique(tool_label(m) for m in used if is_specific(m))
        ),
        f"{prefix}_generic_terms_used": "; ".join(
            unique(tool_label(m) for m in used if not is_specific(m))
        ),
        f"{prefix}_all_tools_any_role": "; ".join(
            unique(tool_label(m) for m in mentions)
        ),
        f"{prefix}_ai_statement": ai_statement_status(mentions, sections),
        f"{prefix}_ai_found_in": sections_label(
            m["section"] for m in mentions
        ),
        f"{prefix}_author_use_in": sections_label(
            m["section"] for m in used
        ),
        f"{prefix}_author_use_where": use_where(m["section"] for m in used),
        f"{prefix}_nonuse_statement": yes_no("R6" in roles),
        f"{prefix}_ai_study_object": yes_no("R2" in roles),
        f"{prefix}_ai_intervention": yes_no("R3" in roles),
        f"{prefix}_ai_developed": yes_no("R4" in roles),
        f"{prefix}_unclear_mentions": yes_no("R9" in roles),
    }


def section_summary(mentions: list[dict], sections=None) -> dict:
    """Summarise per-section mentions, use and evidence. The section presence flag
    indicates nonempty section text and defines the section-specific
    denominator.
    """
    sections = sections or {}
    row = {}
    for key in SECTIONS_TO_SCREEN:
        here = [m for m in mentions if m["section"] == key]
        row[f"{key}_present"] = yes_no(any(
            " ".join(content_lines(block)).strip()
            for block in sections.get(key, [])
        ))
        row[f"{key}_ai_found"] = yes_no(here)
        row[f"{key}_author_use"] = yes_no(any(counts_as_use(m)
                                              for m in here))
        row[f"{key}_tools"] = "; ".join(unique(tool_label(m) for m in here))
        row[f"{key}_evidence"] = " || ".join(unique(
            shorten(m["evidence"]) for m in here
        ))
    return row


def save_text_for(key: str, mentions: list[dict]) -> bool:
    if SAVE_SECTION_TEXT == "all":
        return True
    if SAVE_SECTION_TEXT == "with_hits":
        return bool(mentions)
    if SAVE_SECTION_TEXT == "sections_with_hits":
        return any(m["section"] == key for m in mentions)
    return False


def screen_article(article: ET.Element) -> tuple[dict, list[dict]]:
    """Screen a PMC article, modifying its XML tree in place."""
    body = article.find("body")
    row = {
        "pmc_full_text": "Yes",
        "pmc_has_body": yes_no(body is not None and text(body)),
        "pmc_article_type": article.get("article-type", ""),
    }
    sections = collect_sections(article)
    mentions = regex_screen(sections)

    titles = sections.get("title", [])
    row["ai_in_title"] = yes_no(any(
        TITLE_TOOL_RE.search(t) or ARTIFICIAL_INTELLIGENCE_RE.search(t)
        for t in titles
    ))
    row["ai_main_topic"] = yes_no(
        row["ai_in_title"] == "Yes"
        or any(m["role"] in ("R2", "R3", "R4") for m in mentions)
    )
    row.update(use_summary(mentions, sections))
    row.update(section_summary(mentions, sections))

    for key in SECTIONS_TO_SCREEN:
        row[f"{key}_text"] = (
            "\n\n".join(sections.get(key, []))
            if save_text_for(key, mentions) else ""
        )
    return row, mentions


def article_columns() -> list[str]:
    """All columns that screen_article() can produce."""
    columns = ["pmc_full_text", "pmc_has_body", "pmc_article_type",
               "ai_in_title", "ai_main_topic"]
    columns += list(use_summary([], {}))
    columns += list(section_summary([], {}))
    columns += [f"{key}_text" for key in SECTIONS_TO_SCREEN]
    return columns


MENTION_COLUMNS = [
    "pmcid", "section", "section_heading", "tool_code", "tool_name",
    "tool_as_written", "model_version", "vendor", "category", "access",
    "generative_ai", "role_code", "role", "tense_code", "tense",
    "counts_as_use", "evidence", "context",
]


def mention_row(mention: dict, pmcid: str) -> dict:
    tool = TOOL_BY_CODE[mention["tool_code"]]
    return {
        "pmcid": pmcid,
        "section": mention["section"],
        "section_heading": mention.get("section_heading", ""),
        "tool_code": tool.code,
        "tool_name": tool.name,
        "tool_as_written": mention["tool_raw"],
        "model_version": mention["model_version"],
        "vendor": tool.vendor,
        "category": tool.category,
        "access": tool.access,
        "generative_ai": yes_no(tool.generative),
        "role_code": mention["role"],
        "role": ROLE_BY_CODE[mention["role"]].name,
        "tense_code": mention["tense"],
        "tense": TENSE_BY_CODE[mention["tense"]].name,
        "counts_as_use": yes_no(counts_as_use(mention)),
        "evidence": mention["evidence"],
        "context": mention["context"],
    }


def screen_pmc_batch(chunk: list[str], responses: list[bytes]):
    """Screen all articles of one downloaded PMC batch."""
    wanted = set(chunk)
    rows, mentions = {}, []
    for payload in responses:
        root = ET.fromstring(payload)
        # Materialise the article list before screening modifies the XML tree.
        for article in list(root.iter("article")):
            matches = [pmcid for pmcid in pmc_ids(article) if pmcid in wanted]
            if not matches or matches[0] in rows:
                continue
            pmcid = matches[0]
            row, found = screen_article(article)
            rows[pmcid] = {"pmcid": pmcid, **row}
            mentions.extend(mention_row(m, pmcid) for m in found)

    missing = [
        {"pmcid": pmcid, "pmc_full_text": "No"}
        for pmcid in chunk if pmcid not in rows
    ]
    articles = pd.DataFrame([*rows.values(), *missing])
    return articles, pd.DataFrame(mentions, columns=MENTION_COLUMNS)