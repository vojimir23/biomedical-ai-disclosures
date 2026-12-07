"""Usage categories reported in the study.

Detailed purpose codes from table.py and additional contextual patterns map to
six categories: language editing, manuscript drafting, literature and reference
management, research planning and analysis, visual content generation, and
other uses.

Category U6 requires a stated purpose outside U1-U5. Unspecified purpose is
recorded separately as Purpose not stated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from table import UNSPECIFIED_PURPOSES


@dataclass(frozen=True)
class Category:
    """Usage category and its reporting metadata.

    code: Stable database identifier (U1-U6).
    number: Numeric display order in the workbook.
    name: Full category label.
    short: Totals column suffix.
    includes: Scope of the category.
    purposes: Associated detailed purpose codes from table.py.
    cues: Additional contextual regular expressions.
    """

    code: str
    number: int
    name: str
    short: str
    includes: str
    purposes: tuple[str, ...]
    cues: str = ""


USAGE_CATEGORIES = [
    Category(
        "U1", 1, "Language editing and refinement", "language_editing",
        "Grammar, spelling, proofreading, clarity, readability, "
        "translation and language polishing",
        purposes=("W1", "W4", "D6"),
        cues=(
            r"\btranslat(?:e|ed|es|ing|ion|ions)\b"
            r"|\blanguage\s+polish\w*"
            r"|(?-i:\bpolish\w*|\bPolish(?:ed|es|ing))\s+(?:the\s+)?"
            r"(?:language|english|text|writing|manuscript)\b"
        ),
    ),
    Category(
        "U2", 2, "Manuscript drafting and content development",
        "drafting",
        "Writing or rewriting manuscript sections, developing manuscript "
        "outlines, summarising text for manuscript preparation",
        purposes=("W2", "W3", "W5", "W9", "O3", "O4"),
        cues=(
            r"\bsummari[sz]\w*\s+(?:the\s+|this\s+|our\s+|a\s+)?(?:text"
            r"|manuscript|paper|article|draft|sections?|discussion"
            r"|introduction|abstract|content)\b"
            r"|\b(?:develop|structur|organi[sz]|outlin)\w*\s+(?:the\s+"
            r"|an?\s+)?(?:manuscript|outline|structure|arguments?|content"
            r"|sections?)\b"
            r"|\bcontent\s+(?:development|generation|creation)\b"
            # Exclude temporal phrases that describe when, rather than why, a
            # tool was used.
            r"|(?<!\bwhen\s)(?<!\bwhile\s)(?<!\bduring\s)"
            r"\b(?:writ|rewrit)\w*\s+(?:the\s+|this\s+|our\s+"
            r"|parts?\s+of\s+the\s+)?(?:manuscript|paper|article"
            r"|sections?)\b"
        ),
    ),
    Category(
        "U3", 3, "Literature searching and reference management",
        "literature",
        "Finding scientific publications, literature screening, evidence "
        "extraction, summarising published studies, managing references",
        purposes=("L1", "L2", "L3", "L4", "L5", "L9", "O2"),
        cues=(
            r"\b(?:reference|citation)\s+manag\w*"
            r"|\b(?:zotero|endnote|mendeley)\b"
            r"|\bmanag\w*\s+(?:the\s+)?(?:references|citations"
            r"|bibliograph\w*)\b"
            r"|\bevidence\s+(?:extraction|synthesis|retrieval)\b"
            r"|\b(?:find|finding|locat\w*|retriev\w*)\s+(?:relevant\s+)?"
            r"(?:scientific\s+)?(?:publications|papers|articles|studies"
            r"|literature)\b"
            r"|\bliterature\s+screening\b"
        ),
    ),
    Category(
        "U4", 4, "Research planning, data analysis and interpretation",
        "research_analysis",
        "Brainstorming research hypotheses, experimental design, planning "
        "analyses, statistical analysis, coding, programming, data "
        "processing and interpreting results",
        purposes=("D1", "D2", "D3", "D4", "D5", "D7", "D8", "D9", "O1"),
        cues=(
            r"\binterpret\w*\s+(?:of\s+)?(?:the\s+|our\s+)?(?:results?"
            r"|findings|data|outputs?|analys[ie]s|statistics)\b"
            r"|\b(?:experimental|study)\s+design\b"
            r"|\bdesign\w*\s+(?:the\s+|our\s+)?(?:experiments?|study"
            r"|analys\w*)\b"
            r"|\banalysis\s+plan\b"
            r"|\bplan\w*\s+(?:the\s+|our\s+)?(?:statistical\s+)?analys\w*"
            r"|\bdata\s+(?:pre-?)?processing\b"
            r"|\bdata\s+(?:cleaning|wrangling|curation|management"
            r"|visuali[sz]ation)\b"
            r"|\bprocess\w*\s+(?:the\s+)?(?:raw\s+)?data\b"
            r"|\bbrainstorm\w*|\bhypothes[ie]s\b"
            r"|\bresearch\s+(?:questions?|ideas?)\b"
        ),
    ),
    Category(
        "U5", 5, "Visual content generation", "visual",
        "Creating or editing images, figures, illustrations, diagrams and "
        "graphical abstracts",
        purposes=("V1", "V2"),
        cues=(
            r"\b(?:graphical|visual)\s+abstracts?\b"
            r"|\b(?:creat|generat|design|draw|produc|illustrat)\w*\b"
            r"[^.;]{0,30}\b(?:images?|figures?|illustrations?|diagrams?"
            r"|schematics?|icons?|artwork|pictures?|infographics?)\b"
            r"(?!\s+(?:legends?|captions?|titles?))"
            # Exclude caption, legend and title editing from visual-content
            # generation.
            r"|\b(?:edit|modif|enhanc|retouch|upscal)\w*\s+(?:the\s+"
            r"|all\s+|our\s+)?(?:images?|figures?|illustrations?|pictures?"
            r"|photo\w*)\b(?!\s+(?:legends?|captions?|titles?))"
        ),
    ),
    Category(
        "U6", 6, "Other", "other",
        "Uses that do not fit the categories above",
        purposes=("O99",),
    ),
]

NOT_STATED = "Purpose not stated"
OTHER_CATEGORY = "U6"

# Assign U6 only when a concrete activity is stated but no other category
# applies. Generic assistance or preparation phrases are insufficient.
STATED_PURPOSE_RE = re.compile(
    r"\b(?:used|employed|utili[sz]ed|applied|leveraged|adopted|consulted"
    r"|asked|prompted|queried)\s+(?:\w+\s+){0,3}?(?:to|for)\s+"
    r"(?!(?:the|this|that|these|those|a|an|our|its|their|all|some|parts?"
    r"|preparation|preparing|writing|assist\w*|help\w*|support\w*|aid\w*"
    r"|facilitat\w*|prepar\w*|complet\w*|improv\w*|enhanc\w*|perform\w*"
    r"|conduct\w*|work\w*|ensur\w*|be|do|make|making|purposes?|research"
    r"|studies|study|minor|general|various|several|different)\b)"
    r"[a-z]{3,}",
    re.IGNORECASE,
)

CATEGORY_BY_CODE = {category.code: category for category in USAGE_CATEGORIES}
CATEGORY_ORDER = [category.code for category in USAGE_CATEGORIES]
PURPOSE_TO_CATEGORY = {
    purpose: category.code
    for category in USAGE_CATEGORIES for purpose in category.purposes
}
CATEGORY_CUES = {
    category.code: re.compile(category.cues, re.IGNORECASE)
    for category in USAGE_CATEGORIES if category.cues
}
LABEL_RE = re.compile(r"^\s*([1-6])\b")


def category_label(code: str) -> str:
    """Return the numbered display label for a category code."""
    category = CATEGORY_BY_CODE[code]
    return f"{category.number} {category.name}"


def category_labels(codes) -> list[str]:
    wanted = set(codes)
    return [category_label(c) for c in CATEGORY_ORDER if c in wanted]


def has_category_cue(text: str) -> bool:
    return any(cue.search(text or "") for cue in CATEGORY_CUES.values())


def states_purpose(text: str) -> bool:
    """Identify an explicitly stated purpose of use."""
    return bool(STATED_PURPOSE_RE.search(text or ""))


def categories_for(purposes, text: str = "") -> list[str]:
    """Return applicable usage categories in codebook order.

    Specific purpose codes and contextual cues take precedence over
    unspecified-purpose codes. A concrete uncategorised purpose maps to U6; an
    unstated purpose produces no category.
    """
    specific = {
        PURPOSE_TO_CATEGORY[p] for p in purposes
        if p in PURPOSE_TO_CATEGORY and p not in UNSPECIFIED_PURPOSES
    }
    if text:
        specific |= {code for code, cue in CATEGORY_CUES.items()
                     if cue.search(text)}
    found = specific or {
        PURPOSE_TO_CATEGORY[p] for p in purposes if p in PURPOSE_TO_CATEGORY
    }
    if not found and text and states_purpose(text):
        found = {OTHER_CATEGORY}
    return [code for code in CATEGORY_ORDER if code in found]


def categories_from_purposes(purposes) -> list[str]:
    """Map detailed purpose codes to usage categories."""
    return categories_for(list(purposes))


def category_codes_in(value) -> list[str]:
    """Extract category codes from stored codes or numbered labels."""
    found = set()
    for part in re.split(r"[;,|]", str(value or "")):
        part = part.strip()
        if part in CATEGORY_BY_CODE:
            found.add(part)
            continue
        match = LABEL_RE.match(part)
        if match:
            found.add(CATEGORY_ORDER[int(match.group(1)) - 1])
    return [code for code in CATEGORY_ORDER if code in found]