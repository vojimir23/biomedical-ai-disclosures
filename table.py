r"""Codebook and regular expressions for automated AI-disclosure screening.

Defines section groups, tool families, role and tense codes, detailed purpose
and human-oversight cues, negation rules, named-use constraints and article
types. Stable identifiers (S, T, R, E, W, H and related codes) link the
screening and analysis outputs.

Tool configuration is maintained in TOOLS_TO_SEARCH in config.py. New tool
entries require unique codes and names; retired codes must not be reused.
Screening fingerprints include this file, so edits invalidate cached screening
results but not the downloaded XML.

Matching is case-insensitive unless case_sensitive is enabled. Version patterns
support numeric variants without enumerating individual releases. Strict
patterns apply throughout eligible sections; relaxed and bare-name patterns are
restricted by section and contextual safeguards. Exclusion patterns reject
ambiguous non-AI matches. Classification cues are evaluated after tool names
have been masked as [AI].
"""

from __future__ import annotations

from dataclasses import dataclass


# =============================================================================
# SECTIONS OF A PAPER
# =============================================================================
@dataclass(frozen=True)
class Section:
    """Article section definition.

    key: Configuration key and workbook column prefix.
    code: Stable section identifier.
    label: Display label.
    tier: Section-level evidence strength (1: author-use context; 2: explicit
    use required; 3: context only).
    heading: Regular expression for the normalised section heading.
    jats_type: Regular expression for JATS type attributes.
    """

    key: str
    code: str
    label: str
    tier: int
    heading: str = ""
    jats_type: str = ""


# First matching section wins. AI declarations precede competing interests;
# acknowledgements precede author contributions to recognise JAMA Additional
# Contributions.
SECTIONS = [
    Section(
        "declarations", "S01", "AI declaration", 1,
        heading=(
            r"^(?:(?:the\s+)?authors?\s+)?"
            r"(?:(?:declarations?|statements?|disclosures?"
            r"|transparency\s+statements?)\s+"
            r"(?:of|on|about|regarding|for)\s+(?:the\s+)?(?:use\s+of\s+)?"
            r"|(?:the\s+)?use\s+of\s+)"
            r"(?:generative\s+)?(?:ai|artificial intelligence"
            r"|large language models?|llms?|chatgpt)\b"
            r"|^(?:generative\s+)?(?:ai|artificial intelligence|llms?"
            r"|large language models?|chatgpt)(?:\s*\((?:gen)?ai\))?"
            r"(?:\s+and\s+ai)?(?:[- ]assisted\s+(?:technolog\w*|tools?))?"
            r"(?:\s+(?:tools?|technolog(?:y|ies)))?"
            r"(?:\s+(?:use|usage|statement|disclosure|declaration)s?\b"
            r"|\s+in\s+(?:the\s+)?(?:scientific\s+)?writing)"
            r"|^(?:generative\s+)?ai\s+and\s+ai[- ]assisted\s+technolog"
        ),
        jats_type=r"(?:^|[-_ ])(?:ai|genai|generative)(?:$|[-_ ])",
    ),
    Section(
        "acknowledgements", "S02", "Acknowledgements", 1,
        heading=r"acknowledg|additional contributions",
        jats_type=r"^ack",
    ),
    Section(
        "funding", "S07", "Funding", 2,
        heading=(
            r"^funding|^sources? of funding|financial support"
            r"|role of the funder"
        ),
        jats_type=r"funding|financial-disclosure|financial-support",
    ),
    Section(
        "coi", "S06", "Competing interests", 2,
        heading=(
            r"competing (?:financial )?interests?|conflicts? of interests?"
            r"|declarations? of interests?|duality of interests?"
            r"|financial disclosures?|^disclosures?$|disclosure statement"
            r"|disclosures? of (?:potential )?conflicts?"
            r"|potential conflicts?"
        ),
        jats_type=r"conflict|competing|coi",
    ),
    Section(
        "author_contributions", "S04", "Author contributions", 1,
        heading=(
            r"\bcontribut(?:ions?|ors?|orship)\b"
            r"(?!\s+(?:of|to|from)\s+(?!(?:the\s+)?authors?\b))"
            r"|credit (?:taxonomy|author)"
        ),
        jats_type=r"^con$|contrib",
    ),
    Section(
        "data_availability", "S05", "Data / code availability", 2,
        heading=(
            r"(?:data|code|software|materials?)(?:\s+and\s+\w+)?\s+"
            r"(?:availability|sharing|access)|availability of data"
        ),
        jats_type=r"data-availability|data_availability|code-availability",
    ),
    Section(
        "methods", "S03", "Methods", 1,
        heading=(
            r"^(?:[\divx]+\.?\s+)?(?:(?:materials?|patients?|participants?"
            r"|subjects?|data|(?:research\s+)?design)\s+and\s+|online\s+"
            r"|star\s+|experimental\s+"
            r"|study\s+|research\s+)?(?:methods?|methodology)\b"
            r"|^(?:[\divx]+\.?\s+)?(?:experimental\s+(?:procedures?|section"
            r"|design|model)|statistical\s+analys[ie]s|data\s+analys[ie]s"
            r"|study\s+design|study\s+protocol)\b"
        ),
        jats_type=r"method",
    ),
    # Classified by XML location rather than heading.
    Section("title", "S09", "Title", 3),
    Section("abstract", "S09", "Abstract", 3),
    Section("figure_legends", "S08", "Figure and table legends", 2),
    # Remaining article text, including introduction, results and discussion.
    Section("other", "S10", "Other sections", 3),
]

SECTION_KEYS = [section.key for section in SECTIONS]

# Restrict generic AI terms to disclosure-related sections, including general
# Disclosures headings classified as competing interests.
GENERIC_TERM_SECTIONS = (
    "methods", "declarations", "acknowledgements", "author_contributions",
    "data_availability", "figure_legends", "coi",
)
# Restrict bare AI to reduce matches on author initials and biomedical
# abbreviations such as aromatase inhibitor.
BARE_AI_SECTIONS = ("declarations", "acknowledgements")
# Sections where author use is the default interpretation unless other role
# cues apply.
DISCLOSURE_SECTIONS = (
    "declarations", "acknowledgements", "author_contributions",
)
# Formal disclosure sections used in article-level use-location summaries.
STATEMENT_SECTIONS = (
    "declarations", "acknowledgements", "coi", "author_contributions",
    "funding", "data_availability",
)
# Sections eligible for financial-tie classification.
FINANCIAL_SECTIONS = ("coi", "funding")
# Sections eligible for relaxed tool matching.
RELAXED_SECTIONS = ("declarations",)
# Sections eligible for bare product-name matching under the named-use rules.
NAMED_SECTIONS = (
    "methods", "acknowledgements", "author_contributions",
    "data_availability", "figure_legends", "coi",
)

# Exclude specified back-matter headings from implicit AI-declaration
# detection.
NOT_A_DECLARATION = (
       r"abbreviation|glossary|supplement|additional files?|appendi(?:x|ces)"
    r"|prompts?"
    r"|reporting summary|reference|ethic|consent|data|peer review"
    r"|^e(?:table|figure|appendix|methods?|results|references|box)s?\b"
)


# =============================================================================
# AI TOOLS
# =============================================================================
CHATBOT = "Chatbot / general LLM"
OPEN_LLM = "Open-weight LLM"
MEDICAL = "Medical / clinical AI"
LITERATURE = "Literature / review tool"
WRITING = "Writing assistant"
TRANSLATION = "Machine translation"
SPEECH = "Speech and voice"
CODING = "Coding assistant"
DATA_ANALYSIS = "Data / qualitative analysis assistant"
PLATFORM = "LLM platform / framework"
IMAGE = "Image / video generation"
GENERIC = "Generic term (no product named)"
COMPANY = "AI company (financial ties)"

PROPRIETARY = "Proprietary"
OPEN_WEIGHT = "Open-weight"
OPEN_SOURCE = "Open-source"
NOT_APPLICABLE = "-"


@dataclass(frozen=True)
class Tool:
    """AI tool family, product or generic term.

    code: Stable tool identifier.
    name: Workbook label and configuration name.
    vendor: Developer or provider.
    category: Codebook tool category.
    pattern: Primary tool-matching regular expression.
    relaxed: Alternative pattern restricted to RELAXED_SECTIONS.
    access: Access or licensing category.
    generative: Generative AI classification flag.
    case_sensitive: Whether matching is case-sensitive.
    sections: Eligible section keys; empty means unrestricted.
    note: Rationale or context for the entry.
    exclude: Sentence-level pattern that rejects a match.
    context: Required sentence-level context pattern.
    named: Bare product name eligible under NAMED_SECTIONS rules.
    name_exclude: Nearby non-AI matches excluded from named and relaxed
    matching.
    named_context: Additional product-specific disambiguation cues.
    named_needs_ai: Require AI terminology or named_context; purpose cues alone
    are insufficient.
    """

    code: str
    name: str
    vendor: str
    category: str
    pattern: str
    relaxed: str = ""
    access: str = PROPRIETARY
    generative: bool = True
    case_sensitive: bool = False
    sections: tuple[str, ...] = ()
    note: str = ""
    exclude: str = ""
    context: str = ""
    named: str = ""
    name_exclude: str = ""
    named_context: str = ""
    named_needs_ai: bool = False


