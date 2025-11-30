import csv
import os
from datetime import datetime
import pandas as pd
from jobspy import scrape_jobs
from ai_sorter import group_and_ai_sort_jobs  # AI commute-tier + ranking
from travel_time_filter_here import annotate_travel_times
from output import save_jobs_with_style


def main() -> None:
    """
    Fetch process engineer jobs in Düsseldorf and save to CSV.
    """
    # Supported: LinkedIn (global), Indeed/Glassdoor (country needed), Absolventa (Germany), StepStone (Germany)
    sites = [
        "indeed",
        "linkedin",
        "absolventa",  # German job portal for graduates/young professionals
        "stepstone",   # Major German job portal, excellent for engineering positions
        # "google",  # excluded: radius (distance) filtering not directly supported the same way
        # "glassdoor",
    ]

    # Multi-pass queries (refined via config_tester multi-location scoring 2025-09-07).
    # Consolidated high-performing & niche terms (English + German); broadened list for
    # more targeted electrolyzer / hydrogen / modeling roles across NRW cluster.
    # You can override via env BEST_QUERIES (comma-separated) if needed.
    queries_env = os.getenv("BEST_QUERIES", "").strip()
    if queries_env:
        queries: list[str] = [q.strip() for q in queries_env.split(",") if q.strip()]
    else:
        queries: list[str] = [
            # Core & broad
            "process engineer",
            "process engineering simulation",
            # Modeling / data
            #"process modeling engineer",
            # Energy / electrochemistry
            #"hydrogen process engineer",
            "electrolyzer process engineer",
            #"electrochemical process engineer",
            # German variants
            "Prozessingenieur Simulation",
            "Verfahrenstechnik Simulation",
        ]

    # Multiple NRW locations (override with LOCATIONS="Loc1;Loc2" )
    locations_env = os.getenv("LOCATIONS", "").strip()
    if locations_env:
        locations: list[str] = [l.strip() for l in locations_env.split(";") if l.strip()]
    else:
        locations = [
            "Düsseldorf, Germany",
            "Leverkusen, Germany",
            "Dormagen, Germany",
            "Duisburg, Germany",
            "Cologne, Germany",
            "Mülheim an der Ruhr, Germany",
            "Oberhausen, Germany",
            "Wuppertal, Germany",
        ]

    # Tweak as needed (allow env overrides for quick tests)
    results_wanted = int(os.getenv("RESULTS_WANTED", "70"))  # per site, per query
    hours_old = int(os.getenv("HOURS_OLD", "450"))  # search window in hours
    distance_km = int(os.getenv("DISTANCE_KM", "40"))  # radius filter in kilometers for supported sites
    distance_miles = int(distance_km / 1.60934)  # convert to miles for API

    # LinkedIn description fetch (enabled by default, set LINKEDIN_FETCH_DESC=0 to disable)
    linkedin_fetch_description = os.getenv("LINKEDIN_FETCH_DESC", "1") == "1"

    all_jobs_frames: list[pd.DataFrame] = []
    total_found = 0
    total_queries = len(queries) * len(locations)
    step = 0
    for loc in locations:
        print(f"\n📍 Location: {loc}")
        for q in queries:
            step += 1
            print(f"\n🔎 Search {step}/{total_queries}: {q} @ {loc}")
            try:
                df = scrape_jobs(
                    site_name=sites,
                    search_term=q,
                    location=loc,
                    distance=distance_miles,  # converted from km to miles internally
                    results_wanted=results_wanted,
                    hours_old=hours_old,
                    country_indeed="Germany",
                    description_format="markdown",
                    enforce_annual_salary=True,
                    linkedin_fetch_description=linkedin_fetch_description,
                    verbose=1,
                )
                if len(df):
                    df['source_query'] = q
                    df['source_location'] = loc
                    all_jobs_frames.append(df)
                    total_found += len(df)
                    print(f"  • Retrieved {len(df)} rows")
                else:
                    print("  • No results for this query/location.")
            except Exception as e:
                print(f"  • Skipped due to error: {e}")

    if all_jobs_frames:
        jobs = pd.concat(all_jobs_frames, ignore_index=True)
    else:
        print("⚠️  No jobs retrieved from any query.")
        jobs = pd.DataFrame()

    print(f"\n🧩 Aggregated {total_found} raw rows across {len(queries)} queries × {len(locations)} locations & {', '.join(sites)}.")
    if len(jobs):
        print(f"   After concat (pre-dedupe): {len(jobs)} rows.")

    # De-duplicate jobs before further processing
    try:
        before = len(jobs)
        if 'job_url' in jobs.columns:
            jobs = jobs.drop_duplicates(subset=['job_url'], keep='first')
        # Secondary composite key to catch cross-site duplicates
        comp_cols = [c for c in ['title', 'company_name', 'location', 'date_posted'] if c in jobs.columns]
        if comp_cols:
            jobs['__dedupe_key'] = jobs[comp_cols].astype(str).agg('|'.join, axis=1)
            jobs = jobs.drop_duplicates(subset=['__dedupe_key'], keep='first').drop(columns=['__dedupe_key'])
        after = len(jobs)
        removed = before - after
        if removed > 0:
            print(f"🧹 De-duplicated jobs: removed {removed}, keeping {after} unique.")
    except Exception as _e:
        print(f"⚠️  Deduplication skipped due to error: {_e}")

    # Post-processing relevance filtering & scoring before travel-time enrichment
    try:
        def apply_filters_and_scoring(df: pd.DataFrame) -> pd.DataFrame:
            if df.empty:
                return df
            # Gather text fields for searching
            text_cols = [c for c in ['title', 'description', 'company_name'] if c in df.columns]
            if not text_cols:
                return df
            # Build a unified lowercase text field (temporary)
            df['__fulltext'] = df[text_cols].astype(str).agg(' '.join, axis=1).str.lower()

            # MUST include terms (all must appear at least once somewhere)
            must_include_raw = os.getenv('MUST_INCLUDE', '').strip()
            if must_include_raw:
                must_terms = [t.strip().lower() for t in must_include_raw.split(',') if t.strip()]
                for term in must_terms:
                    df = df[df['__fulltext'].str.contains(fr'\b{term}\b', case=False, regex=True)]

            # EXCLUDE terms (drop any row containing any of them)
            exclude_raw = os.getenv('EXCLUDE_TERMS', '').strip()
            if exclude_raw and not df.empty:
                excl_terms = [t.strip().lower() for t in exclude_raw.split(',') if t.strip()]
                if excl_terms:
                    pattern = '|'.join([fr'\b{pd.re.escape(t)}\b' for t in excl_terms]) if hasattr(pd, 're') else '|'.join(excl_terms)
                    df = df[~df['__fulltext'].str.contains(pattern, case=False, regex=True)]

            # Keyword weights for relevance score KEYWORD_WEIGHTS="simulation:3,verfahren:2,prozess:2"
            kw_raw = os.getenv('KEYWORD_WEIGHTS', '').strip()
            weights = {}
            if kw_raw:
                for tok in kw_raw.split(','):
                    if ':' in tok:
                        k, v = tok.split(':', 1)
                        try:
                            weights[k.strip().lower()] = float(v)
                        except ValueError:
                            pass
                    else:
                        weights[tok.strip().lower()] = 1.0
            if weights and not df.empty:
                def score_text(t: str) -> float:
                    t = t.lower()
                    s = 0.0
                    for k, w in weights.items():
                        if k and k in t:
                            s += w
                    return s
                df['relevance_score'] = df['__fulltext'].apply(score_text)
            else:
                df['relevance_score'] = 0.0

            # Salary filtering (annual EUR) if available
            try:
                min_salary_req = os.getenv('MIN_SALARY_EUR', '').strip()
                if min_salary_req and 'min_amount' in df.columns:
                    ms = float(min_salary_req)
                    # We assume enforce_annual_salary=True so interval already annual
                    df = df[(df['min_amount'].fillna(0) >= ms) | (df['max_amount'].fillna(0) >= ms)]
            except Exception:
                pass

            # Drop helper field
            if '__fulltext' in df.columns:
                df.drop(columns=['__fulltext'], inplace=True)
            return df

        before_filter = len(jobs)
        jobs = apply_filters_and_scoring(jobs)
        after_filter = len(jobs)
        removed_filter = before_filter - after_filter
        if removed_filter > 0:
            print(f"🎯 Relevance filtering removed {removed_filter} rows (remaining {after_filter}).")
    except Exception as e:
        print(f"⚠️  Relevance filtering skipped due to error: {e}")

    # Optionally limit number of jobs to annotate (helps avoid HERE rate limits during tests)
    try:
        limit_env = os.getenv("JOBS_LIMIT", "").strip()
        if limit_env:
            n = int(limit_env)
            if n > 0:
                jobs = jobs.head(n).reset_index(drop=True)
                print(f"🧪 Limiting to first {n} jobs for travel-time test (JOBS_LIMIT={n}).")
    except Exception as _e:
        print(f"⚠️  JOBS_LIMIT ignored due to error: {_e}")

    # Prepare a timestamp for output filenames
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # Annotate with HERE travel times
    print("\n🧭 Annotating travel times (HERE)...")
    # Use HOME_ADDRESS env var if set; default to your home address
    HOME_ADDRESS = os.getenv("HOME_ADDRESS", "Adersstraße 74, Düsseldorf, Germany")
    # Define the single desired CSV output (timestamped) ahead of try so it's in scope later
    times_csv_path = f"reports/jobs_multi_locations_with_times_{timestamp}.csv"
    try:
        jobs = annotate_travel_times(
            jobs,
            home_address=HOME_ADDRESS,
            country_bias="DE",
            departure_time=None,  # use 'now' semantics
            max_drive_min=45,
            max_transit_min=60,
        )
        os.makedirs(os.path.dirname(times_csv_path), exist_ok=True)
        jobs.to_csv(
            times_csv_path,
            quoting=csv.QUOTE_NONNUMERIC,
            escapechar="\\",
            index=False,
        )
        print(f"🚦 Travel-time CSV saved: {times_csv_path}")
    except Exception as e:
        print(f"Skipping travel-time annotation due to error: {e}")
    # Optional AI-based ranking modifies the in-memory DataFrame; overwrite same CSV if applied
    try:
        if not jobs.empty and os.getenv("AI_SORT", "1").lower() not in {"0", "false", "no"}:
            print("\n🤖 Applying AI commute-tier ranking (low/medium/large by transit thirds)...")
            jobs = group_and_ai_sort_jobs(jobs)
            # Overwrite CSV with ranked ordering
            jobs.to_csv(
                times_csv_path,
                quoting=csv.QUOTE_NONNUMERIC,
                escapechar="\\",
                index=False,
            )
            print(f"🧮 AI-ranked (overwritten) CSV saved: {times_csv_path}")
    except Exception as e:
        print(f"⚠️  AI sorting skipped due to error: {e}")

    # # Generate auxiliary (non-CSV) reports if desired
    # try:
    #     if os.getenv("GENERATE_REPORTS", "1").lower() not in {"0", "false", "no"} and not jobs.empty:
    #         print("\n📊 Generating auxiliary reports (Markdown/HTML/PDF if available)...")
    #         save_jobs_with_style(jobs, base_filename="job_report", include_csv=False)
    # except Exception as e:
    #     print(f"⚠️  Report generation skipped due to error: {e}")

    # print("\n🎉 Processing complete. Single timestamped CSV plus optional non-CSV reports done.")


if __name__ == "__main__":
    main()
