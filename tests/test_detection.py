"""
Regression tests for the AI-use screen: sentences that must (or must not)
be found, counted as the authors' use, put in a usage category, or given a
human check. Every error found so far is in here.

Run:  python test_detection.py        (prints a table, exit code 1 on
                                       failures)
or:   pytest test_detection.py
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from analysis import add_occurrences, code_mention
from screening import TOOL_BY_CODE, counts_as_use, declaration_status
from screening import regex_screen, screen_block
from sections import collect_sections


@dataclass
class Case:
    """One test sentence (or short statement) and what must happen."""

    name: str
    section: str
    text: str
    found: tuple = ()          # tool names that must be found (any role)
    absent: tuple = ()         # tool names that must NOT be found
    used: tuple = ()           # tool names that must count as use
    not_used: tuple = ()       # found, but must NOT count as use
    categories: dict = field(default_factory=dict)  # tool -> {U-codes}
    checks: dict = field(default_factory=dict)      # tool -> {H-codes}
    status: str = ""           # DS code (AI statements)
    article: bool = False      # screen as a whole part of an article
    no_checks: dict = field(default_factory=dict)   # tool -> H-codes
    prompts: object = None     # True/False: prompts reported (any tool)


CASES = [
    # --- Errors found in the example paper ---------------------------------
    Case("whisper with OpenAI", "methods",
         "Interviews were transcribed with Whisper (OpenAI), and two "
         "researchers checked every transcript against the audio.",
         used=("Whisper",), categories={"Whisper": {"U4"}},
         checks={"Whisper": {"H4"}}),
    Case("whisper bare, used", "methods",
         "All interviews were transcribed using Whisper and then corrected "
         "manually.",
         used=("Whisper",), checks={"Whisper": {"H1"}}),
    Case("whisper hearing test", "methods",
         "Hearing was screened with the Whisper test.",
         absent=("Whisper",)),
    Case("whisper verb", "methods",
         "Participants whispered the words twice.",
         absent=("Whisper",)),
    Case("copilot, statistician check", "methods",
         "The R analysis code was written with help from GitHub Copilot; "
         "a statistician reviewed all code line by line.",
         used=("GitHub Copilot",), categories={"GitHub Copilot": {"U4"}},
         checks={"GitHub Copilot": {"H1"}}),
    Case("drafting a statistics section", "author_contributions",
         "EF drafted the statistical analysis section with help from "
         "ChatGPT; AB checked all text.",
         used=("ChatGPT",), categories={"ChatGPT": {"U2"}},
         checks={"ChatGPT": {"H1"}}),
    Case("DALL-E icons", "figure_legends",
         "Figure 1. Study flow. DALL-E 3 was used to create the icons, "
         "which the authors then edited.",
         used=("OpenAI images and video",),
         categories={"OpenAI images and video": {"U5"}},
         checks={"OpenAI images and video": {"H1"}}),
    Case("OpenAI financial tie", "coi",
         "JS has received consulting fees from OpenAI.",
         found=("AI company (financial tie)",),
         not_used=("AI company (financial tie)",)),
    # --- Big tools without version or company --------------------------------
    Case("Claude bare in Methods", "methods",
         "We used Claude to improve the readability of the manuscript.",
         used=("Claude",), categories={"Claude": {"U1"}}),
    Case("Claude bare in Acknowledgements", "acknowledgements",
         "The authors used Claude for language editing.",
         used=("Claude",)),
    Case("Claude with version and company", "methods",
         "Claude 3.5 Sonnet (Anthropic) was used to summarise the "
         "interview notes.",
         used=("Claude",)),
    Case("Claude Shannon", "methods",
         "Entropy was defined by Claude Shannon in 1948.",
         absent=("Claude",)),
    Case("Claude as a person (thanks)", "acknowledgements",
         "We thank Claude Dupont for statistical advice.",
         absent=("Claude",)),
    Case("Claude as a person (help)", "acknowledgements",
         "We thank Claude for help with the figures.",
         absent=("Claude",)),
    Case("Gemini bare", "methods",
         "We used Gemini to improve the clarity of the text.",
         used=("Gemini",), categories={"Gemini": {"U1"}}),
    Case("Gemini PET scanner", "methods",
         "Images were acquired using a Philips Gemini TF PET/CT scanner.",
         absent=("Gemini",)),
    Case("GEMINI trial", "methods",
         "Patients were enrolled in the GEMINI trial.",
         absent=("Gemini",)),
    Case("Gemini as lab platform (precision)", "methods",
         "Data were analysed with the Gemini platform and figures were "
         "drawn in R.",
         absent=("Gemini",)),
    Case("Bard bare", "methods",
         "We used Bard to brainstorm possible research questions.",
         used=("Gemini",), categories={"Gemini": {"U4"}}),
    Case("Perplexity used", "methods",
         "We used Perplexity to search for relevant literature.",
         used=("Perplexity",), categories={"Perplexity": {"U3"}}),
    Case("Perplexity t-SNE", "methods",
         "Perplexity was set to 30 for t-SNE.",
         absent=("Perplexity",)),
    Case("perplexity metric", "methods",
         "The fine-tuned model reached a lower perplexity than the "
         "baseline.",
         absent=("Perplexity",)),
    Case("Grok bare", "methods",
         "We used Grok to draft the abstract.",
         used=("Grok",), categories={"Grok": {"U2"}}),
    Case("list of chatbots", "methods",
         "We compared answers from ChatGPT, Gemini and Claude.",
         found=("ChatGPT", "Gemini", "Claude"),
         not_used=("ChatGPT", "Gemini", "Claude")),
    Case("Julius AI", "methods",
         "Statistical analyses were performed with Julius AI.",
         used=("AI data-analysis assistants",)),
    Case("ChatGTP misspelling", "declarations",
         "The authors used ChatGTP to edit the text.",
         used=("ChatGPT",)),
    # --- Merging GPT models into ChatGPT ----------------------------------
    Case("GPT-4 far from ChatGPT stays separate", "methods",
         "ChatGPT was used for language editing, whereas data were "
         "extracted with the GPT-4 API in a separate pipeline.",
         found=("ChatGPT", "OpenAI GPT and o-series models")),
    Case("GPT-4o next to ChatGPT is its version", "declarations",
         "The authors used ChatGPT (GPT-4o) to edit the text.",
         used=("ChatGPT",), absent=("OpenAI GPT and o-series models",)),
    # --- Clauses, roles and tenses ------------------------------------------
    Case("denial in another clause", "declarations",
         "No AI tools were used for data analysis; ChatGPT was used to "
         "edit the text.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    Case("designed the study is not developing AI", "methods",
         "We designed the study and used ChatGPT to edit the manuscript.",
         used=("ChatGPT",)),
    Case("study object", "methods",
         "As a secondary aim, we tested how accurately ChatGPT (GPT-4o) "
         "answered 50 common patient questions about blood pressure.",
         found=("ChatGPT",), not_used=("ChatGPT",)),
    Case("planned use", "methods",
         "In a future trial, we plan to use ChatGPT to personalise walking "
         "goals.",
         not_used=("ChatGPT",)),
    Case("background", "methods",
         "Chatbots such as ChatGPT are increasingly used by patients.",
         not_used=("ChatGPT",)),
    Case("GEMMA genetics software", "methods",
         "Genetic associations were tested with GEMMA, a mixed-model "
         "program for GWAS that uses SNP kinship matrices.",
         absent=("Gemma",)),
    Case("llama nanobodies", "methods",
         "Nanobodies were raised by immunizing a Llama with the purified "
         "antigen.",
         absent=("Llama",)),
    # --- Purposes -----------------------------------------------------------
    Case("editing the text", "declarations",
         "ChatGPT was used for editing the text.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    Case("generic AI in Competing interests", "coi",
         "Disclosure: generative AI was used for language editing.",
         used=("Generative AI (generic)",)),
    # --- AI statement status --------------------------------------------------
    Case("limited denial is no conflict", "declarations",
         "The authors used ChatGPT to improve the language. AI was not used "
         "to generate content.",
         used=("ChatGPT",), status="DS1"),
    Case("real conflict stays a conflict", "declarations",
         "No AI tools were used in this work. ChatGPT was used to edit the "
         "text.",
         used=("ChatGPT",), status="DS5"),
    Case("exception", "declarations",
         "Apart from DeepL, which was used to translate the patient "
         "questionnaire into Croatian, no other AI tools were used.",
         used=("DeepL",), categories={"DeepL": {"U1"}}, status="DS1"),
    Case("exception before the denial, other tool denied", "declarations",
         "Apart from DeepL, no other tools such as ChatGPT were used.",
         used=("DeepL",), not_used=("ChatGPT",), status="DS1"),
    Case("'besides' that is not an exception", "declarations",
         "Besides being unreliable, ChatGPT was not used in this work.",
         not_used=("ChatGPT",)),
    # --- Llama, Gemma, Gemini versions ----------------------------------------
    Case("Llama-3 near 'blood'", "methods",
         "Llama-3 was used to extract clinical features from patient blood "
         "test records.",
         used=("Llama",)),
    Case("numbered llama in immunisation", "methods",
         "Serum was collected from llama 2 after immunization with the "
         "antigen.",
         absent=("Llama",)),
    Case("Gemma-7B in a GWAS paper", "methods",
         "Gemma-7B was used to extract phenotype descriptions from clinical "
         "notes in our GWAS cohort.",
         used=("Gemma",)),
    Case("Gemini 2 with Google", "methods",
         "Gemini 2, a Google chatbot, was used to edit the text.",
         used=("Gemini",)),
    Case("GEMINI 2 cohort", "methods",
         "Patients in GEMINI 2 were followed for 5 years.",
         absent=("Gemini",)),
    # --- Strongest use construction -------------------------------------------
    Case("Claude was used to analyse", "methods",
         "Claude was used to analyse the interview transcripts.",
         used=("Claude",)),
    Case("Cursor in ImageJ", "methods",
         "Cursor was used to select regions of interest in ImageJ.",
         absent=("Cursor",)),
    Case("Bard medical device", "methods",
         "Bard (Murray Hill, NJ) was used to drain the effusion.",
         absent=("Gemini",)),
    # --- Consensus --------------------------------------------------------------
    Case("Consensus as AI search engine", "methods",
         "We used Consensus, an AI search engine, to identify relevant "
         "papers.",
         used=("Consensus",)),
    Case("consensus in a systematic review", "methods",
         "Consensus was used to resolve disagreements during literature "
         "screening.",
         absent=("Consensus",)),
    # --- Tense and role ---------------------------------------------------------
    Case("'could' before 'we used'", "methods",
         "To determine whether AI could assist with literature synthesis, "
         "we used ChatGPT to summarise the included studies.",
         used=("ChatGPT",)),
    Case("'polished by' is use", "methods",
         "The discussion was polished by ChatGPT.",
         used=("ChatGPT",)),
    # --- Writing tools ----------------------------------------------------------
    Case("ProWriting Aid with a space", "declarations",
         "The authors used ProWriting Aid to check the grammar.",
         used=("Other writing assistants",)),
    Case("Word Tune with a space", "declarations",
         "The authors used Word Tune to improve the wording.",
         used=("Wordtune",)),
    Case("LanguageTool", "declarations",
         "Spelling was checked with LanguageTool.",
         used=("Other writing assistants",)),
    Case("'AI language tool' is not LanguageTool", "declarations",
         "The authors used an AI language tool to check the grammar.",
         absent=("Other writing assistants",)),
    # --- From the diagnostic of 9 November --------------------------------
    Case("DeepL as translation software", "methods",
         "Non-English articles were screened by a second reviewer using "
         "artificial intelligence\u2013powered translation software (DeepL "
         "Translator; DeepL).",
         used=("DeepL",)),
    Case("plane mid-journey", "methods",
         "It was possible to leave or join the plane mid-journey.",
         absent=("Midjourney",)),
    Case("Midjourney image", "figure_legends",
         "The cover image was created with Midjourney v6.",
         used=("Midjourney",)),
    Case("'ChatGPT copilot' is not Microsoft Copilot", "methods",
         "This study tested the value of the ChatGPT copilot in creating "
         "content.",
         absent=("Microsoft Copilot",)),
    Case("Microsoft Copilot", "declarations",
         "The authors used Microsoft Copilot to edit the text.",
         used=("Microsoft Copilot",)),
    Case("supplement title in AI statement", "declarations",
         "GPT-4 Prompts",
         found=("OpenAI GPT and o-series models",),
         not_used=("OpenAI GPT and o-series models",)),
    Case("evaluation study: queries to ChatGPT", "methods",
         "We evaluated the accuracy of ChatGPT responses to 50 patient "
         "questions. We also asked the queries to ChatGPT version 3.5 on "
         "February 13.",
         found=("ChatGPT",), not_used=("ChatGPT",), article=True),
    Case("evaluation study that also edits with ChatGPT", "methods",
         "We evaluated the accuracy of ChatGPT responses to 50 patient "
         "questions. ChatGPT was also used to improve the language of the "
         "manuscript.",
         used=("ChatGPT",), article=True),

    Case("'was additionally used' in Methods", "methods",
         "ChatGPT was additionally used to check the grammar.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),

             # --- From the diagnostic of 10,000 articles ---------------------------
    Case("'GPT-4 for checking spelling' in a software list", "methods",
         "GPT-4 (OpenAI) for checking spelling and grammar.",
         used=("OpenAI GPT and o-series models",),
         categories={"OpenAI GPT and o-series models": {"U1"}}),
    Case("'GPT-4 for checking drug interactions' is not use", "methods",
         "GPT-4 (OpenAI) for checking drug interactions was compared with "
         "pharmacists.",
         not_used=("OpenAI GPT and o-series models",)),
    Case("Gemini astronomy software", "acknowledgements",
         "Processed using the Gemini IRAF package and DRAGONS (Data "
         "Reduction for Astronomy from Gemini Observatory North and South).",
         absent=("Gemini",)),
    Case("Gemini SEM microscope", "methods",
         "Images were acquired using a Zeiss Gemini SEM 300 microscope and "
         "analysed with AI-based software.",
         absent=("Gemini",)),

    # --- From the code review --------------------------------------------
    Case("ChatGPT and Julius AI are two tools", "declarations",
         "The authors used ChatGPT and Julius AI to analyse the data.",
         used=("ChatGPT", "AI data-analysis assistants")),
    Case("ChatGPT Advanced Data Analysis is ChatGPT", "declarations",
         "The authors used ChatGPT (Advanced Data Analysis) to analyse the "
         "data.",
         used=("ChatGPT",), absent=("AI data-analysis assistants",)),
    Case("Microsoft Excel is no AI context", "methods",
         "Statistical analyses were performed by Claude using Microsoft "
         "Excel.",
         absent=("Claude",)),

    # --- analysis.py fixes ------------------------------------------------
    Case("same tool twice gets its own purposes", "declarations",
         "ChatGPT was used for language editing; ChatGPT was also used to "
         "write the R code.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1", "U4"}}),
    Case("AI doing the checking is no human check", "acknowledgements",
         "ChatGPT was used to verify the references.",
         used=("ChatGPT",), no_checks={"ChatGPT": ("H1", "H3")}),
    Case("human check written before the tool", "declarations",
         "The authors reviewed and edited all suggestions made by ChatGPT.",
         used=("ChatGPT",), checks={"ChatGPT": {"H1"}}),
    Case("prompts not provided", "declarations",
         "ChatGPT was used to edit the text; the prompts were not "
         "provided.",
         used=("ChatGPT",), prompts=False),
    Case("prompts provided", "declarations",
         "ChatGPT was used to edit the text; all prompts are provided in "
         "Supplementary Table 1.",
         used=("ChatGPT",), prompts=True),
    # --- categories.py fixes ------------------------------------------------
    Case("stated but unusual purpose is 'Other'", "declarations",
         "ChatGPT was used to suggest a name for the mobile app.",
         used=("ChatGPT",), categories={"ChatGPT": {"U6"}}),
    Case("vague help is 'purpose not stated'", "declarations",
         "ChatGPT was used to assist the authors.",
         used=("ChatGPT",), categories={"ChatGPT": set()}),
    Case("editing figure legends is not visual content", "declarations",
         "ChatGPT was used to edit the text and the figure legends.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    Case("'while writing the manuscript' is not drafting", "declarations",
         "While writing the manuscript, the authors used ChatGPT to check "
         "grammar.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    # --- From the second code review --------------------------------------
    Case("limited denial after a use, same sentence", "declarations",
         "ChatGPT was used to improve the language but was not used to "
         "generate content.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}, status="DS1"),
    Case("'no AI for the content' after a use", "declarations",
         "We used ChatGPT to polish the language, but no AI was used to "
         "generate the scientific content.",
         used=("ChatGPT",)),
    Case("another tool's use does not undo a denial", "declarations",
         "We used DeepL, and ChatGPT was not used.",
         used=("DeepL",), not_used=("ChatGPT",)),
    Case("'grammar and syntax' is not coding", "declarations",
         "ChatGPT was used to improve grammar and syntax.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    Case("'fine-tune the wording' is not model development",
         "declarations",
         "The authors used ChatGPT to fine-tune the wording of the "
         "manuscript.",
         used=("ChatGPT",)),
    Case("AI programme in a funding sentence is not use",
         "acknowledgements",
         "This work was supported by the Artificial Intelligence Graduate "
         "School Program.",
         absent=("AI (bare term)",)),
    # --- Offline reclassification fixes ------------------------------------
    Case("Claude Code assisted, Code availability", "data_availability",
         "In the latest stages, development of Delphy, Sapling and the "
         "analysis scripts for this paper were assisted by AI (Claude "
         "Code); all AI-generated code was carefully reviewed by the "
         "authors.",
         used=("Coding agents",), absent=("Claude",),
         categories={"Coding agents": {"U4"}},
         checks={"Coding agents": {"H1"}}),
    Case("Claude Code assisted, Acknowledgements", "acknowledgements",
         "In the latest stages, development of Delphy, Sapling and the "
         "analysis scripts for this paper were assisted by AI (Claude "
         "Code); all AI-generated code was carefully reviewed by the "
         "authors.",
         used=("Coding agents",), categories={"Coding agents": {"U4"}},
         checks={"Coding agents": {"H1"}}),
    Case("'assisted by AI (tool)' in Methods", "methods",
         "Development of the analysis scripts was assisted by AI (Claude "
         "Code).",
         used=("Coding agents",), categories={"Coding agents": {"U4"}}),
    Case("AI-assisted coding", "declarations",
         "AI-assisted coding was used to write the analysis scripts.",
         used=("Generative AI (generic)",),
         categories={"Generative AI (generic)": {"U4"}}),
    Case("scripts written with AI assistance", "methods",
         "The analysis scripts were written with AI assistance.",
         used=("Generative AI (generic)",),
         categories={"Generative AI (generic)": {"U4"}}),
    Case("edited with assistance from ChatGPT", "methods",
         "The manuscript was edited with assistance from ChatGPT.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    Case("thanking ChatGPT for clarity is use", "acknowledgements",
         "We thank ChatGPT for enhancing the clarity and correctness of "
         "our English writing.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    Case("'supported by DeepSeek-AI' is funding", "acknowledgements",
         "This research was supported by DeepSeek-AI.",
         found=("DeepSeek",), not_used=("DeepSeek",)),
    Case("Baichuan Fellowship", "acknowledgements",
         "The authors acknowledge support from the Baichuan Fellowship.",
         absent=("Other chatbots and models",)),
    Case("MIT-IBM Watson AI Lab", "acknowledgements",
         "Our research was supported by the MIT-IBM Watson AI Lab.",
         absent=("Clinical AI assistants and ambient scribes",
                 "AI (bare term)")),
    Case("Microsoft AI for Health grant", "acknowledgements",
         "This work was supported by a Microsoft AI for Health grant.",
         absent=("AI (bare term)", "Model named only by its company")),
    Case("Schmidt AI in Science Fellowship", "acknowledgements",
         "KL is supported by a Schmidt AI in Science Postdoctoral "
         "Fellowship.",
         absent=("AI (bare term)",)),
    Case("NIH grant number with AI", "acknowledgements",
         "This work was supported by NIH grant R01 AI-123456.",
         absent=("AI (bare term)",)),
    Case("initials 'AI' are a person", "acknowledgements",
         "VP and AI were supported by a research foundation.",
         absent=("AI (bare term)",)),
    Case("access to an account is not use", "acknowledgements",
         "A researcher provided access to a GPT-4 account.",
         not_used=("OpenAI GPT and o-series models",)),
    Case("API credits are not use", "acknowledgements",
         "We thank OpenAI for providing GPT-4 API credits.",
         not_used=("OpenAI GPT and o-series models",)),
    Case("the Gemini team is not use", "acknowledgements",
         "We thank the Gemini team at Google DeepMind for helpful "
         "discussions.",
         not_used=("Gemini",)),
    Case("PHIND research unit", "acknowledgements",
         "We thank the PHIND research unit for their support.",
         absent=("Other chatbots",)),
    Case("SafeTraffic Copilot", "methods",
         "SafeTraffic Copilot was evaluated on 200 traffic scenarios.",
         absent=("Microsoft Copilot",)),
    Case("bare Copilot used as a tool", "methods",
         "We used Copilot to edit the text.",
         used=("Microsoft Copilot",)),
    Case("New Bing", "declarations",
         "The authors used New Bing to improve the wording.",
         used=("Microsoft Copilot",)),
    Case("InstaText", "declarations",
         "InstaText was used for language editing.",
         used=("Other writing assistants",),
         categories={"Other writing assistants": {"U1"}}),
    Case("Curie from American Journal Experts", "declarations",
         "The manuscript was edited with Curie from American Journal "
         "Experts.",
         used=("AI tools of editing services",)),
    Case("'Polish' as a nationality is not editing", "methods",
         "ChatGPT was used to create the Polish version of the "
         "questionnaire.",
         used=("ChatGPT",), categories={"ChatGPT": {"U4"}}),
    Case("'transcriptomics' is not transcription", "methods",
         "ChatGPT was used to improve the language of this "
         "transcriptomics study.",
         used=("ChatGPT",), categories={"ChatGPT": {"U1"}}),
    Case("grant in another clause gives no purpose", "acknowledgements",
         "ChatGPT was used to check the code; this work was funded by the "
         "Polish National Science Centre.",
         used=("ChatGPT",), categories={"ChatGPT": {"U4"}}),
]

# Whole articles (JATS XML): which parts become AI statements.
XML_CASES = [
    ("JAMA supplement list is not an AI statement",
     "<article><body><sec><title>Methods</title><p>We recruited patients."
     "</p></sec></body><back><sec sec-type=\"supplementary-material\">"
     "<title>Supplement 1.</title><p>eTable 2. GPT-4 Prompts</p>"
     "<p>eAppendix. Prompt Used to Prime ChatGPT to Answer Ophthalmology "
     "Questions</p></sec></back></article>",
     False),
    ("supplementary-material element is dropped",
     "<article><body><sec><title>Methods</title><p>We recruited patients."
     "</p></sec></body><back><supplementary-material><label>Supplement 1."
     "</label><caption><p>eTable 2. GPT-4 Prompts</p></caption>"
     "</supplementary-material></back></article>",
     False),
    ("real AI statement in the back matter still counts",
     "<article><body><sec><title>Methods</title><p>We recruited patients."
     "</p></sec></body><back><notes><title>Use of ChatGPT</title>"
     "<p>ChatGPT was used to edit the language of the manuscript.</p>"
     "</notes></back></article>",
     True),
    ("JAMA 'Additional Information' disclosure counts",
     "<article><front><article-meta><author-notes><fn><p><bold>Additional "
     "Information:</bold> The authors used the ChatGPT 3.5 and 4 language "
     "model developed by OpenAI for editing of original author content to "
     "improve readability.</p></fn></author-notes></article-meta></front>"
     "<body><sec><title>Methods</title><p>We recruited patients.</p></sec>"
     "</body></article>",
     True),
    ("'Additional Information' about prompts in an evaluation paper",
     "<article><front><article-meta><author-notes><fn><p><bold>Additional "
     "Information:</bold> The prompts used with ChatGPT are provided in "
     "Supplement 1.</p></fn></author-notes></article-meta></front><body>"
     "<sec><title>Methods</title><p>We evaluated the accuracy of ChatGPT "
     "responses to 50 patient questions.</p></sec></body></article>",
     False),
    ("tool in the title is the studied tool",
     "<article><front><article-meta><title-group><article-title>Quality "
     "of ChatGPT Answers to Patient Questions</article-title></title-group>"
     "</article-meta></front><body><sec><title>Methods</title><p>We also "
     "asked the queries to ChatGPT version 3.5 on February 13.</p></sec>"
     "</body></article>",
     False),

    ("disclosure in the Discussion is found",
     "<article><body><sec><title>Methods</title><p>We recruited patients."
     "</p></sec><sec><title>Discussion</title><p>Our findings are robust. "
     "The writing of the preprint version of this manuscript was assisted "
     "by ChatGPT (specifically, GPT-4 being used for grammar and typos)."
     "</p></sec></body></article>",
     True),
    ("evaluation sentence in the Discussion is not moved",
     "<article><body><sec><title>Methods</title><p>We recruited patients."
     "</p></sec><sec><title>Discussion</title><p>In this study, we used "
     "ChatGPT to answer 50 patient questions, and two physicians rated the "
     "answers.</p></sec></body></article>",
     False),
    ("policy sentence in the Discussion is not moved",
     "<article><body><sec><title>Methods</title><p>We recruited patients."
     "</p></sec><sec><title>Discussion</title><p>Journals should require "
     "that the authors disclose whether they used ChatGPT for the writing "
     "of the manuscript.</p></sec></body></article>",
     False),
]


def tool_name(mention: dict) -> str:
    return TOOL_BY_CODE[mention["tool_code"]].name


def check(case: Case) -> list[str]:
    """Failure messages for one case (empty list = passed)."""
    if case.article:
        mentions = regex_screen({case.section: [case.text]})
    else:
        mentions = screen_block(case.text, case.section)
    names = {tool_name(m) for m in mentions}
    used = {tool_name(m) for m in mentions if counts_as_use(m)}
    coded = {}
    for mention in add_occurrences([dict(m) for m in mentions]):
        if counts_as_use(mention):
            result = code_mention(mention)
            entry = coded.setdefault(tool_name(mention),
                                     {"categories": set(), "checks": set(),
                                      "prompts": False})
            entry["categories"] |= set(result["categories"])
            entry["checks"] |= set(result["oversight"])
            entry["prompts"] = entry["prompts"] or result["prompts_reported"]

    failures = []
    for name in case.found:
        if name not in names:
            failures.append(f"not found: {name}")
    for name in case.absent:
        if name in names:
            failures.append(f"found but should not be: {name}")
    for name in case.used:
        if name not in used:
            roles = [(m["role"], m["tense"]) for m in mentions
                     if tool_name(m) == name]
            failures.append(f"not counted as use: {name} {roles or ''}")
    for name in case.not_used:
        if name not in names:
            failures.append(f"not found: {name}")
        elif name in used:
            failures.append(f"counted as use but should not be: {name}")
    for name, expected in case.categories.items():
        got = coded.get(name, {}).get("categories", set())
        if got != set(expected):
            failures.append(f"categories of {name}: got "
                            f"{sorted(got) or 'none'}, expected "
                            f"{sorted(expected)}")
    for name, expected in case.checks.items():
        got = coded.get(name, {}).get("checks", set())
        if not set(expected) <= got:
            failures.append(f"human checks of {name}: got "
                            f"{sorted(got) or 'none'}, expected at least "
                            f"{sorted(expected)}")
    for name, codes in case.no_checks.items():
        wrong = coded.get(name, {}).get("checks", set()) & set(codes)
        if wrong:
            failures.append(f"human checks of {name}: got {sorted(wrong)}, "
                            "which should not be there")
    if case.prompts is not None:
        got = any(entry["prompts"] for entry in coded.values())
        if got != case.prompts:
            failures.append(f"prompts reported: got {got}, expected "
                            f"{case.prompts}")
    if case.status:
        status = declaration_status(mentions,
                                    {"declarations": [case.text]})[:3]
        if status != case.status:
            failures.append(f"AI statement status: got {status}, expected "
                            f"{case.status}")
    return failures


def check_xml(name: str, xml: str, expect_use: bool) -> list[str]:
    """Failure messages for one whole-article case."""
    article = ET.fromstring(xml)
    mentions = regex_screen(collect_sections(article))
    used = any(counts_as_use(m) for m in mentions)
    if used != expect_use:
        found = [(tool_name(m), m["section"], m["role"]) for m in mentions]
        return [f"author use: got {used}, expected {expect_use} {found}"]
    return []


def test_cases():
    """pytest entry point: one assertion with all failures."""
    failures = {case.name: check(case) for case in CASES}
    failures.update({name: check_xml(name, xml, use)
                     for name, xml, use in XML_CASES})
    failures = {name: f for name, f in failures.items() if f}
    assert not failures, failures


def main() -> int:
    failed = 0
    results = [(case.name, check(case)) for case in CASES]
    results += [(name, check_xml(name, xml, use))
                for name, xml, use in XML_CASES]
    for name, problems in results:
        mark = "ok  " if not problems else "FAIL"
        print(f"{mark}  {name}")
        for problem in problems:
            print(f"        - {problem}")
        failed += bool(problems)
    print(f"\n{len(results) - failed} of {len(results)} cases passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())