TOOLS = [
    # OpenAI
    Tool(
        "T01", "ChatGPT", "OpenAI", CHATBOT,
        pattern=(
            r"\bchatgpt\s+(?:plus|pro|team|enterprise|edu|search"
            r"|deep\s+research|agent|atlas|app)\b"
            r"|\bchat[- ]?gpt(?:[- ]?(?:\d+(?:\.\d+)?o?|o\d)"
            r"(?:[- ]?(?:turbo|mini|nano|plus|pro|thinking|instant))*)?\b"
            r"|\bchat[- ]?gtp\b"
            r"|\bchatgpt\.com\b|\bchat\.openai\.com\b"
            r"|\bchat\s+generative\s+pre-?trained\s+transformer\b"
        ),
        note="Any ChatGPT version (ChatGPT-4, -4o, -5.1, ...) and plan, "
             "and the common misspelling 'ChatGTP'.",
    ),
    Tool(
        "T02", "OpenAI GPT and o-series models", "OpenAI", CHATBOT,
        pattern=(
            r"\bgpt[- ]?[3-9](?:\.\d+)?(?:[- ]?(?:o|omni|turbo|v|vision"
            r"|mini|nano|pro|codex|thinking|chat|instant|realtime|audio"
            r"|preview|32k|16k|\d{4}))*\b"
            r"|\bopenai\S*\s+o[1-9](?:[- ](?:mini|pro|preview|high"
            r"|low))*\b"
            r"|(?-i:\bo[1-9])(?:[- ](?:mini|pro|preview))+"
            r"(?:[- ](?:high|low))?\b"
            r"|(?-i:\bo[1-9]\b)(?=[^.]{0,40}\bopenai\b)"
            r"|\btext-davinci-00\d\b|\binstructgpt\b"
            r"|\btext-embedding-(?:ada-002|3-(?:small|large))\b"
            r"|\b(?:azure\s+)?openai(?:['\u2019]s)?\s+(?:api|service"
            r"|playground|platform|assistants?\s+api|models?|llms?"
            r"|language\s+models?|reasoning\s+models?)\b"
            r"|\bgenerative\s+pre-?trained\s+transformers?\b"
            r"|\bgpts?\b(?![- ]?(?:\d|j\b|neo|oss|image))"
            r"(?=[^.]{0,60}\b(?:openai|chatbots?|language\s+models?"
            r"|llms?)\b)"
        ),
        note="GPT-3 to GPT-9 with any decimal and suffix, o1/o3/o4 "
             "models and API names. Plain 'GPT' is also an enzyme "
             "(alanine aminotransferase), so OpenAI or an LLM must be "
             "named nearby.",
    ),
    Tool(
        "T80", "OpenAI images and video", "OpenAI", IMAGE,
        pattern=(
            r"\bdall[-\u00b7 ]e(?:[- ]?[23])?\b|\bdalle[- ]?[23]\b"
            r"|(?-i:\bDALLE\b)"
            r"|\bgpt[- ]image(?:[- ]\d(?:\.\d)?)?\b"
            r"|\bopenai(?:['\u2019]s)?\s+sora\b"
            r"|\bsora(?:[- ]?2)?\b(?=[^.]{0,60}\b(?:openai"
            r"|video\s+generat\w*|text-to-video)\b)"
        ),
        note="DALL-E 2/3, GPT Image and Sora. 'Sora' alone is a name, so "
             "OpenAI or video generation must be mentioned.",
    ),
    Tool(
        "T60", "Whisper", "OpenAI", SPEECH,
        pattern=(
            r"\bopenai(?:['\u2019]s)?\s+whisper\b"
            r"|\bwhisper[- ](?:large|medium|small|base|tiny|turbo|v\d)"
            r"(?:[- ]v\d)?\b|\bwhisperx\b|\bmacwhisper\b"
            r"|\bwhisper\b(?=\s*\(\s*(?:openai|v\d|large|medium|small"
            r"|base|tiny|turbo)"
            r"|[^.]{0,50}\b(?:openai|automatic\s+speech\s+recognition"
            r"|asr\s+models?|speech[- ]to[- ]text)\b)"
        ),
        relaxed=r"\bwhisper\b",
        access=OPEN_SOURCE, generative=False,
        named=r"(?-i:\bWhisper\b)",
        name_exclude=(
            r"\bwhisper(?:ed|ing|s)\b"
            r"|\bwhisper(?:ed)?\s+(?:tests?|voice|speech|words?)\b"
            r"|\bforced\s+whisper"
        ),
        named_context=(
            r"\btranscri\w*|\bspeech\b|\baudio\b|\brecordings?\b"
            r"|\binterviews?\b|\bdictat\w*|\basr\b"
        ),
        note="'whisper' alone is an ordinary word (and the Whisper test "
             "of hearing). 'Whisper (OpenAI)' and 'transcribed using "
             "Whisper' count.",
    ),

    # Microsoft
    Tool(
        "T03", "Microsoft Copilot", "Microsoft", CHATBOT,
        pattern=(
            r"\bmicrosoft\s+(?:365\s+)?copilot\b"
            r"|\bcopilot\.microsoft\.com\b"
            r"|(?<!github )(?<!dax )(?<!dragon )(?-i:\bCopilot)\s+(?:pro"
            r"|studio|chat)\b"
            r"|(?<!github )(?<!dax )(?<!dragon )(?-i:\bCopilot\b)"
            r"(?=[^.]{0,60}\b(?:microsoft|bing|windows|edge)\b)"
            r"|\bbing\s+(?:chat|ai|copilot)\b|(?-i:\b[Nn]ew\s+Bing\b)"
        ),
        relaxed=r"(?<!github )(?<!dax )(?<!dragon )(?-i:\bCopilot\b)",
        named=r"(?<!github )(?<!dax )(?<!dragon )(?-i:\bCopilot\b)",
        name_exclude=(
            r"(?-i:\b(?!(?:GitHub|Github|Microsoft|Bing|Windows|Office)\b)"
            r"[A-Z][a-z]+[A-Z][A-Za-z]*\s+Copilot\b)"
            r"|\bcopilot\s+(?:trial|study)\b"
        ),
        note="GitHub Copilot (T70) and DAX/Dragon Copilot (T23) are "
             "counted separately. A bare 'Copilot' needs Microsoft/Bing "
             "nearby or a clear use as a tool, because many products are "
             "called '<Name> Copilot' (SafeTraffic Copilot, ...). Includes "
             "'New Bing'.",
    ),

    # Google
    Tool(
        "T04", "Gemini", "Google", CHATBOT,
        pattern=(
            r"\bgemini[- ]?(?:\d\.\d|\d[- ](?:pro|ultra|nano|flash|argon|carbon"
            r"|advanced|deep)|pro|ultra|nano|flash|advanced"
            r"|deep\s+research|live)"
            r"(?:[- ](?:pro|ultra|nano|flash|lite|advanced|experimental"
            r"|exp|deep\s+think|thinking|image|live|preview))*\b"
            r"|\bgemini[- ]?[1-9](?:\.\d)?\b(?=[^.]{0,60}\b(?:google"
            r"|deepmind|llms?|language\s+models?|chatbots?|ai)\b)"
            r"|\bgemini\s+(?:app|for\s+(?:google\s+)?workspace"
            r"|in\s+(?:google\s+)?(?:docs|workspace|gmail|sheets"
            r"|drive))\b"
            r"|\bgemini\.google\.com\b|\bduet\s+ai\b"
            r"|\bgoogle\s+ai\s+studio\b"
            r"|\b(?:google|deepmind)(?:['\u2019]s)?\s+gemini\b"
            r"|\bgemini\b(?=[^.]{0,60}\b(?:google|deepmind|alphabet)\b)"
            r"|\bgoogle(?:['\u2019]s)?\s+bard\b"
            r"|\bbard\b(?=[^.]{0,60}\bgoogle\b)"
        ),
        relaxed=r"\bgemini\b|\bbard\b",
        named=r"(?-i:\bGemini\b|\bBard\b)",
        name_exclude=(
            r"\b(?:philips|pet|ct|spect|mri|scanners?|cameras?|tf|gxl"
            r"|telescopes?|observatory|constellation|zodiac|trials?"
            r"|surgical|ultrasound|spacecraft|nasa|zeiss|sem|microscop\w*"
            r"|columns?|c18|phenomenex|fbs|fetal\s+bovine|bio-?products"
            r"|hplc|lidar|plate\s+reader|spectra\s?max|iraf|dragons"
            r"|noirlab|astronom\w*|gmos)\b"
            r"|(?-i:\bBard\s+(?:College|et\s+al|[A-Z][a-z]+|[A-Z]\.))"
            r"|\b(?:catheters?|drains?|stents?|mesh|needles?|biops\w*"
            r"|murray\s+hill|becton|dickinson|c\.\s?r\.)\b"

        ),
        note="Includes Bard (old name), Duet AI, Google AI Studio and "
             "Gemini in Workspace. GEMINI 1-3 are clinical trials and "
             "Gemini is a PET/CT scanner (Philips), so a decimal version, "
             "a tier (Pro, Flash, ...), Google, or a clear use as a tool is "
             "required.",
    ),
    Tool(
        "T12", "Gemma", "Google", OPEN_LLM,
        pattern=(
            r"\b(?:med|code|pali|shield|tx|data|recurrent|t5)gemma\b"
            r"(?:[- ]?(?:\d+(?:\.\d+)?[bm]|\d(?:\.\d)?n?|e\d+b|it|pt"
            r"|instruct|chat)\b)*"
            r"|\bgemma[- ]?[1-9](?:\.\d)?n?\b(?:[- ]?(?:\d+(?:\.\d+)?[bm]"
            r"|e\d+b|it|pt|instruct|chat)\b)*"
            r"|\bgemma[- ]\d+(?:\.\d+)?[bm]\b(?:[- ]?(?:it|pt|instruct"
            r"|chat)\b)*"
            r"|\bgoogle(?:['\u2019]s)?\s+gemma\b"
            r"|\bgemma\b(?=[^.]{0,60}\b(?:google|deepmind|llms?"
            r"|language\s+models?)\b)"
        ),
        relaxed=r"\bgemma\b",
        access=OPEN_WEIGHT,
        exclude=(
            r"^(?!.*\b(?:google|deepmind|llms?|language\s+models?"
            r"|chatbots?|generative|prompt\w*|(?:med|code|pali|tx)gemma"
            r"|gemma[- ]?[1-9](?:\.\d)?n?|gemma[- ]\d+(?:\.\d+)?b)\b)"
            r".*\b(?:gwas|genome[- ]wide|snps?|single[- ]nucleotide"
            r"|kinship|mixed[- ]models?|lmms?|association\s+(?:analys[ie]s"
            r"|tests?|testing|stud(?:y|ies)|mapping)|genotyp\w*"
            r"|phenotyp\w*|heritabilit\w*|e?qtls?|loci|locus|polygenic"
            r"|genetic\s+association\w*)\b"
        ),
        named=r"(?-i:\bGemma\b)",
        name_exclude=(
            r"(?-i:\bGemma\s+[A-Z][a-z]+)"
            r"|(?-i:\b(?:Dr|Prof|Ms|Mrs|Miss)\.?\s+Gemma\b)"
        ),
        note="Gemma 1-3 (2B, 7B, 9B, 27B, 3n), MedGemma, CodeGemma, "
             "PaliGemma and TxGemma. GEMMA (Genome-wide Efficient Mixed "
             "Model Association, versions 0.9x) is GWAS software: a "
             "version must start with 1-9, and sentences about GWAS, SNPs "
             "or mixed models are skipped unless Google or a language "
             "model is named. Gemma is also a first name.",
    ),
    Tool(
        "T16", "PaLM and LaMDA", "Google", CHATBOT,
        pattern=(
            r"(?<!Med-)\bPaLM(?:[- ]?(?:2|E))?\b|\bFlan-PaLM\b|\bLaMDA\b"
            r"|(?i:\bpathways\s+language\s+model\b)"
        ),
        case_sensitive=True,
        note="Case-sensitive, so 'palm' (hand) and 'PALM' (microscopy) "
             "are not matched.",
    ),
    Tool(
        "T85", "Google images and video", "Google", IMAGE,
        pattern=(
            r"\bnano[- ]banana(?:\s+pro)?\b|\bgoogle\s+imagen\b"
            r"|\bimagen[- ]?\d(?:\.\d)?\b|\bgoogle\s+veo\b"
            r"|\bveo[- ]?\d(?:\.\d)?\b|\bimagefx\b|\bgoogle\s+whisk\b"
        ),
        note="Imagen, Veo, Nano Banana (Gemini image model), ImageFX.",
    ),

    # Anthropic
    Tool(
        "T05", "Claude", "Anthropic", CHATBOT,
        pattern=(
            r"\bclaude[- ]?(?:\d(?:\.\d)?|instant|opus|sonnet|haiku"
            r"|fable|mythos|duet)(?:[- ](?:\d(?:\.\d)?|opus|sonnet|haiku"
            r"|instant|fable|mythos|duet))*\b"
            r"|\bclaude\s+(?:pro|max|team|enterprise|desktop|app)\b"
            r"|\bclaude\s+ai\b|\bclaude\.ai\b"
            r"|\banthropic(?:['\u2019]s)?\s+claude\b"
            r"|\bclaude\b(?=[^.]{0,60}\banthropic\b)"
        ),
        relaxed=r"\bclaude\b",
        named=r"(?-i:\bClaude\b)",
        name_exclude=(
            r"(?-i:\b(?:Dr|Prof|Professor|Mr|Mrs|Ms|Mme|Saint|St|Jean"
            r"|Pierre)\.?\s+Claude\b)"
            r"|(?-i:\bClaude\s+(?!(?:Sonnet|Opus|Haiku|Instant|Code|Pro"
            r"|Max|Team|Enterprise|Desktop|App|Chat|AI|Fable|Mythos)\b)"
            r"[A-Z][a-z\u00e0-\u00ff'\-]+)"
            r"|(?-i:\bClaude\s+[A-Z]\.)"
            r"|(?-i:\b[A-Z][a-z]+-Claude\b)"
        ),
        note="Any version, tier (Opus, Sonnet, Haiku, ...) and plan (Pro, "
             "Max, Team). Also a first name (Claude Shannon, Claude "
             "Bernard), so a version, a tier, Anthropic, or a clear use as "
             "a tool is required.",
    ),

    # Meta
    Tool(
        "T10", "Llama", "Meta", OPEN_LLM,
        pattern=(
            r"\bcode\s?llama(?:[- ]?\d(?:\.\d)?)?(?:[- ](?:\d+b|instruct"
            r"|python|hf))*\b"
            r"|\bllama[- ]?\d+(?:\.\d+)?b\b"
            r"|\bllama[- ]?\d(?:\.\d)?(?:[- ](?:\d+b|instruct|chat|scout"
            r"|maverick|behemoth|vision|guard|hf))+\b"
            r"|\bllama(?:-|(?=\d))\d(?:\.\d)?\b"
            r"|\bllama[- ]?\d\.\d\b"
            r"|\bllama\s\d\b(?![^.]{0,80}\b(?:immuni[sz]\w*|nanobod\w*"
            r"|vhhs?|camelids?|alpacas?|serum|sera|blood|antibod\w*"
            r"|animals?)\b)"
            r"|\bmeta(?:['\u2019]s)?[- ]llama(?:[- ]?\d(?:\.\d)?"
            r"(?:[- ](?:\d+b|instruct|chat|scout|maverick|vision))*)?\b"
            r"|\bllama\s+guard\b"
            r"|\bllama\b(?=[^.]{0,60}\b(?:meta(?![- ]?analy)"
            r"|language\s+models?|llms?)\b)"
        ),
        relaxed=r"\bllama\b",
        access=OPEN_WEIGHT,
        named=r"(?-i:\bLlama\b|\bLLaMA\b)",
        name_exclude=(
            r"\b(?:immuni[sz]\w*|nanobod\w*|vhhs?|camelids?|alpacas?"
            r"|serum|sera|antibod\w*|animals?|farm\w*|wool)\b"
        ),
        note="Llama 1-4, Code Llama, Llama Guard. Llamas and llama "
             "nanobodies are common in biology, so a version or LLM "
             "context is required.",
    ),
    Tool(
        "T17", "Meta AI and Muse", "Meta", CHATBOT,
        pattern=(
            r"\bmeta\s+ai\s+(?:assistant|chatbot|app)\b"
            r"|\bmeta\s+ai\b(?=[^.]{0,60}\b(?:chatbot|assistant"
            r"|whatsapp|messenger)\b)"
            r"|\bmuse\s+(?:spark|glimmer|wonder)(?:[- ]?\d(?:\.\d)?)?\b"
            r"|\bmeta(?:['\u2019]s)?\s+muse\b"
        ),
        relaxed=r"\bmeta\s+ai\b",
        note="Meta AI assistant and Meta's Muse models (Muse Spark, Muse "
             "Glimmer). 'Meta AI' is also Meta's research lab; context "
             "is required.",
    ),

    # Other large language models
    Tool(
        "T06", "Perplexity", "Perplexity AI", CHATBOT,
        pattern=(
            r"\bperplexity(?:\.ai|\s+ai|\s+pro|\s+labs)\b"
            r"|\bperplexity\s+(?:deep\s+research|comet|sonar"
            r"|assistant)\b"
            r"|\bpplx(?:-api|\s+api)\b"
            r"|\bperplexity\b(?=[^.]{0,60}\b(?:search\s+engine"
            r"|answer\s+engine|chatbots?|sonar)\b)"
            r"|\bsonar\b(?=[^.]{0,40}\bperplexity\b)"
        ),
        relaxed=r"\bperplexity\b",
        named=r"(?-i:\bPerplexity\b)",
        name_exclude=(
            r"\bt-?sne\b|\btsne\b|\bumap\b|\bembedding\w*"
            r"|\bperplexity\s*(?:=|of\s+\d|values?|parameters?|scores?"
            r"|was\s+set|was\s+computed|was\s+calculated|metrics?)"
            r"|\b(?:low|lower|high|higher|mean|average|validation|test"
            r"|model)\s+perplexity\b|\bppl\b|\bcross[- ]entropy\b"
            r"|\bbits?\s+per\b"
        ),
        note="Perplexity is also a t-SNE setting and a model metric "
             "(usually lowercase), so the capitalised name must be used "
             "as a tool, or 'Perplexity AI', '.ai', Pro, ... must be "
             "written.",
    ),
    Tool(
        "T07", "Grok", "xAI", CHATBOT,
        pattern=(
            r"\bgrok[- ]?\d(?:\.\d)?(?:[- ](?:mini|heavy|fast))?\b"
            r"|\bgrok\b(?=[^.]{0,60}\bx\.?ai\b)"
            r"|\bx\.?ai(?:['\u2019]s)?\s+grok\b"
        ),
        relaxed=r"\bgrok\b",
        named=r"(?-i:\bGrok\b)",
    ),
    Tool(
        "T08", "DeepSeek", "DeepSeek", OPEN_LLM,
        pattern=(
            r"\bdeep[- ]?seek(?:[- ]?(?:v\d(?:\.\d+)?|r\d(?:\.\d)?|coder"
            r"|chat|janus|vl\d?|math|prover|llm|reasoner|distill|ocr"
            r"|flash|pro|lite|terminus|exp|moe|base|instruct|\d{4}"
            r"|\d+(?:\.\d+)?b|(?:qwen|llama)(?:[- ]?\d+(?:\.\d+)?)?))*\b"
            r"|\bjanus[- ]pro\b(?=[^.]{0,60}\bdeep[- ]?seek\b)"
        ),
        access=OPEN_WEIGHT,
        note="All DeepSeek models: V2 to V4.x (Flash, Pro, Exp), R1 and "
             "its distilled versions (DeepSeek-R1-Distill-Qwen-32B counts "
             "once, as DeepSeek), Coder, VL, Math, Prover, Janus, OCR.",
    ),
    Tool(
        "T09", "Qwen", "Alibaba", OPEN_LLM,
        pattern=(
            r"\bqwen(?:[- ]?\d+(?:\.\d+)?)?(?:[- ]?(?:\d+(?:\.\d+)?b"
            r"|a\d+(?:\.\d+)?b|max|plus|turbo|flash|vl|coder|audio|omni"
            r"|image|math|instruct|chat|long|thinking|preview|next"
            r"|embedding|reranker|guard|mt|asr|tts|\d{4}))*\b"
            r"|\bqwq(?:[- ]?\d+b)?(?:[- ](?:preview|plus))?\b"
            r"|\bqvq(?:[- ]?\d+b)?(?:[- ](?:max|preview))?\b"
            r"|\btongyi\s+(?:qianwen|app)\b"
            r"|\btongyi\b(?=[^.]{0,60}\b(?:alibaba|qwen|llms?"
            r"|language\s+models?|chatbots?|ai)\b)"
            r"|\b(?:alibaba|aliyun)(?:\s+cloud)?(?:['\u2019]s)?\s+"
            r"(?:qwen|tongyi|bailian|model\s+studio)\b"
            r"|\bquark\s+ai\b"
        ),
        access=OPEN_WEIGHT,
        note="Qwen 1 to 3.x and later, with or without a space (Qwen2.5, "
             "Qwen 2.5, Qwen3-235B-A22B, Qwen3.6-Plus), QwQ, QVQ, Tongyi "
             "Qianwen and the Quark app. Some versions (Qwen-Max, -Plus) "
             "are only available through an API.",
    ),
    Tool(
        "T11", "Mistral", "Mistral AI", OPEN_LLM,
        pattern=(
            r"\bmixtral(?:[- ]?\d+x\d+b)?(?:[- ](?:instruct|v0\.\d))*\b"
            r"|\bmistral[- ](?:\d+(?:\.\d+)?b|ai|large|medium|small|nemo"
            r"|saba|tiny|instruct|v0\.\d)(?:[- ](?:\d+(?:\.\d+)?|instruct"
            r"|v0\.\d|\d{4}))*\b"
            r"|\b(?:codestral|pixtral|ministral|magistral|devstral|voxtral"
            r"|mathstral)(?:[- ](?:\d[\w.]*|large|medium|small|latest))?\b"
            r"|\ble\s+chat\b(?=[^.]{0,60}\bmistral\b)"
        ),
        relaxed=r"\bmistral\b|\ble\s+chat\b",
        access=OPEN_WEIGHT,
        named=r"(?-i:\bMistral\b)",
        name_exclude=r"\bmistral\s+(?:winds?|valves?)\b|\bwinds?\b",
        note="Mistral, Mixtral, Codestral, Pixtral, Magistral, Le Chat. "
             "Mistral Large and Medium are proprietary.",
    ),
    Tool(
        "T19", "Amazon Nova, Titan and Amazon Q", "Amazon", CHATBOT,
        pattern=(
            r"\bamazon\s+(?:nova|titan)(?:[- ](?:pro|lite|micro|premier"
            r"|text|express|canvas|reel))*\b"
            r"|\bamazon\s+q\b(?!\s+developer)"
        ),
    ),
    Tool(
        "T13", "Other chatbots and models", "various", OPEN_LLM,
        pattern=(
            r"\bbaichuan[- ]?(?:\d(?:\.\d)?|m\d|\d+b|chat|turbo|omni)"
            r"(?:[- ](?:m\d|\d+b|chat|turbo|omni|base|\d{4}))*\b"
            r"|\bbaichuan\b(?=[^.]{0,60}\b(?:llms?|language\s+models?"
            r"|chatbots?)\b)"
            r"|\biflytek(?:['\u2019]s)?\s+(?:spark|xinghuo)\b"
            r"|\bspark\s?desk\b|\bxinghuo\b(?=[^.]{0,60}\b(?:iflytek|llms?"
            r"|language\s+models?)\b)"
            r"|\bsense(?:chat|nova)(?:[- ]?v?\d(?:\.\d)?)?\b"
            r"|\byi-(?:\d+(?:\.\d+)?b|large|lightning|vision|coder"
            r"|1\.5)(?:-(?:chat|\d+k))*\b|\b01\.ai\b"
            r"|\bstepfun\b|\bstep[- ]?\d\.\d[- ](?:flash|mini|vl|audio)\b"
            r"|\bstep-[12]v?-\d+k\b"
            r"|\bmimo-v\d(?:\.\d)?(?:-(?:pro|flash|vl|audio|\d+b))*\b"
            r"|\bmimo-7b\b|\bxiaomi(?:['\u2019]s)?\s+mimo\b"
            r"|\blongcat(?:[- ](?:flash|chat|video|thinking|lite"
            r"|\d(?:\.\d)?))*\b"
            r"|\bintern(?:lm|vl)\d?(?:\.\d)?(?:[- ](?:\d+b|chat|math"
            r"|xcomposer\d?(?:\.\d)?))*\b|\bintern-s1\b"
            r"|\bpangu[- ]?(?:alpha|\u03b1|\u03c3|sigma|ultra|pro"
            r"|\d(?:\.\d)?)\b|\bhuawei(?:['\u2019]s)?\s+pangu\b"
            r"|\bskywork(?:[- ](?:o1|r1v\d?|moe|reward|\d+b"
            r"|\d(?:\.\d)?))*\b"
            r"|(?-i:\b(?:Ling|Ring)-(?:1T|lite|plus|flash|mini)\b)"
            r"|\bant\s+group(?:['\u2019]s)?\s+(?:ling|ring|bailing)\b"
            r"|\bmetaso\b|\btiangong\s+(?:ai|chat)\b"
            r"|\bmanus\s+(?:ai|agent)\b"
        ),
        relaxed=r"\bbaichuan\b|\bxinghuo\b",
        access=OPEN_WEIGHT,
        note="Smaller chatbots and models: Baichuan, iFlytek Spark, "
             "SenseNova, Yi (01.AI), StepFun, MiMo (Xiaomi), LongCat "
             "(Meituan), InternLM and InternVL, PanGu (Huawei), Skywork, "
             "Ling and Ring (Ant Group), Metaso, Manus. Ordinary words "
             "(step, ring, mimo) need a version or the developer.",
    ),
    Tool(
        "T110", "Kimi", "Moonshot AI", OPEN_LLM,
        pattern=(
            r"\bkimi[- ]?k\d(?:\.\d+)?(?:[- ](?:thinking|instruct|code"
            r"|coder|turbo|vl|base|dev|linear|preview|\d{4}))*\b"
            r"|\bkimi[- ](?:chat|ai|vl|dev|linear|researcher|k1\.5"
            r"|latest|thinking)\b"
            r"|\bkimi\.(?:ai|com)\b|\bkimi\.moonshot\.cn\b"
            r"|\bmoonshot(?:\s+ai)?(?:['\u2019]s)?\s+kimi\b"
            r"|\bmoonshot-v1(?:-\d+k)?\b"
            r"|\bkimi\b(?=[^.]{0,60}\b(?:moonshot|llms?|language\s+models?"
            r"|chatbots?)\b)"
        ),
        relaxed=r"\bkimi\b",
        access=OPEN_WEIGHT,
        named=r"(?-i:\bKimi\b)",
        name_exclude=r"(?-i:\bKimi\s+[A-Z][a-z]+)",
        note="Kimi Chat and the Kimi K1.5, K2, K2.5, K2.6, K2.7 and K3 "
             "models, and any later version. Kimi is also a first name, "
             "so a version or Moonshot is required outside AI statements.",
    ),
    Tool(
        "T111", "GLM and ChatGLM", "Zhipu AI (Z.ai)", OPEN_LLM,
        pattern=(
            r"\bchat[- ]?glm\d?(?:[- ]?\d+b)?(?:[- ](?:turbo|pro|std"
            r"|lite))*\b"
            r"|\bglm-[4-9]\.\d+(?:[- ]?(?:flash|airx|air|plus|long|v"
            r"|thinking|turbo|vision|\d+b))*\b"
            r"|\bglm-[4-9](?:[- ]?(?:flash|airx|air|plus|long|v|vision"
            r"|voice|thinking|turbo|z1|\d+b|\d{4}))+\b"
            r"|\bglm[- ]?[4-9](?:\.\d+)?\b(?=[^.]{0,80}\b(?:zhipu|z\.ai"
            r"|chatglm|llms?|language\s+models?|chatbots?|chatgpt"
            r"|gpt-?\d|deepseek|qwen|llama|claude|gemini|kimi)\b)"
            r"|\bzhipu(?:\s+ai)?(?:['\u2019]s)?\s+(?:qingyan|chatglm"
            r"|glm)\b"
            r"|\bchat\.z\.ai\b|\bchatglm\.cn\b"
            r"|\bcog(?:view|videox?|vlm|agent)\d?(?:\.\d)?\b"
        ),
        relaxed=r"\bglm[- ]?\d(?:\.\d+)?\b",
        access=OPEN_WEIGHT,
        note="ChatGLM, GLM-4 to GLM-5.x and later (Flash, Air, V), Zhipu "
             "Qingyan, CogView and CogVLM. 'GLM' alone is a generalised "
             "linear model, so 'GLM-4' without a decimal or suffix needs "
             "a language-model word nearby.",
    ),
    Tool(
        "T112", "Doubao and ByteDance Seed", "ByteDance", CHATBOT,
        pattern=(
            r"\bdoubao(?:[- ](?:pro|lite|seed|vision|thinking"
            r"|\d(?:\.\d)?|\d+k|\d{4}))*\b"
            r"|\bseed-oss(?:-\d+b)?(?:-(?:instruct|base))?\b"
            r"|\bseed-?(?:coder|thinking|vl)(?:-v?\d(?:\.\d)?)?\b"
            r"|\bseed[- ]?\d\.\d\b(?=[^.]{0,60}\b(?:bytedance|doubao)\b)"
            r"|\bbytedance(?:['\u2019]s)?\s+(?:seed|doubao|cici)\b"
            r"|\bcici\s+ai\b"
            r"|\bcoze(?:\.com|\s+(?:ai|platform|bots?|studio))\b"
        ),
        note="Doubao (ByteDance's chatbot and models), the Seed models "
             "(Seed-OSS, Seed-Thinking), Cici and Coze. Seedream and "
             "Seedance (images and video) are under 'Other image and "
             "video generators'.",
    ),
    Tool(
        "T113", "ERNIE", "Baidu", CHATBOT,
        pattern=(
            r"\bernie[- ]?bot\b"
            r"|\bernie[- ]?(?:\d\.\d|[3-9]|x\d(?:\.\d)?)\b"
            r"(?:[- ](?:turbo|speed|lite|tiny|character|vl|thinking"
            r"|preview|\d+b|a\d+b|\d+k)\b)*"
            r"|\bbaidu(?:['\u2019]s)?\s+(?:ernie|wenxin)\b"
            r"|\bwenxin\s+(?:yiyan|yige)\b|\byiyan\.baidu\.com\b"
            r"|\bernie\b(?=[^.]{0,60}\bbaidu\b)"
        ),
        relaxed=r"\bernie\b",
        named=r"(?-i:\bERNIE\b)",
        note="ERNIE Bot (Wenxin Yiyan), ERNIE 3.5 to 5 and X1. Ernie is "
             "also a first name, so a version, Baidu or the upper-case "
             "name used as a tool is required outside AI statements.",
    ),
    Tool(
        "T114", "Hunyuan and Yuanbao", "Tencent", OPEN_LLM,
        pattern=(
            r"\bhunyuan(?:[- ](?:t1|turbos?|large|lite|pro|standard"
            r"|vision|video|image|dit|3d|mt|a\d+b|\d+b"
            r"|\d(?:\.\d)?))*\b"
            r"|\btencent(?:['\u2019]s)?\s+(?:hunyuan|yuanbao|hy\d)\b"
            r"|\bhy[34](?:[- ]preview)?\b(?=[^.]{0,60}\btencent\b)"
            r"|\byuanbao\b(?=[^.]{0,60}\b(?:tencent|chatbots?|llms?"
            r"|language\s+models?|ai)\b)"
        ),
        relaxed=r"\byuanbao\b",
        access=OPEN_WEIGHT,
        note="Tencent's Hunyuan models (Hunyuan-T1, Hunyuan-Large, Hy3, "
             "Hy4) and the Yuanbao chatbot.",
    ),
    Tool(
        "T115", "MiniMax", "MiniMax", OPEN_LLM,
        pattern=(
            r"\bminimax[- ](?:m\d(?:\.\d)?|text-?\d+|vl-?\d+"
            r"|abab\d?(?:\.\d)?|speech|audio|video|agent|01)\b"
            r"(?:[- ](?:\d+k|\d{4}|turbo|hd|preview)\b)*"
            r"|\babab\d(?:\.\d)?(?:[- ]chat)?\b"
            r"|\bhailuo\s+(?:ai|chat)\b|\btalkie\s+ai\b"
            r"|(?-i:\bMiniMax)(?:['\u2019]s)?\s+(?:AI|LLM|chatbot)\b"
        ),
        access=OPEN_WEIGHT,
        note="MiniMax-Text-01, MiniMax-M1, -M2, -M3 and the abab models; "
             "Hailuo AI. 'Minimax' alone is a statistical and "
             "game-theory term, so a model name is required.",
    ),
    Tool(
        "T14", "Other open-weight models", "various", OPEN_LLM,
        pattern=(
            r"\bmicrosoft(?:['\u2019]s)?\s+phi(?:[- ]?\d(?:\.\d)?)?\b"
            r"|\bphi-[1-4](?:\.\d)?(?:-(?:mini|small|medium|vision|moe"
            r"|reasoning|multimodal|instruct|flash))+\b"
            r"|\bphi-[1-4](?:\.\d)?\b(?=[^.]{0,60}\b(?:microsoft"
            r"|language\s+models?|llms?|slms?)\b)"
            r"|\bfalcon[- ](?:\d+b|llm|mamba|h1|\d(?:\.\d)?-\d+b)\b"
            r"|\bvicuna[- ]\d+b\b|\balpaca[- ]\d+b\b|\bstanford\s+alpaca\b"
            r"|\bgpt[- ]?oss(?:-\d+b)?\b|\bgpt-2\b|\bgpt[- ]?(?:j|neox?)\b"
            r"|(?-i:\bCommand[- ](?:R\+?|A)(?=\W|$))"
            r"|\bcohere(?:['\u2019]s)?\s+(?:command|aya)\b"
            r"|\baya[- ](?:\d+b|expanse|vision)\b"
            r"|\bibm\s+granite\b|\bgranite[- ]\d(?:\.\d)?\b(?=[^.]{0,60}"
            r"\b(?:ibm|language\s+models?|llms?)\b)|\bwatsonx(?:\.ai)?\b"
            r"|\bnemotron\b|\bjamba[- ](?:\d(?:\.\d)?|large|mini"
            r"|instruct)\b|\bjurassic-\d\b|\bflan-t5\b|\bdbrx\b"
            r"|\bmpt-\d+b\b|\bsmollm\d?\b|\btinyllama\b|\bopenchat\b"
            r"|\bzephyr-\d+b\b"
            r"|\bgalactica\b(?=[^.]{0,60}\b(?:meta|language\s+models?"
            r"|llms?)\b)"
            r"|(?-i:\bOLMo\b)(?:[- ]?\d)?|(?-i:\bOlmo[- ]?\d)\b"
            r"|(?-i:\bBLOOMZ?\b)(?=[^.]{0,60}\b(?:language\s+models?"
            r"|llms?|bigscience)\b)"
            r"|\byandexgpt(?:[- ]?\d(?:\.\d)?)?(?:[- ](?:lite|pro))*\b"
            r"|\bgigachat(?:[- ]?(?:pro|max|lite|\d(?:\.\d)?))*\b"
            r"|\bhyperclova(?:[- ]?x)?\b|\bk-?exaone\b"
            r"|\bexaone(?:[- ]?\d(?:\.\d)?)?\b"
            r"|\bsarvam[- ](?:\d+b|m|1|ai)\b"
            r"|\bupstage(?:['\u2019]s)?\s+solar\b"
            r"|\bsolar[- ](?:pro|mini|open)(?:[- ]?\d)?\b(?=[^.]{0,60}"
            r"\bupstage\b)"
            r"|\bapertus(?:[- ]\d+b)?\b(?=[^.]{0,60}\b(?:eth|epfl|swiss"
            r"|llms?|language\s+models?)\b)"
            r"|\bk2[- ](?:think|horizon)\b|\bplamo[- ]?\d(?:\.\d)?\b"
            r"|\bfugaku-llm\b|\bfugu-ultra\b"
            r"|\bcerebras-gpt\b|\bbloomberggpt\b|\bmegatron-turing\b"
            r"|\bopt-\d+(?:\.\d+)?b\b|\bopenassistant\b"
            r"|\binkling(?:[- ]small)?\b(?=[^.]{0,60}"
            r"\bthinking\s+machines\b)"
        ),
        relaxed=r"\bfalcon\b|\bvicuna\b|\bphi-?[1-4]\b",
        access=OPEN_WEIGHT,
        note="Phi (Microsoft), Falcon, Vicuna, Alpaca, gpt-oss, Command "
             "and Aya (Cohere), Granite (IBM), Nemotron (NVIDIA), Jamba, "
             "OLMo, BLOOM, YandexGPT, GigaChat, HyperCLOVA X, EXAONE, "
             "Sarvam, Solar, Apertus, K2 Think, PLaMo and others. Many "
             "are ordinary words, so a size, version or developer is "
             "required.",
    ),
    Tool(
        "T15", "Poe and HuggingChat", "Quora / Hugging Face", CHATBOT,
        pattern=(
            r"\bpoe\.com\b|(?-i:\bPoe\b)(?=[^.]{0,60}\b(?:quora"
            r"|chatbots?|llms?)\b)|\bhugging\s?chat\b"
        ),
        relaxed=r"(?-i:\bPoe\b)",
        note="Gives access to several models; record the model if given.",
    ),
    Tool(
        "T18", "Other chatbots", "various", CHATBOT,
        pattern=(
            r"\byou\.com\b|\bpi\.ai\b|\binflection(?:['\u2019]s)?\s+pi\b"
            r"|\bcharacter\.ai\b|\bjasper\s+chat\b|(?-i:\bPhind\b)"
            r"|\bphind\.com\b|\bduck\.ai\b"
            r"|\bduckduckgo\s+ai\s+chat\b"
        ),
    ),

    # Medical and clinical AI (usually a study object)
    Tool(
        "T20", "OpenEvidence", "OpenEvidence", MEDICAL,
        pattern=r"(?-i:\bOpenEvidence\b)|\bopenevidence\.com\b",
    ),
    Tool(
        "T21", "Med-PaLM, Med-Gemini and AMIE", "Google", MEDICAL,
        pattern=(
            r"\bmed-?palm(?:[- ]?(?:2|m))?\b|\bmed-?gemini\b"
            r"|\barticulate\s+medical\s+intelligence\s+explorer\b"
        ),
    ),
    Tool(
        "T22", "Other medical language models", "various", MEDICAL,
        pattern=(
            r"\bmeditron(?:[- ]\d+b)?\b|\bbiogpt\b|\bbiomedlm\b"
            r"|\bpmc-?llama\b|\bclinical\s?camel\b|\bbiomistral\b"
            r"|\bopenbiollm\b|\bmedalpaca\b|\bchatdoctor\b|\bmed42\b"
            r"|\bme-?llama\b|\bgatortrongpt\b"
            r"|\bhuatuogpt(?:-?(?:ii|o1|vision|2))?\b|\bdoctorglm\b"
            r"|\bbianque-?\d\b|\bzhongjing-llama\b|\bqizhengpt\b"
            r"|\bdisc-medllm\b|\bchatglm-med\b"
            r"|\b(?:bianque|zhongjing)\b(?=[^.]{0,60}\b(?:llms?"
            r"|language\s+models?|chatglm)\b)"
        ),
        access=OPEN_WEIGHT,
    ),
    Tool(
        "T23", "Clinical AI assistants and ambient scribes", "various",
        MEDICAL,
        pattern=(
            r"\bdax\s+(?:copilot|express)\b|\bnuance\s+dax\b"
            r"|\bdragon\s+copilot\b"
            r"|\babridge\b(?=[^.]{0,60}\b(?:ai|scribe|ambient"
            r"|documentation)\b)"
            r"|\bnabla\b(?=[^.]{0,60}\b(?:ai|scribe|ambient|copilot)\b)"
            r"|\bsuki\s+(?:ai|assistant)\b|\bheidi\s+health\b"
            r"|\bambience\s+healthcare\b|\bhippocratic\s+ai\b"
            r"|\bdoximity\s?gpt\b|\bglass\s+(?:health|ai)\b"
            r"|\bclinicalkey\s+ai\b|\buptodate\s+expert\s+ai\b"
            r"|(?<!mit-)(?<!mit )\bibm\s+watson(?:\s+for\s+oncology)?\b"
            r"(?!\s+ai\s+lab)"
        ),
        note="Mostly a study object or intervention, rarely an author "
             "tool.",
    ),

    # Literature and systematic-review tools
    Tool(
        "T30", "Elicit", "Elicit", LITERATURE,
        pattern=(
            r"\b[Ee]licit\.(?:org|com)\b"
            r"|\bElicit\b(?=[^.]{0,60}\b(?:Ought|AI|LLM|research"
            r"\s+assistant)\b)"
        ),
        relaxed=r"\bElicit\b",
        case_sensitive=True,
        named=r"\bElicit\b",
        note="'elicit' is a common verb; only the product form counts.",
    ),
    Tool(
        "T31", "Consensus", "Consensus", LITERATURE,
        pattern=r"\bconsensus\.app\b|\bConsensus\s+(?:AI|app|GPT)\b",
        relaxed=r"\bConsensus\b",
        case_sensitive=True,
        named=r"\bConsensus\b",
        named_needs_ai=True,
        named_context=r"\bsearch\s+engine\b|\bapp\b",
        note="The plain word 'consensus' (systematic reviews, Delphi) is "
             "never counted. The capitalised name only counts outside AI "
             "statements when the sentence also speaks of AI or calls it an "
             "app or search engine.",
    ),
    Tool(
        "T32", "SciSpace", "SciSpace", LITERATURE,
        pattern=r"\bsci\s?space\b|\btypeset\.io\b",
    ),
    Tool(
        "T33", "scite", "scite", LITERATURE,
        pattern=r"\bscite(?:\.ai)?\b",
    ),
    Tool(
        "T34", "NotebookLM", "Google", LITERATURE,
        pattern=r"\bnotebook\s?lm\b",
    ),
    Tool(
        "T35", "Other AI reading and search tools", "various", LITERATURE,
        pattern=(
            r"\bchat\s?pdf\b|\bscholarcy\b|\bresearch\s?rabbit\b"
            r"|\bhumata\b|\bexplainpaper\b|\bpaper\s?digest\b"
            r"|\bundermind\b|\bkeenious\b|\biris\.ai\b|\bscholar\s?gpt\b"
            r"|\bscopus\s+ai\b|\bweb\s+of\s+science\s+research\s+assistant\b"
        ),
    ),
    Tool(
        "T36", "ASReview", "Utrecht University", LITERATURE,
        pattern=r"\basreview\b",
        access=OPEN_SOURCE, generative=False,
        note="Active-learning screening, not generative.",
    ),
    Tool(
        "T37", "Review software with AI features", "various", LITERATURE,
        pattern=(
            r"\bdistiller\s?ai\b|\brobot\s?(?:reviewer|search)\b"
            r"|\babstrackr\b|\blaser\s?ai\b|\bcolandr\b|\blitsuggest\b"
            r"|\bswift[- ](?:review|active\s+screener)\b"
            r"|\bresearch\s+screener\b"
            r"|\b(?:rayyan|covidence|distillersr|eppi-?reviewer"
            r"|nested\s+knowledge)\b"
            r"(?=[^.]{0,80}\b(?:machine\s+learning|artificial"
            r"\s+intelligence|ai|classifier|active\s+learning"
            r"|prioriti[sz]\w*)\b)"
        ),
        generative=False,
        note="Rayyan, Covidence and similar tools are mostly used by hand; "
             "they only count when an AI feature is mentioned.",
    ),

    # Writing assistants
    Tool(
        "T40", "Grammarly", "Grammarly", WRITING,
        pattern=r"\bgrammarly(?:\s?go)?\b",
        generative=False,
        note="Generative features only in newer versions.",
    ),
    Tool("T41", "QuillBot", "QuillBot", WRITING,
         pattern=r"\bquill[- ]?bot\b"),
    Tool("T42", "Paperpal", "Cactus Communications", WRITING,
         pattern=r"\bpaperpal\b"),
    Tool("T43", "Writefull", "Digital Science", WRITING,
         pattern=r"\bwritefull\b", generative=False),
    Tool("T44", "Trinka", "Crimson Interactive", WRITING,
         pattern=r"\btrinka\b", generative=False),
    Tool("T45", "Wordtune", "AI21 Labs", WRITING,
         pattern=r"\bword[- ]?tune\b"),
    Tool(
        "T46", "Other writing assistants", "various", WRITING,
        pattern=(
            r"\bprowriting[- ]?aid\b|\bjenni(?:\.ai|\s+ai)\b"
            r"|\bjasper(?:\.ai|\s+ai)\b|\bwritesonic\b|\bcopy\.ai\b"
            r"|\brytr\b|\bnotion\s+ai\b|\bmicrosoft\s+editor\b"
            r"|\blanguage-?tool\b|(?-i:\bLanguage\s+Tool\b)"
            r"|\bwordvice(?:\s+ai)?\b"
            r"|\bscribbr(?:['\u2019]s)?\s+(?:ai|paraphras\w*"
            r"|proofread\w*|grammar\s+checker)\b"
            r"|\bginger\s+(?:software|grammar)\b"
            r"|\boverleaf(?:['\u2019]s)?\s+ai\b"
            r"|\binstatext\b"
        ),
    ),
    Tool(
        "T47", "AI tools of editing services", "various", WRITING,
        pattern=(
            r"\baje\s+(?:digital\s+editing|curie)\b"
            r"|\bcurie\b(?=[^.]{0,60}\b(?:aje|american\s+journal\s+experts"
            r"|springer\s+nature)\b)"
            r"|\bamerican\s+journal\s+experts(?:['\u2019]s)?\s+(?:curie"
            r"|digital\s+editing|ai)\b"
            r"|\beditage(?:['\u2019]s)?\s+(?:ai|paperpal)\b"
            r"|\benago\s+(?:ai|read)\b|\bspringer\s+nature\s+curie\b"
        ),
        note="Human editing by these services (no 'AI') is not matched.",
    ),

    # Machine translation
    Tool(
        "T50", "DeepL", "DeepL", TRANSLATION,
        pattern=r"\bdeepl(?:\s+(?:write|translator|pro))?\b",
        generative=False,
        note="DeepL Write is usually purpose W1 (language editing).",
    ),
    Tool(
        "T51", "Google Translate", "Google", TRANSLATION,
        pattern=r"\bgoogle\s+(?:machine\s+)?translat(?:e|or|ion)\b",
        generative=False,
    ),
    Tool(
        "T52", "Microsoft Translator", "Microsoft", TRANSLATION,
        pattern=r"\b(?:microsoft|bing|azure)\s+translator\b",
        generative=False,
    ),
    Tool(
        "T53", "Other machine translation", "various", TRANSLATION,
        pattern=(
            r"\bpapago\b|\byandex\s+translat\w*|\bbaidu\s+translat\w*"
            r"|\bsystran\b|\bamazon\s+translate\b|\breverso\b"
            r"|\bnllb(?:-\d+)?\b|\bno\s+language\s+left\s+behind\b"
            r"|\bseamless\s?m4t\b|\byoudao\b|\bsogou\s+translat\w*"
        ),
        generative=False,
    ),

    # Speech
    Tool("T61", "Otter.ai", "Otter.ai", SPEECH,
         pattern=r"\botter(?:\.ai|\s+ai)\b", generative=False),
    Tool(
        "T62", "Other transcription software", "various", SPEECH,
        pattern=(
            r"\btrint\b|\bdragon\s+(?:naturally\s*speaking"
            r"|medical(?:\s+one)?|dictate)\b|\brev\.com\b"
            r"|\bdescript\b|\bsonix(?:\.ai)?\b|\bhappy\s?scribe\b"
            r"|\bamazon\s+transcribe\b"
            r"|\bgoogle\s+(?:cloud\s+)?speech-to-text\b"
            r"|\bazure\s+(?:ai\s+)?speech\b|\bnvivo\s+transcription\b"
            r"|\btemi\b(?=[^.]{0,40}\btranscri)|\bfireflies\.ai\b"
            r"|\btactiq\b|\bsembly\b|\bnoscribe\b|\bassemblyai\b"
            r"|\bdeepgram\b|\bspeechmatics\b|\btranskriptor\b"
            r"|\batrain\b(?=[^.]{0,40}\btranscri)|\bnotta(?:\.ai|\s+ai)\b"
        ),
        generative=False,
    ),
    Tool(
        "T63", "Zoom and Teams transcription", "Zoom / Microsoft", SPEECH,
        pattern=(
            r"\b(?:zoom|microsoft\s+teams)\b[^.]{0,40}\b(?:automated"
            r"|automatic|auto-generated|built-in|live)\s+"
            r"(?:transcription|captions?)\b"
        ),
        generative=False,
    ),
    Tool(
        "T64", "Text-to-speech and voice tools", "various", SPEECH,
        pattern=(
            r"\beleven\s?labs\b|\bmurf(?:\.ai|\s+ai)\b|\bspeechify\b"
            r"|\bwellsaid\s+labs\b"
        ),
    ),

    # Coding, data analysis and platforms
    Tool("T70", "GitHub Copilot", "GitHub / Microsoft", CODING,
         pattern=r"\bgithub\s+copilot(?:\s+chat)?\b"),
    Tool("T71", "Cursor", "Anysphere", CODING,
         pattern=(r"\bcursor\s+(?:ai|ide|editor)\b"
                  r"|\bcursor(?:['\u2019]s)?\s+composer\b"),
         relaxed=r"\bcursor\b",
         named=r"(?-i:\bCursor\b)",
         name_exclude=(r"\b(?:mouse|click\w*|screen|select\w*|imagej|fiji"
                       r"|pixels?|regions?|drag\w*)\b"),
         named_context=(r"\bcod(?:e|es|ing)\b|\bide\b|\bprogramm\w*"
                        r"|\bscripts?\b|\bsoftware\b")),
    Tool(
        "T72", "Coding agents", "various", CODING,
        pattern=(
            r"\bclaude\s+code\b|\bopenai(?:['\u2019]s)?\s+codex\b"
            r"|\bcodex[- ]cli\b|\bgemini\s+cli\b"
            r"|\bdevin(?:\s+ai\b|\s*\(\s*cognition)"
            r"|\bswe-1(?:\.\d)?\b"
        ),
        note="Claude Code, OpenAI Codex, Gemini CLI, Devin and SWE-1 "
             "(Cognition). 'Codex' alone (Codex Alimentarius) is not "
             "matched.",
    ),
    Tool(
        "T73", "Other coding assistants", "various", CODING,
        pattern=(
            r"\btabnine\b|\bcodewhisperer\b|\bamazon\s+q\s+developer\b"
            r"|\bcodeium\b|\bwindsurf\s+(?:ide|editor)\b"
            r"|\breplit\s+(?:ai|agent|ghostwriter)\b|\bjetbrains\s+ai\b"
            r"|\bgemini\s+code\s+assist\b|\bsourcegraph\s+cody\b"
            r"|\bstarcoder\d?\b|\bcodegeex\d?\b"
            r"|\btrae\s+(?:ide|ai|agent)\b|\bmarscode\b"
            r"|\btongyi\s+lingma\b|\bbaidu\s+comate\b"
        ),
        note="Includes the Chinese coding assistants Trae and MarsCode "
             "(ByteDance), Tongyi Lingma (Alibaba), Comate (Baidu) and "
             "CodeGeeX (Zhipu).",
    ),
    Tool(
        "T74", "AI data-analysis assistants", "various", DATA_ANALYSIS,
        pattern=(
            r"\bjulius(?:\.ai|\s+ai)\b|\bjulius\s*\(\s*(?:julius\.ai"
            r"|ai\b)"
            r"|\bpandas\s?ai\b|\bjupyter\s+ai\b"
            r"|\bformula\s?bot\b"
            r"|(?-i:\bAdvanced\s+Data\s+Analysis\b|\bCode\s+Interpreter\b)"
            r"|\b(?:advanced\s+data\s+analysis|code\s+interpreter)\b"
            r"(?=[^.]{0,60}\b(?:chatgpt|openai|gpt-?\d)\b)"
        ),
        named=r"(?-i:\bJulius\b)",
        name_exclude=(
            r"(?-i:\bJulius\s+(?:Caesar|[A-Z][a-z]+))"
            r"|(?-i:\b(?:Dr|Prof|Mr)\.?\s+Julius\b)"
        ),
        named_context=(
            r"\banaly[sz]\w*|\bstatistic\w*|\bplots?\b|\bcharts?\b"
            r"|\bdatasets?\b|\bspreadsheets?\b"
        ),
        note="Julius AI, PandasAI, Jupyter AI, Formula Bot. ChatGPT's "
             "'Advanced Data Analysis' is listed here when ChatGPT itself "
             "is not named in the sentence.",
    ),
    Tool(
        "T75", "Qualitative-analysis software with AI", "various",
        DATA_ANALYSIS,
        pattern=(
            r"\bmaxqda\s+ai\s+assist\b|\batlas\.ti\s+ai\b"
            r"|\b(?:nvivo|atlas\.ti|maxqda|dedoose)\b(?=[^.]{0,60}"
            r"\b(?:ai|artificial\s+intelligence|ai\s+assist\w*"
            r"|ai\s+coding|intelligent\s+coding|automat\w*\s+coding)\b)"
        ),
        note="These programs are mostly used by hand; they only count "
             "when an AI feature is mentioned.",
    ),
    Tool(
        "T76", "LLM platforms and frameworks", "various", PLATFORM,
        pattern=(
            r"\bollama\b|\blm\s?studio\b|\bgpt4all\b|\bllama\.cpp\b"
            r"|\bvllm\b|\blangchain\b|\bllama[- ]?index\b|\bopenrouter\b"
            r"|\b(?:amazon|aws)\s+bedrock\b|\b(?:google\s+)?vertex\s+ai\b"
            r"|\bazure\s+ai\s+(?:foundry|studio)\b"
            r"|\bhugging\s?face\s+(?:hub|inference)\b"
        ),
        access=NOT_APPLICABLE,
        note="Software used to run or build on language models; the "
             "model itself is usually named nearby.",
    ),

    # Image and video generation
    Tool("T81", "Midjourney", "Midjourney", IMAGE,
         pattern=(r"\bmidjourney(?:[- ]?v\d(?:\.\d)?)?\b"
                  r"|(?-i:\bMid[- ]?[Jj]ourney\b)(?:[- ]?v\d(?:\.\d)?)?"
                  r"(?=[^.]{0,60}\b(?:ai|images?|generat\w*|illustrat\w*"
                  r"|figures?)\b)"),
         note="'mid-journey' is an ordinary word; only the one-word name, "
              "or 'Mid-Journey' with an image or AI word, counts."),
    Tool(
        "T82", "Stable Diffusion", "Stability AI", IMAGE,
        pattern=(
            r"\bStable Diffusion(?: XL| \d(?:\.\d)?)?\b|\bSDXL\b"
            r"|(?i:\bdream\s?studio\b|\bstable\s+(?:image|cascade"
            r"|video\s+diffusion)\b)"
        ),
        access=OPEN_WEIGHT, case_sensitive=True,
        note="Case-sensitive; 'stable diffusion' also occurs in physics.",
    ),
    Tool(
        "T83", "Adobe Firefly", "Adobe", IMAGE,
        pattern=(
            r"\badobe\s+firefly\b|\bfirefly\b(?=[^.]{0,40}\badobe\b)"
            r"|\bgenerative\s+(?:fill|expand)\b"
        ),
    ),
    Tool(
        "T84", "Other image and video generators", "various", IMAGE,
        pattern=(
            r"\bideogram(?:\.ai|\s+ai|\s+\d(?:\.\d)?)\b"
            r"|\bleonardo(?:\.ai|\s+ai)\b"
            r"|\bcanva(?:['\u2019]s)?\s+(?:magic\s+\w+|ai|dream\s+lab)\b"
            r"|\bmicrosoft\s+designer\b|\bbing\s+image\s+creator\b"
            r"|\bflux(?:\.[12])?\s*(?:\[\s*(?:pro|dev|schnell|kontext)"
            r"\s*\]|(?:pro|dev|schnell|kontext)\b)"
            r"|\bblack\s+forest\s+labs\b|\bsynthesia\b|\bheygen\b"
            r"|\brunway(?:ml\b|\s+(?:gen-?\d|ml|ai|aleph)\b)"
            r"|\bpika\s+(?:labs|art|\d(?:\.\d)?)\b"
            r"|\bluma\s+(?:ai|dream\s+machine|ray\s?\d?)\b"
            r"|\bkling(?:\s+ai|\s+\d(?:\.\d)?)\b|\bhailuo\b"
            r"|\bseed(?:ream|ance)\b|\bgrok\s+imagine\b"
            r"|\brecraft(?:\.ai|\s+ai)\b|\bkrea(?:\.ai|\s+ai)\b"
            r"|\bnightcafe\b|\bcraiyon\b|\bplayground\s+ai\b"
            r"|\bjimeng\s+ai\b|\bdreamina\b|\btongyi\s+wanxiang\b"
            r"|\bvidu(?:\s+(?:ai|q?\d(?:\.\d)?))\b"
            r"|\bwan[- ]?2\.\d\b(?=[^.]{0,60}\b(?:alibaba|video|qwen"
            r"|tongyi)\b)"
        ),
        note="FLUX, Ideogram, Leonardo, Canva, Microsoft Designer, "
             "Runway, Pika, Luma, Kling, Hailuo, Seedream, Synthesia, "
             "HeyGen and others. Ordinary words need a product suffix.",
    ),

    # Generic terms (no product named)
    Tool(
        "T90", "Generative AI (generic)", "", GENERIC,
        pattern=(
            r"\bgenerative\s+(?:artificial\s+intelligence|ai)\b"
            r"(?:\s*\(\s*(?:gen\s?)?ai\s*\))?"
            r"|\bgen[- ]?ai\b"
            # Tool-level descriptions, such as AI-assisted tools and AI-powered
            # chatbots.
            r"|\b(?:ai|artificial[- ]intelligence)[- ](?:assisted|based"
            r"|powered|driven|enabled|supported)\s+(?:technolog(?:y|ies)"
            r"|tools?|assistants?|chatbots?|writing\s+(?:tools?"
            r"|assistants?)|language\s+tools?)\b"
            # Mask the AI qualifier only, retaining the activity for purpose
            # coding (e.g. AI-assisted coding).
            r"|\b(?:ai|artificial[- ]intelligence)[- ](?:assisted|aided)\b"
            r"(?=\s+(?:writing|editing|copy-?editing|proofreading"
            r"|translation|paraphrasing|language\s+(?:editing|polishing"
            r"|assistance)|coding|code|programming|scripts?"
            r"|software\s+development|data\s+analys[ie]s"
            r"|literature\s+search\w*|transcription))"
            r"|\b(?:ai|artificial[- ]intelligence)[- ](?:based|powered"
            r"|driven|enabled|supported)\b(?=\s+(?:writing|editing"
            r"|copy-?editing|proofreading|translation|paraphrasing"
            r"|language\s+(?:editing|assistance)))"
            r"|\b(?:ai|artificial\s+intelligence)\s+(?:(?:writing|language"
            r"|editing)\s+(?:tools?|technolog(?:y|ies)|software"
            r"|assistance|programs?|applications?|platforms?|services?"
            r"|assistants?)|tools?|technolog(?:y|ies)|assistance)\b"
            r"|\bai[- ]generated\b"
            r"|\b(?:assistance|help|support)\s+(?:of|from)\s+(?:an?\s+)?"
            r"(?:ai|artificial\s+intelligence)\b"
        ),
        access=NOT_APPLICABLE, sections=GENERIC_TERM_SECTIONS,
        note="Generative-AI wording. 'AI-based software' and 'AI "
             "platform' are left out: in Methods they mostly describe "
             "clinical AI (image analysis, ECG reading), not writing "
             "tools.",
    ),
    Tool(
        "T91", "Large language model (generic)", "", GENERIC,
        pattern=(
            r"\b(?:large|small|ai|generative|conversational"
            r"|multimodal(?:\s+large)?)\s+language\s+models?\b"
            r"|\bllms?\b|\bmllms?\b|\bvision[- ]language\s+models?\b"
        ),
        access=NOT_APPLICABLE, sections=GENERIC_TERM_SECTIONS,
        note="'LLM' is also a law degree; affiliations are not screened.",
    ),
    Tool(
        "T92", "Chatbot (generic)", "", GENERIC,
        pattern=(
            r"\bchat[- ]?bots?\b"
            r"|\bconversational\s+(?:agents?|ai|assistants?)\b"
            r"|\bai\s+(?:assistants?|chatbots?|writing\s+assistants?)\b"
            r"|\bvirtual\s+assistants?\b"
        ),
        access=NOT_APPLICABLE, sections=GENERIC_TERM_SECTIONS,
    ),
    Tool(
        "T93", "AI (bare term)", "", GENERIC,
        pattern=r"(?-i:\bAI\b)|\bartificial\s+intelligence\b",
        access=NOT_APPLICABLE, generative=False, sections=BARE_AI_SECTIONS,
        note="Only in AI statements and acknowledgements. In Author "
             "contributions 'AI' is often an author's initials.",
    ),
    Tool(
        "T99", "AI use in disclosures (generic)", "", GENERIC,
        pattern=(
            r"\b(?:generative\s+)?(?:artificial\s+intelligence"
            r"|(?-i:AI))\b(?!-)"
        ),
        access=NOT_APPLICABLE, generative=False, sections=("coi",),
        context=(
            r"\b(?:used|using|use\s+of|usage\s+of|utili[sz]\w*|employ\w*"
            r"|help|assist\w*)\b"
            r"(?=[^.]*\b(?:writ\w*|edit\w*|language|proofread\w*"
            r"|translat\w*|draft\w*|revis\w*|manuscript|grammar\w*"
            r"|readability|paraphras\w*|preparation)\b)"
        ),
        note="'AI' or 'artificial intelligence' in Competing interests / "
             "Disclosures, only when the sentence says it was (not) used "
             "for writing, editing or the manuscript. A bare 'AI' there "
             "is often an author's initials.",
    ),
    Tool(
        "T94", "Machine translation (generic)", "", GENERIC,
        pattern=(
            r"\b(?:neural\s+)?machine[- ]translat\w*"
            r"|\bautomat(?:ic|ed)\s+translat\w*"
            r"|\bonline\s+translat(?:ion|or)\s+(?:tools?|software"
            r"|services?)\b"
        ),
        access=NOT_APPLICABLE, generative=False,
        sections=GENERIC_TERM_SECTIONS,
    ),
    Tool(
        "T95", "Speech-to-text (generic)", "", GENERIC,
        pattern=(
            r"\b(?:automatic|automated)\s+(?:speech\s+recognition"
            r"|transcription)\b|\bspeech[- ]to[- ]text\b"
            r"|\bai[- ](?:based|powered|assisted)\s+transcription\b"
        ),
        access=NOT_APPLICABLE, generative=False,
        sections=GENERIC_TERM_SECTIONS,
    ),
    Tool(
        "T97", "AI image generation (generic)", "", GENERIC,
        pattern=(
            r"\btext-to-(?:image|video)\b"
            r"|\bai[- ]generated\s+(?:images?|illustrations?|figures?"
            r"|pictures?|artwork|videos?)\b"
            r"|\b(?:ai|generative)\s+image\s+(?:generators?|generation"
            r"|tools?|models?)\b"
            r"|\bimage[- ]generat(?:ion|ing|or)\s+(?:models?|tools?"
            r"|software|ai)\b"
        ),
        access=NOT_APPLICABLE, sections=GENERIC_TERM_SECTIONS,
    ),
    Tool(
        "T98", "Model named only by its company", "various", CHATBOT,
        pattern=(
            r"\b(?:anthropic|google|deepmind|meta|microsoft|mistral\s+ai"
            r"|alibaba|deepseek|xai|cohere|amazon|baidu|nvidia|ibm|apple)"
            r"(?:['\u2019]s)?\s+(?:(?:large\s+)?language\s+models?|llms?"
            r"|chatbots?|generative\s+ai(?:\s+(?:models?|tools?))?"
            r"|ai\s+(?:models?|chatbots?|assistants?))\b"
        ),
        sections=GENERIC_TERM_SECTIONS,
        note="For example 'Google's large language model'.",
    ),
    Tool(
        "T96", "AI company (financial tie)", "", COMPANY,
        pattern=(
            r"\bopenai\b|\banthropic\b|\bdeepmind\b"
            r"|\bgoogle\s+(?:health|research|ai)\b|\bhugging\s?face\b"
            r"|\bmistral\s+ai\b|\bnvidia\b|\bmicrosoft\s+research\b"
            r"|\bmeta\s+(?:ai|platforms)\b|\bx\.ai\b|\bperplexity\s+ai\b"
            r"|\bcohere\b|\bai21\s+labs\b|\bstability\s+ai\b"
            r"|\bscale\s+ai\b|\binflection\s+ai\b|\bmoonshot\s+ai\b"
            r"|\bnuance\s+communications\b|\babridge\b"
            r"|\bzhipu(?:\s+ai)?\b|\bbytedance\b|\bsensetime\b"
            r"|\biflytek\b|\bbaichuan\s+(?:ai|inc)\b|\bstepfun\b"
            r"|\btencent\s+ai\s+lab\b|\bbaidu\s+research\b"
            r"|\balibaba\s+(?:cloud|damo\s+academy)\b|\b01\.ai\b"
            r"|(?-i:\bMiniMax\b)"
        ),
        access=NOT_APPLICABLE, generative=False,
        sections=("coi", "funding"),
        note="Only in COI and funding; never counted as tool use.",
    ),
]

