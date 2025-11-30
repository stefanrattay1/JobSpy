# Travel time annotation (HERE)

This repo includes `travel_time_filter_here.py` to annotate your jobs CSV with driving and public transit durations from a home address using HERE APIs.

Requirements
- Environment: `.env` with HERE_API_KEY (and optional HERE_APP_ID).
- Dependencies: requests, pandas, python-dotenv.

Usage
1. Ensure `.env` exists:
   - HERE_APP_ID=...
   - HERE_API_KEY=...
2. Export from `main.py` (already creates `jobs_duesseldorf_process_engineer.csv`), or use any CSV with a `location` column (e.g., "City, State, Country").
3. Run the script:

```
python travel_time_filter_here.py \
  --input jobs_duesseldorf_process_engineer.csv \
  --output reports/jobs_with_times.csv \
  --home "Düsseldorf, Germany" \
  --country DE \
  --depart now \
  --max-drive 45 \
  --max-transit 60
```

Output columns
- drive_minutes
- transit_minutes
- acceptable_by_drive (if --max-drive provided)
- acceptable_by_transit (if --max-transit provided)

Notes
- The script caches geocoding and duration results in `cache/` to reduce API calls.
- Transit times depend on schedule and availability; if none, `transit_minutes` is blank.
- For better accuracy, if a row has an exact address in `company_addresses`, it's preferred. Otherwise `location` text is used.
