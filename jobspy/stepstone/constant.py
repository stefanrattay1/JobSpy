"""
StepStone.de Constants
"""

HEADERS = {
    "authority": "www.stepstone.de",
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "accept-language": "de-DE,de;q=0.9,en;q=0.8",
    "cache-control": "max-age=0",
    "sec-ch-ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

# Job type mappings for German terms
JOB_TYPE_MAPPING = {
    "feste anstellung": "Vollzeit",
    "vollzeit": "Vollzeit",
    "teilzeit": "Teilzeit",
    "befristet": "Befristet",
    "freiberuflich": "Freiberuflich",
    "praktikum": "Praktikum",
    "werkstudent": "Werkstudent",
    "ausbildung": "Ausbildung",
    "minijob": "Minijob",
}
