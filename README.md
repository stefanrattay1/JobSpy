# 🔍 JobSpy

**JobSpy** is a comprehensive job search and application toolkit that aggregates jobs from multiple job boards, enriches them with commute times, ranks them using AI, and generates personalized cover letters.

> **Note**: This project is a fork/extension of the original [python-jobspy](https://github.com/Bunsly/JobSpy) library with significant additions for travel time filtering, AI-powered job ranking, and cover letter generation.

## ✨ Features

### Job Scraping
- Scrapes job postings from **LinkedIn**, **Indeed**, **Glassdoor**, **Google**, **ZipRecruiter**, **StepStone**, **Absolventa**, and more
- Aggregates jobs into a unified dataframe
- Supports proxy rotation to bypass rate limiting
- Multi-location and multi-query searches

### Travel Time Analysis
- Calculates commute times (driving & public transit) using the **HERE API**
- Filters jobs based on maximum acceptable commute time
- Caches geocoding and routing results for efficiency

### AI-Powered Features
- **Job Ranking**: Uses OpenAI to rank jobs based on your profile and preferences
- **Cover Letter Generation**: Generates personalized cover letters based on your CV and job descriptions
- **Language Detection**: Automatically detects job language (German/English) and uses appropriate CV
- **Iterative Editing**: Refine cover letters with AI while maintaining context

### Web Interface
- Modern web UI for job search configuration
- Real-time search progress with live logging
- Browse and filter job results
- Save favorite jobs for later
- Generate and edit cover letters with one click
- Export cover letters as TXT or PDF (LaTeX)

## 📦 Installation

### Prerequisites

- Python 3.10 or higher
- LaTeX installation (for PDF cover letter generation)

### Python Dependencies

```bash
# Clone the repository
git clone https://github.com/yourusername/JobSpy.git
cd JobSpy

# Create a virtual environment (recommended)
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### LaTeX Installation (Optional - for PDF generation)

<details>
<summary><b>Ubuntu/Debian</b></summary>

```bash
sudo apt-get install texlive-latex-base texlive-fonts-recommended \
     texlive-latex-extra texlive-lang-german texlive-fonts-extra
```
</details>

<details>
<summary><b>Fedora/RHEL</b></summary>

```bash
sudo dnf install texlive-scheme-medium texlive-babel-german
```
</details>

<details>
<summary><b>macOS</b></summary>

```bash
brew install --cask mactex
# Or for a smaller installation:
brew install --cask basictex
sudo tlmgr update --self
sudo tlmgr install babel-german tgheros fontawesome collection-fontsrecommended
```
</details>

<details>
<summary><b>Windows</b></summary>

Install [MiKTeX](https://miktex.org/download). German packages will be installed automatically on first use.
</details>

## ⚙️ Configuration

### 1. Environment Variables

Create a `.env` file in the project root:

```bash
# Required for cover letter generation
OPENAI_API_KEY=your-openai-api-key

# Required for travel time calculation
HERE_API_KEY=your-here-api-key

# Optional: Your home address for commute calculations
HOME_ADDRESS="Your Street 123, City, Country"

# Optional: Web server configuration
JOBSPY_HOST=127.0.0.1
JOBSPY_PORT=5000
JOBSPY_DEBUG=false
```

### 2. Python Config (optional)

Copy and adjust the Python config without committing personal defaults:

```bash
cp config.example.py config.py
# edit config.py with your defaults (sites, queries, commute limits)
```

Environment variables still override values in `config.py`, so you can keep that file minimal.

### 3. Personal Files Setup

Copy the example files and customize them with your information:

```bash
# Cover letter generation prompt configuration
cp personal/prompt.example.json personal/prompt.json

# LaTeX cover letter template (customize with your details)
cp templates/cover_letter_template.example.tex templates/cover_letter_template.tex

# Add your CVs to the personal folder
# - personal/CV_en.pdf (English CV)
# - personal/CV_de.pdf (German CV)
```

### 4. Cache Files (Auto-generated)

The following cache files are created automatically but you can initialize them:

```bash
cp cache/geocode.example.json cache/geocode.json
cp cache/duration.example.json cache/duration.json
cp cache/saved_jobs.example.json cache/saved_jobs.json
```

## 🚀 Usage

### Web Application (Recommended)

The web application provides a user-friendly interface for all features:

```bash
python app.py
```

Then open http://127.0.0.1:5000 in your browser.

**Features:**
- **Search Tab**: Configure and run multi-location job searches
- **Jobs Tab**: Browse results, view details, generate cover letters
- **Saved Tab**: Manage saved jobs and generate cover letters

### Command Line - Job Search

For batch job searching without the web interface:

```bash
python main.py
```

**Environment variable overrides:**
```bash
# Custom queries (comma-separated)
export BEST_QUERIES="process engineer,simulation engineer"

# Custom locations (semicolon-separated)
export LOCATIONS="Berlin, Germany;Munich, Germany"

# Search parameters
export RESULTS_WANTED=50
export HOURS_OLD=168
export DISTANCE_KM=30

# Your home address for commute calculation
export HOME_ADDRESS="Your Address, City, Country"

# Enable/disable AI sorting
export AI_SORT=1
```

### Command Line - Cover Letter Generator

Interactive terminal-based cover letter generation:

```bash
python cover_letter_generator.py
```

### Command Line - Travel Time Annotation

Annotate an existing jobs CSV with commute times:

```bash
python travel_time_filter_here.py \
  --input reports/jobs.csv \
  --output reports/jobs_with_times.csv \
  --home "Your Address, City, Country" \
  --country DE \
  --max-drive 45 \
  --max-transit 60
```

## 📁 Project Structure

```
JobSpy/
├── app.py                      # Flask web application entry point
├── main.py                     # CLI job search script
├── cover_letter_generator.py   # CLI cover letter generator
├── travel_time_filter_here.py  # HERE API travel time calculations
├── ai_sorter.py                # AI-powered job ranking
├── output.py                   # Report generation utilities
├── latex_compiler.py           # LaTeX PDF compilation
├── requirements.txt            # Python dependencies
│
├── jobspy/                     # Core scraping library
│   ├── __init__.py             # Main scrape_jobs() function
│   ├── model.py                # Data models
│   ├── linkedin/               # LinkedIn scraper
│   ├── indeed/                 # Indeed scraper
│   ├── glassdoor/              # Glassdoor scraper
│   ├── stepstone/              # StepStone scraper (Germany)
│   ├── absolventa/             # Absolventa scraper (Germany)
│   └── ...                     # Other job board scrapers
│
├── routes/                     # Flask API routes
│   ├── main.py                 # Main routes
│   ├── job_search.py           # Search API endpoints
│   ├── cover_letter.py         # Cover letter API endpoints
│   └── saved_jobs.py           # Saved jobs API endpoints
│
├── templates/                  # Templates
│   ├── index.html              # Web UI
│   └── cover_letter_template.example.tex  # Example LaTeX template
│
├── personal/                   # Personal data (gitignored)
│   ├── prompt.example.json     # Example prompt config
│   ├── prompt.json             # Your prompt config
│   ├── CV_en.pdf               # Your English CV
│   └── CV_de.pdf               # Your German CV
│
├── cache/                      # Cached data (gitignored)
│   ├── geocode.json            # Geocoding cache
│   ├── duration.json           # Travel time cache
│   └── saved_jobs.json         # Saved jobs
│
├── reports/                    # Generated reports (gitignored)
│   └── jobs_*.csv              # Job search results
│
└── cover_letters/              # Generated cover letters (gitignored)
    └── *.txt, *.pdf            # Cover letter files
```

## 🔧 API Reference

### `scrape_jobs()` Parameters

```python
from jobspy import scrape_jobs

jobs = scrape_jobs(
    site_name=["indeed", "linkedin", "stepstone"],  # Job boards to scrape
    search_term="software engineer",                 # Search query
    location="Berlin, Germany",                      # Location
    distance=50,                                     # Radius in miles
    results_wanted=20,                               # Results per site
    hours_old=72,                                    # Max job age in hours
    country_indeed="Germany",                        # Country for Indeed/Glassdoor
    linkedin_fetch_description=True,                 # Fetch full LinkedIn descriptions
    description_format="markdown",                   # Output format
    enforce_annual_salary=True,                      # Normalize salaries
    verbose=1,                                       # Logging level (0-2)
)
```

<details>
<summary><b>All Parameters</b></summary>

| Parameter | Type | Description |
|-----------|------|-------------|
| `site_name` | list\|str | Job boards: linkedin, indeed, glassdoor, google, zip_recruiter, stepstone, absolventa, bayt, bdjobs, naukri |
| `search_term` | str | Search query |
| `google_search_term` | str | Specific search term for Google Jobs |
| `location` | str | Location to search |
| `distance` | int | Search radius in miles (default: 50) |
| `job_type` | str | fulltime, parttime, internship, contract |
| `is_remote` | bool | Filter for remote jobs |
| `results_wanted` | int | Number of results per site |
| `hours_old` | int | Maximum job age in hours |
| `easy_apply` | bool | Filter for easy apply jobs |
| `linkedin_fetch_description` | bool | Fetch full LinkedIn descriptions (slower) |
| `linkedin_company_ids` | list[int] | Filter by company IDs |
| `country_indeed` | str | Country for Indeed/Glassdoor |
| `enforce_annual_salary` | bool | Convert all salaries to annual |
| `description_format` | str | markdown or html |
| `proxies` | list | Proxy servers for rotation |
| `ca_cert` | str | CA certificate for proxies |
| `user_agent` | str | Custom user agent |
| `offset` | int | Start from result offset |
| `verbose` | int | Logging verbosity (0-2) |

</details>

### Supported Countries

| Region | Countries |
|--------|-----------|
| **Europe** | Germany*, Austria*, Belgium*, Czech Republic, Denmark, Finland, France*, Greece, Hungary, Ireland*, Italy*, Luxembourg, Netherlands*, Norway, Poland, Portugal, Romania, Spain*, Sweden, Switzerland*, UK*, Ukraine |
| **Americas** | Argentina, Brazil*, Canada*, Chile, Colombia, Costa Rica, Ecuador, Mexico*, Panama, Peru, USA*, Uruguay, Venezuela |
| **Asia/Pacific** | Australia*, Bahrain, China, Hong Kong*, India*, Indonesia, Israel, Japan, Kuwait, Malaysia, New Zealand*, Oman, Pakistan, Philippines, Qatar, Saudi Arabia, Singapore*, South Korea, Taiwan, Thailand, Turkey, UAE, Vietnam* |
| **Africa** | Egypt, Morocco, Nigeria, South Africa |

\* Indicates Glassdoor support

### Job Sites by Region

| Site | Best For |
|------|----------|
| **LinkedIn** | Global, professional roles |
| **Indeed** | Global, high volume |
| **Glassdoor** | Global, company reviews |
| **StepStone** | Germany, Austria, Belgium |
| **Absolventa** | Germany (graduates/students) |
| **Google Jobs** | Aggregated results |
| **ZipRecruiter** | US/Canada |
| **Bayt** | Middle East |
| **Naukri** | India |
| **BDJobs** | Bangladesh |

## 🔑 API Keys

### OpenAI API
Required for cover letter generation and AI job ranking.
Get your key at: https://platform.openai.com/api-keys

### HERE API
Required for travel time calculations.
Get your key at: https://developer.here.com/ (Free tier: 250k transactions/month)

## ⚠️ Limitations & Tips

- **Rate Limiting**: LinkedIn is most restrictive (~10 pages per IP). Use proxies for large searches.
- **Indeed**: Best scraper with minimal rate limiting.
- **Result Caps**: Most job boards cap at ~1000 results per search.
- **Indeed Search Tips**: 
  - Use `-` to exclude words
  - Use `""` for exact match
  - Example: `"process engineer" simulation -senior -manager`

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- Original [python-jobspy](https://github.com/Bunsly/JobSpy) library by Bunsly/Cullen Watson
- [HERE Developer](https://developer.here.com/) for routing APIs
- [OpenAI](https://openai.com/) for AI capabilities
