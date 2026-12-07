"""
Tests for the offline re-classification (postprocess_classification.py).
Stored rows carry the OLD codes; the test checks that they are corrected
and that Articles follow the corrected Mentions.

Run:  python test_postprocess_classification.py   or   pytest
"""

from __future__ import annotations

import sys

import pandas as pd

from postprocess_classification import (
    check_consistency,
    rebuild_articles,
    reclassify_mentions,
)
from screening import TOOL_BY_CODE

CLAUDE_CODE = (
    "In the latest stages, development of Delphy, Sapling and the analysis "
    "scripts for this paper were assisted by AI (Claude Code); all "
    "AI-generated code was carefully reviewed by the authors."
)


def stored(pmcid, section, code, raw, role, use, evidence):
    tool = TOOL_BY_CODE[code]
    return {
        "query_year": 2025, "journal_label": "Nature Communications",
        "pmcid": pmcid, "section": section, "section_heading": "",
        "tool_code": code, "tool_name": tool.name, "tool_as_written": raw,
        "model_version": "", "vendor": tool.vendor,
        "category": tool.category, "access": tool.access,
        "generative_ai": "Yes", "role_code": role, "role": "",
        "tense_code": "E1", "tense": "", "counts_as_use": use,
        "evidence": evidence, "context": "", "in_main_analysis": "Yes",
    }


MENTIONS = pd.DataFrame([
    stored("PMC1", "data_availability", "T72", "Claude Code", "R9", "No",
           CLAUDE_CODE),
    stored("PMC2", "acknowledgements", "T08", "DeepSeek", "R1", "Yes",
           "This research was supported by DeepSeek-AI."),
    stored("PMC3", "acknowledgements", "T93", "AI", "R1", "Yes",
           "VP and AI were supported by a research foundation."),
    stored("PMC4", "acknowledgements", "T01", "ChatGPT", "R2", "No",
           "We thank ChatGPT for enhancing the clarity and correctness of "
           "our English writing."),
])

ARTICLES = pd.DataFrame([
    {"pmcid": pmcid, "title": "A study", "ai_in_title": "No",
     "ai_main_topic": "No", "declarations_present": "No",
     "regex_ai_mentioned": "Yes", "regex_author_use": old_use,
     "regex_tools_used": "", "regex_declaration_status": "",
     "data_availability_author_use": "No",
     "acknowledgements_author_use": old_use,
     "acknowledgements_tools": ""}
    for pmcid, old_use in (("PMC1", "No"), ("PMC2", "Yes"),
                           ("PMC3", "Yes"), ("PMC4", "No"))
])


def run():
    mentions, internal, log = reclassify_mentions(
        MENTIONS, {"PMC1": "A study"})
    articles = rebuild_articles(ARTICLES, internal, {})
    return mentions, articles, log


def row_of(frame, pmcid):
    return frame[frame["pmcid"] == pmcid].iloc[0]


def check() -> list[str]:
    failures = []
    mentions, articles, log = run()

    claude = row_of(mentions, "PMC1")
    if (claude["role_code"], claude["counts_as_use"]) != ("R1", "Yes"):
        failures.append(f"Claude Code: {claude['role_code']} "
                        f"{claude['counts_as_use']}")
    if claude["tool_name"] != "Coding agents" or claude["vendor"] != \
            "Anthropic":
        failures.append(f"Claude Code identity: {claude['tool_name']} / "
                        f"{claude['vendor']}")
    art = row_of(articles, "PMC1")
    if (art["regex_author_use"], art["data_availability_author_use"]) != \
            ("Yes", "Yes"):
        failures.append("PMC1 article columns not rebuilt")

    deepseek = row_of(mentions, "PMC2")
    if (deepseek["role_code"], deepseek["counts_as_use"]) != ("R7", "No"):
        failures.append(f"DeepSeek funding: {deepseek['role_code']}")
    if row_of(articles, "PMC2")["regex_author_use"] != "No":
        failures.append("PMC2 should have no author use")

    if (mentions["pmcid"] == "PMC3").any():
        failures.append("initials 'AI' should be dropped")
    if row_of(articles, "PMC3")["regex_ai_mentioned"] != "No":
        failures.append("PMC3 should have no AI mention")
    if not log["reason"].str.startswith("dropped").any():
        failures.append("dropped mention missing from the log")

    thanks = row_of(mentions, "PMC4")
    if (thanks["role_code"], thanks["counts_as_use"]) != ("R1", "Yes"):
        failures.append(f"thank ChatGPT: {thanks['role_code']}")

    if check_consistency(articles, mentions):
        failures.append("Articles and Mentions disagree")

    again, _, _ = reclassify_mentions(mentions, {"PMC1": "A study"})
    if list(again["role_code"]) != list(mentions["role_code"]):
        failures.append("not idempotent")
    return failures


def test_postprocess():
    failures = check()
    assert not failures, failures


if __name__ == "__main__":
    problems = check()
    for problem in problems:
        print(f"FAIL  {problem}")
    print("all postprocess checks passed" if not problems
          else f"{len(problems)} failure(s)")
    sys.exit(1 if problems else 0)