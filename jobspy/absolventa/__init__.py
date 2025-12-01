"""
Absolventa.de job scraper - German job portal for graduates and young professionals.
"""

from __future__ import annotations

import html
import json
import math
import random
import time
from datetime import datetime
from typing import Optional, Dict, Any
from urllib.parse import urljoin, urlencode, quote

import regex as re
from bs4 import BeautifulSoup
from bs4.element import Tag

from jobspy.absolventa.constant import headers, JOB_TYPE_PATHS
from jobspy.absolventa.util import (
    parse_location,
    parse_date,
    parse_salary,
    is_job_remote,
    parse_job_type,
    extract_job_id,
)
from jobspy.model import (
    JobPost,
    Location,
    JobResponse,
    Country,
    Compensation,
    CompensationInterval,
    DescriptionFormat,
    Scraper,
    ScraperInput,
    Site,
    JobType,
)
from jobspy.util import (
    extract_emails_from_text,
    create_session,
    create_logger,
    remove_attributes,
    markdown_converter,
    plain_converter,
)

log = create_logger("Absolventa")


class Absolventa(Scraper):
    """
    Scraper for absolventa.de - German job portal for graduates and young professionals.
    """
    
    base_url = "https://www.absolventa.de"
    delay = 2
    band_delay = 3
    jobs_per_page = 20

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes Absolventa Scraper.
        """
        super().__init__(Site.ABSOLVENTA, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=5,
            clear_cookies=True,
        )
        self.session.headers.update(headers)
        if user_agent:
            self.session.headers["User-Agent"] = user_agent
        self.scraper_input = None
        self.country = "germany"

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes Absolventa for jobs with scraper_input criteria.
        
        :param scraper_input: Search criteria
        :return: JobResponse containing job listings
        """
        self.scraper_input = scraper_input
        job_list: list[JobPost] = []
        seen_ids = set()
        page = 1
        request_count = 0

        continue_search = lambda: len(job_list) < scraper_input.results_wanted

        while continue_search():
            request_count += 1
            log.info(
                f"search page: {request_count} / {math.ceil(scraper_input.results_wanted / self.jobs_per_page)}"
            )

            try:
                # Build search URL
                search_url = self._build_search_url(page)
                
                response = self.session.get(
                    search_url,
                    timeout=scraper_input.request_timeout,
                )

                if response.status_code != 200:
                    if response.status_code == 429:
                        log.error("429 Response - Rate limited by Absolventa")
                    else:
                        log.error(f"Absolventa response status code {response.status_code} for URL: {search_url}")
                        log.error(f"Response headers: {dict(response.headers)}")
                        log.error(f"Response text (first 500 chars): {response.text[:500] if response.text else 'Empty response'}")
                    break

                soup = BeautifulSoup(response.text, "html.parser")
                
                # Find job cards - Absolventa uses links to /stellenangebote/
                job_cards = soup.find_all("a", href=re.compile(r"/stellenangebote/\d+"))
                
                if not job_cards:
                    log.info("No more job listings found")
                    break

                # Deduplicate by href since same job can appear multiple times
                unique_hrefs = {}
                for card in job_cards:
                    href = card.get("href", "")
                    if href and "/stellenangebote/" in href and href not in unique_hrefs:
                        unique_hrefs[href] = card

                log.info(f"Found {len(unique_hrefs)} unique job cards on page {page}")

                for href, job_card in unique_hrefs.items():
                    job_id = extract_job_id(href)
                    
                    if job_id in seen_ids:
                        continue
                    seen_ids.add(job_id)

                    try:
                        job_post = self._process_job(job_card, href, job_id)
                        if job_post:
                            job_list.append(job_post)

                        if not continue_search():
                            break
                    except Exception as e:
                        log.error(f"Error processing job {job_id}: {str(e)}")

                page += 1
                
                # Check if there are more pages
                if not self._has_next_page(soup):
                    break

                # Rate limiting
                time.sleep(random.uniform(self.delay, self.delay + self.band_delay))

            except Exception as e:
                log.error(f"Error during scraping: {str(e)}")
                break

        job_list = job_list[: scraper_input.results_wanted]
        return JobResponse(jobs=job_list)

    # Mapping of English city names to German city names for Absolventa URLs
    CITY_NAME_MAPPING = {
        "cologne": "koeln",
        "munich": "muenchen",
        "nuremberg": "nuernberg",
        "frankfurt": "frankfurt-am-main",
        "hanover": "hannover",
        "vienna": "wien",
        "zurich": "zuerich",
        "basle": "basel",
        "brunswick": "braunschweig",
        "aachen": "aachen",
        "freiburg": "freiburg-im-breisgau",
    }

    def _build_search_url(self, page: int = 1) -> str:
        """
        Builds the search URL based on scraper input.
        
        :param page: Page number
        :return: Search URL string
        """
        # Determine base path based on job type
        base_path = "/jobs"
        if self.scraper_input.job_type:
            if self.scraper_input.job_type == JobType.INTERNSHIP:
                base_path = "/praktikum"
            elif self.scraper_input.job_type == JobType.PART_TIME:
                base_path = "/werkstudentenjobs"
        
        # Build location path
        location_path = ""
        if self.scraper_input.location:
            # Clean and format location for URL
            location = self.scraper_input.location.lower().strip()
            # Remove country suffix (e.g., ", Germany" or ", Deutschland")
            location = re.sub(r',\s*(germany|deutschland|de)$', '', location, flags=re.IGNORECASE)
            # Extract just the city name (first part before any comma)
            location = location.split(',')[0].strip()
            # Replace spaces with hyphens
            location = location.replace(" ", "-")
            # Convert German umlauts to ASCII equivalents
            location = location.replace("ü", "ue").replace("ä", "ae").replace("ö", "oe").replace("ß", "ss")
            # Map English city names to German equivalents
            if location in self.CITY_NAME_MAPPING:
                location = self.CITY_NAME_MAPPING[location]
            if location:
                location_path = f"/stadt/{quote(location, safe='-')}"
        
        url = f"{self.base_url}{base_path}{location_path}"
        
        # Add query parameters
        params = {}
        if self.scraper_input.search_term:
            params["search_term"] = self.scraper_input.search_term
        
        if page > 1:
            params["page"] = page
        
        if self.scraper_input.is_remote:
            params["homeoffice_moeglich"] = "true"
        
        if params:
            url += "?" + urlencode(params)
        
        return url

    def _has_next_page(self, soup: BeautifulSoup) -> bool:
        """
        Checks if there's a next page of results.
        
        :param soup: BeautifulSoup object
        :return: True if next page exists
        """
        # Look for pagination elements
        pagination = soup.find("nav", {"aria-label": re.compile(r"pagination|seiten", re.I)})
        if pagination:
            next_link = pagination.find("a", {"rel": "next"})
            return next_link is not None
        
        # Alternative: check for "Laden" (load more) button
        load_more = soup.find("button", string=re.compile(r"laden|mehr", re.I))
        return load_more is not None

    def _process_job(self, job_card: Tag, href: str, job_id: str) -> Optional[JobPost]:
        """
        Processes a job card element into a JobPost object.
        
        :param job_card: Job card element
        :param href: Job URL path
        :param job_id: Extracted job ID
        :return: JobPost object or None
        """
        try:
            job_url = urljoin(self.base_url, href)
            
            # Extract info from job card text
            card_text = job_card.get_text(separator=" ", strip=True)
            
            # Try to extract title from the card
            title = self._extract_title_from_card(job_card, card_text)
            
            # Try to extract company name
            company_name = self._extract_company_from_card(job_card, card_text)
            
            # Try to extract location
            location = self._extract_location_from_card(job_card, card_text)
            
            # Check for remote/homeoffice
            is_remote_job = "homeoffice" in card_text.lower() or "remote" in card_text.lower()
            
            # Check for salary info
            salary_match = re.search(r'(\d+)\s*bis\s*(\d+)\s*€', card_text)
            compensation = None
            if salary_match:
                min_sal, max_sal, currency, interval = parse_salary(salary_match.group())
                if min_sal and max_sal:
                    compensation = Compensation(
                        min_amount=min_sal,
                        max_amount=max_sal,
                        currency=currency or "EUR",
                        interval=CompensationInterval.YEARLY if interval == "yearly" else CompensationInterval.MONTHLY,
                    )
            
            # Fetch job details page for more information
            job_details = self._get_job_details(job_url)
            
            # Determine job type
            job_type = None
            if "praktikum" in card_text.lower() or "praktikum" in href.lower():
                job_type = [JobType.INTERNSHIP]
            elif "werkstudent" in card_text.lower():
                job_type = [JobType.PART_TIME]
            elif "festanstellung" in card_text.lower() or "vollzeit" in card_text.lower():
                job_type = [JobType.FULL_TIME]
            elif "teilzeit" in card_text.lower():
                job_type = [JobType.PART_TIME]
            
            # Use details from job page if available
            if job_details:
                if not title or title == "N/A":
                    title = job_details.get("title", title)
                if not company_name or company_name == "N/A":
                    company_name = job_details.get("company_name", company_name)
                if not location:
                    location = job_details.get("location", location)
                if job_details.get("is_remote"):
                    is_remote_job = True
                if job_details.get("job_type"):
                    job_type = job_details.get("job_type")
                if job_details.get("compensation") and not compensation:
                    compensation = job_details.get("compensation")
            
            # Create job post
            job_post = JobPost(
                id=job_id,
                title=title or "N/A",
                company_name=company_name or "N/A",
                location=location or Location(country=Country.GERMANY),
                job_url=job_url,
                date_posted=job_details.get("date_posted") if job_details else None,
                is_remote=is_remote_job,
                description=job_details.get("description") if job_details else None,
                emails=extract_emails_from_text(job_details.get("description", "")) if job_details else None,
                job_type=job_type,
                compensation=compensation,
                company_url=job_details.get("company_url") if job_details else None,
            )
            
            return job_post

        except Exception as e:
            log.error(f"Error in _process_job: {str(e)}")
            return None

    def _extract_title_from_card(self, job_card: Tag, card_text: str) -> str:
        """
        Extracts job title from job card.
        
        :param job_card: Job card element
        :param card_text: Full card text
        :return: Job title string
        """
        # The title is often the first significant text or in a specific element
        # Try common patterns
        title_elem = job_card.find(["h2", "h3", "h4", "strong"])
        if title_elem:
            return title_elem.get_text(strip=True)
        
        # Extract from URL slug
        href = job_card.get("href", "")
        if href:
            # URL format: /stellenangebote/ID-p-title-slug
            match = re.search(r'/stellenangebote/\d+-[bp]-(.+?)(?:\?|$)', href)
            if match:
                title_slug = match.group(1)
                # Convert slug to readable title
                title = title_slug.replace("-", " ").title()
                return title
        
        # Fall back to first line of card text
        lines = card_text.split("\n")
        if lines:
            return lines[0].strip()[:100]
        
        return "N/A"

    def _extract_company_from_card(self, job_card: Tag, card_text: str) -> str:
        """
        Extracts company name from job card.
        
        :param job_card: Job card element
        :param card_text: Full card text
        :return: Company name string
        """
        # Look for Logo text pattern (Company Name + "Logo")
        # But exclude common false positives
        logo_match = re.search(r'^([^"\n]+?)\s*Logo\s', card_text)
        if logo_match:
            company = logo_match.group(1).strip()
            # Clean up common suffixes
            company = re.sub(r'\s*(GmbH|AG|KG|Co\.|Inc\.|Ltd\.?)\s*$', r' \1', company)
            return company.strip()
        
        # Look for elements with company-related classes
        company_elem = job_card.find(class_=re.compile(r'company|unternehmen|arbeitgeber', re.I))
        if company_elem:
            return company_elem.get_text(strip=True)
        
        return "N/A"

    def _extract_location_from_card(self, job_card: Tag, card_text: str) -> Optional[Location]:
        """
        Extracts location from job card.
        
        :param job_card: Job card element
        :param card_text: Full card text
        :return: Location object or None
        """
        # Look for "Standort" keyword - capture only the location part
        standort_match = re.search(r'Standort\s+(\d{5}\s+)?([A-Za-zäöüÄÖÜß\s-]+?)(?:\s+(?:Gehaltsangabe|kein|Neu|Premium|Homeoffice|\+)|$)', card_text)
        if standort_match:
            location_text = (standort_match.group(2) or "").strip()
            if location_text:
                return parse_location(location_text)
        
        # Look for postal code + city pattern
        postal_match = re.search(r'(\d{5})\s+([A-Za-zäöüÄÖÜß][A-Za-zäöüÄÖÜß\s-]{2,30}?)(?:\s+(?:Gehaltsangabe|kein|Neu|Premium|Homeoffice|\+)|$)', card_text)
        if postal_match:
            city = postal_match.group(2).strip()
            return Location(city=city, country=Country.GERMANY)
        
        # Look for major German cities
        german_cities = ["Berlin", "München", "Hamburg", "Frankfurt", "Köln", "Stuttgart", 
                        "Düsseldorf", "Leipzig", "Dresden", "Hannover", "Nürnberg", "Bremen",
                        "Dortmund", "Essen", "Mannheim", "Karlsruhe", "Bonn", "Wiesbaden"]
        for city in german_cities:
            if re.search(rf'\b{city}\b', card_text, re.IGNORECASE):
                return Location(city=city, country=Country.GERMANY)
        
        return None

    def _get_job_details(self, job_url: str) -> Dict[str, Any]:
        """
        Fetches and parses the job details page.
        
        Uses JSON-LD structured data when available (most reliable),
        falls back to HTML parsing.
        
        :param job_url: Job page URL
        :return: Dictionary with job details
        """
        try:
            time.sleep(random.uniform(0.5, 1.5))  # Small delay before fetching details
            
            response = self.session.get(job_url, timeout=30)
            if response.status_code != 200:
                return {}

            soup = BeautifulSoup(response.text, "html.parser")
            details = {}

            # Try to extract from JSON-LD first (most reliable)
            json_ld_data = self._extract_json_ld(soup)
            if json_ld_data:
                details.update(json_ld_data)

            # Extract title from h1 if not from JSON-LD
            if not details.get("title"):
                title_elem = soup.find("h1")
                if title_elem:
                    details["title"] = title_elem.get_text(strip=True)

            # Extract company name from links if not from JSON-LD
            if not details.get("company_name"):
                company_links = soup.find_all("a", href=re.compile(r"/unternehmen/"))
                for company_link in company_links:
                    company_text = company_link.get_text(strip=True)
                    if company_text:
                        company_text = re.sub(r'\s*Logo\s*$', '', company_text, flags=re.IGNORECASE)
                        if company_text:
                            details["company_name"] = company_text
                            details["company_url"] = urljoin(self.base_url, company_link.get("href", ""))
                            break

            # Extract description if not from JSON-LD
            if not details.get("description"):
                details["description"] = self._extract_description_from_html(soup)

            # Format description based on user preference
            if details.get("description") and self.scraper_input:
                if self.scraper_input.description_format == DescriptionFormat.PLAIN:
                    details["description"] = re.sub(r'#{1,6}\s*', '', details["description"])

            # Check for remote/homeoffice
            page_text = soup.get_text().lower()
            if not details.get("is_remote"):
                details["is_remote"] = "homeoffice" in page_text or "remote" in page_text

            # Extract job type if not from JSON-LD
            if not details.get("job_type"):
                if "festanstellung" in page_text:
                    details["job_type"] = [JobType.FULL_TIME]
                elif "praktikum" in page_text:
                    details["job_type"] = [JobType.INTERNSHIP]
                elif "werkstudent" in page_text:
                    details["job_type"] = [JobType.PART_TIME]
                elif "teilzeit" in page_text:
                    details["job_type"] = [JobType.PART_TIME]

            # Extract salary if present and not from JSON-LD
            if not details.get("compensation"):
                salary_text = soup.find(string=re.compile(r'\d+\s*bis\s*\d+\s*€'))
                if salary_text:
                    min_sal, max_sal, currency, interval = parse_salary(str(salary_text))
                    if min_sal and max_sal:
                        details["compensation"] = Compensation(
                            min_amount=min_sal,
                            max_amount=max_sal,
                            currency=currency or "EUR",
                            interval=CompensationInterval.YEARLY if interval == "yearly" else CompensationInterval.MONTHLY,
                        )

            # Extract location if not from JSON-LD
            if not details.get("location"):
                location_elem = soup.find(string=re.compile(r'Standort'))
                if location_elem:
                    location_parent = location_elem.parent
                    if location_parent:
                        location_text = location_parent.get_text(strip=True)
                        location_text = location_text.replace("Standort", "").strip()
                        details["location"] = parse_location(location_text)

            return details

        except Exception as e:
            log.error(f"Error getting job details from {job_url}: {str(e)}")
            return {}

    def _extract_json_ld(self, soup: BeautifulSoup) -> Dict[str, Any]:
        """
        Extracts job details from JSON-LD structured data.
        
        :param soup: BeautifulSoup object
        :return: Dictionary with extracted details
        """
        details = {}
        
        for script in soup.find_all("script", {"type": "application/ld+json"}):
            raw = script.string
            if not raw or "JobPosting" not in raw:
                continue
                
            try:
                # Clean control characters that may cause JSON parsing to fail
                cleaned = re.sub(r'[\x00-\x1f\x7f-\x9f]', ' ', raw)
                data = json.loads(cleaned)
                
                if data.get("@type") != "JobPosting":
                    continue
                
                # Extract title
                if data.get("title"):
                    details["title"] = data["title"]
                
                # Extract date posted
                if data.get("datePosted"):
                    try:
                        details["date_posted"] = datetime.strptime(
                            data["datePosted"], "%Y-%m-%d"
                        ).date()
                    except ValueError:
                        pass
                
                # Extract description (HTML encoded)
                if data.get("description"):
                    desc_html = html.unescape(data["description"])
                    desc_soup = BeautifulSoup(desc_html, "html.parser")
                    details["description"] = desc_soup.get_text(separator="\n", strip=True)
                
                # Extract location
                if data.get("jobLocation"):
                    locations = data["jobLocation"]
                    if isinstance(locations, list) and locations:
                        loc = locations[0]
                    else:
                        loc = locations
                    
                    if loc.get("address"):
                        addr = loc["address"]
                        city = addr.get("addressLocality", "")
                        if city:
                            details["location"] = Location(city=city, country=Country.GERMANY)
                
                # Extract company
                if data.get("hiringOrganization"):
                    org = data["hiringOrganization"]
                    if org.get("name"):
                        details["company_name"] = org["name"]
                    if org.get("url"):
                        details["company_url"] = org["url"]
                
                # Extract employment type
                if data.get("employmentType"):
                    emp_type = data["employmentType"]
                    if isinstance(emp_type, str):
                        emp_type = emp_type.lower()
                        if "intern" in emp_type:
                            details["job_type"] = [JobType.INTERNSHIP]
                        elif "full" in emp_type:
                            details["job_type"] = [JobType.FULL_TIME]
                        elif "part" in emp_type:
                            details["job_type"] = [JobType.PART_TIME]
                
                break  # Found JobPosting, stop searching
                
            except json.JSONDecodeError as e:
                log.debug(f"Failed to parse JSON-LD: {e}")
                continue
        
        return details

    def _extract_description_from_html(self, soup: BeautifulSoup) -> str:
        """
        Extracts job description from HTML when JSON-LD is not available.
        
        Looks for the 'prose' div which contains the main job description.
        
        :param soup: BeautifulSoup object
        :return: Description text
        """
        # Look for prose div (Absolventa's main content container)
        prose_divs = soup.find_all("div", class_=re.compile(r"\bprose\b"))
        
        for div in prose_divs:
            text = div.get_text(separator="\n", strip=True)
            # Only use divs with substantial content (job descriptions)
            if len(text) > 200:
                return text
        
        # Fallback: try to get main content area
        main_content = soup.find("main") or soup.find("article")
        if main_content:
            return main_content.get_text(separator="\n", strip=True)
        
        return ""
