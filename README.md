# Generative AI disclosures in biomedical publishing, 2023–2026

## About this repository

This repository contains the Python code and final dataset accompanying our study, *Generative AI disclosures in biomedical publishing, 2023–2026: What do published AI disclosures tell medical writers?*

The aim of this study was to examine how authors disclose the use of artificial intelligence (AI) in biomedical publications, which tools they use, for which purposes, and whether they describe how the AI-generated output was checked.

We collected articles from ten biomedical and life science journals using PubMed and PubMed Central (PMC). The Python code was used to retrieve full-text articles, identify potential AI-use disclosures and automatically classify the information reported by the authors.

Approximately 1,120 articles identified by the automated screening were subsequently reviewed manually to assess their eligibility and verify the information extracted by the code.

The code and final dataset are shared to allow other researchers to examine our methodology, repeat the automated screening or adapt the approach to other journals and publication periods.

## How the code works

The automated workflow consists of two main steps.

**Step 1 — Article retrieval and screening**

The program searches PubMed for articles from the selected journals and retrieves available full texts from the PubMed Central Open Access subset.

It searches relevant parts of each article, including AI declarations, Acknowledgements, Methods, Author contributions, Competing interests, Funding, Data availability statements, and figure and table captions. It also attempts to identify relevant disclosures appearing outside these sections.

The program uses predefined search terms and text-matching rules to identify AI tools and distinguish potential author use from unrelated mentions of AI or statements declaring that AI was not used.

**Step 2 — Classification and analysis**

The identified passages are analysed to extract information about the AI tools, models or versions, purposes of use, reported human verification, and other details, such as dates of use and prompts, where available.

The purposes of AI use are grouped into six categories:

1. Language editing and refinement
2. Manuscript drafting and content development
3. Literature searching and reference management
4. Research planning, data analysis and interpretation
5. Visual content generation
6. Other

More than one category may apply to an article.

The program then generates Excel tables summarising the automated findings by journal, publication year, AI tool and purpose of use.

## Python files

The code is divided into several files to make it easier to understand, maintain and adapt.

| File | Description |
|---|---|
| `scraper.py` | Runs the article retrieval and automated screening process and saves the initial findings in an Excel file. |
| `pubmed.py` | Searches PubMed, retrieves article information and downloads full texts from PubMed Central. |
| `config.py` | Defines the journals, publication years, search cutoff date, AI tools and article sections to be screened. |
| `table.py` | Contains the search terms and rules used to identify AI tools, article sections, purposes of use and statements about human verification. |
| `sections.py` | Identifies and separates the different sections of each article. |
| `screening.py` | Searches the article text for AI mentions and assesses whether they indicate use by the authors. |
| `helpers.py` | Contains supporting functions for text processing and saving downloaded articles so that they do not need to be downloaded repeatedly. |
| `report.py` | Organises the screening results and generates the initial Excel workbook. |
| `analysis.py` | Analyses the identified disclosures, classifies the reported AI use and generates summary tables. |
| `categories.py` | Defines the six categories of AI use and the rules used to assign them. |
| `postprocess_classification.py` | Reassesses previously identified AI mentions using the current classification rules and records changes to the automated classifications. |

## How to run the code

### 1. Download the files

Download this repository by selecting **Code → Download ZIP** on GitHub. Extract the files into a folder on your computer.

Keep all Python files in the same folder.

### 2. Install Python and the required packages

Python can be downloaded from [python.org](https://www.python.org/downloads/). Python 3.11 is recommended.

Open a terminal or command prompt in the folder containing the downloaded files and install the required packages:

```bash
pip install pandas requests urllib3 openpyxl
```

### 3. Set up access to PubMed

The program retrieves articles using the NCBI E-utilities service, which provides automated access to PubMed and PubMed Central.

We recommend providing your email address and an NCBI API key, particularly when downloading a large number of articles. An API key allows more requests to be made within a given period and can help speed up article retrieval.

An API key can be obtained free of charge:

1. Create or sign in to your [NCBI account](https://www.ncbi.nlm.nih.gov/account/).
2. Open your account settings.
3. Find the **API Key Management** section and create an API key.

Open `config.py` and find the following two lines:

```python
NCBI_EMAIL = os.getenv("NCBI_EMAIL", "your.email@example.com")
NCBI_API_KEY = os.getenv("NCBI_API_KEY", "")
```

Replace the example email address and the empty quotation marks with your own email address and API key, respectively, in your local copy.

Do not share or publicly upload your personal API key.

The program can also run without an API key, although downloading a large number of articles may take longer.

### 4. Check the search settings

The `config.py` file contains the settings used for this study, including the ten selected journals, publication years from 2023 to 2026, and a PubMed entry-date cutoff of November 8, 2026.

Researchers wishing to adapt the code to another study can change the journals, publication years, AI tools or sections of interest in this file.

To repeat the original screening procedure, keep the original search settings unchanged, apart from your email address and API key.

### 5. Retrieve and screen the articles

Run the following command:

```bash
python scraper.py
```

The program will search PubMed, download the available full-text articles from PubMed Central and screen them for potential AI-use disclosures.

The results will be saved in:

`ai_use_screen_2023_2026.xlsx`

Depending on the number of articles and the internet connection, this process may take a considerable amount of time.

Downloaded articles are saved locally. If the process is interrupted, running the same command again allows the program to continue without downloading all previously saved articles again.

### 6. Analyse the findings

Once the screening is complete, run:

```bash
python analysis.py
```

This step analyses the previously identified AI mentions and generates an additional Excel file:

`ai_use_analysis_2023_2026.xlsx`

The file contains article-level and AI-mention-level information, classifications of AI use, and summary tables organised by journal and publication year.

This step does not require the articles to be downloaded again.

## Final dataset and manual review

In addition to the Python code, this repository contains the final Excel dataset used in our study.

The automated screening was designed to identify potential AI-use disclosures rather than replace human assessment. Articles flagged by the program were subsequently reviewed manually to determine whether they met the study's inclusion criteria and to verify the information reported in their disclosures.

The final Excel file includes the results of this manual review and is the dataset on which the findings presented in our paper are based.

Running the Python scripts reproduces the automated part of the study, not the subsequent manual assessment. Researchers who wish to examine the manually verified findings can use the final Excel dataset directly without downloading or screening the articles again.

## Limitations and reproducibility

The automated screening relies on predefined search terms and text-matching rules. It may therefore miss disclosures expressed using unexpected wording or identify passages that do not represent eligible AI use.

Furthermore, the absence of an AI disclosure does not necessarily mean that AI was not used. This study examines reported AI use rather than actual AI use.

PubMed and PubMed Central are regularly updated. Although the original search settings are provided, repeating the search at a later date may result in differences in the number of articles retrieved.

## Contact

For questions about the study, the code or the dataset, please contact the corresponding author.

## Citation

If you use or adapt this code or dataset in your research, please cite the accompanying publication:

