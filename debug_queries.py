import json
from urllib.parse import urlencode, quote_plus
from jobspy.indeed.constant import job_search_query

# Original inputs (mirroring main.py)
search_term = '"process engineering" OR "Prozessingenieur" OR "Prozess Ingenieur" OR "Verfahrenstechnik" OR "Simulation process engineer"'
location = "Düsseldorf, Germany"
hours_old = 210  # ~8.75 days
results_wanted = 120

print("=== RAW INPUT ===")
print("search_term:", search_term)
print("location:", location)
print("hours_old:", hours_old)
print()

# --- Indeed ---
escaped = search_term.replace('"', '\\"') if search_term else ""
indeed_query = job_search_query.format(
    what=(f'what: "{escaped}"' if escaped else ""),
    location=(f'location: {{where: "{location}", radius: 50, radiusUnit: MILES}}' if location else ""),
    cursor="",
    filters=f"""
            filters: {{
                date: {{
                  field: \"dateOnIndeed\",
                  start: \"{hours_old}h\"
                }}
            }}
            """,
)
print("=== INDEED GRAPHQL JOB SEARCH QUERY (payload['query']) ===")
print(indeed_query.strip())
print()

# --- LinkedIn ---
# Params actually sent (core subset)
linkedin_params = {
    "keywords": search_term,
    "location": location,
    "distance": 50,
    "pageNum": 0,
    "start": 0,
}
linkedin_url = (
    "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + urlencode(linkedin_params, quote_via=quote_plus)
)
print("=== LINKEDIN REQUEST URL (seeMoreJobPostings) ===")
print(linkedin_url)
print()

# Note: LinkedIn supports boolean operators (AND OR NOT) in uppercase; phrases need quotes (already present).
# The OR operators should be recognized. Umlaut handling (ü) is URL-encoded.

# --- Google Jobs ---
# Logic from code: f"{search_term} jobs", then adds location & time range phrase.
# Reproduce time range mapping

def google_time_range(h):
    if h <= 24:
        return "since yesterday"
    elif h <= 72:
        return "in the last 3 days"
    elif h <= 168:
        return "in the last week"
    else:
        return "in the last month"

google_query = f"{search_term} jobs near {location} {google_time_range(hours_old)}".strip()
print("=== GOOGLE SERP QUERY PARAM (q) ===")
print(google_query)
print("Encoded:", quote_plus(google_query))
print()

# --- Glassdoor ---
# Payload variables used in POST body (simplified to the parts impacted by search term)
fromage_days = max(hours_old // 24, 1)
glassdoor_variables = {
    "excludeJobListingIds": [],
    "filterParams": [{"filterKey": "fromAge", "values": str(fromage_days)}],
    "keyword": search_term,
    "numJobsToShow": 30,
    "locationType": "CITY",  # assumed resolved
    "locationId": 0,          # placeholder since resolution is API-derived
    "parameterUrlInput": "IL.0,12_ICITY0",  # placeholder pattern
    "pageNumber": 1,
    "pageCursor": None,
    "fromage": fromage_days,
    "sort": "date",
}
print("=== GLASSDOOR GRAPHQL VARIABLES (excerpt) ===")
print(json.dumps(glassdoor_variables, ensure_ascii=False, indent=2))
print()

print("=== INTERPRETATION / NOTES ===")
print("Indeed: Double quotes in phrases retained; entire boolean string passed as a single what: value. Quotes are escaped (\\\" ) inside GraphQL. Indeed supports boolean operators; description is also searched, so broad recall may include unrelated process topics.")
print("LinkedIn: Boolean OR should function. However LinkedIn relevance may still prioritize English terms; consider separate runs per language for higher recall if limits hit.")
print("Google: The library auto-appends 'jobs near <location>' and a coarse time window phrase. Your complex OR may reduce Google Jobs results; Google Jobs UI style queries often prefer simpler natural language; consider a custom google_search_term for precision.")
print("Glassdoor: Keyword passed verbatim; Glassdoor often treats OR as a literal token (not boolean). May behave like simple text search. Consider simplifying or splitting queries.")
print()
print("Recommendation: For Glassdoor & Google, try shorter variants or run multiple queries and union results: e.g. '\"process engineer\"', 'Prozessingenieur', 'Verfahrenstechnik'.")