# Merge compatible model and product codes only within MERGE_DISTANCE. Distant
# mentions remain separate even within one sentence.
MERGE_INTO = {"T02": "T01", "T74": "T01"}
MERGE_DISTANCE = 40
# Conditional merges apply to named product features, not separate tools from
# the same category.
MERGE_ONLY_IF = {"T74": r"advanced\s+data\s+analysis|code\s+interpreter"}

# Non-tool text masked before matching.
IGNORE_PATTERNS = [
    # Reporting guidelines with AI in their name
    r"(?-i:\b(?:TRIPOD|CONSORT|SPIRIT|STARD|DECIDE|CHART|PRISMA|QUADAS"
    r"|PROBAST|FUTURE)[- +]?(?:AI|LLM|ML)\b)",
    r"\bMI-CLAIM\b|\bCANGARU\b|\bGAMER\s+(?:statement|checklist"
    r"|guidelines?)\b",
    r"\bChecklist\s+for\s+Artificial\s+Intelligence\s+in\s+Medical"
    r"\s+Imaging\b",
    r"\bChatbot\s+Assessment\s+Reporting\s+Tool\b",
    # Names that resemble tools
    r"\bClaude\s+Bernard\b",
    r"\bFalcon\s+(?:tubes?|conical)\b",
    r"\bCOPILOT\s+(?:trial|study)\b",
    r"\bGEMINI[- ]?\d\s+(?:trial|study)\b",
    # Institutes, programmes and grants with AI in their name
    r"(?-i:\b(?:Institute|Center|Centre|Laboratory|Lab|School|Department"
    r"|Faculty|College|Program|Programme|Initiative|Hub|Office"
    r"|Foundation|Academy|Society|Council|Network|Consortium)\s+"
    r"(?:of|for|on|in)\s+(?:(?:[A-Z][\w-]*|and|&|the)\s+){0,6}"
    r"(?:Artificial\s+Intelligence|AI)\b)",
    r"(?-i:\b(?:Artificial\s+Intelligence|AI)"
    r"(?:\s+(?:and|&)\s+[A-Z][\w-]*)*\s+(?:Institute|Center|Centre"
    r"|Laboratory|Lab|Initiative|Program|Programme|Hub|Office|Fund"
    r"|Research\s+(?:Institute|Center|Centre|Program|Programme"
    r"|Resource|Lab))\b)",
    r"(?-i:\bAI\s+Singapore\b)",
    # Institutional names, programmes, fellowships, grants and author initials,
    # including MIT-IBM Watson AI Lab and IBM T. J. Watson Research Center.
    r"(?-i:\bMIT[- ]IBM\s+Watson(?:\s+AI)?\s+Lab(?:oratory|s)?\b)",
    r"(?-i:\bIBM\s+(?:T\.\s?J\.\s+)?Watson\s+(?:AI\s+)?(?:Lab(?:oratory|s)?"
    r"|Research\s+Cent(?:er|re))\b)",
    # Programmes: "Microsoft AI for Health", "AI for Good", "Google Quantum AI"
    r"(?-i:\b(?:(?:Microsoft|Google|Amazon|IBM)\s+)?AI\s+for\s+(?:Health"
    r"|Good|Earth|Science|Accessibility|Social\s+Good|Humanitarian"
    r"\s+Action|Cultural\s+Heritage)\b)",
    r"(?-i:\bGoogle\s+Quantum\s+AI\b)",
    # Capitalised AI-related institutional, programme and award names.
    r"(?-i:\b(?:Artificial\s+Intelligence|AI)(?:\s+(?:and|&|in|for|of)"
    r"\s+[A-Z][\w-]*|\s+[A-Z][\w-]*){0,4}\s+(?:Institutes?|Cent(?:er|re)s?"
    r"|Laborator(?:y|ies)|Labs?|Initiatives?|Programs?|Programmes?|Hubs?"
    r"|Offices?|Funds?|Fellowships?|Scholarships?|Grants?|Awards?|Prizes?"
    r"|Schools?|Academy|Consortium|Network|Alliance|Council|Foundation)\b)",
    # Fellowships and awards named after AI companies: "Baichuan Fellowship"
    r"(?-i:\b(?:Baichuan|DeepSeek|OpenAI|Anthropic|Google|Microsoft|Meta"
    r"|NVIDIA|Tencent|Alibaba|ByteDance|Baidu|Huawei)\s+(?:PhD\s+"
    r"|Research\s+|Postdoctoral\s+|Graduate\s+)?(?:Fellowships?"
    r"|Scholarships?|Scholars?|Awards?|Prizes?|Faculty\s+Awards?)\b)",
    # NIH-style grant numbers: "R01 AI-123456", "AI 123456"
    r"(?-i:\b(?:[A-Z]\d{2}[- ]?)?AI[- ]?\d{5,6}\b)",
    # People's initials next to AI: "VP and AI were supported", "AI, JS"
    r"(?-i:\b(?!(?:ML|DL|NLP|LLMs?|GPT|VR|AR|IT|CV|IoT|XAI|NN|CNN|RL"
    r"|OCR|ASR|EHR)\b)[A-Z]{2,3}(?:\s*,\s*|\s+(?:and|&)\s+)AI\b"
    r"(?!\s*[-\u2010\u2011(]|\s+(?:tools?|technolog\w*|models?|systems?"
    r"|software|assist\w*|chatbots?|applications?|platforms?|methods?"
    r"|algorithms?|was|is)\b))",
    r"(?-i:\bAI(?:\s*,\s*|\s+(?:and|&)\s+)(?!(?:ML|DL|NLP|LLMs?|GPT|VR|AR"
    r"|IT|CV|IoT|XAI|NN|CNN|RL|OCR|ASR|EHR)\b)[A-Z]{2,3}\b(?![-\u2010]))",
]


