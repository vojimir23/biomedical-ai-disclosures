# AI disclosures in biomedical publishing, 2023–2026

This repository accompanies our study, *AI disclosures in biomedical publishing, 2023–2026: What do published AI disclosures tell medical writers?*

We examined how authors in biomedical and life science journals report their use of artificial intelligence (AI): where they disclose it, which tools they name, what they use them for and what they say about checking the output. We also looked for explicit statements that AI had not been used.

The code in this repository retrieves articles from PubMed and PubMed Central (PMC), identifies possible AI disclosures and prepares an Excel workbook for manual review. This README also explains how we classified the confirmed disclosures and calculated the results in the paper, so that readers can repeat the screening and carry out their own analysis.

We studied **reported AI use**, not actual AI use. The program does not detect AI-generated text or determine whether authors used AI without disclosing it.

## Contents

- [Journals and search strategy](#journals-and-search-strategy)
- [How we identified possible AI disclosures](#how-we-identified-possible-ai-disclosures)
  - [Which AI tools did we search for?](#which-ai-tools-did-we-search-for)
  - [Model versions and spelling variants](#model-versions-and-spelling-variants)
  - [How we distinguished tool use from other mentions of AI](#how-we-distinguished-tool-use-from-other-mentions-of-ai)
  - [Statements of non-use](#statements-of-non-use)
  - [How the search was extended](#how-the-search-was-extended)
- [Repeating the automated screening](#repeating-the-automated-screening)
  - [1. Install Python and the required packages](#1-install-python-and-the-required-packages)
  - [2. Set the search parameters](#2-set-the-search-parameters)
  - [3. Retrieve and analyse the articles](#3-retrieve-and-analyse-the-articles)
  - [4. Review the Excel workbook](#4-review-the-excel-workbook)
- [Manual verification](#manual-verification)
- [Counting articles and disclosure locations](#counting-articles-and-disclosure-locations)
- [Classification of AI tools for the paper (Figure 5)](#classification-of-ai-tools-for-the-paper-figure-5)
  - [Which tools were grouped as Other named tools?](#which-tools-were-grouped-as-other-named-tools)
  - [What we included under Generic AI terms](#what-we-included-under-generic-ai-terms)
  - [How we counted the tools](#how-we-counted-the-tools)
- [Classification of purposes (Figure 4)](#classification-of-purposes-figure-4)
- [Reporting completeness (Figure 6)](#reporting-completeness-figure-6)
- [Study dataset and limitations](#study-dataset-and-limitations)
- [Declaration of AI use](#declaration-of-ai-use)


## Journals and search strategy

We searched ten journals covering clinical medicine, biomedical research and life sciences for publication years 2023–2026.

| Journal | PubMed journal abbreviation |
| --- | --- |
| BMC Medicine | BMC Med |
| The BMJ | BMJ |
| BMJ Open | BMJ Open |
| Communications Biology | Commun Biol |
| JAMA Network Open | JAMA Netw Open |
| Nature | Nature |
| Nature Communications | Nat Commun |
| Nature Medicine | Nat Med |
| PLOS Medicine | PLoS Med |
| Signal Transduction and Targeted Therapy | Signal Transduct Target Ther |

We searched [PubMed](https://pubmed.ncbi.nlm.nih.gov/) separately for each journal and year using the National Center for Biotechnology Information (NCBI) E-utilities service. We recorded the number of records with and without the PMC Open Access filter. For screening, we selected the open-access subset and retrieved available full texts from [PMC](https://pmc.ncbi.nlm.nih.gov/). No AI-related keywords were used to select articles in PubMed.

For example, the search for BMC Medicine in 2025 was:

```text
(2025/01/01:2025/12/31[dp] AND "pubmed pmc open access"[filter]) AND "BMC Med"[ta]
```

Here, `[dp]` specifies the publication date and `[ta]` the journal title or abbreviation. We also applied a PubMed entry-date cutoff of 8 November 2026 (`datetype=edat`, `mindate=1900/01/01`, `maxdate=2026/11/08`). The cutoff concerns when a record entered PubMed, rather than its exact publication date. The 2026 data therefore represent an incomplete year.

Records with the same PubMed identifier (PMID) were counted once. If a record matched more than one publication year, we assigned it to the earliest year matched. The final screening included all article types with retrieved PMC full text. Records without retrieved full text were retained in the search results but excluded from the screening denominator.

## How we identified possible AI disclosures

We downloaded the articles in XML, a structured text format that allows the program to recognise article sections. The first screening covered eight section groups; subsequent searches extended the coverage to abstracts and the remaining article text.

| Initial screening | Additional screening |
| --- | --- |
| AI declarations, Acknowledgements, Competing interests, Methods, Author contributions, Funding, Data and code availability, Figure and table legends (including table footnotes) | Abstracts and other sections, including Introduction, Results, Discussion and author notes |

Reference lists, supplementary files, table bodies and images were not searched. Keywords were excluded from the supplementary searches. Article titles helped identify cases in which AI was the subject of a study rather than a tool used by the authors. Disclosures were also sought in notes without a dedicated AI heading and in statements about manuscript preparation elsewhere in the article.

The program uses predefined text patterns (regular expressions, or regex) to recognise tool names, spelling variants, model versions and wording that indicates AI use or non-use. No generative AI model is called by the screening scripts to read or classify articles.

### Which AI tools did we search for?

Authors may name a product, a particular model, a developer's service or simply refer to AI. We therefore used a broad search vocabulary covering general-purpose language models and tools designed for specific tasks. The configuration includes 77 search entries, many of which cover several products or model versions. The list below gives the configured entries and the names covered by the grouped entries. These are search targets, not a list of tools actually found in the study.

**General-purpose chatbots and language models**

- ChatGPT; OpenAI GPT and o-series models (e.g. GPT-3.5, GPT-4o, GPT-5, o1, o3, InstructGPT, text-davinci and OpenAI API references).
- Microsoft Copilot (including Bing Chat, Bing AI and New Bing); Gemini (including Bard, Duet AI and Google AI Studio); Claude; Perplexity; Grok; DeepSeek; Qwen (including QwQ, QVQ, Tongyi Qianwen and Quark); Llama (including Code Llama and Llama Guard); Mistral (including Mixtral, Codestral, Pixtral, Magistral and Le Chat); Gemma (including MedGemma, CodeGemma, PaliGemma and TxGemma).
- PaLM and LaMDA; Meta AI and Muse; Amazon Nova, Titan and Amazon Q; Kimi; GLM and ChatGLM (including Zhipu Qingyan, CogView and CogVLM); Doubao and ByteDance Seed (including Seed-OSS, Seed-Thinking, Cici and Coze); ERNIE (including ERNIE Bot and Wenxin Yiyan); Hunyuan and Yuanbao; MiniMax (including abab and Hailuo AI).
- Other chatbots and models: Baichuan, iFlytek Spark/Xinghuo, SparkDesk, SenseChat, SenseNova, Yi/01.AI, StepFun, MiMo, LongCat, InternLM, InternVL, Intern-S1, PanGu, Skywork, Ling, Ring, Bailing, Metaso, Tiangong AI and Manus.
- Other open-weight models: Phi, Falcon, Vicuna, Alpaca, gpt-oss, GPT-2, GPT-J, GPT-Neo/NeoX, Cohere Command and Aya, Granite, watsonx, Nemotron, Jamba, Jurassic, FLAN-T5, DBRX, MPT, SmolLM, TinyLlama, OpenChat, Zephyr, Galactica, OLMo, BLOOM/BLOOMZ, YandexGPT, GigaChat, HyperCLOVA X, EXAONE, Sarvam, Solar, Apertus, K2 Think/Horizon, PLaMo, Fugaku-LLM, Fugu-Ultra, Cerebras-GPT, BloombergGPT, Megatron-Turing, OPT, OpenAssistant and Inkling.
- Poe and HuggingChat; Other chatbots (You.com, Pi.ai, Character.ai, Jasper Chat, Phind and Duck.ai).

**Specialised tools and AI-enabled software**

- **Medical and clinical AI:** OpenEvidence; Med-PaLM, Med-Gemini and AMIE; Other medical language models (Meditron, BioGPT, BioMedLM, PMC-LLaMA, Clinical Camel, BioMistral, OpenBioLLM, MedAlpaca, ChatDoctor, Med42, Me-LLaMA, GatorTronGPT, HuatuoGPT, DoctorGLM, BianQue, Zhongjing-Llama, QiZhenGPT, DISC-MedLLM and ChatGLM-Med); Clinical AI assistants and ambient scribes (Nuance DAX, Dragon Copilot, Abridge, Nabla, Suki, Heidi Health, Ambience Healthcare, Hippocratic AI, Doximity GPT, Glass Health, ClinicalKey AI, UpToDate Expert AI and IBM Watson).
- **Literature searching and reviews:** Elicit, Consensus, SciSpace, scite, NotebookLM, ASReview; Other AI reading and search tools (ChatPDF, Scholarcy, ResearchRabbit, Humata, Explainpaper, Paper Digest, Undermind, Keenious, Iris.ai, ScholarGPT, Scopus AI and Web of Science Research Assistant); Review software with AI features (DistillerAI, RobotReviewer, RobotSearch, Abstrackr, LASER AI, Colandr, LitSuggest, SWIFT-Review, SWIFT-Active Screener, Research Screener, Rayyan, Covidence, DistillerSR, EPPI-Reviewer and Nested Knowledge).
- **Writing and language editing:** Grammarly, QuillBot, Paperpal, Writefull, Trinka, Wordtune; Other writing assistants (ProWritingAid, Jenni AI, Jasper AI, Writesonic, Copy.ai, Rytr, Notion AI, Microsoft Editor, LanguageTool, Wordvice, Scribbr, Ginger, Overleaf AI and InstaText); AI tools of editing services (AJE Digital Editing, Curie, Editage AI and Enago AI/Read).
- **Translation:** DeepL (including DeepL Write), Google Translate, Microsoft Translator; Other machine translation (Papago, Yandex Translate, Baidu Translate, SYSTRAN, Amazon Translate, Reverso, NLLB, SeamlessM4T, Youdao and Sogou Translate).
- **Speech and voice:** Whisper (including WhisperX and MacWhisper), Otter.ai; Other transcription software (Trint, Dragon NaturallySpeaking/Medical/Dictate, Rev.com, Descript, Sonix, Happy Scribe, Amazon Transcribe, Google Speech-to-Text, Azure Speech, NVivo Transcription, Temi, Fireflies.ai, Tactiq, Sembly, noScribe, AssemblyAI, Deepgram, Speechmatics, Transkriptor, aTrain and Notta); Zoom and Teams transcription; Text-to-speech and voice tools (ElevenLabs, Murf, Speechify and WellSaid Labs).
- **Coding:** GitHub Copilot, Cursor; Coding agents (Claude Code, OpenAI Codex, Gemini CLI, Devin and SWE-1); Other coding assistants (Tabnine, CodeWhisperer, Amazon Q Developer, Codeium, Windsurf, Replit AI/Agent/Ghostwriter, JetBrains AI, Gemini Code Assist, Sourcegraph Cody, StarCoder, CodeGeeX, Trae, MarsCode, Tongyi Lingma and Baidu Comate).
- **Data analysis and model platforms:** AI data-analysis assistants (Julius AI, PandasAI, Jupyter AI, Formula Bot, Advanced Data Analysis and Code Interpreter); Qualitative-analysis software with AI (NVivo, ATLAS.ti, MAXQDA and Dedoose); LLM platforms and frameworks (Ollama, LM Studio, GPT4All, llama.cpp, vLLM, LangChain, LlamaIndex, OpenRouter, Amazon Bedrock, Vertex AI, Azure AI Foundry/Studio and Hugging Face Hub/Inference).
- **Images and video:** OpenAI images and video (DALL-E, GPT Image and Sora), Midjourney, Stable Diffusion, Adobe Firefly, Google images and video (Imagen, Veo, Nano Banana, ImageFX and Google Whisk); Other image and video generators (Ideogram, Leonardo AI, Canva Magic tools, Microsoft Designer, Bing Image Creator, FLUX, Black Forest Labs, Synthesia, HeyGen, Runway, Pika, Luma, Kling, Hailuo, Seedream, Seedance, Grok Imagine, Recraft, Krea, NightCafe, Craiyon, Playground AI, Jimeng AI, Dreamina, Tongyi Wanxiang, Vidu and Wan).

**General AI terms and company references**

We also searched for Generative AI (generic), Large language model (generic), Chatbot (generic), AI (bare term), AI use in disclosures (generic), Machine translation (generic), Speech-to-text (generic), AI image generation (generic), and Model named only by its company. Examples include “generative artificial intelligence”, “GenAI”, “LLM”, “AI-assisted writing”, “neural machine translation” and “Google's large language model”. A separate entry, AI company (financial tie), identifies financial relationships in Funding and Competing interests; these do not establish tool use.

Some of these tools, such as ASReview, translation and transcription software, do not necessarily use generative AI. Other software, such as Rayyan, Covidence and qualitative-analysis programs, can be used without AI. The corresponding search rules require AI-related wording where appropriate. Including a product in the search does not mean that it was counted in the final analysis.

### Model versions and spelling variants

We did not rely on exact product names alone. The search patterns recognise many ways in which authors write names, including spaces, hyphens, common misspellings, model numbers and subscription names. Examples include:

- **ChatGPT:** Chat GPT, Chat-GPT, ChatGTP, ChatGPT-4, GPT-4o, GPT-5, GPT models with Turbo, Mini, Nano, Pro or Thinking suffixes, and ChatGPT Plus, Team and Enterprise. The o-series and some API names are recognised with appropriate wording.
- **Claude:** Anthropic Claude, Claude 2, Claude 3.5 Sonnet, Claude Opus, Claude Haiku, Claude Instant and plans such as Pro, Max and Team. Claude Code has a separate coding-agent entry in the automated screen.
- **Gemini:** Google Gemini, Gemini 1.5, Gemini 2.5 Pro, Gemini Flash, Ultra, Nano, Advanced and the earlier names Bard and Duet AI. Some forms require additional Google or AI-related wording.
- **Other model families:** DeepSeek-R1, DeepSeek-V3, DeepSeek Coder, Qwen2.5 and Qwen 2.5, Llama 3, Code Llama, Mixtral and Gemma 2B or 7B. Patterns for numerical versions allow a range of variants to be recognised without listing every release.

When possible, the program records the name as written, the version and an automated tool-family label. These labels assist the review but are not the final categories used in the paper. For example, the screening distinguishes GitHub Copilot from Microsoft Copilot; the final analysis combines them. The exact names, variants and restrictions are defined in [`table.py`](table.py), with the enabled entries in [`config.py`](config.py).

### How we distinguished tool use from other mentions of AI

The search examines wording around a recognised name, not just the name itself. It looks for expressions such as “we used”, “utilised”, “employed”, “applied”, “prompted”, “consulted”, “with the assistance of”, “generated using”, “translated with” and “was used to”. A disclosure may be written in the active or passive voice, or may acknowledge a tool's assistance without using the word “used”.

The program also checks for unrelated meanings of AI tool names, particularly in biomedical literature. Examples of the exclusions and contextual checks are:

- **Claude:** personal names such as Claude Shannon and Claude Bernard, and surnames in expressions such as Dr Claude or Pierre Claude. A name followed by a recognised model designation, associated with Anthropic or clearly used as a tool provides stronger evidence.
- **Gemini and Bard:** GEMINI clinical trials, Philips Gemini PET/CT scanners, astronomical instruments and constellations, Bard medical devices or personal names.
- **GPT, GLM, GEMMA and PaLM:** GPT as an enzyme abbreviation (alanine aminotransferase), GLM as a generalised linear model, GEMMA as genetics software used in genome-wide association studies, and PALM as a microscopy technique.
- **Perplexity, Llama and Falcon:** perplexity as a statistical parameter (e.g. t-SNE) or model metric, llamas or llama-derived antibodies, and Falcon laboratory tubes.
- **Other ambiguous names:** consensus as agreement among experts, elicit as a verb, Whisper as ordinary speech or a hearing test, Cursor as a computer pointer, Codex as in Codex Alimentarius, and Sora or Kimi as personal names. Bare Copilot is distinguished from trial names and unrelated products with Copilot in their names.
- **General AI wording:** author initials, aromatase inhibitor, grant identifiers, institutions and research programmes, and reporting guidelines such as CONSORT-AI, PRISMA-AI and TRIPOD+AI are subject to exclusions.

Depending on the name, the program may require a developer, a version, an AI-related term, a relevant task or clear wording indicating use. Some names are accepted more readily in a dedicated AI declaration than in Methods or other sections. These safeguards reduce unrelated matches but cannot eliminate them completely.

The role of AI in the article also matters. We sought the authors' own use of AI in carrying out the research or preparing the manuscript, rather than mentions of AI in earlier studies, descriptions of an intervention received by participants, evaluations of AI as a study subject, model development, proposed future use or financial relationships. The article title and other mentions of a tool help identify study-related use; clearer evidence of assistance with writing or literature work can still be retained for review.

### Statements of non-use

The program also searches for expressions such as “no”, “not”, “never” and “without” near AI terms. Wording such as “except”, “apart from”, “other than” and “but only” helps distinguish a denial from a statement describing limited AI use. The examples below are illustrative, not quotations from the dataset.

| Example statement | Interpretation for screening |
| --- | --- |
| We used Chat GPT to improve the grammar. | Possible author-use disclosure |
| ChatGPT was evaluated for its diagnostic accuracy. | AI is the subject of the study, not necessarily author assistance |
| The authors plan to use an LLM in a future study. | Planned use, not completed use |
| We did not use AI to prepare this manuscript. | Possible explicit declaration of non-use |
| No AI tools were used except Grammarly for proofreading. | Possible positive disclosure, with an exception to non-use |
| No AI was used for analysis; Claude was used for editing. | Positive use for editing, with non-use limited to analysis |

An article with at least one retained indication of completed author use is a positive candidate. An article with a retained denial and no positive author-use mention is a non-use-only candidate. The latter does not establish that AI was absent from every aspect of the work. An article with no detected statement is neither a positive nor a non-use-only candidate.

### How the search was extended

The initial eight-section search used section-specific restrictions; for example, bare “AI” was generally restricted to dedicated AI declarations and Acknowledgements, with a separate writing-related rule for Competing interests. The first supplementary pass searched abstracts and remaining text for eligible research articles using a restricted named-tool list. The final supplementary pass extended this search to all article types with full text and all enabled named and generic entries apart from the financial-tie entry. Explicit non-use was searched across all ten section groups. Earlier evidence was retained, and repeated evidence was checked to avoid adding the same statement again. The name and context safeguards remained in place.

These stages are incorporated in the public workflow described below. The output is a set of candidates and supporting evidence for manual verification, rather than a definitive classification of each article.

## Repeating the automated screening

### 1. Install Python and the required packages

Download the repository from GitHub and keep all Python files in the same folder. Install [Python](https://www.python.org/downloads/) (3.11 or later is recommended), open a terminal in the project folder and run:

```bash
python -m pip install -r requirements.txt
```

### 2. Set the search parameters

In [`config.py`](config.py), specify the journals and publication years. The supplied configuration corresponds to the full study search and uses the following settings:

```python
YEARS = [2023, 2024, 2025, 2026]

JOURNALS = {
    "BMC Medicine": "BMC Med",
    "BMJ": "BMJ",
    "BMJ Open": "BMJ Open",
    "Communications Biology": "Commun Biol",
    "JAMA Network Open": "JAMA Netw Open",
    "Nature": "Nature",
    "Nature Communications": "Nat Commun",
    "Nature Medicine": "Nat Med",
    "PLOS Medicine": "PLoS Med",
    "Signal Transduction and Targeted Therapy": "Signal Transduct Target Ther",
}

PUBMED_ENTRY_DATE_CUTOFF = "2026/11/08"
MAX_ARTICLES_PER_YEAR = None
```

Keep the existing eight entries in `SECTIONS_TO_SCREEN` in their original order and retain the enabled tool list for a reproduction attempt. The supplementary sections are added by the program itself. For a small test, you can use fewer journals or years or set `MAX_ARTICLES_PER_YEAR = 100` to limit the number of records selected per year.

Provide your email address for NCBI requests. An API key, available through an [NCBI account](https://www.ncbi.nlm.nih.gov/account/), is optional.

On Windows (PowerShell):

```powershell
$env:NCBI_EMAIL = "your.email@example.com"
```

On macOS or Linux:

```bash
export NCBI_EMAIL="your.email@example.com"
```

If you have an NCBI API key, set the `NCBI_API_KEY` environment variable in the same way. Do not share the key or commit it to GitHub.

### 3. Retrieve and analyse the articles

Run these two commands in order:

```bash
python scraper.py
python screen_full_text.py
```

| Script | Output for the full study configuration |
| --- | --- |
| `scraper.py` | `ai_use_screen_2023_2026.xlsx`: article retrieval and initial screening results |
| `screen_full_text.py` | `ai_use_fullscope_2023_2026.xlsx`: combined automated screening results, including the additional searches and suggested classifications |

The second script brings together the screening and analysis modules, including `analysis.py`. There is no need to run these modules separately. In particular, `fullscope_update.py` supplies the supplementary screening rules; its original database-related workflow is not required. No review database or generative AI service is required.

Downloaded full texts and completed screening batches are saved in `pubmed_ai_checkpoints`. Keep this folder and the raw workbook together. If retrieval is interrupted, the program can reuse completed batches when restarted with the same settings. The final script uses the saved full texts rather than downloading them again. It will not overwrite an existing output workbook; use `--output` to specify a different file name.

### 4. Review the Excel workbook

Start with the following worksheets in the full-scope workbook:

| Worksheet | What it contains |
| --- | --- |
| `Candidates` | Articles flagged for possible AI use or possible non-use only |
| `Mentions` | Matching passages, tool names, section locations, surrounding text and suggested classifications |
| `Articles` | One row per selected PMID, including article details, full-text availability and screening results |
| `Screening_counts` | Numbers of screened, flagged and unflagged articles by year and journal |
| `Journals` | PubMed search counts and queries |
| `Column_guide`, `Read_me`, `Codebook_*`, `Run_info` | Explanations of the columns, screening rules and run settings |

Use the PMID to find the supporting passages in `Mentions`, and follow the article link to check the original wording. In `Articles`, `in_analysis_scope = Yes` identifies all articles with retrieved full text. The older `in_main_analysis` field identifies research-related article types only and should not be used to define the final study population.

The workbook contains automated suggestions, not confirmed disclosures. Fields beginning with `regex_` and the field `human_oversight` are generated by the program, not by a human reviewer.

## Manual verification

We manually reviewed the flagged articles to establish whether the authors had disclosed their own use of AI in the research or manuscript preparation, explicitly declared non-use, or merely mentioned AI in another context. A disclosure could be eligible even if it did not name a tool or describe its purpose. We also skimmed the full text of randomly selected unflagged articles to check for missed disclosures, as described in the paper.

For each eligible disclosure, we recorded its location, the tool or model family, the model version, the purpose or purposes of use, reported human checks, author responsibility, date of use and whether prompts were provided, where these details were available.

The final analysis was based on these manual classifications, rather than the automated suggestions. Readers can perform the same review in Excel using the article and evidence worksheets and the classification rules below.

## Counting articles and disclosure locations

We used the current manual review answers. For Figures 2 and 3, we counted confirmed use statements in positive candidates and confirmed non-use statements in non-use-only candidates. Findings outside the corresponding candidate groups, including validation-sample findings, were not automatically added to these counts. Figure 2 counts each PMID once and divides the number of articles containing either statement by the total number of screened full-text articles in the relevant year or journal.

Figure 3 counts each article–section pair once, including both eligible use and non-use statements. For example, an article with statements in Methods and Acknowledgements contributes two locations. Locations occurring fewer than 15 times were grouped under Other sections in Figure 3A, except Additional Information, which was retained separately. For Figure 3B, locations were grouped into Acknowledgements, AI declaration, Methods and Other sections (including Additional Information). JAMA Network Open statements under Additional Information were classified accordingly when identified in the reviewed text.

Figures 4–6 used positive candidates with confirmed AI-use sections. Articles with conflicting current assessments of the same section were excluded, except for JAMA Network Open, where positive evidence was retained because some original locations shared a review label. Review completion and approval were also checked when the article-level review information was available. Only retained positive sections contributed to the content analysis, after applying the software exclusions described below. Its denominator may therefore differ from that of the AI-use statement count in Figure 2.

## Classification of AI tools for the paper (Figure 5)

During manual verification, we recorded the name of the tool or model family rather than counting every version separately. For example, GPT-4o and GPT-5 were recorded as ChatGPT, and Claude Sonnet and Claude Opus as Claude. We recorded version information separately when the authors provided it.

For Figure 5, we presented named tools separately if they were reported in at least 15 articles over the study period. Less frequently reported tools were grouped as *Other named tools*. We used *Generic AI terms* for articles that reported AI use but had only a general AI term or a broad tool label in the final review data.

| Category in Figure 5 | What it includes |
| --- | --- |
| ChatGPT | ChatGPT and the OpenAI GPT and o-series models recorded under this family |
| Claude | Claude models, including Sonnet, Opus and Haiku; Claude Code and Anthropic labels were also grouped here |
| Grammarly | Grammarly, without separating versions |
| Gemini | Gemini models, including Pro and Flash |
| Microsoft Copilot | Microsoft Copilot and GitHub Copilot |
| DeepL | DeepL and its variants when recorded under DeepL |
| DeepSeek | DeepSeek models, including R1 and V3 |
| Other named tools | Named tools or tool-family labels reported in fewer than 15 articles each |
| Generic AI terms | General AI terms and broad tool labels, counted only when the article had no retained named tool |

The search vocabulary described earlier is broader than this final classification. For example, the automated search recognises Bard alongside Gemini, but Bard was retained as a separate label in the reviewed data and appears under *Other named tools*. Similarly, Bing and PaLM and LaMDA were retained separately from Microsoft Copilot and Gemini, respectively. These groupings were used for reporting frequencies in our study; they do not imply that all products from the same developer are equivalent.

### Which tools were grouped as Other named tools?

The following are all 48 labels recorded in this group in the study's final tool table. We have kept the names as recorded in the analysis so readers can match them to the dataset.

Adobe Firefly, AI-Ready Mount Sinai, Artificial Intelligence HPC platform, ASReview, Bard, Bing, Canva, Consensus, Curie, DALL-E, Doubao, Doubao and ByteDance Seed, Editage, Elicit, EnglishEdit.ai, Grok, Harvard AI Sandbox, InstaText, JSJ, Julius AI, Kimi, Llama, Microsoft365, Midjourney, NLLB, NotebookLM, NVIVO, OpenArt, Otter.ai, otto-SR, PaLM and LaMDA, Paperpal, Penelope AI, Perplexity, Poe and HuggingChat, QuillBot, Qure, Qwen, Rayyan, Rayyan AI, SciSpace, Seamless, Seedance, vLLM, Washington University ChatGPT Beta, Whisper, Wordvice, Writefull.

Some entries represent a named service, platform or group of models rather than a single model. The analysis retained these recorded labels as separate entries unless they had been combined during standardisation.

### What we included under Generic AI terms

In the final dataset, this group contained six types of recorded label: AI (bare term), generative AI, large language model (LLM), chatbot, LLM platforms and frameworks, and Google images and video. Several of these labels could occur in the same article, but they contributed only one count to this group.

The general rule also covers unnamed tool types (such as coding agents, AI writing or editing services, machine translation, transcription and image-generation tools), broad groups beginning with “Other”, and developer names alone (such as OpenAI, Google, Microsoft, Meta or DeepMind). The analysis also treated OpenEvidence and OpenAI Codex as generic labels, although neither appears in the final tool table. A financial tie alone was not considered evidence of author use.

If an article reported a named tool as well as a generic term, we counted the named tool only. If no tool was recorded at all, the article would still be included in the AI-use analysis, but would not contribute to either tool group. In the final dataset, all 966 articles in the AI-use content analysis had a retained tool label: 884 had at least one named tool and 82 had only generic or broad labels.

### How we counted the tools

Google Translate, Adobe Illustrator, Adobe Photoshop and BioRender were excluded. If a disclosure section named only excluded software, we omitted that section from the analysis of tools, purposes and completeness (Figures 4–6). We omitted the article from these analyses only if no other eligible AI-use disclosure remained. These software exclusions did not affect the statement counts in Figures 2–3.

We counted each standardised tool label once per article, regardless of how many versions or mentions were recorded. An article could contribute to several named-tool categories.

| Example | How it was counted |
| --- | --- |
| GPT-4o and GPT-5 | ChatGPT once |
| ChatGPT and Grammarly | One count for each tool |
| AI and LLM, with no named tool | Generic AI terms once |
| Grammarly in Methods and a general reference to AI in Acknowledgements | Grammarly only |
| ChatGPT and Google Translate | ChatGPT only |
| Elicit and Perplexity | Other named tools once in Figure 5A; two tool records in Figure 5B |

Figure 5A shows how common each tool group was among articles disclosing AI use. For each group, we divided the number of articles reporting it by the total number of articles in the AI-use content analysis. As articles could report more than one tool, these percentages need not add up to 100%.

Figure 5B shows how the mix of reported tools changed from year to year. Here, the denominator is the total number of retained tool records in that year rather than the number of articles. For example, an article naming Elicit and Perplexity contributes two records to *Other named tools*, although it contributes only one article to that group in Figure 5A. Generic-only articles contribute one record each. The shares for each year add up to 100%.

## Classification of purposes (Figure 4)

We assigned all applicable categories when the authors described more than one purpose, based on the task described rather than the type of tool. The six categories and their examples are given below.

| Category | Examples |
| --- | --- |
| Language editing and refinement | Grammar, spelling, proofreading, translation, clarity and readability |
| Manuscript drafting and content development | Drafting, rewriting, structuring or summarising manuscript text |
| Literature searching and reference management | Finding publications, screening literature, extracting evidence, managing references |
| Research planning, data analysis and interpretation | Generating research ideas, study design, coding, statistical analysis, data processing and interpreting results |
| Visual content generation | Creating or editing images, figures, diagrams and graphical abstracts; visualising data when reported as visual-content creation |
| Other | A stated task not covered by the preceding categories |

For example, using ChatGPT to write statistical code and improve the manuscript's language was classified under both research planning and data analysis, and language editing. If no purpose was recorded, we classified the article as *Purpose not stated*, rather than *Other*.

Figure 4A counts each purpose once per article and includes articles with no stated purpose. Figure 4B shows the distribution of stated article–purpose records by year; an article with two purposes contributes two records. The missing-purpose category is omitted from this panel.

## Reporting completeness (Figure 6)

We assessed which details authors reported across all retained positive sections of each article. One point was awarded for each of five items: a specific named AI tool (as defined for Figure 5), an identified model version, at least one stated purpose, a reported human check and a reported date of use. The score ranged from 0 to 5. Prompt reporting was recorded separately and was not included in the score.

We distinguished author responsibility from other reported human checks using the following categories.

| Code | Type of reported oversight |
| --- | --- |
| H1 | Reviewed or edited by the authors |
| H2 | Authors take full responsibility |
| H3 | Output verified or fact-checked |
| H4 | Independent human check |
| H5 | Use limited or humans made final decisions |

Each article was then assigned to one of five groups based on all its eligible positive sections.

| Article-level group | Broad oversight | Output check (excluding responsibility alone) |
| --- | --- | --- |
| Author responsibility only (H2 alone) | Yes | No |
| Responsibility and another described check | Yes | Yes |
| Another described check without responsibility | Yes | Yes |
| Human check marked Yes, but no type or description recorded | No | No |
| No human check reported | No | No |

Other described checks include H1, H3, H4, H5 and additional meaningful check descriptions. In the paper's output-check definition, responsibility alone does not earn a completeness point. We also considered the broader definition including responsibility alone. A statement of responsibility is not evidence of a specific verification procedure. Nor does the score establish whether the AI output was correct.

The automated workbook has a separate preliminary four-item completeness measure; it is not the manually assessed five-item score used in the paper.

## Study dataset and limitations

The reviewed dataset supporting the paper is provided separately from the automated screening workbook: [ai_disclosures_use_analysis_2023_2026.xlsx](dataset/ai_disclosures_use_analysis_2023_2026.xlsx). The article identifiers and review classifications allow readers to trace the findings back to the publications and examine the reported information. The rules above explain how to group and count the reviewed findings independently; the repository does not generate the publication figures automatically.

Our findings are limited to the selected journals and available PMC Open Access full texts. A rule-based search may miss disclosures written in unexpected ways or identify unrelated mentions, and manual verification cannot establish that every disclosure was found. Differences in journal policies may also affect what authors report. Absence of a disclosure does not demonstrate non-use.

PubMed and PMC change over time, even when an entry-date cutoff is applied. For an exact comparison with the study, retain the original PMID/PMCID list, search settings, code version, raw workbook, full-text cache and reviewed data. The standalone screening runner combines the study's automated rules without the original review database; its numerical agreement with the historical results should be checked against the archived study data. Use only trusted local checkpoint files.

## Declaration of AI use

The authors declare no conflicts of interest. ChatGPT (OpenAI; GPT-6.1 and GPT-6.2) was used in October to December 2026 to refine the language of the manuscript and to assist in developing, refining and troubleshooting the regular expressions and related Python code used to identify AI tool names and their spelling variants, detect potential disclosures of AI use and declarations of non-use, and apply contextual exclusions. The authors reviewed all AI-assisted manuscript edits, and the author responsible for code development reviewed and verified the AI-assisted code by manual and automatic tests. The screening output was checked through manual review, as described in the Methods section. The authors take full responsibility for the methodology, code, interpretation of the findings and final content of the article.


