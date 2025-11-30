#!/usr/bin/env python3
"""
Test script to debug LinkedIn description parsing
"""
import requests
from bs4 import BeautifulSoup

# Test with a real LinkedIn job URL
job_id = "4091291575"  # Example job ID - may need to update with a current one

headers = {
    "authority": "www.linkedin.com",
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,image/apng,*/*;q=0.8",
    "accept-language": "en-US,en;q=0.9",
    "cache-control": "max-age=0",
    "sec-ch-ua": '"Not/A)Brand";v="99", "Google Chrome";v="115", "Chromium";v="115"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Linux"',
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36",
}

def test_job_page(job_id: str):
    """Test fetching a LinkedIn job page"""
    url = f"https://www.linkedin.com/jobs/view/{job_id}"
    print(f"Fetching: {url}")
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        print(f"Status code: {response.status_code}")
        print(f"Final URL: {response.url}")
        
        if "linkedin.com/signup" in response.url:
            print("Redirected to signup page!")
            return
        
        soup = BeautifulSoup(response.text, "html.parser")
        
        # Save HTML for inspection
        with open("linkedin_job_page.html", "w", encoding="utf-8") as f:
            f.write(response.text)
        print("Saved HTML to linkedin_job_page.html")
        
        # Test the current selector
        div_content = soup.find(
            "div", class_=lambda x: x and "show-more-less-html__markup" in x
        )
        print(f"\nCurrent selector (show-more-less-html__markup): {div_content is not None}")
        if div_content:
            print(f"Content length: {len(div_content.get_text())}")
            print(f"First 200 chars: {div_content.get_text()[:200]}")
        
        # Try alternative selectors
        print("\n--- Trying alternative selectors ---")
        
        # Try description__text
        desc_text = soup.find("div", class_="description__text")
        print(f"description__text: {desc_text is not None}")
        
        # Try decorated-job-posting__details
        decorated = soup.find("div", class_="decorated-job-posting__details")
        print(f"decorated-job-posting__details: {decorated is not None}")
        
        # Try finding any div with 'description' in class
        desc_divs = soup.find_all("div", class_=lambda x: x and "description" in x.lower() if x else False)
        print(f"Divs with 'description' in class: {len(desc_divs)}")
        for i, div in enumerate(desc_divs[:5]):
            classes = div.get("class", [])
            print(f"  {i}: {classes}")
        
        # Try finding section with job description
        sections = soup.find_all("section")
        print(f"\nNumber of sections: {len(sections)}")
        for i, section in enumerate(sections):
            classes = section.get("class", [])
            if classes:
                print(f"  Section {i}: {classes}")
        
        # Check for article tag with description
        articles = soup.find_all("article")
        print(f"\nNumber of articles: {len(articles)}")
        
        # Look for common job description patterns
        print("\n--- Looking for job description content ---")
        
        # Check for core-section-container
        core_sections = soup.find_all("section", class_=lambda x: x and "core-section-container" in " ".join(x) if x else False)
        print(f"core-section-container sections: {len(core_sections)}")
        
        # Check for data attributes
        job_desc_by_data = soup.find(attrs={"data-job-description": True})
        print(f"Element with data-job-description: {job_desc_by_data is not None}")
        
        # Check for specific IDs
        job_details = soup.find(id="job-details")
        print(f"Element with id='job-details': {job_details is not None}")
        
        if job_details:
            print(f"job-details content length: {len(job_details.get_text())}")
            print(f"job-details first 300 chars: {job_details.get_text()[:300]}")
            
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()


def test_search_page():
    """Test fetching LinkedIn search page to get job IDs"""
    url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    params = {
        "keywords": "software engineer",
        "location": "Germany",
        "start": 0,
    }
    
    print(f"Fetching search page...")
    try:
        response = requests.get(url, params=params, headers=headers, timeout=10)
        print(f"Status code: {response.status_code}")
        
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, "html.parser")
            job_cards = soup.find_all("div", class_="base-search-card")
            print(f"Found {len(job_cards)} job cards")
            
            for card in job_cards[:3]:
                href_tag = card.find("a", class_="base-card__full-link")
                if href_tag and "href" in href_tag.attrs:
                    href = href_tag.attrs["href"].split("?")[0]
                    job_id = href.split("-")[-1]
                    print(f"Job ID: {job_id}")
                    return job_id
    except Exception as e:
        print(f"Error: {e}")
    
    return None


if __name__ == "__main__":
    # First get a valid job ID from search
    print("=" * 50)
    print("Step 1: Getting job IDs from search")
    print("=" * 50)
    job_id = test_search_page()
    
    if job_id:
        print("\n" + "=" * 50)
        print(f"Step 2: Testing job page for ID: {job_id}")
        print("=" * 50)
        test_job_page(job_id)
    else:
        print("Could not get job ID, testing with hardcoded ID")
        test_job_page("4091291575")