# =============================================================================
# NAMED-USE RULES (bare product names outside AI statements)
# =============================================================================
# Bare product names require a listed AI tool or explicit use with AI
# terminology, product-specific context or a typical purpose. Use constructions
# are evaluated after masking the name as [AI].
USE_CONSTRUCT = (
    r"\b(?:using|used|use\s+of|usage\s+of|utili[sz]\w*|employ\w*|with|via"
    r"|through|by|assisted\s+by|aided\s+by|supported\s+by"
    r"|(?:help|assistance|aid|support)\s+(?:of|from)|prompt\w*|quer\w*"
    r"|asked|consult\w*|run\s+on)\s+(?:the\s+|an?\s+)?(?:[\w.\-]+\s+){0,2}"
    r"\[AI\]"
    r"|\[AI\]\s*(?:\([^)]{0,80}\)\s*)?(?:,[^,.;]{0,50},\s*)?"
    r"(?:was|were|has\s+been|have\s+been|had\s+been|is|are)\s+"
    r"(?:also\s+|then\s+|additionally\s+|subsequently\s+|only\s+)?"
    r"(?:used|employed|utili[sz]ed|applied|queried|prompted|consulted"
    r"|asked|leveraged|adopted)\b"
    r"|\[AI\]\s*(?:\([^)]{0,80}\)\s*)?(?:to|for)\s+(?:the\s+)?"
    r"(?:\w+\s+){0,2}(?:edit|improv|translat|draft|check|proofread"
    r"|summari|search|generat|creat|writ|rewrit|paraphras|polish|refin"
    r"|correct|analy|cod|transcri|identif|screen|extract|brainstorm"
    r"|design|draw)\w*"
    r"|\[AI\][^.;]{0,30}\b(?:helped|assisted|supported|aided|generated"
    r"|suggested|produced|transcribed|translated)\b"
)

