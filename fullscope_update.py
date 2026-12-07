"""Extend screening to all article types with cached PMC full text and append new
candidates to a copy of the review database.

Positive-use screening covers abstracts and remaining article text, including
enabled named and generic AI terms. Financial-tie entries are excluded.
Explicit non-use is screened across all ten section groups. Existing mentions
and manual reviews are retained.

Run python fullscope_update.py --database local_db_vg_alltypes for a read-only
preflight and audit workbook. Add --apply to import the additions in one
transaction. Use a copy of the review database.

Additional options: --exclude-positive NAME (repeatable), --workers N,
--xml-dir PATH, --output FILE.xlsx, --allow-missing, --ignore-locks and
--rescan.

No articles are downloaded. New candidates require manual review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

import analysis
import config
import expanded_screening as es
import screening
import table
from categories import CATEGORY_ORDER, category_codes_in
from helpers import (code_signature, save_pickle_atomic, shorten,
                     stable_signature, unique, yes_no)
from pubmed import normalize_pmcid

PROJECT_DIR = Path(__file__).resolve().parent
EXTRA = tuple(es.EXTRA)
ALL_SECTIONS = tuple(es.NONUSE_SECTIONS)     # Original eight groups plus abstract and other.
SECTION_LABEL = dict(screening.SECTION_LABELS)
STUDY_ROLES = tuple(screening.STUDY_ROLES)

NEW_ARTICLE = "New candidate article"
NEW_PASSAGE = "Additional passage in original candidate"
NONUSE_REASON = es.NONUSE_REASON
BORDERLINE = "Borderline: author-use cue, demoted as study tool"
OTHER_AUDIT = "Other AI mention (audit only)"
TASK_POSITIVE = "New positive evidence"
TASK_NONUSE = "New non-use evidence"

RUN_TABLE = "fullscope_review_import"
BEFORE_TABLE = "fullscope_article_before"
EXPANDED_RUN_TABLE = "expanded_review_import"
TASK_TABLE = "expanded_review_tasks"
SAMPLE_TABLE = "expanded_random_samples"
AUDIT_TABLE = "expanded_sample_audit"
MANUAL_TABLES = (
    "section_reviews", "article_reviews", "mention_reviews", "annotators",
    "app_custom_models", "app_custom_labels", "random_negative_sample",
    "app_random_sample", "app_skips", "expanded_review_ack",
    "expanded_review_history", "expanded_random_samples",
)
SIGNATURE_FILES = ("expanded_screening.py", "analysis.py", "categories.py",
                   "postprocess_classification.py", "review_expansion.py",
                   "fullscope_update.py")
BATCH = 500
LOCK_MINUTES = 45

ORIGINAL_EXTRA_TOOLS = es.EXTRA_TOOLS
ORIGINAL_EXTRA_CODES = es.EXTRA_CODES
KEEP_ALL: frozenset = frozenset()        # Worker-local validation-sample PMCIDs.

ARTICLE_READ = ["pmid", "pmcid", "query_year", "journal_label",
                "journal_stratum", "title", "article_type",
                "in_main_analysis", "pmc_full_text", "pmc_url",
                "regex_ai_mentioned", "regex_author_use",
                "regex_negative_declaration_only"]
ARTICLE_REQUIRED = {"pmid", "pmcid", "pmc_full_text", "in_main_analysis",
                    "regex_author_use", "regex_ai_mentioned",
                    "regex_negative_declaration_only", "last_import_id"}
MENTION_READ = ["mention_key", "pmid", "section", "tool_code",
                "tool_as_written", "evidence", "role_code", "tense_code",
                "counts_as_use"]
MENTION_CODED = ["pmid", "pmcid", "section", "section_heading", "tool_code",
                 "role_code", "tense_code", "evidence", "context",
                 "model_version", "usage_categories", "oversight_codes",
                 "oversight_evidence", "access_date", "prompts_reported",
                 "counts_as_use"]
HIT_FIELDS = ["section", "section_heading", "tool_code", "tool_name",
              "tool_family", "tool_as_written", "model_version", "vendor",
              "category", "access", "generative_ai", "role_code", "role",
              "tense_code", "tense", "counts_as_use", "usage_categories",
              "oversight_codes", "human_oversight", "oversight_evidence",
              "access_date", "prompts_reported", "evidence", "context"]
MENTION_INSERT = ["mention_key", "occurrence", "pmid", "pmcid", "query_year",
                  "journal_label", "journal_stratum", "title", "article_type",
                  "in_main_analysis", *HIT_FIELDS, "usage_category_codes",
                  "pmc_url", "expanded_screening_pass",
                  "expanded_review_reason", "fullscope_screening_pass",
                  "fullscope_review_reason", "first_import_id",
                  "last_import_id"]
REPORT_FLAGS = ("regex_report_tool_named", "regex_report_version_named",
                "regex_report_purpose_described",
                "regex_report_human_check_described")
OTHER_FLAGS = ("regex_human_oversight", "regex_human_verification",
               "regex_version_reported", "regex_access_date_reported",
               "regex_prompts_reported", "regex_report_prompts_provided")
POP_FLAGS = ["fullscope_screened", "fullscope_new_candidate",
             "fullscope_additional_passage",
             "fullscope_nonuse_review_required",
             "fullscope_new_negative_only", "fullscope_borderline",
             "fullscope_extra_mentions"]

ARTICLE_COLUMNS = {
    "fullscope_screened": "VARCHAR(3) NULL",
    "fullscope_original_author_use": "VARCHAR(3) NULL",
    "fullscope_original_negative_only": "VARCHAR(3) NULL",
    "fullscope_new_candidate": "VARCHAR(3) NULL",
    "fullscope_additional_passage": "VARCHAR(3) NULL",
    "fullscope_nonuse_review_required": "VARCHAR(3) NULL",
    "fullscope_new_negative_only": "VARCHAR(3) NULL",
    "fullscope_borderline": "VARCHAR(3) NULL",
    "fullscope_extra_mentions": "INT NULL",
    "fullscope_import_id": "INT NULL",
}
for _s in ALL_SECTIONS:
    ARTICLE_COLUMNS.update({
        f"{_s}_ai_found": "VARCHAR(3) NULL",
        f"{_s}_author_use": "VARCHAR(3) NULL",
        f"{_s}_tools": "TEXT NULL",
        f"{_s}_evidence": "MEDIUMTEXT NULL",
        f"{_s}_text": "LONGTEXT NULL",
    })
for _s in EXTRA:
    ARTICLE_COLUMNS[f"{_s}_present"] = "VARCHAR(3) NULL"
MENTION_COLUMNS = {
    "expanded_screening_pass": "VARCHAR(16) NULL",
    "expanded_review_reason": "TEXT NULL",
    "fullscope_screening_pass": "VARCHAR(8) NULL",
    "fullscope_review_reason": "VARCHAR(60) NULL",
}


# =============================================================================
# SMALL HELPERS
# =============================================================================
def blank(row: dict) -> dict:
    return {k: ("" if v is None else v) for k, v in row.items()}


def positive(value) -> bool:
    return str(value or "").strip().casefold() == "yes"


def strip_illegal(value) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", str(value or ""))


def canon(value) -> str:
    return " ".join(strip_illegal(value).split()).casefold()


def use_key(pmcid, tool_code, evidence):
    return (pmcid, screening.tool_key(str(tool_code)), canon(evidence))


def deny_key(pmcid, evidence):
    return (pmcid, canon(evidence))


def chunks(values, size=BATCH):
    values = list(values)
    for start in range(0, len(values), size):
        yield values[start:start + size]


def split_list(value, separator="; "):
    return [x for x in str(value or "").split(separator) if x]


def quoted(names) -> str:
    return ", ".join(f"`{name}`" for name in names)


def connect(database: str):
    import pymysql
    from pymysql.cursors import DictCursor
    import to_database as db
    settings = {**db.DB_CONFIG, "database": database,
                "cursorclass": DictCursor}
    return pymysql.connect(**settings), db


def table_exists(cur, name: str) -> bool:
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
                (name,))
    return cur.fetchone()["n"] > 0


def columns_info(cur, name: str) -> dict:
    cur.execute("SELECT COLUMN_NAME AS c, DATA_TYPE AS t, "
                "CHARACTER_MAXIMUM_LENGTH AS n FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s", (name,))
    return {r["c"]: (str(r["t"]).lower(), r["n"]) for r in cur.fetchall()}


def limits_of(info: dict) -> dict:
    """Derive conservative character limits for MySQL text columns."""
    limits = {}
    for column, (kind, length) in info.items():
        if kind in ("varchar", "char") and length:
            limits[column] = int(length)
        elif kind == "text":
            limits[column] = 16000          # Conservative character limit for utf8mb4 TEXT (65,535 bytes).
        elif kind == "tinytext":
            limits[column] = 60
    return limits


# =============================================================================
# TOOL SET AND WORKERS (same engine as expanded_screening.py)
# =============================================================================
def full_extra_tools(excluded=()):
    """Enable non-financial tool entries for the supplementary sections, subject
    to exclusions.
    """
    excluded = set(excluded)
    tools = []
    for tool in es.ORIGINAL_ACTIVE_TOOLS:
        if tool.category == table.COMPANY or tool.name in excluded:
            continue
        if tool.sections and not set(EXTRA) <= set(tool.sections):
            tool = replace(tool, sections=tuple(unique((*tool.sections,
                                                        *EXTRA))))
        tools.append(tool)
    return tuple(tools)


def check_excluded(names) -> tuple:
    known = {tool.name for tool in es.ORIGINAL_ACTIVE_TOOLS}
    unknown = sorted(set(names) - known)
    if unknown:
        raise SystemExit("Unknown --exclude-positive name(s): "
                         + "; ".join(unknown)
                         + ". Use the exact tool names of table.py.")
    return tuple(sorted(set(names)))


def init_worker(wanted, studied, titles, excluded, keep_all):
    global KEEP_ALL
    KEEP_ALL = frozenset(keep_all)
    tools = full_extra_tools(excluded)
    es.EXTRA_TOOLS = tools
    es.EXTRA_CODES = frozenset(tool.code for tool in tools)
    es.setup_worker(set(wanted), dict(studied), dict(titles))


def restore_rules():
    es.restore_original_rules()
    es.EXTRA_TOOLS = ORIGINAL_EXTRA_TOOLS
    es.EXTRA_CODES = ORIGINAL_EXTRA_CODES


def scan_one_batch(path):
    """Screen a cached batch, retaining candidates, borderline passages and
    validation-sample mentions.
    """
    out = {}
    for pmcid, (rows, present) in es.scan_batch(path).items():
        extra = [r for r in rows if r.get("nonuse_pass") != "Yes"]
        kept = [r for r in rows
                if r.get("nonuse_pass") == "Yes"
                or r.get("counts_as_use") == "Yes"
                or r.get("before_study_tool_filter") == "Yes"
                or pmcid in KEEP_ALL]
        out[pmcid] = {
            "rows": kept,
            "present": dict(present),
            "n_extra": len(extra),
        }
    return out


def scan_signature(paths, wanted, studied, excluded, keep_all) -> str:
    hashes = []
    for name in SIGNATURE_FILES:
        path = PROJECT_DIR / name
        digest = (hashlib.sha256(path.read_bytes()).hexdigest()
                  if path.exists() else "-")
        hashes.append(f"{name}:{digest}")
    return stable_signature([
        code_signature(), *hashes, "excluded:" + "|".join(excluded),
        str(paths[0].parent.resolve()), len(paths), *sorted(wanted),
        *(f"{k}:{','.join(sorted(v))}" for k, v in sorted(studied.items())
          if k in wanted),
        "keep:" + "|".join(sorted(keep_all)),
    ])


def run_scan(paths, eligible, studied, excluded, keep_all, workers, rescan):
    wanted = {a["pmcid"] for a in eligible.values()}
    titles = {a["pmcid"]: str(a.get("title") or "")
              for a in eligible.values()}
    studied = {k: v for k, v in studied.items() if k in wanted}
    signature = scan_signature(paths, wanted, studied, excluded, keep_all)
    folder = config.CHECKPOINT_DIR / "fullscope_scan"
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder / f"{signature}.pkl.gz"
    if cache.exists() and not rescan:
        print(f"Using the cached scan result ({cache.name}).", flush=True)
        return pd.read_pickle(cache), signature

    print(f"Screening {len(paths):,} cached batches on {workers} worker(s); "
          "no downloads.", flush=True)
    initargs = (wanted, studied, titles, excluded, tuple(sorted(keep_all)))
    collected = {}

    def consume(iterator):
        for number, results in enumerate(iterator, 1):
            for pmcid, value in results.items():
                collected.setdefault(pmcid, value)
            if number % 50 == 0 or number == len(paths):
                print(f"  {number:,}/{len(paths):,} batches; "
                      f"{len(collected):,}/{len(wanted):,} articles",
                      flush=True)

    if workers == 1:
        init_worker(*initargs)
        try:
            consume(map(scan_one_batch, paths))
        finally:
            restore_rules()
    else:
        with ProcessPoolExecutor(max_workers=workers,
                                 initializer=init_worker,
                                 initargs=initargs) as pool:
            consume(pool.map(scan_one_batch, paths, chunksize=4))
    save_pickle_atomic(collected, cache)
    return collected, signature


# =============================================================================
# DATABASE STATE
# =============================================================================
def read_state(cur) -> dict:
    for name in ("imports", "articles", "mentions", EXPANDED_RUN_TABLE,
                 TASK_TABLE, SAMPLE_TABLE, AUDIT_TABLE, "section_reviews"):
        if not table_exists(cur, name):
            raise SystemExit(f"Table {name} is missing. Use a COPY of the "
                             "database on which the expanded migration "
                             "was applied.")
    cur.execute("SELECT MAX(import_id) AS n FROM imports")
    latest = cur.fetchone()["n"]
    cur.execute(f"SELECT import_id FROM `{EXPANDED_RUN_TABLE}`")
    runs = cur.fetchall()
    if len(runs) != 1:
        raise SystemExit("The expanded migration is not committed exactly "
                         "once in this database.")
    expected, prior_runs = runs[0]["import_id"], 0
    if table_exists(cur, RUN_TABLE):
        cur.execute(f"SELECT COUNT(*) AS k, MAX(import_id) AS n "
                    f"FROM `{RUN_TABLE}`")
        row = cur.fetchone()
        prior_runs, expected = row["k"], row["n"] or expected
    if latest != expected:
        raise SystemExit(f"Latest import {latest} is not the expected "
                         f"migration import {expected}. Use the verified "
                         "copy of the database.")

    ainfo, minfo = columns_info(cur, "articles"), columns_info(cur, "mentions")
    missing = ARTICLE_REQUIRED - set(ainfo)
    if missing:
        raise SystemExit(f"articles lacks columns: {sorted(missing)}")
    acols = [c for c in ARTICLE_READ if c in ainfo]
    cur.execute(f"SELECT {quoted(acols)} FROM `articles` "
                "WHERE `last_import_id` = %s", (latest,))
    articles = {}
    for row in cur.fetchall():
        row = blank(row)
        row["pmid"] = str(row["pmid"])
        row["pmcid"] = normalize_pmcid(row["pmcid"])
        articles[row["pmid"]] = row
    cur.execute("SELECT COUNT(*) AS n FROM articles")
    if cur.fetchone()["n"] != len(articles):
        raise SystemExit("Some articles are not in the latest import.")

    cur.execute(f"SELECT {quoted(MENTION_READ)} FROM `mentions` "
                "WHERE `last_import_id` = %s", (latest,))
    mentions = [blank(r) for r in cur.fetchall()]
    cur.execute("SELECT mention_key FROM mentions")
    all_keys = {r["mention_key"] for r in cur.fetchall()}
    cur.execute(f"SELECT DISTINCT pmid FROM `{SAMPLE_TABLE}`")
    samples = {str(r["pmid"]) for r in cur.fetchall()}
    cur.execute(f"SELECT pmid, section, tool_code, evidence "
                f"FROM `{AUDIT_TABLE}`")
    audit = [blank(r) for r in cur.fetchall()]
    cur.execute(f"SELECT pmid, section, revision, reason FROM `{TASK_TABLE}`")
    tasks = {(str(r["pmid"]), r["section"]): r for r in cur.fetchall()}
    cur.execute("SELECT DISTINCT pmid, section FROM section_reviews")
    reviewed = {(str(r["pmid"]), r["section"]) for r in cur.fetchall()}
    return {"latest": latest, "prior_runs": prior_runs, "articles": articles,
            "mentions": mentions, "all_keys": all_keys, "samples": samples,
            "audit": audit, "tasks": tasks, "reviewed": reviewed,
            "ainfo": ainfo, "minfo": minfo}


def build_indices(state):
    pmcid_of = {p: a["pmcid"] for p, a in state["articles"].items()}
    old_uses, old_denials, studied = set(), set(), defaultdict(set)
    for m in state["mentions"]:
        pmcid = pmcid_of.get(str(m["pmid"]), "")
        if not pmcid:
            continue
        if m["counts_as_use"] == "Yes":
            old_uses.add(use_key(pmcid, m["tool_code"], m["evidence"]))
        if m["role_code"] == "R6":
            old_denials.add(deny_key(pmcid, m["evidence"]))
        if m["role_code"] in STUDY_ROLES:
            studied[pmcid].add(screening.tool_key(m["tool_code"]))
    return (pmcid_of, old_uses, old_denials,
            {k: frozenset(v) for k, v in studied.items()})


def read_affected(cur, pmids, latest, ainfo, minfo, db):
    acols = [c for c in ainfo
             if not db.TEXT_COLUMN_RE.match(c) and c != "abstract"]
    mcols = [c for c in MENTION_CODED if c in minfo]
    articles, mentions = {}, defaultdict(list)
    for part in chunks(pmids):
        marks = ",".join(["%s"] * len(part))
        cur.execute(f"SELECT {quoted(acols)} FROM `articles` WHERE "
                    f"`last_import_id` = %s AND `pmid` IN ({marks})",
                    (latest, *part))
        for row in cur.fetchall():
            articles[str(row["pmid"])] = blank(row)
        cur.execute(f"SELECT {quoted(mcols)} FROM `mentions` WHERE "
                    f"`last_import_id` = %s AND `pmid` IN ({marks})",
                    (latest, *part))
        for row in cur.fetchall():
            mentions[str(row["pmid"])].append(blank(row))
    return articles, mentions


# =============================================================================
# CLASSIFICATION, KEYS, ARTICLE CHANGES
# =============================================================================
def classify(eligible, collected, old_uses, old_denials):
    new_rows, border, audit, flags = [], [], [], {}
    for pmid, a in eligible.items():
        result = collected.get(a["pmcid"])
        if result is None:
            continue
        was_used = positive(a.get("regex_author_use"))
        seen_pos, seen_neg = set(), set()
        flag = {"new_pos": False, "new_neg": False, "border": False}
        for hit in result["rows"]:
            row = dict(hit)
            row["pmid"], row["pmcid"] = pmid, a["pmcid"]
            row["evidence"] = strip_illegal(row.get("evidence")).strip()
            row["context"] = strip_illegal(row.get("context")).strip()
            if row.get("nonuse_pass") == "Yes":
                if (row["role_code"] != "R6" or row["tense_code"] != "E4"
                        or positive(row.get("counts_as_use"))):
                    raise RuntimeError("Unexpected non-use row; stopped.")
                key = deny_key(a["pmcid"], row["evidence"])
                if key in old_denials or (key, row["tool_code"]) in seen_neg:
                    continue
                seen_neg.add((key, row["tool_code"]))
                row["review_reason"] = NONUSE_REASON
                new_rows.append(row)
                flag["new_neg"] = True
                continue
            key = use_key(a["pmcid"], row["tool_code"], row["evidence"])
            if positive(row.get("counts_as_use")):
                identity = (key, row["tool_code"],
                            canon(row.get("model_version")),
                            str(row.get("usage_categories", "")),
                            str(row.get("oversight_codes", "")),
                            str(row.get("prompts_reported", "")),
                            str(row.get("access_date", "")))
                duplicate = key in old_uses or identity in seen_pos
                seen_pos.add(identity)
                if duplicate:
                    continue
                row["review_reason"] = NEW_PASSAGE if was_used else NEW_ARTICLE
                new_rows.append(row)
                flag["new_pos"] = True
            elif (positive(row.get("before_study_tool_filter"))
                  and key not in old_uses):
                row["review_reason"] = BORDERLINE
                border.append(row)
                flag["border"] = True
            else:
                row["review_reason"] = OTHER_AUDIT
                audit.append(row)
        flags[pmid] = flag
    return new_rows, border, audit, flags


def assign_keys(new_rows, state, db, mention_limits):
    """Generate mention keys using the original database import convention."""
    def base(pmid, section, tool_code, written, evidence):
        return "\x1f".join(db.clean(v) for v in
                           (pmid, section, tool_code, written, evidence))

    counts = Counter(base(m["pmid"], m["section"], m["tool_code"],
                          m["tool_as_written"], m["evidence"])
                     for m in state["mentions"])
    keys = set(state["all_keys"])
    limit = mention_limits.get("tool_as_written")
    for row in new_rows:
        written = db.clean(row.get("tool_as_written", ""))
        row["tool_as_written"] = written[:limit] if limit else written
        text = base(row["pmid"], row["section"], row["tool_code"],
                    row["tool_as_written"], row["evidence"])
        while True:
            counts[text] += 1
            key = hashlib.sha1(f"{text}\x1f{counts[text]}"
                               .encode("utf-8")).hexdigest()
            if key not in keys:
                break
        keys.add(key)
        row["mention_key"], row["occurrence"] = key, counts[text]


def coded(rows):
    out = []
    for row in rows:
        mention = es.coded_from_saved(blank(row))
        mention["oversight"] = [c for c in mention["oversight"]
                                if c in analysis.OVERSIGHT_BY_CODE]
        out.append(mention)
    return out


def article_changes(old, old_mentions, fresh) -> dict:
    """Calculate automated article fields by combining existing and newly retained
    evidence.
    """
    is_pos = [positive(r.get("counts_as_use"))
              and r.get("nonuse_pass") != "Yes" for r in fresh]
    pos = [r for r, p in zip(fresh, is_pos) if p]
    neg = [r for r in fresh if r.get("nonuse_pass") == "Yes"]
    combined = coded([*old_mentions, *fresh])
    summary = analysis.analysis_summary(combined)
    was_used = positive(old.get("regex_author_use"))
    used = was_used or bool(pos)
    had_neg = positive(old.get("regex_negative_declaration_only"))

    def labels(rows):
        return [SECTION_LABEL.get(s, s) for s in ALL_SECTIONS
                if any(r["section"] == s for r in rows)]

    changes = {
        "regex_ai_mentioned": "Yes",
        "regex_all_tools_any_role": es.union_text(
            old.get("regex_all_tools_any_role"),
            [r["tool_name"] for r in fresh]),
        "regex_ai_found_in": es.union_text(old.get("regex_ai_found_in"),
                                           labels(fresh), " + "),
        "regex_negative_declaration_only": yes_no(
            not used and (had_neg or bool(neg))),
    }
    status = screening.declaration_status(combined, {})
    if not (status.startswith("DS4") and str(
            old.get("regex_declaration_status", "")).startswith("DS3")):
        changes["regex_declaration_status"] = status
    if neg:
        changes["regex_nonuse_statement"] = "Yes"
    if any(r["section"] == "declarations" for r in neg):
        if old.get("regex_ai_statement") != "Declares use":
            changes["regex_ai_statement"] = "Declares non-use"
        changes["regex_ai_statement_source"] = summary.get(
            "regex_ai_statement_source", "")
    if pos:
        generic = [r["tool_name"] for r in pos
                   if screening.TOOL_BY_CODE[r["tool_code"]].category
                   == table.GENERIC]
        specific = [r["tool_name"] for r in pos
                    if r["tool_name"] not in generic]
        codes = (set(category_codes_in(old.get("regex_usage_categories")))
                 | set(category_codes_in(
                     summary.get("regex_usage_categories"))))
        ordered = [c for c in CATEGORY_ORDER if c in codes]
        changes.update({
            "regex_author_use": "Yes",
            "regex_tools_used": es.union_text(old.get("regex_tools_used"),
                                              specific),
            "regex_generic_terms_used": es.union_text(
                old.get("regex_generic_terms_used"), generic),
            "regex_author_use_in": es.union_text(
                old.get("regex_author_use_in"), labels(pos), " + "),
            "regex_author_use_where": es.add_where(
                old.get("regex_author_use_where", ""), was_used),
            "regex_usage_categories": analysis.usage_text(ordered),
            "regex_usage_category_codes": ",".join(ordered) or None,
            "regex_use_scope": analysis.use_scope(ordered),
            "regex_tool_usage_categories": (
                summary.get("regex_tool_usage_categories")
                or old.get("regex_tool_usage_categories", "")),
            "regex_tool_families_used": es.union_text(
                old.get("regex_tool_families_used"),
                split_list(summary.get("regex_tool_families_used"))),
            "regex_oversight_types": es.union_text(
                old.get("regex_oversight_types"),
                split_list(summary.get("regex_oversight_types"))),
            "regex_oversight_evidence": es.union_text(
                old.get("regex_oversight_evidence"),
                [r["oversight_evidence"] for r in pos
                 if r.get("oversight_evidence")], " || "),
            "regex_negative_declaration_only": "No",
        })
        for field in (*REPORT_FLAGS, *OTHER_FLAGS):
            changes[field] = yes_no(positive(old.get(field))
                                    or positive(summary.get(field)))
        changes["regex_report_completeness_score"] = sum(
            changes[f] == "Yes" for f in REPORT_FLAGS)
    for section in ALL_SECTIONS:
        here = [(r, p) for r, p in zip(fresh, is_pos)
                if r["section"] == section]
        if not here:
            continue
        changes[f"{section}_ai_found"] = "Yes"
        if any(p for _, p in here):
            changes[f"{section}_author_use"] = "Yes"
        changes[f"{section}_tools"] = es.union_text(
            old.get(f"{section}_tools"), [r["tool_name"] for r, _ in here])
        changes[f"{section}_evidence"] = es.union_text(
            old.get(f"{section}_evidence"),
            [shorten(r["evidence"]) for r, _ in here], " || ")
    return changes


def plan_tasks(new_rows, state):
    wanted = defaultdict(set)
    for row in new_rows:
        wanted[(row["pmid"], row["section"])].add(
            TASK_NONUSE if row.get("nonuse_pass") == "Yes" else TASK_POSITIVE)
    plan = []
    for (pmid, section), reasons in sorted(wanted.items()):
        old = state["tasks"].get((pmid, section))
        if old:
            reason = "; ".join(sorted(set(split_list(old["reason"]))
                                      | reasons))[:100]
            item = {"old_revision": int(old["revision"]),
                    "new_revision": int(old["revision"]) + 1,
                    "existing_task": "Yes"}
        else:
            reason = "; ".join(sorted(reasons))
            item = {"old_revision": 0, "new_revision": 1,
                    "existing_task": "No"}
        plan.append({"pmid": pmid, "section": section, "reason": reason,
                     "already_reviewed": yes_no((pmid, section)
                                                in state["reviewed"]),
                     **item})
    return plan


# =============================================================================
# AUDIT WORKBOOK
# =============================================================================
PASSAGE_COLUMNS = ["review_reason", "pmid", "pmcid", "query_year",
                   "journal_label", "article_type", "in_main_analysis",
                   "section", "section_heading", "tool_name",
                   "tool_as_written", "model_version", "role_code",
                   "tense_code", "counts_as_use", "usage_categories",
                   "oversight_codes", "evidence", "context", "pmc_url"]
SUMMARY_COLUMNS = ["articles", "with_pmc_full_text", "screened_now",
                   "original_author_use", "new_candidate_articles",
                   "articles_with_additional_passages",
                   "articles_with_new_nonuse_passages",
                   "new_negative_only_articles",
                   "borderline_articles_audit_only", "author_use_after",
                   "negative_only_after", "in_app_queue_after"]


def passage_frame(rows, articles):
    out = []
    for row in rows:
        a = articles[row["pmid"]]
        out.append({**{c: row.get(c, "") for c in PASSAGE_COLUMNS},
                    "query_year": a.get("query_year"),
                    "journal_label": a.get("journal_label"),
                    "article_type": a.get("article_type"),
                    "in_main_analysis": a.get("in_main_analysis"),
                    "pmc_url": a.get("pmc_url") or
                    f"https://pmc.ncbi.nlm.nih.gov/articles/{a['pmcid']}/"})
    return pd.DataFrame(out, columns=PASSAGE_COLUMNS)


def summary_by_type(articles, final):
    counts = defaultdict(Counter)
    for pmid, a in articles.items():
        c = counts[a.get("article_type") or "(unknown)"]
        c["articles"] += 1
        c["with_pmc_full_text"] += a.get("pmc_full_text") == "Yes"
        st = final.get(pmid)
        if st is None:
            continue
        c["screened_now"] += st["screened"]
        c["original_author_use"] += st["was_used"]
        c["new_candidate_articles"] += st["new_candidate"]
        c["articles_with_additional_passages"] += st["additional"]
        c["articles_with_new_nonuse_passages"] += st["new_neg"]
        c["new_negative_only_articles"] += st["new_neg_only"]
        c["borderline_articles_audit_only"] += st["border"]
        c["author_use_after"] += st["final_use"]
        c["negative_only_after"] += st["final_neg"]
        c["in_app_queue_after"] += st["final_use"] or st["final_neg"]
    rows = [{"article_type": t, **{k: int(c[k]) for k in SUMMARY_COLUMNS}}
            for t, c in sorted(counts.items())]
    total = {"article_type": "ALL TYPES"}
    total.update({k: sum(r[k] for r in rows) for k in SUMMARY_COLUMNS})
    return pd.DataFrame([*rows, total],
                        columns=["article_type", *SUMMARY_COLUMNS])


def write_audit(path, sheets, readme):
    target = es.next_output(path)
    with pd.ExcelWriter(target, engine="openpyxl") as writer:
        pd.DataFrame({"How to read this workbook": readme}).to_excel(
            writer, sheet_name="Read_me", index=False)
        writer.sheets["Read_me"].column_dimensions["A"].width = 140
        for name, frame in sheets.items():
            frame = frame.copy()
            for column in frame.select_dtypes(include="object").columns:
                frame[column] = frame[column].map(es.safe_text)
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
    return target


# =============================================================================
# WRITING TO THE DATABASE
# =============================================================================
def snapshot(cur):
    out = {}
    for name in MANUAL_TABLES:
        if table_exists(cur, name):
            cur.execute(f"SELECT * FROM `{name}`")
            out[name] = sorted(json.dumps(r, default=str, sort_keys=True)
                               for r in cur.fetchall())
    return out


def author_use_mismatch(cur, import_id):
    cur.execute("SELECT DISTINCT pmid FROM mentions WHERE last_import_id = "
                "%s AND counts_as_use = 'Yes'", (import_id,))
    used = {str(r["pmid"]) for r in cur.fetchall()}
    cur.execute("SELECT pmid FROM articles WHERE last_import_id = %s "
                "AND regex_author_use = 'Yes'", (import_id,))
    return used ^ {str(r["pmid"]) for r in cur.fetchall()}


def ensure_schema(cur):
    """Apply additive schema changes; MySQL DDL commits implicitly."""
    for name, wanted in (("articles", ARTICLE_COLUMNS),
                         ("mentions", MENTION_COLUMNS)):
        existing = set(columns_info(cur, name))
        for column, definition in wanted.items():
            if column not in existing:
                cur.execute(f"ALTER TABLE `{name}` ADD COLUMN `{column}` "
                            f"{definition}")
    cur.execute(f"""CREATE TABLE IF NOT EXISTS `{RUN_TABLE}` (
        import_id INT PRIMARY KEY, run_sha256 CHAR(64) NOT NULL UNIQUE,
        settings LONGTEXT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)
        ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    cur.execute(f"""CREATE TABLE IF NOT EXISTS `{BEFORE_TABLE}` (
        import_id INT NOT NULL, pmid VARCHAR(16) NOT NULL,
        before_row LONGTEXT NOT NULL, PRIMARY KEY (import_id, pmid))
        ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def blank_text_sections(cur, pmids):
    blanks = defaultdict(set)
    present = [s for s in ALL_SECTIONS]
    exprs = ", ".join(f"(`{s}_text` IS NULL OR CHAR_LENGTH(TRIM(`{s}_text`))"
                      f" = 0) AS `b_{s}`" for s in present)
    for part in chunks(pmids):
        marks = ",".join(["%s"] * len(part))
        cur.execute(f"SELECT pmid, {exprs} FROM articles WHERE pmid IN "
                    f"({marks})", tuple(part))
        for row in cur.fetchall():
            blanks[str(row["pmid"])] = {s for s in present if row[f"b_{s}"]}
    return blanks


def apply_changes(conn, db, state, plan, texts, run_sha, settings):
    with conn.cursor() as cur:
        ensure_schema(cur)
    conn.commit()
    ainfo = mlimits = None
    with conn.cursor() as cur:
        ainfo = columns_info(cur, "articles")
        minfo = columns_info(cur, "mentions")
        alimits, mlimits = limits_of(ainfo), limits_of(minfo)
        old = state["latest"]
        cur.execute("SELECT MAX(import_id) AS n FROM imports")
        if cur.fetchone()["n"] != old:
            raise RuntimeError("Database changed since it was read. "
                               "Run again.")
        before = snapshot(cur)
        mismatch_before = author_use_mismatch(cur, old)

        cur.execute("""INSERT INTO imports (raw_file, raw_sha256,
            analysis_file, analysis_sha256, code_signature,
            articles_per_year, pubmed_cutoff, n_articles, n_mentions)
            SELECT raw_file, raw_sha256, %s, %s, code_signature,
            articles_per_year, pubmed_cutoff, %s, %s FROM imports
            WHERE import_id = %s""",
                    ("fullscope_update.py: all article types; abstract + "
                     "other with all tools; non-use in all sections",
                     run_sha, len(state["articles"]),
                     len(state["mentions"]) + len(plan["new_rows"]), old))
        new = cur.lastrowid
        cur.execute("UPDATE articles SET last_import_id = %s "
                    "WHERE last_import_id = %s", (new, old))
        cur.execute("UPDATE mentions SET last_import_id = %s "
                    "WHERE last_import_id = %s", (new, old))

        # Insert new positive-use and non-use mention rows.
        columns = [c for c in MENTION_INSERT if c in minfo]
        sql = (f"INSERT INTO mentions ({quoted(columns)}) VALUES ("
               + ",".join(["%s"] * len(columns)) + ")")
        values = []
        for row in plan["new_rows"]:
            a = state["articles"][row["pmid"]]
            full = {
                **{c: row.get(c, "") for c in HIT_FIELDS},
                "mention_key": row["mention_key"],
                "occurrence": row["occurrence"], "pmid": row["pmid"],
                "pmcid": a["pmcid"], "query_year": a.get("query_year"),
                "journal_label": a.get("journal_label"),
                "journal_stratum": (a.get("journal_stratum") or
                                    analysis.stratum_of(
                                        a.get("journal_label"))),
                "title": a.get("title"), "article_type": a.get("article_type"),
                "in_main_analysis": a.get("in_main_analysis"),
                "usage_category_codes": db.category_list(
                    row.get("usage_categories", "")),
                "pmc_url": a.get("pmc_url") or
                f"https://pmc.ncbi.nlm.nih.gov/articles/{a['pmcid']}/",
                "expanded_screening_pass": "Additional",
                "expanded_review_reason": row["review_reason"],
                "fullscope_screening_pass": "Yes",
                "fullscope_review_reason": row["review_reason"],
                "first_import_id": new, "last_import_id": new,
            }
            values.append(tuple(db.to_sql(full[c], mlimits.get(c))
                                for c in columns))
        for part in chunks(values):
            cur.executemany(sql, part)

        # Update automated flags for the full population.
        sets = [f"`{c}` = %s" for c in POP_FLAGS]
        sets += ["`fullscope_original_author_use` = COALESCE("
                 "`fullscope_original_author_use`, `regex_author_use`)",
                 "`fullscope_original_negative_only` = COALESCE("
                 "`fullscope_original_negative_only`, "
                 "`regex_negative_declaration_only`)"]
        fill = [f"{s}_{x}" for s in EXTRA
                for x in ("present", "ai_found", "author_use")]
        sets += [f"`{c}` = IF(`{c}` IS NULL OR `{c}` = '', %s, `{c}`)"
                 for c in fill]
        sql = f"UPDATE articles SET {', '.join(sets)} WHERE pmid = %s"
        rows = []
        for pmid in state["articles"]:
            st = plan["final"].get(pmid)
            if st and st["screened"]:
                flags = ["Yes", yes_no(st["new_candidate"]),
                         yes_no(st["additional"]), yes_no(st["new_neg"]),
                         yes_no(st["new_neg_only"]), yes_no(st["border"]),
                         st["n_extra"]]
                extra = []
                for s in EXTRA:
                    extra += [yes_no(st["present"].get(s)), "No", "No"]
            else:
                flags = ["No", None, None, None, None, None, None]
                extra = [None] * len(fill)
            rows.append((*flags, *extra, pmid))
        for part in chunks(rows):
            cur.executemany(sql, part)

        # Archive affected article rows before updating them.
        for pmid, old_row in plan["old_rows"].items():
            cur.execute(f"INSERT INTO `{BEFORE_TABLE}` (import_id, pmid, "
                        "before_row) VALUES (%s, %s, %s)",
                        (new, pmid, json.dumps(old_row, default=str,
                                               ensure_ascii=False)))
        for pmid, changes in plan["changes"].items():
            changes = {**changes, "fullscope_import_id": new}
            usable = [c for c in changes if c in ainfo]
            cur.execute(f"UPDATE articles SET "
                        + ", ".join(f"`{c}` = %s" for c in usable)
                        + " WHERE pmid = %s",
                        (*[db.to_sql(changes[c], alimits.get(c))
                           for c in usable], pmid))

        # Create or revise review tasks.
        for task in plan["tasks"]:
            if task["existing_task"] == "Yes":
                cur.execute(f"UPDATE `{TASK_TABLE}` SET revision = %s, "
                            "reason = %s, import_id = %s WHERE pmid = %s "
                            "AND section = %s",
                            (task["new_revision"], task["reason"], new,
                             task["pmid"], task["section"]))
            else:
                cur.execute(f"INSERT INTO `{TASK_TABLE}` (pmid, section, "
                            "revision, reason, import_id) VALUES "
                            "(%s, %s, 1, %s, %s)",
                            (task["pmid"], task["section"], task["reason"],
                             new))

        # Retain audit-only mentions for validation-sample articles.
        if plan["sample_audit"]:
            audit_info = limits_of(columns_info(cur, AUDIT_TABLE))
            names = ["pmid", "section", "tool_code", "tool_as_written",
                     "model_version", "role_code", "evidence"]
            cur.executemany(
                f"INSERT INTO `{AUDIT_TABLE}` ({quoted(names)}) VALUES ("
                + ",".join(["%s"] * len(names)) + ")",
                [tuple(db.to_sql(r.get(n, ""), audit_info.get(n))
                       for n in names) for r in plan["sample_audit"]])

        # Store section text required for manual review.
        text_columns = [s for s in ALL_SECTIONS if f"{s}_text" in ainfo]
        for pmid in sorted(plan["text_pmids"]):
            parts = texts.get(state["articles"][pmid]["pmcid"])
            if not parts:
                continue
            cur.execute(f"SELECT {quoted(f'{s}_text' for s in text_columns)}"
                        " FROM articles WHERE pmid = %s", (pmid,))
            stored_row = cur.fetchone()
            for s in text_columns:
                fresh = strip_illegal(parts.get(s, "")).strip()
                if not fresh:
                    continue
                stored = stored_row[f"{s}_text"] or ""
                evidence = plan["evidence_by_part"].get((pmid, s), [])
                if not stored.strip():
                    value = fresh
                elif (evidence and canon(fresh) not in canon(stored)
                      and any(canon(e) not in canon(stored)
                              for e in evidence)):
                    value = (stored + "\n\n# Additional cached section "
                             "text\n" + fresh)
                else:
                    continue
                cur.execute(f"UPDATE articles SET `{s}_text` = %s "
                            "WHERE pmid = %s", (value, pmid))

        # Retain reference sheets under the latest import.
        cur.execute("SELECT TABLE_NAME AS t FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() "
                    "AND TABLE_NAME LIKE 'ref\\_%'")
        for name in [r["t"] for r in cur.fetchall()]:
            names = [c for c in columns_info(cur, name)
                     if c not in ("row_id", "import_id")]
            if names and "import_id" in columns_info(cur, name):
                cur.execute(f"INSERT INTO `{name}` (import_id, "
                            f"{quoted(names)}) SELECT %s, {quoted(names)} "
                            f"FROM `{name}` WHERE import_id = %s", (new, old))

        cur.execute(f"INSERT INTO `{RUN_TABLE}` (import_id, run_sha256, "
                    "settings) VALUES (%s, %s, %s)",
                    (new, run_sha, json.dumps(settings, ensure_ascii=False)))

        # Validate the import before committing.
        cur.execute("SELECT COUNT(*) AS n FROM mentions "
                    "WHERE last_import_id = %s", (new,))
        if cur.fetchone()["n"] != len(state["mentions"]) + len(
                plan["new_rows"]):
            raise RuntimeError("Mention count mismatch; rolled back.")
        if not author_use_mismatch(cur, new) <= mismatch_before:
            raise RuntimeError("Articles/Mentions author-use disagreement "
                               "would grow; rolled back.")
        if snapshot(cur) != before:
            raise RuntimeError("A manual table would change; rolled back.")
    conn.commit()
    return new


def refresh_views(conn, db):
    import pymysql
    try:
        with conn.cursor(pymysql.cursors.Cursor) as cur:
            db.create_views(cur)
        conn.commit()
    except Exception as error:      # The transaction has already committed.
        conn.rollback()
        print(f"WARNING: views were not refreshed ({error}). The data is "
              "committed; the app does not use the views.")


# =============================================================================
# MAIN
# =============================================================================
def parse_args():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", required=True,
                        help="COPY of the review database (never created).")
    parser.add_argument("--apply", action="store_true",
                        help="Write to MySQL. Without it: read-only.")
    parser.add_argument("--exclude-positive", action="append", default=[],
                        metavar="TOOL NAME",
                        help="Tool name of table.py left out of the "
                             "POSITIVE abstract/other pass (repeatable).")
    parser.add_argument("--workers", type=int,
                        default=max(1, min(6, (os.cpu_count() or 2) - 1)))
    parser.add_argument("--xml-dir", type=Path,
                        help="Exact pmc_xml cache subfolder if needed.")
    parser.add_argument("--output", type=Path,
                        default=PROJECT_DIR /
                        f"fullscope_audit_{date.today():%Y%m%d}.xlsx")
    parser.add_argument("--allow-missing", action="store_true",
                        help="Apply even if some full-text articles are "
                             "missing from the cache.")
    parser.add_argument("--ignore-locks", action="store_true",
                        help="Apply although the app has recent locks.")
    parser.add_argument("--rescan", action="store_true",
                        help="Ignore the cached scan result.")
    return parser.parse_args()


def main():
    args = parse_args()
    if args.workers < 1:
        raise SystemExit("--workers must be at least 1.")
    es.require_original_config()
    excluded = check_excluded(args.exclude_positive)
    full_codes = {t.code for t in full_extra_tools(excluded)}
    print(f"Positive abstract/other pass: {len(full_codes)} tool entries "
          f"(excluded: {', '.join(excluded) or 'none'}).", flush=True)

    # Read the current database state using a short-lived connection.
    conn, db = connect(args.database)
    try:
        with conn.cursor() as cur:
            state = read_state(cur)
    finally:
        conn.close()
    articles = state["articles"]
    eligible = {p: a for p, a in articles.items()
                if a.get("pmc_full_text") == "Yes" and a.get("pmcid")}
    pmcid_of, old_uses, old_denials, studied = build_indices(state)
    keep_all = {articles[p]["pmcid"] for p in state["samples"]
                if p in eligible}
    print(f"Articles in DB: {len(articles):,}; with PMC full text "
          f"(all types): {len(eligible):,}; latest import "
          f"{state['latest']}.", flush=True)

    # Scan cached XML; reuse the preflight scan for --apply when available.
    all_articles = {p: {"pmcid": a["pmcid"]} for p, a in articles.items()}
    folder, paths = es.locate_xml(config.CHECKPOINT_DIR.resolve(),
                                  all_articles, args.xml_dir)
    print(f"PMC XML cache: {folder}", flush=True)
    collected, scan_sig = run_scan(paths, eligible, studied, excluded,
                                   keep_all, args.workers, args.rescan)
    missing = sorted(p for p, a in eligible.items()
                     if a["pmcid"] not in collected)

    # Compare candidates with existing database evidence.
    new_rows, border, audit, flags = classify(eligible, collected,
                                              old_uses, old_denials)
    bad = [r for r in new_rows if r.get("nonuse_pass") != "Yes"
           and r["tool_code"] not in full_codes]
    if bad:
        raise RuntimeError("Positive row with an unexpected tool; stopped.")
    by_pmid = defaultdict(list)
    for row in new_rows:
        by_pmid[row["pmid"]].append(row)

    conn, db = connect(args.database)
    try:
        with conn.cursor() as cur:
            minfo = columns_info(cur, "mentions")
            old_rows, old_mentions = read_affected(
                cur, sorted(by_pmid), state["latest"], state["ainfo"],
                minfo, db)
        assign_keys(new_rows, state, db, limits_of(minfo))
        changes = {p: article_changes(old_rows[p], old_mentions.get(p, []),
                                      rows) for p, rows in by_pmid.items()}

        final = {}
        for pmid, a in eligible.items():
            f = flags.get(pmid, {"new_pos": False, "new_neg": False,
                                 "border": False})
            res = collected.get(a["pmcid"], {})
            was_used = positive(a.get("regex_author_use"))
            old_neg = positive(a.get("regex_negative_declaration_only"))
            final_neg = (positive(changes[pmid]
                                  ["regex_negative_declaration_only"])
                         if pmid in changes else old_neg)
            final[pmid] = {
                "screened": a["pmcid"] in collected, "was_used": was_used,
                "final_use": was_used or f["new_pos"], "final_neg": final_neg,
                "new_candidate": f["new_pos"] and not was_used,
                "additional": f["new_pos"] and was_used,
                "new_neg": f["new_neg"], "new_neg_only": final_neg
                and not old_neg, "border": f["border"],
                "research": a.get("in_main_analysis") == "Yes",
                "n_extra": res.get("n_extra", 0),
                "present": res.get("present", {}),
            }
        tasks = plan_tasks(new_rows, state)
        existing_audit = {(r["pmid"], r["section"], r["tool_code"],
                           canon(r["evidence"])) for r in state["audit"]}
        sample_audit = []
        for row in [*border, *audit]:
            key = (row["pmid"], row["section"], row["tool_code"],
                   canon(row["evidence"]))
            if row["pmid"] in state["samples"] and key not in existing_audit:
                existing_audit.add(key)
                sample_audit.append(row)

        # Generate the audit workbook.
        positives = [r for r in new_rows if r.get("nonuse_pass") != "Yes"]
        negatives = [r for r in new_rows if r.get("nonuse_pass") == "Yes"]
        tool_counts = (pd.DataFrame(positives).groupby("tool_name")
                       .agg(passages=("pmid", "size"),
                            articles=("pmid", "nunique"))
                       .sort_values("articles", ascending=False)
                       .reset_index()
                       if positives else
                       pd.DataFrame(columns=["tool_name", "passages",
                                             "articles"]))
        queued = [{"pmid": p, "article_type": articles[p].get("article_type"),
                   "journal_label": articles[p].get("journal_label"),
                   "query_year": articles[p].get("query_year"),
                   "title": articles[p].get("title"),
                   "author_use_after": yes_no(st["final_use"]),
                   "negative_only_after": yes_no(st["final_neg"]),
                   "new_candidate": yes_no(st["new_candidate"])}
                  for p, st in final.items()
                  if not st["research"] and (st["final_use"]
                                             or st["final_neg"])]
        not_downloaded = [{"pmid": p, "pmcid": a.get("pmcid"),
                           "article_type": a.get("article_type"),
                           "journal_label": a.get("journal_label"),
                           "query_year": a.get("query_year"),
                           "reason": "no PMCID" if not a.get("pmcid")
                           else "no PMC full text returned by NCBI"}
                          for p, a in articles.items() if p not in eligible]
        not_downloaded += [{"pmid": p, "pmcid": articles[p]["pmcid"],
                            "article_type": articles[p].get("article_type"),
                            "journal_label": articles[p].get("journal_label"),
                            "query_year": articles[p].get("query_year"),
                            "reason": "full text in DB but missing from "
                                      "the XML cache"} for p in missing]
        summary = summary_by_type(articles, final)
        readme = [
            "Full-scope screening audit (automated candidates only; "
            "nothing here is manually confirmed).",
            f"Database: {args.database}; latest import {state['latest']}; "
            f"XML cache: {folder}",
            "Abstract and 'other' text were screened for positive use with "
            "all tool entries (named and generic); excluded: "
            + (", ".join(excluded) or "none") + ".",
            "Explicit non-use statements were searched in all ten section "
            "groups. All article types with PMC full text were screened.",
            "New_positive_passages and New_nonuse_passages are what --apply "
            "adds to the database and the review queue.",
            "Borderline_audit = author-use wording about a tool the article "
            "studies; NOT added (same rule as before).",
            "Newly_queued_nonresearch = non-research articles that appear in "
            "the app once REVIEW_ALL_ARTICLE_TYPES = True.",
            "Planned_tasks: already_reviewed = Yes means a part you checked "
            "is reopened for its reviewer with the old answer pre-filled.",
            "Not_downloaded = articles that cannot be screened.",
        ]
        output = write_audit(args.output, {
            "Summary_by_type": summary,
            "New_positive_passages": passage_frame(positives, articles),
            "New_nonuse_passages": passage_frame(negatives, articles),
            "Tools_in_new_positives": tool_counts,
            "Planned_tasks": pd.DataFrame(tasks),
            "Newly_queued_nonresearch": pd.DataFrame(queued),
            "Borderline_audit": passage_frame(border, articles),
            "Sample_audit_mentions": passage_frame(sample_audit, articles),
            "Not_downloaded": pd.DataFrame(not_downloaded),
        }, readme)

        print("\nPer article type:\n" + summary.to_string(index=False))
        print(f"\nNew positive passages: {len(positives):,} in "
              f"{len({r['pmid'] for r in positives}):,} articles")
        print(f"New non-use passages: {len(negatives):,} in "
              f"{len({r['pmid'] for r in negatives}):,} articles")
        print(f"Review tasks: {len(tasks):,} parts "
              f"({sum(t['already_reviewed'] == 'Yes' for t in tasks):,} "
              "already reviewed parts will reopen)")
        print(f"Non-research articles entering the app queue: {len(queued):,}")
        print(f"Full-text articles missing from the cache: {len(missing):,}")
        print(f"Audit workbook: {output}")

        if not args.apply:
            print("\nREAD-ONLY PREFLIGHT. Nothing was written to MySQL. "
                  "Check the workbook, then add --apply.")
            return

        # Apply the import after preflight validation.
        if missing and not args.allow_missing:
            raise SystemExit(f"{len(missing)} full-text articles are missing "
                             "from the cache (see Not_downloaded). Fix the "
                             "cache or use --allow-missing.")
        with conn.cursor() as cur:
            cur.execute("SELECT GET_LOCK(%s, 0) AS got",
                        ("fullscope:" + hashlib.sha256(
                            args.database.encode()).hexdigest()[:40],))
            if cur.fetchone()["got"] != 1:
                raise SystemExit("Another run is in progress.")
            if table_exists(cur, "app_locks") and not args.ignore_locks:
                cur.execute("SELECT COUNT(*) AS n FROM app_locks WHERE "
                            "locked_at > NOW() - INTERVAL %s MINUTE",
                            (LOCK_MINUTES,))
                if cur.fetchone()["n"]:
                    raise SystemExit("The review app has recently opened "
                                     "articles. Stop the app (or wait "
                                     f"{LOCK_MINUTES} min), or use "
                                     "--ignore-locks if it is stopped.")
        if not new_rows and state["prior_runs"]:
            print("Nothing new to add; database unchanged.")
            return
        run_sha = hashlib.sha256(json.dumps(
            {"keys": sorted(r["mention_key"] for r in new_rows),
             "excluded": excluded, "scan": scan_sig,
             "latest": state["latest"]}).encode()).hexdigest()
        with conn.cursor() as cur:
            if table_exists(cur, RUN_TABLE):
                cur.execute(f"SELECT COUNT(*) AS n FROM `{RUN_TABLE}` "
                            "WHERE run_sha256 = %s", (run_sha,))
                if cur.fetchone()["n"]:
                    print("This exact update was already applied.")
                    return

        # Collect missing section text and sections containing new passages.
        relevant = defaultdict(set)
        for m in state["mentions"]:
            if m["counts_as_use"] == "Yes" or m["role_code"] == "R6":
                relevant[str(m["pmid"])].add(m["section"])
        evidence_by_part = defaultdict(list)
        for row in new_rows:
            relevant[row["pmid"]].add(row["section"])
            evidence_by_part[(row["pmid"], row["section"])].append(
                row["evidence"])
        targets = {p for p, st in final.items() if st["screened"]
                   and (st["final_use"] or st["final_neg"])}
        targets |= set(by_pmid)
        with conn.cursor() as cur:
            blanks = blank_text_sections(cur, sorted(targets))
        text_pmids = {p for p in targets if relevant[p] & blanks.get(p, set())}
        text_pmids |= set(by_pmid)
        wanted = {articles[p]["pmcid"] for p in text_pmids
                  if articles[p]["pmcid"] in collected}
        print(f"Reading cached section text for {len(wanted):,} articles "
              "...", flush=True)
        from review_expansion import fetch_texts
        texts = fetch_texts(paths, wanted) if wanted else {}
        for row in new_rows:
            text = texts[articles[row["pmid"]]["pmcid"]].get(row["section"],
                                                             "")
            if canon(row["evidence"]) not in canon(text):
                raise SystemExit(f"Passage not found in cached text: PMID "
                                 f"{row['pmid']}, {row['section']}. "
                                 "Nothing was written.")

        plan = {"new_rows": new_rows, "final": final, "changes": changes,
                "old_rows": {p: old_rows[p] for p in by_pmid},
                "tasks": tasks, "sample_audit": sample_audit,
                "text_pmids": text_pmids,
                "evidence_by_part": evidence_by_part}
        settings = {"excluded_positive": excluded, "scan_signature": scan_sig,
                    "new_positive_rows": len(positives),
                    "new_nonuse_rows": len(negatives),
                    "tasks": len(tasks), "date": date.today().isoformat()}
        new_import = apply_changes(conn, db, state, plan, texts, run_sha,
                                   settings)
        refresh_views(conn, db)
        print(f"\nImport {new_import} committed. All manual tables are "
              "unchanged. Patch app.py and start it with MYSQL_DATABASE="
              f"{args.database}.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    # Import by module name for multiprocessing spawn compatibility.
    import fullscope_update
    fullscope_update.main()