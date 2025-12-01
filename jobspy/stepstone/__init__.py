"""
StepStone.de Scraper for JobSpy

StepStone is one of the largest job platforms in Germany, particularly popular for engineering,
IT, and professional positions.
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse
from datetime import datetime
from typing import Optional, Dict, Any
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed

from jobspy.model import (
    Scraper,
    ScraperInput,
    Site,
    JobPost,
    Location,
    JobResponse,
    JobType,
    Compensation,
)
from jobspy.stepstone.constant import HEADERS, JOB_TYPE_MAPPING
from jobspy.stepstone.util import (
    parse_location,
    parse_date,
    is_job_remote,
    clean_job_title,
    extract_job_id,
    build_search_url,
)
from jobspy.util import create_session, create_logger

log = create_logger("StepStone")


class StepStone(Scraper):
    """
    Scraper for StepStone.de - German job platform
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        super().__init__(
            Site.STEPSTONE,
            proxies=proxies,
            ca_cert=ca_cert,
            user_agent=user_agent,
        )
        self.base_url = "https://www.stepstone.de"
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=True,  # Use TLS client for better compatibility with StepStone
        )
        self.session.headers.update(HEADERS)
        if user_agent:
            self.session.headers["User-Agent"] = user_agent
        self.scraper_input = None

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Main scraping method for StepStone
        """
        self.scraper_input = scraper_input
        
        all_jobs = []
        page = 1
        results_wanted = scraper_input.results_wanted or 15
        
        # Build location string
        location = self._build_location_string(scraper_input)
        
        while len(all_jobs) < results_wanted:
            search_url = build_search_url(
                scraper_input.search_term,
                location,
                page
            )
            
            log.info(f"Fetching page {page}: {search_url}")
            
            try:
                response = self.session.get(search_url)
                
                if response.status_code != 200:
                    log.warning(f"Got status {response.status_code} for {search_url}")
                    break
                
                soup = BeautifulSoup(response.text, "html.parser")
                jobs = self._parse_job_listings(soup)
                
                if not jobs:
                    log.info("No more jobs found on this page")
                    break
                
                all_jobs.extend(jobs)
                log.info(f"Found {len(jobs)} jobs on page {page}, total: {len(all_jobs)}")
                page += 1
                
                # StepStone typically has 25 jobs per page
                if len(jobs) < 20:
                    break
                    
            except Exception as e:
                log.error(f"Error fetching page {page}: {e}")
                break
        
        # Limit to requested results
        all_jobs = all_jobs[:results_wanted]
        
        # Fetch job details if requested
        if scraper_input.linkedin_fetch_description:
            log.info("Fetching job descriptions...")
            all_jobs = self._fetch_job_details(all_jobs)
        
        return JobResponse(jobs=all_jobs)

    def _build_location_string(self, scraper_input: ScraperInput) -> str:
        """
        Build location string from scraper input
        """
        if scraper_input.location:
            # location is passed as a string
            if isinstance(scraper_input.location, str):
                # Extract city from string like "Düsseldorf, Germany"
                parts = scraper_input.location.split(',')
                return parts[0].strip() if parts else "Deutschland"
            # If it's a Location object (shouldn't happen based on model, but be safe)
            elif hasattr(scraper_input.location, 'city'):
                return scraper_input.location.city or scraper_input.location.state or "Deutschland"
        return "Deutschland"

    def _parse_job_listings(self, soup: BeautifulSoup) -> list[JobPost]:
        """
        Parse job listings from search results page
        """
        jobs = []
        
        # StepStone uses article tags or divs with specific data attributes for job cards
        # Look for links to job details
        job_links = soup.find_all("a", href=re.compile(r'/stellenangebote--.*--\d+.*\.html'))
        
        seen_urls = set()
        
        for link in job_links:
            try:
                href = link.get("href", "")
                
                # Skip if we've already processed this URL
                full_url = f"{self.base_url}{href}" if href.startswith("/") else href
                if full_url in seen_urls:
                    continue
                seen_urls.add(full_url)
                
                # Extract job ID
                job_id = extract_job_id(href)
                if not job_id:
                    continue
                
                # Get job title from link text or nested elements
                title = self._extract_title_from_link(link)
                if not title:
                    continue
                
                # Skip if this is a "similar jobs" link without proper title
                if len(title) < 3:
                    continue
                
                # Try to find parent container for more info
                parent = link.find_parent("article") or link.find_parent("div")
                
                # Extract company name
                company = self._extract_company(parent, soup, href)
                
                # Extract location
                location_text = self._extract_location(parent)
                city, country = parse_location(location_text)
                
                # Extract date
                date_text = self._extract_date(parent)
                date_posted = parse_date(date_text) if date_text else None
                
                # Check if remote
                is_remote = is_job_remote(location_text or "")
                
                job = JobPost(
                    id=f"stepstone-{job_id}",
                    title=title,
                    company_name=company,
                    location=Location(
                        city=city,
                        country=country,
                    ) if city else None,
                    job_url=full_url,
                    date_posted=date_posted,
                    is_remote=is_remote,
                )
                
                jobs.append(job)
                
            except Exception as e:
                log.debug(f"Error parsing job link: {e}")
                continue
        
        return jobs

    def _extract_title_from_link(self, link) -> Optional[str]:
        """
        Extract job title from a link element
        """
        # First try direct text
        title = link.get_text(strip=True)
        
        # If empty or too short, look for nested heading or span
        if not title or len(title) < 3:
            h_tag = link.find(["h1", "h2", "h3", "h4", "span"])
            if h_tag:
                title = h_tag.get_text(strip=True)
        
        # Clean the title
        if title:
            title = clean_job_title(title)
        
        return title if title and len(title) > 2 else None

    def _extract_company(self, parent, soup, job_href: str) -> Optional[str]:
        """
        Extract company name from job listing
        """
        # Try to find company link near the job
        if parent:
            company_links = parent.find_all("a", href=re.compile(r'/cmp/de/'))
            for link in company_links:
                # The company name might be in a nested span
                span = link.find("span")
                if span:
                    text = span.get_text(strip=True)
                    if text and len(text) > 1:
                        return text
                # Or directly in the link
                text = link.get_text(strip=True)
                if text and len(text) > 1:
                    return text
            
            # Look for company name in spans (often appears with GmbH, AG, etc.)
            spans = parent.find_all("span")
            for span in spans:
                text = span.get_text(strip=True)
                # Company names typically contain GmbH, AG, etc.
                if text and len(text) > 3:
                    if any(suffix in text for suffix in ['GmbH', 'AG', 'SE', 'KG', 'Ltd', 'Inc', 'Group']):
                        # Clean out any location info
                        text = re.split(r'(?:Leverkusen|Düsseldorf|Köln|Berlin|München|Hamburg|Frankfurt|Stuttgart)', text)[0].strip()
                        if text:
                            return text
        
        # Try to extract from URL pattern
        # Format: /stellenangebote--Title-Location-CompanyName--ID.html
        if job_href:
            # The URL pattern has the company name before the --ID
            match = re.search(r'--([^-]+(?:-[^-]+)*)--\d+(?:-inline)?\.html$', job_href)
            if match:
                company_part = match.group(1)
                # Replace URL-encoded characters and hyphens
                company = urllib.parse.unquote(company_part.replace('-', ' '))
                if company and len(company) > 2:
                    return company
        
        return None

    def _extract_location(self, parent) -> Optional[str]:
        """
        Extract location from job listing
        """
        if not parent:
            return None
        
        # Common German cities to look for
        cities = ['Berlin', 'München', 'Hamburg', 'Köln', 'Frankfurt', 'Düsseldorf', 
                 'Stuttgart', 'Dortmund', 'Essen', 'Leipzig', 'Dresden', 'Hannover',
                 'Nürnberg', 'Duisburg', 'Bochum', 'Wuppertal', 'Bielefeld', 'Bonn',
                 'Leverkusen', 'Wolfsburg', 'Aachen', 'Mönchengladbach', 'Karlsruhe',
                 'Ulm', 'Ratingen', 'Neuss', 'Krefeld', 'Moers', 'Eschweiler',
                 'Hilchenbach', 'Weeze', 'Bad Homburg', 'Grevenbroich', 'Essen Ruhr',
                 'Monheim', 'Dormagen', 'Langenfeld', 'Erkrath', 'Mettmann', 'Haan',
                 'Solingen', 'Remscheid', 'Oberhausen', 'Mülheim', 'Gelsenkirchen',
                 'Herne', 'Witten', 'Hagen', 'Iserlohn', 'Lüdenscheid', 'Siegen',
                 'Paderborn', 'Gütersloh', 'Minden', 'Detmold', 'Herford', 'Osnabrück']
        
        # Look for location in span elements - often standalone city names
        spans = parent.find_all("span")
        for span in spans:
            text = span.get_text(strip=True)
            # City names are typically short and match exactly
            if text and 3 < len(text) < 40:
                # Skip company-like names
                if any(suffix in text for suffix in ['GmbH', 'AG', 'SE', 'KG', 'Ltd', 'Inc', 'Group', 'Gehalt']):
                    continue
                # Check if it's a city name
                for city in cities:
                    if city.lower() == text.lower() or text.lower().startswith(city.lower()):
                        return text
        
        # Fallback: look for any text with city name
        text_elements = parent.find_all(["span", "div"])
        for elem in text_elements:
            text = elem.get_text(strip=True)
            if text and 3 < len(text) < 60:
                for city in cities:
                    if city.lower() in text.lower():
                        # Try to extract just the city
                        if len(text) < 30:
                            return text
                        # For longer text, try to split out the city
                        parts = text.split()
                        for part in parts:
                            if city.lower() in part.lower():
                                return city
        
        return None

    def _extract_date(self, parent) -> Optional[str]:
        """
        Extract posting date from job listing
        """
        if not parent:
            return None
        
        # Look for date patterns
        text_elements = parent.find_all(["span", "div", "time"])
        for elem in text_elements:
            text = elem.get_text(strip=True)
            if text and re.search(r'vor\s+\d+\s+(stunde|tag|woche|monat)', text, re.IGNORECASE):
                return text
            if 'heute' in text.lower() or 'gestern' in text.lower():
                return text
            if 'NEU' in text.upper():
                return 'heute'
        
        return None

    def _fetch_job_details(self, jobs: list[JobPost]) -> list[JobPost]:
        """
        Fetch detailed job descriptions in parallel
        """
        def fetch_single(job: JobPost) -> JobPost:
            try:
                response = self.session.get(job.job_url)
                if response.status_code == 200:
                    soup = BeautifulSoup(response.text, "html.parser")
                    
                    # Try JSON-LD first (most reliable)
                    json_ld_data = self._extract_json_ld(soup)
                    if json_ld_data:
                        if json_ld_data.get("description"):
                            job.description = json_ld_data["description"]
                        # Always prefer company name from JSON-LD as URL parsing is unreliable
                        if json_ld_data.get("company_name"):
                            job.company_name = json_ld_data["company_name"]
                        if json_ld_data.get("date_posted") and not job.date_posted:
                            job.date_posted = json_ld_data["date_posted"]
                        if json_ld_data.get("location") and not job.location:
                            job.location = json_ld_data["location"]
                    
                    # Fall back to HTML parsing if JSON-LD didn't have description
                    if not job.description:
                        job.description = self._extract_description_from_html(soup)
                    
                    # Try to extract additional info
                    job_type = self._extract_job_type(soup)
                    if job_type:
                        job.job_type = job_type
                    
                    # Update company if we didn't get it before
                    if not job.company_name:
                        company = self._extract_company_from_detail(soup)
                        if company:
                            job.company_name = company
                    
            except Exception as e:
                log.debug(f"Error fetching details for {job.job_url}: {e}")
            return job
        
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(fetch_single, job): job for job in jobs}
            results = []
            for future in as_completed(futures):
                results.append(future.result())
        
        return results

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
                    details["description"] = self._format_html_description(desc_html)
                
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
                            details["location"] = Location(city=city)
                
                # Extract company
                if data.get("hiringOrganization"):
                    org = data["hiringOrganization"]
                    if org.get("name"):
                        details["company_name"] = org["name"]
                
                break  # Found JobPosting, stop searching
                
            except json.JSONDecodeError as e:
                log.debug(f"Failed to parse JSON-LD: {e}")
                continue
        
        return details

    def _format_html_description(self, desc_html: str) -> str:
        """
        Format HTML description into clean text with proper structure.
        Preserves section headers, list items, and paragraph breaks.
        """
        desc_soup = BeautifulSoup(desc_html, "html.parser")
        
        # Add newlines before block elements for better separation
        for tag in desc_soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
            # Add section header formatting
            tag.insert_before('\n\n')
            tag.insert_after('\n')
        
        for tag in desc_soup.find_all(['p', 'div', 'br']):
            tag.insert_after('\n')
        
        for tag in desc_soup.find_all('li'):
            tag.insert_before('• ')
            tag.insert_after('\n')
        
        for tag in desc_soup.find_all(['ul', 'ol']):
            tag.insert_before('\n')
            tag.insert_after('\n')
        
        # Get text and clean up
        text = desc_soup.get_text(separator='', strip=False)
        
        # Clean up excessive whitespace while preserving intentional newlines
        text = re.sub(r'[ \t]+', ' ', text)  # Normalize horizontal whitespace
        text = re.sub(r'\n{3,}', '\n\n', text)  # Max 2 consecutive newlines
        text = re.sub(r'^\s+', '', text)  # Remove leading whitespace
        text = re.sub(r'\s+$', '', text)  # Remove trailing whitespace
        
        # Clean up lines
        lines = text.split('\n')
        cleaned_lines = []
        for line in lines:
            line = line.strip()
            if line:
                cleaned_lines.append(line)
            elif cleaned_lines and cleaned_lines[-1] != '':
                cleaned_lines.append('')  # Preserve paragraph breaks
        
        return '\n'.join(cleaned_lines)

    def _clean_text(self, text: str) -> str:
        """
        Clean text by removing HTML entities and normalizing whitespace.
        """
        # Decode HTML entities like &nbsp;, &amp;, etc.
        text = html.unescape(text)
        # Normalize whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        return text

    def _extract_description_from_html(self, soup: BeautifulSoup) -> Optional[str]:
        """
        Extract job description from detail page HTML when JSON-LD is not available.
        Uses a robust approach to find content and format it with proper section headers.
        """
        # Patterns to skip navigation/footer/meta sections
        skip_patterns = [
            'stepstone', 'bewerbende', 'arbeitgebende', 'cookies', 'apps',
            'group gmbh', 'diese jobs', 'verbinden sie sich', 'fakten',
            'über uns', 'beliebt', 'copyright', '©', 'registriere', 
            'anmelden', 'branche', 'gegründet', 'unternehmensgröße',
            'gehalt anzeigen', 'feste anstellung', 'erschienen', 'jobsuchenden',
            'war bei anderen', 'das unternehmen gehört', 'job-ad-display',
            'box-sizing', 'margin:', 'display:', 'flex'
        ]
        
        # Common job section headers (German) - used to identify and format sections
        section_headers_map = {
            'das können sie bewegen': 'Das können Sie bewegen:',
            'ihre aufgaben': 'Ihre Aufgaben:',
            'aufgaben': 'Aufgaben:',
            'das bringen sie mit': 'Das bringen Sie mit:',
            'ihr profil': 'Ihr Profil:',
            'profil': 'Profil:',
            'qualifikation': 'Qualifikationen:',
            'anforderung': 'Anforderungen:',
            'worauf sie sich': 'Was wir bieten:',
            'was wir bieten': 'Was wir bieten:',
            'wir bieten': 'Wir bieten:',
            'benefits': 'Benefits:',
            'ihre vorteile': 'Ihre Vorteile:',
            'freuen können': 'Was wir bieten:',
        }
        
        # Strategy: Find the main job content area and extract text with section formatting
        # StepStone often has the content in divs with specific class patterns
        
        # Look for the main content by finding divs that contain job section h4 headers
        content_candidates = []
        
        for h4 in soup.find_all("h4"):
            title = self._clean_text(h4.get_text(strip=True))
            title_lower = title.lower()
            
            # Skip navigation headers
            if any(skip in title_lower for skip in skip_patterns):
                continue
            
            # Check if this is a job section header
            is_section = any(key in title_lower for key in section_headers_map.keys())
            if not is_section:
                continue
            
            # Try to find the common ancestor that contains all job content
            # Go up to find a container that has all the job sections
            current = h4
            for _ in range(10):  # Go up max 10 levels
                parent = current.find_parent("div")
                if parent:
                    # Check if this parent contains multiple h4 job sections
                    parent_h4s = parent.find_all("h4")
                    job_h4_count = sum(1 for h in parent_h4s 
                                      if any(key in h.get_text(strip=True).lower() 
                                            for key in section_headers_map.keys()))
                    if job_h4_count >= 2:
                        # This is likely the main content container
                        text = parent.get_text(separator="\n", strip=True)
                        if len(text) > 300:
                            content_candidates.append((job_h4_count, len(text), parent))
                        break
                    current = parent
                else:
                    break
        
        # Sort by number of job sections found, then by text length
        content_candidates.sort(key=lambda x: (-x[0], -x[1]))
        
        if content_candidates:
            best_container = content_candidates[0][2]
            raw_text = best_container.get_text(separator="\n", strip=True)
            
            # Clean and format the text
            formatted_text = self._format_job_description(raw_text, section_headers_map, skip_patterns)
            if formatted_text and len(formatted_text) > 100:
                return formatted_text
        
        # Fallback: look for any large div with job keywords
        for div in soup.find_all("div"):
            text = div.get_text(strip=True)
            if 500 < len(text) < 8000:
                text_lower = text.lower()
                # Must contain key job keywords
                if sum(1 for kw in ['aufgaben', 'qualifikation', 'anforderung', 'profil', 'bieten'] 
                       if kw in text_lower) >= 2:
                    # Should not have too many skip patterns
                    skip_count = sum(1 for skip in skip_patterns if skip in text_lower)
                    if skip_count < 5:
                        raw_text = div.get_text(separator="\n", strip=True)
                        formatted_text = self._format_job_description(raw_text, section_headers_map, skip_patterns)
                        if formatted_text and len(formatted_text) > 100:
                            return formatted_text
        
        return None
    
    def _format_job_description(self, text: str, section_headers_map: dict, skip_patterns: list) -> Optional[str]:
        """
        Format raw job description text with proper section headers.
        """
        # Clean the text
        cleaned = self._clean_text(text)
        
        # Skip if it looks like CSS or code
        if 'box-sizing' in cleaned or 'display:' in cleaned or 'margin:' in cleaned:
            return None
        
        # Add markdown formatting for section headers
        # Only match headers at the start of a sentence (after period or at start)
        for pattern, header in section_headers_map.items():
            # Match only if preceded by sentence boundary or start
            regex = re.compile(rf'(?:^|\.)\s*({re.escape(pattern)}:?\s*)', re.IGNORECASE)
            cleaned = regex.sub(f'. \n\n**{header}**\n', cleaned)
        
        # Clean up the leading period from the first match
        cleaned = re.sub(r'^\.\s*\n', '', cleaned)
        
        # Clean up multiple newlines and spaces
        cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
        cleaned = re.sub(r' {2,}', ' ', cleaned)
        cleaned = cleaned.strip()
        
        # Filter out lines that match skip patterns
        lines = cleaned.split('\n')
        filtered_lines = []
        for line in lines:
            line = line.strip()
            if not line:
                filtered_lines.append('')
                continue
            line_lower = line.lower()
            if any(skip in line_lower for skip in skip_patterns):
                continue
            if len(line) < 3:
                continue
            filtered_lines.append(line)
        
        result = '\n'.join(filtered_lines)
        # Clean up multiple newlines again
        result = re.sub(r'\n{3,}', '\n\n', result).strip()
        
        return result[:4000] if result else None

    def _extract_job_type(self, soup: BeautifulSoup) -> Optional[JobType]:
        """
        Extract job type from detail page
        """
        text = soup.get_text().lower()
        
        if 'vollzeit' in text:
            return JobType.FULLTIME
        elif 'teilzeit' in text:
            return JobType.PARTTIME
        elif 'praktikum' in text:
            return JobType.INTERNSHIP
        elif 'befristet' in text or 'zeitarbeit' in text:
            return JobType.CONTRACT
        
        return None

    def _extract_company_from_detail(self, soup: BeautifulSoup) -> Optional[str]:
        """
        Extract company name from job detail page
        """
        # Look for company link
        company_link = soup.find("a", href=re.compile(r'/cmp/de/'))
        if company_link:
            text = company_link.get_text(strip=True)
            if text and len(text) > 1:
                return text
        
        return None