# Strong explicit-use constructions can establish a bare-name match without
# additional AI or purpose cues, subject to named_needs_ai and name_exclude
# restrictions.
STRONG_USE_CONSTRUCT = (
    r"\[AI\]\s*(?:\([^)]{0,80}\)\s*)?(?:was|were|has\s+been|have\s+been"
    r"|had\s+been)\s+(?:also\s+|then\s+|additionally\s+|subsequently\s+"
    r"|only\s+)?(?:used|employed|utili[sz]ed|applied|leveraged)\s+to\s+"
    r"[a-z]+"
    r"|\b(?:we|the\s+authors?|authors)\s+(?:also\s+|then\s+"
    r"|additionally\s+)?(?:used|employed|utili[sz]ed|applied|leveraged)\s+"
    r"(?:the\s+)?\[AI\]\s*(?:\([^)]{0,80}\)\s*)?to\s+[a-z]+"
    r"|\busing\s+(?:the\s+)?\[AI\]\s*(?:\([^)]{0,80}\)\s*)?to\s+[a-z]+"
)
# Contextual AI terminology; the candidate name is masked before matching.
AI_CONTEXT = (
    r"\b(?:ai|artificial\s+intelligence|chat\s?bots?|llms?|large\s+language"
    r"\s+models?|language\s+models?|generative|gen\s?ai|prompt(?:s|ed"
    r"|ing)?|chat[- ]?gpt|gpt-?\d\w*|openai|anthropic|deepmind"
    r"|x\.?ai|deep[- ]?seek|machine\s+learning)\b"
)

