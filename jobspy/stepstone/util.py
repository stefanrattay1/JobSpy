"""
StepStone.de Utility Functions
"""

import re
from datetime import datetime, timedelta, date
from typing import Optional


def parse_location(location_text: str) -> tuple[Optional[str], Optional[str]]:
    """
    Parse location string from StepStone
    Returns (city, country)
    """
    if not location_text:
        return None, None
    
    # Clean the location text
    location = location_text.strip()
    
    # Remove common suffixes
    location = re.sub(r'\s*\(.*?\)', '', location)  # Remove parentheses content
    
    # Check for "Teilweise Home-Office" or remote indicators
    location = re.sub(r'\s*Teilweise Home-Office.*', '', location, flags=re.IGNORECASE)
    location = re.sub(r'\s*Home-Office.*', '', location, flags=re.IGNORECASE)
    location = re.sub(r'\s*Remote.*', '', location, flags=re.IGNORECASE)
    
    location = location.strip()
    
    if not location:
        return None, None
    
    # Split by comma for multiple locations
    parts = [p.strip() for p in location.split(',')]
    city = parts[0] if parts else None
    
    # Germany is default country for stepstone.de
    country = "Germany"
    
    return city, country


def parse_date(date_text: str) -> Optional[date]:
    """
    Parse German date strings from StepStone
    e.g., "vor 1 Tag", "vor 2 Wochen", "vor 23 Stunden"
    Returns a date object (not datetime)
    """
    if not date_text:
        return None
    
    date_text = date_text.lower().strip()
    
    # Remove "NEU" indicator if present
    date_text = date_text.replace('neu', '').strip()
    
    today = datetime.now().date()
    
    # Match patterns like "vor X Tagen/Wochen/Stunden"
    match = re.search(r'vor\s+(\d+)\s+(stunde|stunden|tag|tagen|woche|wochen|monat|monaten)', date_text)
    
    if match:
        number = int(match.group(1))
        unit = match.group(2)
        
        if 'stunde' in unit:
            return today  # Same day for hours
        elif 'tag' in unit:
            return today - timedelta(days=number)
        elif 'woche' in unit:
            return today - timedelta(weeks=number)
        elif 'monat' in unit:
            return today - timedelta(days=number * 30)
    
    # Check for "heute" (today)
    if 'heute' in date_text:
        return today
    
    # Check for "gestern" (yesterday)
    if 'gestern' in date_text:
        return today - timedelta(days=1)
    
    return None


def is_job_remote(job_text: str) -> bool:
    """
    Check if job offers remote/home-office work
    """
    if not job_text:
        return False
    
    job_text = job_text.lower()
    
    remote_indicators = [
        'home-office',
        'homeoffice',
        'remote',
        'teilweise home-office',
        'vollständig remote',
        'mobiles arbeiten',
    ]
    
    return any(indicator in job_text for indicator in remote_indicators)


def clean_job_title(title: str) -> str:
    """
    Clean job title by removing common patterns
    """
    if not title:
        return ""
    
    # Remove gender indicators
    title = re.sub(r'\s*\(m/w/d\)\s*', ' ', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\(w/m/d\)\s*', ' ', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\(d/m/w\)\s*', ' ', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\(f/m/d\)\s*', ' ', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*m/w/d\s*', ' ', title, flags=re.IGNORECASE)
    
    return title.strip()


def extract_job_id(url: str) -> Optional[str]:
    """
    Extract job ID from StepStone URL
    e.g., from /stellenangebote--Title-Location-Company--13318420-inline.html
    """
    if not url:
        return None
    
    # Pattern: --NUMBER-inline.html or --NUMBER.html
    match = re.search(r'--(\d+)(?:-inline)?\.html', url)
    if match:
        return match.group(1)
    
    return None


def build_search_url(search_term: str, location: str, page: int = 1) -> str:
    """
    Build StepStone search URL
    """
    base_url = "https://www.stepstone.de/jobs"
    
    # Clean search term for URL
    search_clean = search_term.lower().replace(' ', '-')
    
    # Clean location for URL
    location_clean = location.lower().replace(' ', '-').replace('ü', 'ue').replace('ö', 'oe').replace('ä', 'ae').replace('ß', 'ss')
    
    url = f"{base_url}/{search_clean}/in-{location_clean}"
    
    if page > 1:
        url += f"?page={page}"
    
    return url
