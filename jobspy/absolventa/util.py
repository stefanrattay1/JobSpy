"""
Utility functions for the Absolventa job scraper.
"""

import re
from datetime import datetime, timedelta
from typing import Optional

from jobspy.model import Location, Country, JobType
from jobspy.absolventa.constant import JOB_TYPE_MAPPING


def parse_location(location_text: str) -> Location:
    """
    Parses location text from Absolventa into a Location object.
    Format is typically: "12345 Berlin" or just "Berlin"
    
    :param location_text: Raw location text
    :return: Location object
    """
    if not location_text:
        return Location(country=Country.GERMANY)
    
    original_text = location_text.strip()
    
    # Remove common extra text that appears in card info
    unwanted_patterns = [
        r'\s*Gehaltsangabe.*$',
        r'\s*kein Anschreiben.*$',
        r'\s*Schnellbewerbung.*$',
        r'\s*Homeoffice möglich.*$',
        r'\s*Vollzeit.*$',
        r'\s*Teilzeit.*$',
        r'\s*Neu\s*$',
        r'\s*Premium\s*$',
        r'\s*\+\s*\d+\s*weitere.*$',
    ]
    
    for pattern in unwanted_patterns:
        location_text = re.sub(pattern, '', location_text, flags=re.IGNORECASE)
    
    location_text = location_text.strip()
    
    # Remove postal code if present (German postal codes are 5 digits)
    location_text = re.sub(r'^\d{5}\s*', '', location_text)
    
    # Handle "weitere Standorte" (more locations)
    if "weitere" in location_text.lower():
        # Extract the main city before "weitere"
        match = re.match(r'^([^+]+)', location_text)
        if match:
            location_text = match.group(1).strip()
    
    # Remove trailing punctuation and whitespace
    location_text = location_text.strip(' ,+-')
    
    # Split by comma for city, state format
    parts = [p.strip() for p in location_text.split(',') if p.strip()]
    
    city = parts[0] if parts else None
    state = parts[1] if len(parts) > 1 else None
    
    return Location(
        city=city,
        state=state,
        country=Country.GERMANY
    )


def parse_date(date_text: str) -> Optional[datetime]:
    """
    Parses date text from Absolventa into a datetime object.
    Format: "Veröffentlicht am 27.11.2025" or "vor X Tagen"
    
    :param date_text: Raw date text
    :return: datetime object or None
    """
    if not date_text:
        return None
    
    date_text = date_text.strip().lower()
    
    # Try "Veröffentlicht am DD.MM.YYYY" format
    match = re.search(r'(\d{1,2})\.(\d{1,2})\.(\d{4})', date_text)
    if match:
        try:
            day, month, year = match.groups()
            return datetime(int(year), int(month), int(day)).date()
        except ValueError:
            pass
    
    # Handle relative dates
    if "heute" in date_text or "neu" in date_text:
        return datetime.now().date()
    
    if "gestern" in date_text:
        return (datetime.now() - timedelta(days=1)).date()
    
    # "vor X Tagen"
    match = re.search(r'vor\s+(\d+)\s+tag', date_text)
    if match:
        days = int(match.group(1))
        return (datetime.now() - timedelta(days=days)).date()
    
    # "vor X Wochen"
    match = re.search(r'vor\s+(\d+)\s+woche', date_text)
    if match:
        weeks = int(match.group(1))
        return (datetime.now() - timedelta(weeks=weeks)).date()
    
    return None


def parse_salary(salary_text: str) -> tuple:
    """
    Parses salary text from Absolventa.
    Format: "42000 bis 75000 €" or "2000 bis 2200 €"
    
    :param salary_text: Raw salary text
    :return: tuple (min_salary, max_salary, currency, interval)
    """
    if not salary_text:
        return None, None, None, None
    
    salary_text = salary_text.strip()
    
    # Extract numbers
    numbers = re.findall(r'[\d.]+', salary_text.replace('.', '').replace(',', '.'))
    
    if len(numbers) >= 2:
        try:
            min_salary = float(numbers[0])
            max_salary = float(numbers[1])
            
            # Determine if monthly or yearly based on magnitude
            # Monthly salaries are typically under 10,000
            if max_salary < 10000:
                interval = "monthly"
            else:
                interval = "yearly"
            
            return min_salary, max_salary, "EUR", interval
        except ValueError:
            pass
    elif len(numbers) == 1:
        try:
            salary = float(numbers[0])
            interval = "monthly" if salary < 10000 else "yearly"
            return salary, salary, "EUR", interval
        except ValueError:
            pass
    
    return None, None, None, None


def is_job_remote(title: str, description: str = None, job_info: dict = None) -> bool:
    """
    Determines if a job is remote based on title, description, and job info.
    
    :param title: Job title
    :param description: Job description
    :param job_info: Additional job information dict
    :return: True if job is remote
    """
    remote_keywords = [
        "remote", "homeoffice", "home office", "home-office",
        "mobiles arbeiten", "remote work", "fernarbeit",
        "100% remote", "fully remote", "vollständig remote"
    ]
    
    text_to_check = (title or "").lower()
    if description:
        text_to_check += " " + description.lower()
    
    for keyword in remote_keywords:
        if keyword in text_to_check:
            return True
    
    # Check job_info dict for remote indicators
    if job_info:
        if job_info.get("homeoffice_moeglich"):
            return True
    
    return False


def parse_job_type(job_type_text: str) -> list:
    """
    Parses job type text into JobType enums.
    
    :param job_type_text: Raw job type text
    :return: List of JobType enums
    """
    if not job_type_text:
        return None
    
    job_type_text = job_type_text.lower()
    job_types = []
    
    for german_type, english_type in JOB_TYPE_MAPPING.items():
        if german_type in job_type_text:
            if english_type == "fulltime":
                job_types.append(JobType.FULL_TIME)
            elif english_type == "parttime":
                job_types.append(JobType.PART_TIME)
            elif english_type == "internship":
                job_types.append(JobType.INTERNSHIP)
            elif english_type == "contract":
                job_types.append(JobType.CONTRACT)
    
    return job_types if job_types else None


def extract_job_id(url: str) -> str:
    """
    Extracts job ID from Absolventa URL.
    Format: /stellenangebote/10749031-p-senior-mobile-engineer-m-w-d-react-native
    
    :param url: Job URL
    :return: Job ID string
    """
    if not url:
        return None
    
    # Extract the numeric ID from the URL path
    match = re.search(r'/stellenangebote/(\d+)', url)
    if match:
        return f"abs-{match.group(1)}"
    
    # Fallback to hash
    return f"abs-{hash(url)}"