# Writing and literature purpose cues for ambiguous names. Exclude broad
# laboratory terms to reduce false positives; product-specific purposes belong
# in named_context.
PURPOSE_HINT = (
    r"\b(?:edit\w*|proofread\w*|grammar\w*|spelling|language|readability"
    r"|clarity|fluency|translat\w*|draft\w*|writ(?:e|es|ing|ten)"
    r"|rewrit\w*|paraphras\w*|summari[sz]\w*"
    r"|(?-i:polish\w*|Polish(?:ed|es|ing))|literature"
    r"|brainstorm\w*|manuscript)\b"
)


# =============================================================================
# CODES: ROLE, TENSE, PURPOSE, HUMAN CHECK
# =============================================================================
@dataclass(frozen=True)
class Code:
    """Codebook entry with descriptive metadata and optional classification cues."""

    code: str
    name: str
    definition: str
    cues: str = ""


ROLES = [
    Code(
        "R1", "Authors used it",
        "The authors used AI to do part of the study or to write the "
        "manuscript.",
        cues=(
            r"\b(?:we|the\s+authors?|authors|our\s+team)\b[^.;]{0,80}"
            r"\b(?:used|use|utili[sz]ed|employed|applied|relied|asked"
            r"|prompted|consulted|leveraged|queried|instructed|entered"
            r"|uploaded|fed|ran)\b"
            r"|\b(?:was|were|has\s+been|have\s+been|is|are|being)\s+"
            r"(?:(?:also|then|additionally|subsequently|further|only"
            r"|partly|partially|primarily|mainly|solely)\s+)?"
            r"(?:used|utili[sz]ed|employed|applied|leveraged|adopted"
            r"|consulted)\b"
            r"|\b(?:with|under)\s+(?:the\s+)?(?:help|assistance|aid"
            r"|support)\s+(?:of|from)\b"
            # Exclude generic support wording that may describe funding rather
            # than use.
            r"|\b(?:help|assistance|aid)\s+(?:of|from)\s+"
            r"(?:an?\s+|the\s+)?\[AI\]"
            # Do not treat financial support as author use. Recognise
            # assisted-by wording even where bare AI is not masked.
            r"|\b(?:aided|assisted|helped|facilitated|performed"
            r"|done|conducted|generated|produced|created|translated"
            r"|transcribed|edited|checked|proofread|polished|refined"
            r"|improved|analy[sz]ed|extracted|summari[sz]ed|paraphrased"
            r"|rewritten|revised|written|drafted|developed|coded"
            r"|debugged)\s+(?:by|with|using|through|via|in)\s+"
            r"(?:an?\s+|the\s+)?(?:(?:generative\s+)?(?:ai|artificial"
            r"\s+intelligence)\s*\(\s*)?\[AI\]"
            r"|\bsupported\s+(?:with|using|through|via)\s+"
            r"(?:an?\s+|the\s+)?\[AI\]"
            r"|\b(?:using|with|via|through|by\s+means\s+of)\s+"
            r"(?:an?\s+|the\s+)?\[AI\]"
            r"|\b(?:using|with|via|through)\s+(?:an?\s+|the\s+)?"
            r"(?:[\w\u2013-]+\s+){0,5}(?:software|tools?|programs?"
            r"|programmes?|applications?|apps?|services?|platforms?"
            r"|translators?|assistants?)\s*\(\s*\[AI\]"
            r"|\[AI\]\s*(?:\([^)]{0,80}\)\s*)?for\s+(?:checking|correcting"
            r"|editing|proofreading|copy-?editing|polishing)\s+(?:the\s+"
            r"|our\s+)?(?:spelling|grammar|language|english|manuscript|text"
            r"|writing|wording|typos)\b"
            r"|\[AI\]\s*(?:\([^)]{0,80}\)\s*)?for\s+(?:proofreading"
            r"|copy-?editing|language\s+editing|grammar\s+check\w*"
            r"|spell(?:ing)?\s+check\w*)\b"
            r"|\[AI\][^.;]{0,40}\b(?:helped|assisted|aided)\b"
            # "AI-assisted" where only "AI" is the tool
            r"|\[AI\]\s*[-\u2010\u2011]\s*(?:assisted|aided)\b"
            # "We thank ChatGPT for enhancing the clarity of our writing"
            r"|\b(?:thank\w*|acknowledg\w*|grateful\s+(?:to|for)"
            r"|gratitude\s+to)\s+(?:the\s+)?(?:[\w'\u2019.\-]+\s+){0,2}?"
            r"\[AI\]\s*(?:\([^)]{0,80}\)\s*)?(?:,[^,.;]{0,60},\s*)?for\s+"
            r"(?:its\s+|their\s+)?(?:help|assistance|aid"
            r"|(?!(?:providing|funding|supporting|sponsoring)\b)\w+ing)\b"
        ),
    ),
    Code(
        "R2", "Study object",
        "The AI's answers or performance are what the study measures.",
        cues=(
            r"\b(?:evaluat\w*|compar\w*|benchmark\w*|accura\w*"
            r"|performance|rated|graded|scored|concordance|hallucinat\w*"
            r"|vignettes?|correctness|reliability|reproducibility"
            r"|capabilit\w*|ability\s+of|versus|vs\.?|sensitivity"
            r"|specificity|kappa"
            r"|(?:assess|test|examin|investigat|explor)\w*\s+(?:the\s+)?"
            r"(?:performance|accuracy|quality|ability|abilities"
            r"|capabilit\w*|responses?|outputs?|answers?|potential"
            r"|feasibility|utility|usefulness)"
            r"|tested\s+(?:on|with|against)"
            r"|(?:questions?|prompts?|cases?|queries)\s+(?:were|was)\s+"
            r"(?:posed|entered|submitted|input|asked|presented)"
            r"|readability\s+of\s+(?:the\s+)?(?:responses?|answers?"
            r"|outputs?|materials?))\b"
            r"|\[AI\](?:['\u2019]s)?\s+(?:responses?|answers?|outputs?"
            r"|recommendations?|suggestions?|diagnos[ie]s|performance)\b"
            r"|\b(?:responses?|answers?|outputs?|recommendations?)\s+"
            r"(?:of|from|by|generated\s+by|provided\s+by|produced\s+by)\s+"
            r"(?:the\s+|each\s+)?\[AI\]"
            r"|\[AI\][^.;]{0,40}\b(?:answered|responded|outperformed"
            r"|achieved)\b"
        ),
    ),
    Code(
        "R3", "Intervention",
        "AI was given to participants, patients or clinicians as part of "
        "the study.",
        cues=(
            r"\b(?:intervention\s+(?:arm|group)|control\s+(?:arm|group)"
            r"|randomi[sz]ed|(?:participants?|patients?|clinicians?)\s+"
            r"(?:used|received|interacted|were\s+(?:given|offered"
            r"|assigned|allocated))"
            r"|deploy\w*|ambient\s+(?:ai\s+)?scribes?|usability"
            r"|user\s+experience"
            r"|implemented\s+in\s+(?:clinical|routine)\s+(?:care"
            r"|practice))\b"
        ),
    ),
    Code(
        "R4", "Developed by the authors",
        "The authors built, trained or fine-tuned the model as a main "
        "contribution.",
        cues=(
            r"\b(?:fine-?tun\w*|pre-?train\w*|instruction-?tun\w*)\b"
            r"|\bwe\s+(?:have\s+)?(?:trained|developed|built|designed"
            r"|created|propose|proposed|present|introduce|implemented)\s+"
            r"(?:a\s+|an\s+|our\s+|the\s+)?(?:new\s+|novel\s+|custom\s+"
            r"|own\s+)?(?:[\w-]+\s+){0,3}(?:models?|systems?|tools?"
            r"|pipelines?|frameworks?|chatbots?|algorithms?|classifiers?"
            r"|networks?|agents?|applications?|apps?)\b"
            r"|\bour\s+(?:own\s+|new\s+|novel\s+|proposed\s+)?(?:models?"
            r"|system|tool|pipeline|framework|chatbot|algorithm"
            r"|classifier|agent)\b"
            r"|\b(?:developed|trained|built)\s+(?:a|an|our)\s+(?:new\s+"
            r"|novel\s+)?(?:model|system|tool|pipeline|framework|chatbot"
            r"|algorithm)\b"
        ),
    ),
    Code(
        "R5", "Background",
        "Others' work or a general remark, not this study.",
        cues=(
            r"\b(?:previous\s+(?:studies|work|research)|prior\s+(?:studies"
            r"|work)|recent\s+(?:studies|advances|work)|increasingly"
            r"|studies\s+have|reported\s+that|has\s+been\s+widely"
            r"|(?:has|have)\s+been\s+(?:proposed|shown|reported|suggested"
            r"|developed)|et\s+al)\b"
        ),
    ),
    Code(
        "R6", "Declared non-use",
        "An explicit statement that AI was not used.",
    ),
    Code(
        "R7", "Financial tie",
        "Conflict of interest, funding, API credits or employment at an AI "
        "company.",
        cues=(
            r"\b(?:consult\w*|advis\w*|honorari\w*|grants?|fund\w*"
            r"|employ\w*|shares?|stocks?|equity|credits?|speaker|paid"
            r"|fees?|sponsor\w*|royalt\w*|founder|board)\b"
        ),
    ),
    Code(
        "R8", "Guideline name",
        "Only the name of a reporting guideline (e.g. TRIPOD+AI). The "
        "regex screen removes these names before screening.",
    ),
    Code("R9", "Unclear", "Cannot be decided from the text."),
]

TENSES = [
    Code("E1", "Done", "The use happened (past or present perfect)."),
    Code(
        "E2", "Planned",
        "Use is planned, as in protocols ('will be used').",
        cues=(
            r"\b(?:will|shall)\s+(?:be\s+)?\w+"
            r"|\b(?:plans?|intends?)\s+to\b"
            r"|\bis\s+(?:planned|intended)\b"
            r"|\bwould\s+be\s+(?:used|applied)\b"
        ),
    ),
    Code(
        "E3", "Hypothetical",
        "Could, may, might or should; a suggestion, not a use.",
        cues=(
            r"\b(?:could|may|might|should|can)\s+(?:potentially\s+)?"
            r"(?:be\s+)?(?:used|help|helps|assist|improve|support|serve"
            r"|replace|facilitate|enable|aid)\b"
        ),
    ),
    Code("E4", "Negated", "The text says the tool was not used."),
    Code(
        "E5", "Exception",
        "Named as an exception to a non-use statement ('no AI was used "
        "except X'), so it was used.",
    ),
    Code(
        "E6", "General statement",
        "Present tense about the world ('ChatGPT is widely used').",
        cues=(
            r"\b(?:is|are)\s+(?:widely|increasingly|commonly|frequently"
            r"|often|now)\s+(?:used|adopted|applied|available)\b"
            r"|\b(?:has|have)\s+(?:recently\s+)?(?:emerged|gained"
            r"|attracted)\b"
        ),
    ),
]

# Author use requires role R1 and an affirmed-use tense.
USE_TENSES = ("E1", "E5")

