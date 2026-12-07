"""Extract section groups from PMC JATS XML.

Headings and paragraphs are rendered on separate lines. Headings carry the #
prefix and are excluded from sentence screening.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict

from helpers import ACTIVE_TOOLS, clean_text, combined_pattern, text, unique
from table import BARE_AI_SECTIONS, COMPANY, NOT_A_DECLARATION, SECTIONS

HEADING_PREFIX = "# "

# Exclude non-screened XML elements. Retain custom-meta-group for PLOS data
# availability statements.
EXCLUDED_TAGS = {
    "ref-list", "sub-article", "response", "journal-meta", "contrib-group",
    "aff", "aff-alternatives", "article-categories", "pub-date", "history",
    "permissions", "self-uri", "related-article", "counts", "glossary",
    # Exclude supplementary file descriptions; supplementary files are not
    # screened.
    "supplementary-material",
}
ABSTRACT_TAGS = {"abstract", "trans-abstract", "kwd-group"}
# Elements eligible for heading-based classification.
HEADED_TAGS = {
    "sec", "notes", "fn", "app", "statement", "boxed-text", "custom-meta",
}
# XML elements with fixed section assignments, regardless of heading.
FIXED_CATEGORY_TAGS = {"ack": "acknowledgements", "funding-group": "funding"}
# Note containers eligible for implicit AI-declaration detection.
NOTE_TAGS = {"back", "author-notes", "fn-group"}
FIGURE_TAGS = {"fig", "table-wrap"}
BLOCK_TAGS = {
    "p", "sec", "title", "list-item", "fn", "notes", "def-item",
    "disp-quote", "statement", "boxed-text", "caption", "ack", "app",
    "table-wrap-foot", "meta-name", "meta-value", "funding-statement",
}
HEADING_TAGS = {"title", "meta-name"}
# Treat labels containing words as headings, excluding numeric and symbolic
# labels.
WORDY_LABEL_RE = re.compile(r"[A-Za-z]{3}")

HEADING_RE = {s.key: re.compile(s.heading) for s in SECTIONS if s.heading}
TYPE_RE = {s.key: re.compile(s.jats_type) for s in SECTIONS if s.jats_type}
FIELD_LABEL_RE = re.compile(r"^([^:.]{2,60}):")
NOT_A_DECLARATION_RE = re.compile(NOT_A_DECLARATION)
# Exclude supplementary item lists from AI-declaration detection.
SUPPLEMENT_ITEM_RE = re.compile(
    r"^\s*(?:supplement(?:ary)?\b|e(?:table|figure|appendix|methods?"
    r"|results|references|box)s?\s*\d*\b)",
    re.IGNORECASE,
)
# Use strict, unambiguous tool patterns to identify unlabelled AI declarations.
# Exclude bare AI, company references and tools requiring contextual
# disambiguation.
STATEMENT_TOOL_RE = combined_pattern([
    tool for tool in ACTIVE_TOOLS
    if tool.sections != BARE_AI_SECTIONS and tool.category != COMPANY
    and not tool.context
])


def is_heading(node: ET.Element) -> bool:
    if node.tag in HEADING_TAGS:
        return True
    return node.tag == "label" and bool(WORDY_LABEL_RE.search(text(node)))


def render(element: ET.Element) -> str:
    """Render XML text with explicit heading and paragraph boundaries."""
    parts: list[str] = []

    def visit(node: ET.Element) -> None:
        heading = is_heading(node)
        is_block = node.tag in BLOCK_TAGS or heading
        if is_block:
            parts.append("\n")
        if heading:
            parts.append(HEADING_PREFIX)
        parts.append(node.text or "")
        for child in node:
            visit(child)
            parts.append(child.tail or "")
        if is_block:
            parts.append("\n")

    visit(element)
    lines = (clean_text(line) for line in "".join(parts).split("\n"))
    return "\n".join(
        line for line in lines if line and line != HEADING_PREFIX.strip()
    )


def normalize_label(value: str) -> str:
    value = value.lower().replace("&", " and ")
    for character in "'\u2019`":
        value = value.replace(character, "")
    return " ".join(value.replace(":", " ").split())


def classify_section(heading: str, element_type: str = "") -> str:
    """Section key for a heading and JATS type, or "other"."""
    label = normalize_label(heading)
    kind = element_type.lower()
    for section in SECTIONS:
        if section.key in HEADING_RE and HEADING_RE[section.key].search(label):
            return section.key
        if kind and section.key in TYPE_RE and TYPE_RE[section.key].search(
            kind
        ):
            return section.key
    return "other"


def section_type(element: ET.Element) -> str:
    for attribute in ("sec-type", "notes-type", "fn-type", "content-type"):
        if element.get(attribute):
            return element.get(attribute)
    return ""


def heading_of(element: ET.Element) -> str:
    """Extract a heading from structured or inline XML labels.

    Support title and label elements, inline bold headings, colon-delimited
    labels and PLOS custom metadata.
    """
    if element.tag == "custom-meta":
        return text(element.find("meta-name"))
    title = text(element.find("title"))
    if not title:
        label = text(element.find("label"))
        if WORDY_LABEL_RE.search(label):
            title = label
    if title or element.tag == "sec":
        return title
    paragraph = element.find("p")
    if paragraph is None:
        return ""
    first = paragraph[0] if len(paragraph) else None
    if (
        first is not None
        and first.tag == "bold"
        and not (paragraph.text or "").strip()
    ):
        return text(first)
    match = FIELD_LABEL_RE.match(text(paragraph))
    return match.group(1) if match else ""


def is_headed(element: ET.Element) -> bool:
    return element.tag in FIXED_CATEGORY_TAGS or element.tag in HEADED_TAGS


def element_category(element: ET.Element) -> str | None:
    """Section key of a headed element, or None for ordinary content."""
    if element.tag in FIXED_CATEGORY_TAGS:
        return FIXED_CATEGORY_TAGS[element.tag]
    if element.tag in HEADED_TAGS:
        return classify_section(heading_of(element), section_type(element))
    return None


def has_subsections(element: ET.Element) -> bool:
    return any(
        is_headed(node) for node in element.iter() if node is not element
    )


def remove_elements(root: ET.Element, tags: set[str]) -> None:
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag in tags:
                parent.remove(child)


def looks_like_ai_statement(element: ET.Element) -> bool:
    """Identify unlabelled AI declarations in note containers, excluding
    supplementary item lists.
    """
    body = text(element)
    return (
        not has_subsections(element)
        and "supplement" not in section_type(element).lower()
        and not SUPPLEMENT_ITEM_RE.match(body)
        and not NOT_A_DECLARATION_RE.search(
            normalize_label(heading_of(element))
        )
        and bool(STATEMENT_TOOL_RE.search(body))
    )


def pull_figure_legends(article: ET.Element, sections) -> None:
    """Extract figure and table captions and table footnotes into a separate
    section group, omitting table bodies.
    """
    for parent in list(article.iter()):
        for child in list(parent):
            if child.tag not in FIGURE_TAGS:
                continue
            legend = "\n".join(
                render(node) for node in child.iter()
                if node.tag in ("caption", "table-wrap-foot")
            )
            if legend:
                sections["figure_legends"].append(legend)
            parent.remove(child)


# Retain AI-related Methods subsections unless their headings identify a
# disclosure or manuscript preparation.
STATEMENT_HEADING_RE = re.compile(
    r"declar|statement|disclos|transparen|writing|manuscript|preparation"
)


def store_section(element: ET.Element, category: str, sections) -> None:
    """Store a recognised section after extracting nested sections assigned to
    different groups.

    Retain AI-related Methods subsections unless their headings identify a
    disclosure or manuscript preparation.
    """
    nested = []
    for parent in element.iter():
        for child in list(parent):
            sub = element_category(child)
            if sub in (None, "other", category):
                continue
            if (sub == "declarations" and category == "methods"
                    and not STATEMENT_HEADING_RE.search(
                        normalize_label(heading_of(child)))):
                continue                      # Retain in Methods.
            nested.append((parent, child, sub))
    for parent, child, _ in nested:
        parent.remove(child)
    block = render(element)
    if block:
        sections[category].append(block)
    for _, child, sub in nested:
        store_section(child, sub, sections)


def walk_sections(element: ET.Element, sections, in_back=False) -> None:
    """Assign XML descendants to section groups.

    Preserve recognised sections as blocks, extracting differently classified
    subsections. Recurse into unrecognised wrappers and detect unlabelled AI
    declarations in note containers.
    """
    loose = [element.text or ""]
    for child in element:
        child_in_back = in_back or child.tag in NOTE_TAGS
        category = element_category(child)
        if (category == "other" and child_in_back
                and looks_like_ai_statement(child)):
            category = "declarations"

        if category is None and not has_subsections(child):
            loose.append(render(child))
        elif category in (None, "other"):
            walk_sections(child, sections, child_in_back)
        else:
            store_section(child, category, sections)
        loose.append(child.tail or "")

    loose_text = "\n".join(part.strip() for part in loose if part.strip())
    if loose_text:
        sections["other"].append(loose_text)


def collect_sections(article: ET.Element) -> dict[str, list[str]]:
    """Extract section text from a JATS article, modifying the XML tree in place."""
    remove_elements(article, EXCLUDED_TAGS)
    sections: dict[str, list[str]] = defaultdict(list)

    meta = article.find("front/article-meta")
    if meta is not None:
        for child in list(meta):
            if child.tag == "title-group":
                sections["title"].append(text(child))
                meta.remove(child)
            elif child.tag in ABSTRACT_TAGS:
                sections["abstract"].append(render(child))
                meta.remove(child)

    pull_figure_legends(article, sections)
    walk_sections(article, sections)
    return {
        key: unique(value for value in values if value)
        for key, values in sections.items()
    }


def content_lines(block: str):
    """Yield screenable content lines, excluding heading markers and recognised
    leading section labels.
    """
    for line in block.split("\n"):
        if line.startswith(HEADING_PREFIX):
            continue
        match = FIELD_LABEL_RE.match(line)
        if match and classify_section(match.group(1)) != "other":
            line = line[match.end():].strip()
        if line:
            yield line


def block_headings(block: str) -> list[str]:
    """Return explicit headings and recognised inline section labels in document
    order.
    """
    headings = []
    for line in block.split("\n"):
        if line.startswith(HEADING_PREFIX):
            headings.append(line[len(HEADING_PREFIX):].strip())
            continue
        match = FIELD_LABEL_RE.match(line)
        if match and classify_section(match.group(1)) != "other":
            headings.append(match.group(1).strip())
    return [heading for heading in headings if heading]