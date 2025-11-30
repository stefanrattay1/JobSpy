import re

from jobspy.model import CompensationInterval, JobType, Compensation
from jobspy.util import get_enum_from_job_type


def get_job_type(attributes: list) -> list[JobType]:
    """
    Parses the attributes to get list of job types
    :param attributes:
    :return: list of JobType
    """
    job_types: list[JobType] = []
    for attribute in attributes:
        job_type_str = attribute["label"].replace("-", "").replace(" ", "").lower()
        job_type = get_enum_from_job_type(job_type_str)
        if job_type:
            job_types.append(job_type)
    return job_types


def get_compensation(compensation: dict) -> Compensation | None:
    """
    Parses the job to get compensation
    :param compensation:
    :return: compensation object
    """
    if not compensation["baseSalary"] and not compensation["estimated"]:
        return None
    comp = (
        compensation["baseSalary"]
        if compensation["baseSalary"]
        else compensation["estimated"]["baseSalary"]
    )
    if not comp:
        return None
    interval = get_compensation_interval(comp["unitOfWork"])
    if not interval:
        return None
    min_range = comp["range"].get("min")
    max_range = comp["range"].get("max")
    return Compensation(
        interval=interval,
        min_amount=int(min_range) if min_range is not None else None,
        max_amount=int(max_range) if max_range is not None else None,
        currency=(
            compensation["estimated"]["currencyCode"]
            if compensation["estimated"]
            else compensation["currencyCode"]
        ),
    )


def is_job_remote(job: dict, description: str) -> bool:
    """
    Searches the description, location, and attributes to check if job is remote
    """
    remote_keywords = ["remote", "work from home", "wfh"]
    is_remote_in_attributes = any(
        any(keyword in attr["label"].lower() for keyword in remote_keywords)
        for attr in job["attributes"]
    )
    is_remote_in_description = any(
        keyword in description.lower() for keyword in remote_keywords
    )
    is_remote_in_location = any(
        keyword in job["location"]["formatted"]["long"].lower()
        for keyword in remote_keywords
    )
    return is_remote_in_attributes or is_remote_in_description or is_remote_in_location


def get_compensation_interval(interval: str) -> CompensationInterval:
    interval_mapping = {
        "DAY": "DAILY",
        "YEAR": "YEARLY",
        "HOUR": "HOURLY",
        "WEEK": "WEEKLY",
        "MONTH": "MONTHLY",
    }
    mapped_interval = interval_mapping.get(interval.upper(), None)
    if mapped_interval and mapped_interval in CompensationInterval.__members__:
        return CompensationInterval[mapped_interval]
    else:
        raise ValueError(f"Unsupported interval: {interval}")


def extract_company_name_from_description(description_html: str) -> str | None:
    """Attempt to infer company name from the first paragraph of the job description HTML.

    Heuristics (German + general):
    1. Strip HTML tags.
    2. Look for patterns ending with a common legal suffix (GmbH, AG, etc.).
    3. If none found, look for organization phrases ending with generic org words (Institut, Universität, Hochschule, Zentrum, Forschungszentrum, Stiftung, Klinikum, Behörde, Ministerium, Unternehmen) optionally followed by abbreviation in parentheses.
    4. Return the most concise plausible candidate.
    """
    if not description_html:
        return None
    # Remove tags (simple & fast):
    text = re.sub(r"<[^>]+>", " ", description_html)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    # Consider only the first 300 chars to avoid grabbing from later sections
    head = text[:300]
    # Common company suffixes
    suffixes = [
        r"GmbH & Co\. KG",
        r"GmbH & Co KG",
        r"GmbH",
        r"AG",
        r"SE",
        r"KG",
        r"UG(?: \(haftungsbeschränkt\))?",
        r"Inc\.",
        r"LLC",
        r"Ltd\.",
        r"BV",
        r"SAS",
        r"S\.A\.",
        r"SRL",
        r"S\.r\.l\.",
    ]
    suffix_pattern = "(?:" + "|".join(suffixes) + ")"
    # Capture leading optional article (Die/Der/Das/The) then company words ending in suffix.
    pattern = rf"(?i)\b(?:die|der|das|the)?\s*([A-ZÄÖÜ][\w&.,'\- ]{{1,80}}?\s+{suffix_pattern})\b"
    matches = re.findall(pattern, head)
    candidates = []
    if matches:
        # re.findall returns tuples because of grouping; company name is first element
        candidates = [m[0] if isinstance(m, tuple) else m for m in matches]
        # Filter out overly long names (word count > 8)
        candidates = [c.strip().rstrip(".,") for c in candidates if len(c.split()) <= 8]
        if candidates:
            return min(candidates, key=len)

    # Secondary pass: organization endings (without legal suffix)
    org_endings = [
        "Institut", "Universität", "Hochschule", "Zentrum", "Forschungszentrum",
        "Stiftung", "Klinikum", "Behörde", "Ministerium", "Unternehmen"
    ]
    # Allow lowercase connector words inside the name
    connector = r"(?:[A-ZÄÖÜ][\wÄÖÜäöüß\-]+|für|der|die|des|und|von|für|im|am|zur|zum)"
    org_pattern = rf"((?:{connector}\s+){{0,10}}(?:{'|'.join(org_endings)}))(?:\s*\([A-Z]{2,15}\))?"
    org_matches = re.findall(org_pattern, head)
    if org_matches:
        # Clean, filter overly long or starting with unwanted words
        cleaned = []
        for m in org_matches:
            name = m.strip()
            if len(name.split()) <= 10 and len(name) >= 6 and not name.lower().startswith(("bei ", "wir ")):
                # Capitalize first char only if necessary
                cleaned.append(name.rstrip(".,"))
        if cleaned:
            # Prefer one containing a capitalized abbreviation in parentheses originally
            # (Already consumed, so fallback to shortest meaningful)
            cleaned.sort(key=len)
            return cleaned[0]
    return None