PURPOSES = [
    # Writing
    Code(
        "W1", "Language editing / proofreading",
        "Grammar, spelling, clarity or readability; no new content.",
        cues=(
            r"\b(?:proofread\w*|grammar\w*|grammatical\w*|spelling|typos?"
            r"|typographical|punctuation|language\s+(?:editing|edits?"
            r"|polishing|check\w*|correction|improvement|quality"
            r"|assistance|support|review|refinement)|readability|clarity"
            r"|fluency|(?-i:polish\w*|Polish(?:ed|es|ing))|copy-?edit\w*"
            r"|linguistic\w*|wording"
            r"|phrasing|sentence\s+structure"
            r"|english[- ](?:language\s+)?(?:editing|correction|polishing"
            r"|review|quality|usage)"
            r"|(?:improv|enhanc|refin|check)\w*\s+(?:the\s+)?(?:language"
            r"|english|wording|style|flow|writing|grammar|tone|text"
            r"|readability|clarity)"
            r"|edit\w*\s+(?:of\s+)?(?:the\s+|this\s+|our\s+)?(?:text"
            r"|manuscript|paper|article|draft|language|english|writing"
            r"|wording))\b"
            # "The manuscript was edited with assistance from ChatGPT"
            r"|\b(?:manuscript|text|paper|draft|language|english|writing)"
            r"\s+(?:was|were|has\s+been|had\s+been)\s+(?:\w+\s+)?(?:edited"
            r"|proofread|polished|copy-?edited|checked|revised|improved)\b"
            # "AI-assisted editing" (only "AI-assisted" is masked)
            r"|\[AI\]\s+(?:editing|proofreading|copy-?editing)\b"
        ),
    ),
    Code(
        "W2", "Rewriting / paraphrasing / shortening",
        "Rephrasing, simplifying or condensing existing text.",
        cues=(
            r"\b(?:paraphras\w*|rephras\w*|reword\w*|rewrit\w*"
            r"|shorten\w*|condens\w*|simplif\w*|restructur\w*"
            r"|word\s+(?:count|limit))\b"
        ),
    ),
    Code(
        "W3", "Drafting text",
        "The AI produced first drafts of text (sections, abstract, title).",
        cues=(
            r"\b(?:draft\w*|compos\w*|outlin\w*"
            r"|(?:generat|writ|produc|creat)\w*\s+(?:the\s+|a\s+|an\s+)?"
            r"(?:first\s+|initial\s+)?(?:text|drafts?|abstract"
            r"|introduction|discussion|conclusions?|sections?|summary"
            r"|title|cover\s+letter|paragraphs?|content))\b"
        ),
    ),
    Code(
        "W4", "Translating the manuscript",
        "Manuscript text translated, usually into English.",
        cues=(
            r"\btranslat\w*\s+(?:of\s+)?(?:the\s+|this\s+|our\s+)?"
            r"(?:manuscript|paper|article|text)\b"
            r"|\btranslat\w*\b[^.]{0,30}\binto\s+english\b"
        ),
    ),
    Code(
        "W5", "Plain-language summary",
        "Lay or patient summary of this paper.",
        cues=(
            r"\b(?:plain[- ]language|lay)\s+summar\w*|\blay\s+abstract"
            r"|\bpatient\s+summar\w*"
        ),
    ),
    Code(
        "W9", "Writing, unspecified",
        "Writing help without details ('in preparing this manuscript').",
        cues=(
            r"\b(?:writing|written|manuscript|prepar\w*\s+(?:of\s+)?"
            r"(?:the\s+|this\s+)?(?:manuscript|paper|article|work"
            r"|report))\b"
        ),
    ),
    # Literature
    Code(
        "L1", "Literature search",
        "Finding relevant studies or building a search strategy.",
        cues=(
            r"\bliterature\s+(?:search\w*|review|identification)\b"
            r"|\bsearch\w*\s+(?:for\s+)?(?:the\s+)?(?:literature|studies"
            r"|articles|publications)\b"
            r"|\bidentif\w*\s+(?:relevant\s+)?(?:studies|articles"
            r"|literature|publications)\b"
            r"|\bsearch\s+(?:strateg\w*|strings?|terms|queries)\b"
            r"|\bboolean\b|\bmesh\s+terms\b"
        ),
    ),
    Code(
        "L2", "Study screening (systematic review)",
        "Title/abstract screening, study selection or prioritisation.",
        cues=(
            r"\b(?:title|abstract)s?\b[^.]{0,30}\bscreen\w*"
            r"|\bscreen\w*\s+(?:of\s+)?(?:the\s+)?(?:titles?|abstracts?"
            r"|records|citations|studies)\b|\bactive\s+learning\b"
            r"|\bstudy\s+selection\b"
            r"|\beligibility\s+(?:assessment|screening)\b"
        ),
    ),
    Code(
        "L3", "Data extraction from publications",
        "Pulling data out of included studies.",
        cues=(
            r"\bextract\w*\b[^.]{0,30}\bfrom\s+(?:the\s+)?(?:included\s+)?"
            r"(?:studies|articles|papers|publications|trials)\b"
            r"|\bextraction\s+of\s+data\s+from\b"
        ),
    ),
    Code(
        "L4", "Risk of bias / quality appraisal",
        "Assessing study quality or risk of bias.",
        cues=(
            r"\brisk[- ]of[- ]bias\b|\bquality\s+(?:assessment|appraisal)\b"
            r"|\bcritical\s+appraisal\b"
        ),
    ),
    Code(
        "L5", "Summarising literature",
        "Condensing or synthesising published studies.",
        cues=(
            r"\b(?:summari[sz]\w*|synthesi[sz]\w*)\s+(?:the\s+)?"
            r"(?:literature|studies|articles|papers|evidence"
            r"|publications)\b"
        ),
    ),
    Code("L9", "Literature, unspecified", "Literature work without details.",
         cues=r"\bliterature\b"),
    # Data and analysis
    Code(
        "D1", "Coding / programming",
        "Writing, debugging, converting or explaining code.",
        cues=(
            r"\b(?:code|coding\s+(?:assistance|support|errors?)"
            r"|programming|scripts?|debug\w*|python|stata|matlab|sql"
            r"|r\s+(?:code|scripts?|syntax|packages?|functions?"
            r"|programming)|(?:sas|spss)\s+(?:code|syntax|programs?"
            r"|macros?)|software\s+development)\b"
            # Programming-related coding, excluding qualitative coding and
            # biological coding sequences.
            r"|\bcoding\b(?!\s+(?:of\b|the\b|interviews?|transcripts?"
            r"|responses?|data\b|comments?|schemes?|frames?|sequences?"
            r"|regions?|variants?|genes?|rnas?|dna\b|strands?|exons?))"
        ),
    ),
    Code(
        "D2", "Statistical support",
        "Choosing tests or interpreting statistical output.",
        cues=(
            r"\bstatistic\w*\b(?!\s+(?:analys[ie]s\s+|methods?\s+)?"
            r"(?:section|paragraph|subsection|part)\b)"
            r"|\bregression\b|\bp[- ]values?\b"
            r"|\bhypothesis\s+test\w*"
        ),
    ),
    Code(
        "D3", "Extraction / annotation of study data",
        "Classifying free text, extracting variables from records, labelling "
        "data.",
        cues=(
            r"\b(?:extract\w*|annotat\w*|label\w*|classif\w*|abstract\w*)\b"
            r"[^.]{0,60}\b(?:records?|notes?|reports?|ehrs?|charts?"
            r"|free[- ]text|narratives?|documents?|images?|variables?)\b"
            r"|\binformation\s+extraction\b|\bnamed[- ]entit\w*"
            r"|\bstructured\s+data\s+from\b"
        ),
    ),
    Code(
        "D4", "Qualitative analysis",
        "Thematic coding of interviews or open-ended answers.",
        cues=(
            r"\b(?:themat\w*|qualitative|codebook|codes|themes?"
            r"|content\s+analysis|open[- ]ended\s+(?:responses?|answers?"
            r"|questions?|comments?)|coding\s+(?:of\s+)?(?:the\s+)?"
            r"(?:interviews?|transcripts?|responses?|data|comments?))\b"
        ),
    ),
    Code(
        "D5", "Transcription", "Audio recordings turned into text.",
        # Exclude biological transcription terminology.
        cues=(
            r"(?<!reverse )(?<!reverse-)(?<!vitro )\btranscri"
            r"(?!ptom|ptional|ptase|ption\s+(?:factors?|start"
            r"|regulat\w*|activit\w*|levels?|rates?|units?))\w*"
        ),
    ),
    Code(
        "D6", "Translating study materials",
        "Questionnaires, transcripts, consent forms or quotes translated.",
        cues=(
            r"\btranslat\w*\b[^.]{0,60}\b(?:questionnaires?|surveys?"
            r"|instruments?|items|transcripts?|interviews?|consent"
            r"|participants?|materials?|scales?|quotes?|quotations?)\b"
            r"|\b(?:questionnaires?|surveys?|instruments?|transcripts?"
            r"|interviews?|quotes?|quotations?)\b[^.]{0,40}\btranslat\w*"
        ),
    ),
    Code(
        "D7", "Synthetic data", "Generating artificial data or records.",
        cues=(
            r"\b(?:synthetic|simulated)\s+(?:data\w*|records?|patients?"
            r"|cohorts?|cases?)\b"
        ),
    ),
    Code(
        "D8", "Study design / ideation",
        "Research question, hypotheses or protocol ideas.",
        cues=(
            r"\b(?:hypothes[ie]s|study\s+design|research\s+(?:questions?"
            r"|ideas?)|brainstorm\w*|ideation|protocol\s+development)\b"
        ),
    ),
    Code("D9", "Data analysis, unspecified", "Analysis without details.",
         cues=r"\b(?:data\s+analys\w*|analy[sz]\w*)\b"),
    # Visual
    Code(
        "V1", "Figure or illustration generated",
        "Image, figure, plot or graphical abstract created by AI.",
        cues=(
            r"\b(?:creat\w*|generat\w*|design\w*|draw\w*|produc\w*)\b"
            r"[^.]{0,40}\b(?:figures?|illustrations?|graphical\s+abstract"
            r"|visual\s+abstract|infographics?|images?|icons?|diagrams?"
            r"|schematics?|artwork|pictures?|plots?|charts?|graphs?"
            r"|cover\s+(?:image|art))\b"
            r"|\b(?:figures?|illustrations?|graphical\s+abstract|images?"
            r"|diagrams?|schematics?|infographics?)\b[^.]{0,40}"
            r"\b(?:created|generated|designed|drawn|produced)\b"
        ),
    ),
    Code(
        "V2", "Image editing or enhancement",
        "Upscaling, retouching or generative fill (check for integrity).",
        cues=(
            r"\b(?:image|photo\w*|picture)s?\s+(?:editing|enhancement"
            r"|upscal\w*|retouch\w*|restoration)\b|\bgenerative\s+fill\b"
            r"|\bupscal\w*"
        ),
    ),
    # Other
    Code(
        "O1", "Creating study materials",
        "Questionnaire items, vignettes, exam questions or leaflets used in "
        "the study.",
        cues=(
            r"\b(?:generat\w*|creat\w*|develop\w*|draft\w*)\b[^.]{0,40}"
            r"\b(?:questionnaires?|survey\s+items?|vignettes?|scenarios?"
            r"|clinical\s+cases?|exam\w*\s+questions?|leaflets?"
            r"|patient\s+(?:information|education)|study\s+materials?)\b"
        ),
    ),
    Code(
        "O2", "References / formatting",
        "Finding, checking or formatting references or the manuscript.",
        cues=(
            r"\breferenc\w*|\bcitations?\b|\bbibliograph\w*"
            r"|\bformat\w*\s+(?:the\s+)?(?:references?|citations?"
            r"|manuscript|tables?)"
        ),
    ),
    Code(
        "O3", "Critique of the authors' draft",
        "Feedback on logic, consistency or gaps in the draft.",
        cues=(
            r"\b(?:feedback|critique|critical\s+review|logical\s+"
            r"(?:consistency|flow)|coherence|inconsistenc\w*)\b"
        ),
    ),
    Code(
        "O4", "Responding to peer review",
        "Drafting or editing the response to reviewers.",
        cues=(
            r"\b(?:response|rebuttal|reply)\s+(?:to\s+(?:the\s+)?"
            r"reviewers?|letter)\b|\breviewers?['\u2019]?\s+comments\b"
        ),
    ),
    Code("O9", "Purpose not stated", "Used, but the purpose is not given."),
    Code("O99", "Other purpose", "A purpose not listed above."),
]

# Fallback purpose codes used only in the absence of specific purposes.
UNSPECIFIED_PURPOSES = {"W9", "L9", "D9", "O9"}
DEFAULT_PURPOSE = "O9"

# Workbook purpose groups keyed by the initial letter of each code.
PURPOSE_GROUPS = {
    "W": "Writing",
    "L": "Literature",
    "D": "Data and analysis",
    "V": "Visual",
    "O": "Other",
}

# Human-oversight cues evaluated in the evidence sentence and relevant
# follow-up context.
OVERSIGHT = [
    Code(
        "H1", "Reviewed / edited by the authors",
        "The authors reviewed, edited or corrected the AI output.",
        cues=(
            r"\b(?:review\w*|edit\w*|revis\w*|refin\w*|modif\w*|correct\w*"
            r"|adjust\w*|amend\w*|proofread\w*|check\w*)\b"
            r"(?=[^.;]{0,60}\b(?:as\s+(?:needed|necessary|appropriate"
            r"|required)|by\s+(?:the\s+|all\s+)?(?:authors?|researchers?"
            r"|investigators?|us|a\s+human|humans)|manually|carefully"
            r"|thoroughly|critically|line\s+by\s+line"
            r"|before\s+(?:submission|inclusion|use))\b)"
            r"|\b(?:the\s+|all\s+)?(?:authors?|researchers?|investigators?"
            r"|we)\s+(?:(?:then|subsequently|carefully|thoroughly"
            r"|critically|manually|also|have|had|further)\s+)*"
            r"(?:review\w*|edit\w*|revis\w*|refin\w*|modif\w*|correct\w*"
            r"|check\w*|proofread\w*|verif\w*)"
            r"|\b(?:an?\s+|the\s+)?(?:independent\s+|senior\s+)?"
            r"(?:statisticians?|clinicians?|co-?authors?|editors?|experts?"
            r"|supervisors?|team\s+members?|study\s+team)\s+"
            r"(?:(?:then|subsequently|carefully|thoroughly|independently"
            r"|manually|also)\s+)*(?:review\w*|edit\w*|revis\w*"
            r"|check\w*|correct\w*|verif\w*|proofread\w*)"
            r"|(?-i:\b[A-Z]{2,4}\b)\s+(?:(?:then|also|carefully"
            r"|thoroughly|independently)\s+)?(?:review|edit|check|verif"
            r"|revis|correct|proofread)\w*"
            r"|\b(?:manually|carefully|thoroughly|critically)\s+"
            r"(?:review\w*|edit\w*|revis\w*|check\w*|correct\w*)"
            r"|\b(?:were|was)\s+(?:then\s+|subsequently\s+|all\s+)?"
            r"(?:reviewed|edited|revised|checked|corrected)\s+by\b"
        ),
    ),
    Code(
        "H2", "Authors take full responsibility",
        "The authors state they take responsibility for the content.",
        cues=(
            r"\btak(?:e|es|ing)\s+(?:full\s+|complete\s+|sole\s+"
            r"|ultimate\s+)?responsibility\b"
            r"|\b(?:full|complete|sole|ultimate)\s+responsibility\b"
            r"|\b(?:remain|remains|are|is)\s+(?:fully\s+|solely\s+"
            r"|entirely\s+)?(?:responsible|accountable)\b"
            r"|\baccountab\w*"
        ),
    ),
    Code(
        "H3", "Output verified / fact-checked",
        "The AI output was verified, validated or checked for accuracy.",
        cues=(
            r"\b(?:verif\w*|fact[- ]?check\w*|double[- ]check\w*"
            r"|cross[- ]check\w*|validat\w*|confirm\w*"
            r"|checked\s+(?:for|the)\s+(?:accuracy|correctness|errors?"
            r"|consistency|hallucinations?)"
            r"|accuracy\s+(?:was|were)\s+(?:checked|confirmed"
            r"|verified))\b"
        ),
    ),
    Code(
        "H4", "Independent human check",
        "A second person, back-translation or comparison with the source.",
        cues=(
            r"\b(?:(?:second|two|independent|human|native|bilingual"
            r"|professional)\s+(?:reviewers?|researchers?|authors?"
            r"|annotators?|coders?|raters?|translators?|speakers?"
            r"|editors?)"
            r"|manual(?:ly)?\s+(?:review\w*|check\w*|verif\w*|screen\w*"
            r"|annotat\w*|cod\w*|correct\w*|validat\w*)|by\s+hand"
            r"|back[- ]translat\w*|inter-?rater"
            r"|(?:compared|checked)\s+(?:with|against)\s+(?:the\s+)?"
            r"(?:original|source|human|manual|audio|recordings?))\b"
            r"|\b(?:compared|checked|verified|validated|cross-?checked)\b"
            r"[^.;]{0,40}\b(?:with|against)\s+(?:the\s+)?(?:original"
            r"|source|human|manual|audio|recordings?|transcripts?)\b"
        ),
    ),
    Code(
        "H5", "Use limited / human made final decisions",
        "AI did not generate content, or humans made the final decisions.",
        cues=(
            r"\b(?:final\s+(?:decisions?|judg\w*|version|interpretation)"
            r"|(?:accept\w*|reject\w*)\s+(?:or\s+(?:accept\w*|reject\w*)"
            r"\s+)?(?:the\s+)?(?:suggest\w*|changes|edits|output)"
            r"|no\s+(?:content|text|data)\s+(?:was|were)\s+(?:generated"
            r"|created)|(?:did|does|was)\s+not\s+(?:used\s+to\s+)?"
            r"(?:generate|create|write|draft|replace)\w*)\b"
        ),
    ),
]

