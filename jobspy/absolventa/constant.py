"""
Constants for the Absolventa job scraper.
"""

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Cache-Control": "max-age=0",
}

# Job type mappings for Absolventa
JOB_TYPE_MAPPING = {
    "festanstellung": "fulltime",
    "praktikum": "internship",
    "werkstudent": "parttime",
    "trainee": "internship",
    "teilzeit": "parttime",
    "vollzeit": "fulltime",
    "befristet": "contract",
}

# URL paths for different job types
JOB_TYPE_PATHS = {
    "fulltime": "",  # Default job search
    "internship": "/praktikum",
    "parttime": "/werkstudentenjobs",
    "trainee": "/trainee",
}
