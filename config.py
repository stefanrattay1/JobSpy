"""
Centralized Configuration Module for JobSpy

This module provides a single source of truth for all configuration constants,
environment variable handling, and default values used throughout the application.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()


# =============================================================================
# Path Configuration
# =============================================================================

SCRIPT_DIR = Path(__file__).parent
PERSONAL_DIR = Path(os.getenv("JOBSPY_PERSONAL_DIR", SCRIPT_DIR / "personal"))
REPORTS_DIR = Path(os.getenv("JOBSPY_REPORTS_DIR", SCRIPT_DIR / "reports"))
COVER_LETTERS_DIR = Path(os.getenv("JOBSPY_OUTPUT_DIR", SCRIPT_DIR / "cover_letters"))
CACHE_DIR = Path(os.getenv("JOBSPY_CACHE_DIR", SCRIPT_DIR / "cache"))
TEMPLATES_DIR = SCRIPT_DIR / "templates"


# =============================================================================
# Server Configuration
# =============================================================================

SERVER_HOST = os.getenv("JOBSPY_HOST", "127.0.0.1")
SERVER_PORT = int(os.getenv("JOBSPY_PORT", "5000"))
DEBUG_MODE = os.getenv("JOBSPY_DEBUG", "false").lower() == "true"


# =============================================================================
# API Keys
# =============================================================================

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_KEY")
HERE_API_KEY = os.getenv("HERE_API_KEY")


# =============================================================================
# AI Configuration
# =============================================================================

# Model for AI-based job sorting and ranking
AI_SORT_MODEL = os.getenv("AI_SORT_MODEL", "gpt-5-mini")

# Model for cover letter generation (more powerful model for better quality)
COVER_LETTER_MODEL = os.getenv("COVER_LETTER_MODEL", "gpt-5.1")


# =============================================================================
# Job Search Defaults
# =============================================================================

@dataclass
class JobSearchConfig:
    """Configuration for job search parameters."""
    
    sites: List[str] = field(default_factory=lambda: [
        "indeed", "linkedin", "absolventa", "stepstone"
    ])
    
    queries: List[str] = field(default_factory=lambda: [
        "process engineer",
        "process engineering simulation",
        "electrolyzer process engineer",
        "Prozessingenieur Simulation",
        "Verfahrenstechnik Simulation",
    ])
    
    locations: List[str] = field(default_factory=lambda: [
        "Düsseldorf, Germany",
        "Leverkusen, Germany",
        "Dormagen, Germany",
        "Duisburg, Germany",
        "Cologne, Germany",
        "Mülheim an der Ruhr, Germany",
        "Oberhausen, Germany",
        "Wuppertal, Germany",
    ])
    
    results_wanted: int = 70
    hours_old: int = 450
    distance_km: int = 40
    linkedin_fetch_description: bool = True
    country_indeed: str = "Germany"
    
    # Travel time settings
    home_address: str = "Adersstraße 74, Düsseldorf, Germany"
    max_drive_min: int = 45
    max_transit_min: int = 60
    
    # Processing options
    ai_sort_enabled: bool = True
    generate_reports: bool = True
    
    @classmethod
    def from_env(cls) -> "JobSearchConfig":
        """Create a JobSearchConfig from environment variables."""
        config = cls()
        
        # Override with environment variables if set
        if os.getenv("BEST_QUERIES"):
            config.queries = [
                q.strip() for q in os.getenv("BEST_QUERIES", "").split(",") 
                if q.strip()
            ]
        
        if os.getenv("LOCATIONS"):
            config.locations = [
                loc.strip() for loc in os.getenv("LOCATIONS", "").split(";") 
                if loc.strip()
            ]
        
        if os.getenv("RESULTS_WANTED"):
            config.results_wanted = int(os.getenv("RESULTS_WANTED", "70"))
        
        if os.getenv("HOURS_OLD"):
            config.hours_old = int(os.getenv("HOURS_OLD", "450"))
        
        if os.getenv("DISTANCE_KM"):
            config.distance_km = int(os.getenv("DISTANCE_KM", "40"))
        
        if os.getenv("HOME_ADDRESS"):
            config.home_address = os.getenv("HOME_ADDRESS", config.home_address)
        
        return config
    
    @property
    def distance_miles(self) -> int:
        """Convert distance_km to miles for APIs that require miles."""
        return int(self.distance_km / 1.60934)


# =============================================================================
# Content Limits
# =============================================================================

MAX_DESCRIPTION_LENGTH = 5000
MAX_COMPANY_NAME_LENGTH = 30
MAX_TITLE_LENGTH = 45


# =============================================================================
# File Patterns
# =============================================================================

# Regex pattern for allowed CSV files (prevents directory traversal)
ALLOWED_CSV_PATTERN = r'^jobs_[\w\-]+\.csv$'


# =============================================================================
# Country Mappings
# =============================================================================

COUNTRY_CODE_MAP = {
    "DE": "Germany",
    "NL": "Netherlands",
    "BE": "Belgium",
    "FR": "France",
    "LU": "Luxembourg",
    "AT": "Austria",
    "CH": "Switzerland",
    "PL": "Poland",
    "CZ": "Czechia",
    "DK": "Denmark",
}


# =============================================================================
# Logging Configuration
# =============================================================================

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


# =============================================================================
# Utility Functions
# =============================================================================

def ensure_directories() -> None:
    """Ensure all required directories exist."""
    for directory in [PERSONAL_DIR, REPORTS_DIR, COVER_LETTERS_DIR, CACHE_DIR]:
        directory.mkdir(parents=True, exist_ok=True)


def get_job_search_config() -> JobSearchConfig:
    """Get the job search configuration, loading from environment if available."""
    return JobSearchConfig.from_env()