# Follow-up oversight context must refer to the tool or its output; dedicated
# AI declarations are evaluated in full.
OVERSIGHT_CONTEXT = (
    r"\bafter\s+using\b|\b(?:this|the|these|such|its|their|all|any)\s+"
    r"(?:ai[- ]generated\s+)?(?:tools?|services?|models?|software"
    r"|chatbots?|assistants?|outputs?|suggestions?|responses?|content"
    r"|translations?|transcripts?|transcriptions?|edits|changes|code"
    r"|text)\b|\bai[- ]generated\b|\bgenerated\s+(?:by|with|content"
    r"|text|code|output)\b|\boutputs?\b"
)


# =============================================================================
# NEGATION RULES
# =============================================================================
# Negation patterns operate on evidence with tool names masked as [AI].
NEGATION_BEFORE = (
    r"\b(?:no(?!\s+(?:one|longer|doubt|matter|evidence|difference"
    r"|significant))|none\s+of\s+the|never|neither"
    r"|(?:did|do|does|have|has|had)(?:\s+not|n['\u2019]t)"
    r"|without(?:\s+the)?(?:\s+(?:use|help|assistance|aid|support))?"
    r"(?:\s+of)?)\b[^.;,]{0,40}\[AI\]"
)
# "ChatGPT was not used"
NEGATION_AFTER = (
    r"\[AI\][^.;]{0,80}\b(?:was|were|has|have|had|is|are)"
    r"(?:\s+not|n['\u2019]t)\s+(?:been\s+)?(?:used|utili[sz]ed|employed"
    r"|involved|applied|consulted)\b"
)
# Require a usage verb for pre-tool negation to disambiguate incidental "no"
# wording.
USE_VERBS = (
    r"\b(?:use[sd]?|using|usage|utili[sz]\w*|employ\w*|involv\w*"
    r"|appl(?:y|ied|ies)|assist\w*|generat\w*|creat\w*|prepar\w*"
    r"|writ\w*|draft\w*|edit\w*|produc\w*)\b"
)
# Outside dedicated declarations, require work-specific context for pre-tool
# denials.
NEGATION_CONTEXT = (
    r"\b(?:(?:this|the\s+present|the\s+current|our)\s+(?:study|work"
    r"|manuscript|article|paper|research|analysis)|manuscript|writing"
    r"|preparation)\b"
)
# Negation cues used to locate exceptions.
NEGATION_WORDS = r"\b(?:no|not|never|none|neither|nor|without)\b|n['\u2019]t\b"
# "No AI was used except Grammarly": Grammarly was used.
EXCEPTION_WORDS = (
    r"\b(?:except|apart\s+from|aside\s+from|other\s+than|besides|beyond"
    r"|with\s+the\s+exception\s+of|save\s+for)\b"
)
# Weak exception connectors require an explicit purpose construction to
# establish use rather than human-only activity.
WEAK_EXCEPTION_WORDS = r"\b(?:but|however|only|although|though|whereas)\b"
EXCEPTION_LINK = r"\b(?:for|to)\b"
# An AI statement that only says "None" or "Not applicable".
EMPTY_STATEMENT = (
    r"^(?:none|none\s+declared|nothing\s+to\s+declare|none\s+to\s+declare"
    r"|not\s+applicable|n/?a|nil|no|not\s+relevant|not\s+used)\.?$"
)
# API credits from an AI company (role R7 in any section).
API_CREDITS = (
    r"\b(?:api|cloud|compute|computing)\s+credits?\b"
    r"|\bresearcher\s+access\s+program\b"
)


# Require explicit use wording for generic AI terms in acknowledgements and
# author contributions, where institutional names and other abbreviations are
# common.
USE_NOUN = (
    r"\b(?:use|usage|utili[sz]ation|assistance)\s+of\s+(?:an?\s+|the\s+)?"
    r"(?:[\w-]+\s+){0,2}\[AI\]"
)

# Denials of additional AI use remain non-use evidence but do not contradict an
# affirmed use.
PARTIAL_DENIAL = (
    r"\b(?:no|not|nor|never|without)\b[^.;]{0,40}\b(?:other|further"
    r"|additional)\b"
    r"|\b(?:apart|aside)\s+from\s+(?:this|that|these|those|the\s+above"
    r"|the\s+use)\b|\bbeyond\s+(?:this|that)\b|\botherwise\b"
)
# Purpose-limited denials do not contradict affirmed use for another activity.
LIMITED_DENIAL = (
    r"\bnot\s+(?:been\s+)?(?:used\s+)?(?:to|for)\s+(?:the\s+)?"
    r"(?:generat|creat|writ|draft|produc|analy[sz]|interpret|replac"
    r"|design|conduct)\w*"
    r"|\b(?:no|not)\b[^.;]{0,40}\b(?:content|text|data|results?"
    r"|figures?|images?|conclusions?)\s+(?:was|were)\s+(?:generated"
    r"|created|written|produced)\b"
    r"|\b(?:did|does|do)\s+not\s+(?:generate|create|write|draft"
    r"|replace|produce)\b"
)

# Indirect AI references in declarations without explicit tool names are coded
# as T93. Empty declarations remain classified separately.
AI_REFERENCE = (
    r"\b(?:(?:this|these|such|that|those|the|any|all)\s+)?"
    r"(?:(?:ai|generative|ai[- ]based|ai[- ]assisted)\s+)?"
    r"(?:technolog(?:y|ies)|tools?(?:\s*/\s*services?)?)\b"
    r"|\b(?:this|these|such|that|those)\s+services?\b"
)


# Rescue explicit manuscript-writing and language-editing disclosures from
# unscreened sections. Exclude policy statements, third-party use and
# hypothetical use.
RESCUE_STATEMENT = (
    r"^(?!.*\b(?:should|must|might|could|whether|if|require\w*"
    r"|recommend\w*|polic(?:y|ies)|guidelines?|journals?|editors?"
    r"|reviewers?|et\s+al|studies|previous)\b)"
    r"(?=.*\b(?:the\s+authors?|we)\b"
    r"|.*\b(?:was|were|has\s+been|have\s+been)\s+(?:\w+\s+){0,2}"
    r"(?:assisted|aided|supported|edited|checked|proofread|polished"
    r"|improved|helped|used|utili[sz]ed|employed)\b)"
    r"(?=.*\b(?:manuscript|preprint|english|grammar\w*|spelling|typos?"
    r"|(?:original\s+)?authors?['\u2019]?\s+content)\b)"
    r"(?=.*\b(?:edit\w*|proofread\w*|grammar\w*|spelling|typos?|fluency"
    r"|readability|wording|writing|polish\w*|translat\w*|rephras\w*"
    r"|paraphras\w*|draft\w*|copy-?edit\w*)\b)"
)

# Completed-use wording takes precedence over later planning, possibility and
# general cues under the tense rules.
COMPLETED_USE = (
    r"\b(?:we|i|the\s+authors?|authors)\s+(?:have\s+|had\s+)?"
    r"(?:used|utili[sz]ed|employed|applied|consulted|leveraged)\b"
    r"|\b(?:was|were|has\s+been|have\s+been|had\s+been)\s+"
    r"(?:(?:also|then|additionally|subsequently|further|only"
    r"|partly|partially|primarily|mainly|solely)\s+)?"
    r"(?:used|utili[sz]ed|employed|applied|consulted|leveraged)\b"
)

# Recognise affirmed use preceding a limiting denial within the same clause.
# Evaluate text before the first negation cue with only the current tool
# masked.
AFFIRMED_USE = (
    r"\b(?:used|utili[sz]ed|employed|applied|consulted|leveraged)\s+"
    r"(?:the\s+|an?\s+)?(?:[\w.\-]+\s+){0,2}\[AI\]"
    r"|\b(?:using|with\s+the\s+(?:help|assistance|aid|support)\s+of)\s+"
    r"(?:the\s+|an?\s+)?\[AI\]"
    r"|\[AI\]\s*(?:\([^)]{0,80}\)\s*)?(?:was|were|has\s+been|have\s+been"
    r"|had\s+been)\s+(?:(?:also|then|only|solely|mainly|primarily)\s+)?"
    r"(?:used|utili[sz]ed|employed|applied|consulted|leveraged)\b"
    r"|\[AI\][^.;]{0,30}\b(?:helped|assisted|supported|aided)\b"
)
# Disambiguate generic AI terms in acknowledgements that refer to grants or
# institutional programmes.
FUNDING_CONTEXT = (
    r"\b(?:grants?|fund(?:s|ed|ing)?|financ\w*|sponsor\w*|fellowships?"
    r"|scholarships?|awards?|program(?:me)?s?|cent(?:er|re)s?"
    r"|institutes?|foundations?|initiatives?|consorti(?:um|a))\b"
)

# Classify financial and institutional support separately from author use when
# no explicit use or purpose is stated.
ORG_SUPPORT = (
    r"\b(?:supported|funded|sponsored|financed|endowed)\s+(?:in\s+part\s+"
    r"|partly\s+|partially\s+|generously\s+)?(?:by|from)\s+(?:an?\s+"
    r"|the\s+)?(?:[\w&'\u2019.\-]+\s+){0,4}?\[AI\]"
    r"|\b(?:support|funding|grants?|fellowships?|scholarships?|awards?"
    r"|donations?|gifts?)\s+(?:from|by|of)\s+(?:an?\s+|the\s+)?"
    r"(?:[\w&'\u2019.\-]+\s+){0,4}?\[AI\]"
)
# Distinguish provision of access, accounts, credits or infrastructure from
# actual tool use.
ACCESS_ONLY = (
    r"\b(?:provid\w*|grant\w*|gave|giv(?:e|es|en|ing)|offer\w*|shar\w*"
    r"|donat\w*|suppl(?:y|ied|ies|ying)|arrang\w*|facilitat\w*"
    r"|enabl\w*)\b[^.;]{0,60}\b(?:access|accounts?|subscriptions?"
    r"|licen[cs]es?|api\s+keys?|credits?|tokens?|compute|computing"
    r"\s+(?:resources?|time|power)|infrastructure|hardware|gpus?)\b"
    r"|\baccess\s+to\s+(?:an?\s+|the\s+)?(?:[\w.\-]+\s+){0,2}\[AI\]"
    r"|\[AI\]\s*(?:\([^)]{0,80}\)\s*)?(?:accounts?|subscriptions?"
    r"|licen[cs]es?|api\s+keys?|credits?|tokens?)\b"
)
# AI development teams and personnel are organisational references, not tool
# use.
AI_ORGANISATION = (
    r"\[AI\]\s*(?:[-\u2013]\s*)?(?:teams?|groups?|project|developers?"
    r"|staff|researchers?|engineers?|scientists?|labs?"
    r"|laborator(?:y|ies)|consortium|units?|cent(?:er|re)s?|division"
    r"|department|initiative|hub|fellowships?|scholarships?"
    r"|foundation)\b"
)
# =============================================================================
# OTHER RULES: VERSIONS, DATES, PROMPTS, SENTENCES
# =============================================================================
# Version text immediately following a tool name, including intervening vendor
# or location information. Each alternative provides one capture group.
VERSION_NEAR = (
    r"\s*[,(\[]?\s*"
    r"(?:(?:openai|anthropic|google(?:\s+deepmind)?|meta|microsoft"
    r"|mistral\s+ai|alibaba(?:\s+cloud)?|deepseek|xai|inc|llc|corp"
    r"|san\s+francisco|mountain\s+view|menlo\s+park|redmond|paris"
    r"|hangzhou|ca|usa|us)\b\.?[,;]?\s*){0,5}"
    r"(?:"
    r"(?:model\s+)?(?:version|ver\.)\s*(\d[\w\-]*(?:\.\d[\w\-]*)*"
    r"|gpt-?\d[\w\-]*(?:\.\d[\w\-]*)*|o\d[\w\-]*)"
    r"|v\.?\s?(\d[\w\-]*(?:\.\d[\w\-]*)*)"
    r"|(\d+\.\d+(?:\.\d+)?[a-z]?)\b"
    r"|((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
    r"\s+\d{1,2}(?:,?\s+\d{4})?\s+version)"
    r"|(\d{4}-\d{2}-\d{2})"
    r"|(gpt-?\d[\w\-]*(?:\.\d[\w\-]*)*|o\d(?:-mini|-pro)?)"
    r")"
)
# Version text immediately preceding a tool name.
VERSION_BEFORE = (
    r"(?P<version>(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"[a-z]*\.?\s+(?:\d{1,2},?\s+)?\d{4}|\d+(?:\.\d+)+)\s+version)"
    r"\s+of\s+(?:the\s+)?$"
)
# Reported tool access or use date.
ACCESS_DATE = (
    r"\b(?:accessed|queried|retrieved|prompted|consulted|used)\s+"
    r"(?:on|between|in|during|from)\s+"
    r"(?P<date>(?:\d{1,2}(?:st|nd|rd|th)?\s+)?(?:jan|feb|mar|apr|may"
    r"|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+\d{1,2}"
    r"(?:st|nd|rd|th)?)?,?\s+(?:19|20)\d{2}|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}/\d{1,2}/(?:19|20)\d{2})"
)
# Affirmative prompt-reporting cues.
PROMPTS_REPORTED = (
    r"\bprompts?\b[^.;]{0,80}\b(?:provided|available|shown|listed"
    r"|included|reported|presented|detailed|described|given|supplied)\b"
    r"|\b(?:supplement\w*|appendix|appendices|table\s+s\d+|emethods?)\b"
    r"[^.;]{0,60}\bprompts?\b"
    r"|\b(?:full|complete|exact)\s+prompts?\b"
    r"|\bprompts?\s+(?:was|were|used)\s*[:\"\u201c]"
    r"|\bthe\s+following\s+prompts?\b"
)
# Abbreviations excluded from sentence-boundary splitting.
ABBREVIATIONS = [
    "e.g", "i.e", "et al", "vs", "cf", "fig", "figs", "ref", "refs", "eq",
    "no", "nos", "dr", "prof", "mr", "mrs", "ms", "st", "approx", "ca",
    "inc", "ltd", "co", "corp", "suppl", "vol", "pp", "ver", "v", "jr",
    "dept", "univ", "incl", "esp", "resp",
]


# =============================================================================
# ARTICLE-LEVEL CODES
# =============================================================================
# Article type code mapped to its label and baseline analysis eligibility.
ARTICLE_TYPES = {
    "A1": ("Original research", True),
    "A2": ("Systematic review / meta-analysis", True),
    "A3": ("Research letter / brief report", True),
    "A4": ("Protocol", False),
    "A5": ("Narrative review", False),
    "A6": ("Editorial, comment, letter or news", False),
    "A7": ("Correction, retraction or expression of concern", False),
    "A8": ("Other (guideline, case report, ...)", False),
}

DECLARATION_STATUS = {
    "DS1": "Declared use",
    "DS2": "Declared non-use",
    "DS3": "Empty AI statement (None / Not applicable)",
    "DS4": "No AI statement found",
    "DS5": "Conflict: non-use statement and use found",
}