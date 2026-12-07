"""Configuration for article retrieval, screening and analysis.

Screening settings and codebook changes invalidate the screening cache, while
downloaded XML remains reusable.
"""

from __future__ import annotations

import os
from pathlib import Path


# Resolve project paths independently of the working directory.
PROJECT_DIR = Path(__file__).resolve().parent

# =============================================================================
# WHAT TO SCREEN
# =============================================================================
# Publication years included in the PubMed search.
YEARS = [2023, 2024, 2025, 2026]

# Left: label used in the Excel file. Right: NLM journal abbreviation,
# searched with the [ta] field. Put "#" in front of a line to skip a
# journal.
JOURNALS = {
    "BMJ": "BMJ",
    "JAMA Network Open": "JAMA Netw Open",
    "Nature Medicine": "Nat Med",
    "PLOS Medicine": "PLoS Med",
    "BMC Medicine": "BMC Med",
    "BMJ Open": "BMJ Open",
    "Signal Transduction and Targeted Therapy":
        "Signal Transduct Target Ther",
    "Nature": "Nature",
    "Nature Communications": "Nat Commun",
    "Communications Biology": "Commun Biol",
}

# Section keys supported by the extraction rules:
#   methods: Methods, study design and statistical analysis
#   declarations: Dedicated AI-use statements
#   coi: Competing interests and financial disclosures
#   acknowledgements: Acknowledgements and JAMA Additional Contributions
#   author_contributions: Author contributions and contributorship
#   funding: Funding and role of the funder
#   data_availability: Data and code availability
#   figure_legends: Figure and table captions
#   abstract: Abstract and keywords
#   title: Article title
#   other: Remaining article text
#
# The initial screen uses eight section groups. Each has separate presence,
# mention, author-use and evidence columns; the supplementary passes extend
# coverage to the abstract and remaining text.
SECTIONS_TO_SCREEN = [
    "declarations",
    "acknowledgements",
    "coi",
    "methods",
    "author_contributions",
    "funding",
    "data_availability",
    "figure_legends",
]

# Enabled tool families. Names must match TOOLS in table.py; disabling a family
# excludes its model variants as well.
TOOLS_TO_SEARCH = [
    # Chatbots and large language models
    "ChatGPT",
    "OpenAI GPT and o-series models",
    "Microsoft Copilot",
    "Gemini",
    "Claude",
    "Perplexity",
    "Grok",
    "DeepSeek",
    "Qwen",
    "Llama",
    "Mistral",
    "Gemma",
    "PaLM and LaMDA",
    "Meta AI and Muse",
    "Amazon Nova, Titan and Amazon Q",
    "Other chatbots and models",
    "Kimi",
    "GLM and ChatGLM",
    "Doubao and ByteDance Seed",
    "ERNIE",
    "Hunyuan and Yuanbao",
    "MiniMax",
    "Other open-weight models",
    "Poe and HuggingChat",
    "Other chatbots",
    # Medical and clinical AI
    "OpenEvidence",
    "Med-PaLM, Med-Gemini and AMIE",
    "Other medical language models",
    "Clinical AI assistants and ambient scribes",
    # Literature search and systematic reviews
    "Elicit",
    "Consensus",
    "SciSpace",
    "scite",
    "NotebookLM",
    "Other AI reading and search tools",
    "ASReview",
    "Review software with AI features",
    # Writing and language editing
    "Grammarly",
    "QuillBot",
    "Paperpal",
    "Writefull",
    "Trinka",
    "Wordtune",
    "Other writing assistants",
    "AI tools of editing services",
    # Translation
    "DeepL",
    "Google Translate",
    "Microsoft Translator",
    "Other machine translation",
    # Speech
    "Whisper",
    "Otter.ai",
    "Other transcription software",
    "Zoom and Teams transcription",
    "Text-to-speech and voice tools",
    # Coding, data analysis and platforms
    "GitHub Copilot",
    "Cursor",
    "Coding agents",
    "Other coding assistants",
    "AI data-analysis assistants",
    "Qualitative-analysis software with AI",
    "LLM platforms and frameworks",
    # Images and video
    "OpenAI images and video",
    "Midjourney",
    "Stable Diffusion",
    "Adobe Firefly",
    "Google images and video",
    "Other image and video generators",
    # General terms (no product named)
    "Generative AI (generic)",
    "Large language model (generic)",
    "Chatbot (generic)",
    "AI (bare term)",
    "AI use in disclosures (generic)",
    "Machine translation (generic)",
    "Speech-to-text (generic)",
    "AI image generation (generic)",
    "Model named only by its company",
    # Financial ties (Competing interests and Funding only)
    "AI company (financial tie)",
]

# Maximum articles per publication year. None retains all eligible records;
# a numeric limit enables reproducible sampling across journals.
MAX_ARTICLES_PER_YEAR: int | None = None
RANDOM_SEED = 2026

# Section text retained in the workbook:
#   sections_with_hits: Only sections with AI mentions
#   with_hits: All screened sections of articles with AI mentions
#   all: All screened sections of all articles
#   none: No section text
# Long sections are split across consecutive Excel columns.
SAVE_SECTION_TEXT = "with_hits"

# Context retained for oversight coding. Dedicated AI declarations retain the
# complete statement.
OVERSIGHT_WINDOW_SENTENCES = 2


# =============================================================================
# PUBMED / NCBI
# =============================================================================
# NCBI credentials may be supplied through environment variables.
NCBI_EMAIL = os.getenv("NCBI_EMAIL", "your.email@example.com")
NCBI_API_KEY = os.getenv("NCBI_API_KEY", "")
NCBI_TOOL = "pubmed_ai_audit"

# Records whose full text is in the PMC Open Access subset.
OA_FILTER = '"pubmed pmc open access"[filter]'

# PubMed entry-date cutoff (YYYY/MM/DD), independent of publication date.
# None queries the live index without an entry-date restriction.
PUBMED_ENTRY_DATE_CUTOFF: str | None = "2026/11/08"


# =============================================================================
# FILES AND TECHNICAL TWEAKS
# =============================================================================
# Raw screening workbook.
OUTPUT_FILE = PROJECT_DIR / f"ai_use_screen_{min(YEARS)}_{max(YEARS)}.xlsx"
# Enriched analysis workbook.
ANALYSIS_FILE = OUTPUT_FILE.with_name(
    f"ai_use_analysis_{min(YEARS)}_{max(YEARS)}.xlsx"
)

# Persistent download and screening checkpoints.
CHECKPOINT_DIR = PROJECT_DIR / "pubmed_ai_checkpoints"

# Records per request to PubMed and to PMC.
PUBMED_BATCH_SIZE = 200
PMC_BATCH_SIZE = 20

# Concurrent PMC download workers; request starts are rate-limited in
# pubmed.py.
PMC_MAX_WORKERS = int(
    os.getenv("PMC_MAX_WORKERS", "8" if NCBI_API_KEY else "4")
)

# Maximum length of an evidence sentence in the per-section columns.
EVIDENCE_LENGTH = 1_000

# Excel text limit per column, below the 32,767-character cell limit.
EXCEL_CELL_LIMIT = 32_000
# Review-stage sample sizes; historical MySQL samples are not modified by
# screening.
REVIEW_RANDOM_SAMPLE_SIZES = {
    "no_ai": 100,
    "mentioned": 100,
    "mixed": 100,
}

# Reuse eligible legacy no-mention sample members; False requests a fresh
# sample of 100.
REUSE_LEGACY_NO_AI_SAMPLE = True
