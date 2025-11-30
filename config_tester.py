"""Config testing harness for job search relevance (LinkedIn + Indeed only).

This script enumerates many search configurations (query × site set × time window × distance × location)
and, for each, retrieves ONLY up to two jobs (fast + cheap) using `jobspy.scrape_jobs`. It then
asks the OpenAI `gpt-4o-mini` model (Responses API) to grade those postings for CV relevance.

Glassdoor has been removed (errors / slower & limited location parsing). Site combinations now:
    1. linkedin
    2. indeed
    3. indeed + linkedin

Output:
    * Console scoreboard sorted by average relevance score (descending)
    * Optional CSV at reports/config_scores.csv

Environment variables (override defaults):
    OPENAI_API_KEY  – Required for GPT scoring.
    MAX_CONFIGS     – Limit the number of generated configs (default 30)
    SAMPLE_SEED     – Deterministic sampling seed (default 42)
    SAVE_SCORES_CSV – If set to '0' disables CSV export
    RESULTS_WANTED  – Raw fetch target per site (default 10; still truncated to 2 for scoring)
    TEST_QUERIES    – Comma list to override internal expanded query list
    LOCATIONS       – Semicolon-separated list of locations (default: "Düsseldorf, Germany"). Example:
                      LOCATIONS="Düsseldorf, Germany;Leverkusen, Germany;Dormagen, Germany"

Run examples:
    python config_tester.py --max-configs 40
    python config_tester.py --all --flush-every 15
    python config_tester.py --all --resume
    python config_tester.py --locations "Düsseldorf, Germany;Leverkusen, Germany;Dormagen, Germany" --max-configs 90

Notes:
    * Start small to verify, then scale with --all.
    * Errors in scraping are caught; those configs score 0.
    * Minimal de-dup since only top two rows are used.
    * Strict JSON is requested; basic cleaning attempts applied.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
from dataclasses import dataclass, asdict
from itertools import product
from typing import Any, Dict, List, Sequence

import pandas as pd
try:  # load .env early so OPENAI_API_KEY is available
    from dotenv import load_dotenv  # type: ignore
    load_dotenv(override=False)
except Exception:  # pragma: no cover
    pass

try:
    from openai import OpenAI  # type: ignore
except Exception:  # pragma: no cover - library import guard
    OpenAI = None  # type: ignore

try:
    from jobspy import scrape_jobs  # type: ignore
except Exception as e:  # pragma: no cover
    print(f"Import error for jobspy.scrape_jobs: {e}")
    raise


# ---- Candidate CV SUMMARY (manually distilled from provided CV image) ----
CV_SUMMARY = (
    "MSc Process Engineering student (RWTH Aachen) with BSc Mechanical Engineering. "
    "Experience: COMSOL & gPROMS model expansion, data structuring, ANN training (Optuna, PyTorch, MATLAB), "
    "electrochemical machining experiments, electrolyzer & CO2 process interest. Skills: Python, modeling, "
    "process simulation, electrochemistry, data-driven optimization, automation. Seeking roles in process "
    "engineering, simulation/modeling, electrochemical systems, energy transition, hydrogen, data-enhanced operations."
)


# ---- Data Structures / Site Sets ----

# Restricted to LinkedIn & Indeed (Glassdoor removed for stability)
SITE_SETS: list[tuple[str, ...]] = [
    ("linkedin",),
    ("indeed",),
    ("indeed", "linkedin"),
]
@dataclass
class SearchConfig:
    query: str
    sites: tuple[str, ...]
    hours_old: int
    distance_miles: int
    location: str
    results_wanted: int

    def id(self) -> str:
        sites_short = "+".join(self.sites)
        loc_short = self.location.replace(", Germany", "").replace(",", "").replace(" ", "_")
        return f"q={self.query}|sites={sites_short}|h={self.hours_old}|d={self.distance_miles}|loc={loc_short}"


@dataclass
class ConfigResult:
    config_id: str
    query: str
    sites: str
    hours_old: int
    distance_miles: int
    job_count: int
    avg_score: float
    job_scores: List[float]
    reasoning: str
    location: str


# ---- Config Generation ----
def _base_query_list() -> List[str]:
    """Return expanded default query list (unless TEST_QUERIES overrides).

    Themes covered (English + German):
      * Core process engineering titles
      * Simulation / modeling (COMSOL, gPROMS, digital twin)
      * Electrochemistry / electrolyzer / hydrogen / energy transition
      * Data / optimization / AI / machine learning in processes
    """
    custom = os.getenv("TEST_QUERIES", "").strip()
    if custom:
        return [q.strip() for q in custom.split(",") if q.strip()]
    base = [
        # Core / generic
        "process engineer",
        "process engineering graduate",
        "junior process engineer",
        "chemical process engineer",
        "process engineer python",
        "process engineer data",
        # Simulation / modeling
        "process engineering simulation",
        "process simulation engineer",
        "process modeling engineer",
        "process modelling engineer",  # UK spelling
        "digital twin process engineer",
        "process optimization engineer",
        "process engineer optimization",
        "process engineer machine learning",
        "data driven process engineer",
        "AI process engineer",
        # Electrochemistry / hydrogen / energy
        "electrochemical process engineer",
        "electrolyzer process engineer",
        "electrolyser process engineer",
        "hydrogen process engineer",
        "green hydrogen engineer",
        "power to x engineer",
        "CO2 electrolysis engineer",
        # Tools & methods
        "COMSOL simulation engineer",
        "gPROMS engineer",
        "process engineer COMSOL",
        "process engineer gPROMS",
        # German / mixed
        "Prozessingenieur Simulation",
        "Prozessingenieur Modellierung",
        "Prozessingenieur Optimierung",
        "Prozessingenieur Wasserstoff",
        "Prozessingenieur Elektrolyse",
        "Verfahrensingenieur Modellierung",
        "Verfahrensingenieur Simulation",
        "Verfahrensingenieur Optimierung",
        "Verfahrenstechnik Simulation",
        "Verfahrenstechnik Modellierung",
        "Wasserstoff Prozessingenieur",
        "Elektrolyse Ingenieur",
        "Elektrochemie Ingenieur",
        "Digitaler Zwilling Verfahrenstechnik",
        "Datengetriebener Prozessingenieur",
        "Prozessdaten Ingenieur",
    ]
    # Deduplicate while preserving order
    seen = set()
    deduped: List[str] = []
    for q in base:
        if q.lower() not in seen:
            seen.add(q.lower())
            deduped.append(q)
    return deduped


def _locations_list(arg_locations: str | None = None) -> List[str]:
    env_locs = arg_locations or os.getenv("LOCATIONS", "Düsseldorf, Germany")
    return [l.strip() for l in env_locs.split(";") if l.strip()]


def total_config_space(arg_locations: str | None = None) -> int:
    """Return full Cartesian product count for current parameter sets."""
    q = len(_base_query_list())
    site_sets = len(SITE_SETS)
    hours = 3
    dist = 3
    locs = len(_locations_list(arg_locations))
    return q * site_sets * hours * dist * locs


def generate_configs(max_configs: int, seed: int, arg_locations: str | None = None) -> List[SearchConfig]:
    custom = os.getenv("TEST_QUERIES", "").strip()
    if custom:
        base_queries = [q.strip() for q in custom.split(",") if q.strip()]
    else:
        base_queries = [
            # Core + variations (English)
            "process engineer",
            "process engineering simulation",
            "process modeling engineer",
            "data driven process engineer",
            "electrochemical process engineer",
            "electrolyzer process engineer",
            "hydrogen process engineer",
            "process engineer python",
            # German / mixed terms
            "Prozessingenieur Simulation",
            "Verfahrensingenieur Modellierung",
            "Verfahrenstechnik Simulation",
        ]

    site_sets: List[tuple[str, ...]] = SITE_SETS
    hours_options = [72, 168, 240]
    distance_options = [10, 25, 50]

    results_wanted = int(os.getenv("RESULTS_WANTED", "10"))

    locations = _locations_list(arg_locations)

    all_combos: List[SearchConfig] = [
        SearchConfig(q, sites, h, d, loc, results_wanted)
        for q, sites, h, d, loc in product(base_queries, site_sets, hours_options, distance_options, locations)
    ]

    random.Random(seed).shuffle(all_combos)
    if max_configs < 0:  # -1 means all
        return all_combos
    return all_combos[: max_configs]


# ---- Scraping ----
def run_scrape(conf: SearchConfig) -> pd.DataFrame:
    try:
        df = scrape_jobs(
            site_name=list(conf.sites),
            search_term=conf.query,
            location=conf.location,
            distance=conf.distance_miles,
            results_wanted=conf.results_wanted,
            hours_old=conf.hours_old,
            country_indeed="Germany",
            description_format="markdown",
            enforce_annual_salary=True,
            verbose=0,
        )
    except Exception as e:
        print(f"  ! scrape error: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # Minimal dedupe on URL if present
    if "job_url" in df.columns:
        df = df.drop_duplicates(subset=["job_url"], keep="first")
    return df.head(2).reset_index(drop=True)  # enforce max 2 outputs per config


# ---- GPT Scoring ----
def build_prompt(jobs_df: pd.DataFrame, conf: SearchConfig) -> List[Dict[str, Any]]:
    if jobs_df.empty:
        job_block = "(No jobs returned)"
    else:
        lines = []
        for idx, row in jobs_df.iterrows():
            title = str(row.get("title", "?"))
            company = str(row.get("company_name", "?"))
            loc = str(row.get("location", "?"))
            desc = str(row.get("description", ""))[:2000]
            lines.append(
                f"JOB {idx+1}:\nTitle: {title}\nCompany: {company}\nLocation: {loc}\nDescription:\n{desc}"
            )
        job_block = "\n\n".join(lines)

    system_msg = (
        "You are an expert career assistant. Evaluate up to 2 job postings for relevance "
        "to the candidate's CV. Consider alignment with: process engineering, simulation/modeling, "
        "electrochemistry/electrolyzers, data-driven methods, Python, energy transition, and location (Düsseldorf region acceptable, NRW, or remote in Germany/EU). "
        "Penalize unrelated domains (sales, pure IT support, unrelated trades). Output STRICT JSON only."
    )
    user_msg = (
        f"Candidate CV:\n{CV_SUMMARY}\n\nSearch Config: {conf.id()}\nLocation: {conf.location}\n\n"
        f"Job Postings:\n{job_block}\n\nReturn JSON with schema: {{'config_id': str, 'job_scores': [float], 'avg_score': float, 'reasoning': str}}. Scores 0-10 (decimals ok)."
    )
    return [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg},
    ]


def extract_json(text: str) -> Dict[str, Any]:
    # Attempt to locate JSON object
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("No JSON object found in model output")
    raw = match.group(0)
    # Remove trailing triple backticks if present
    raw = raw.strip().strip("`")
    return json.loads(raw)


def score_with_gpt(conf: SearchConfig, jobs_df: pd.DataFrame) -> Dict[str, Any]:
    if OpenAI is None:
        return {
            "config_id": conf.id(),
            "job_scores": [0.0] * len(jobs_df),
            "avg_score": 0.0,
            "reasoning": "OpenAI library unavailable",
        }
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return {
            "config_id": conf.id(),
            "job_scores": [0.0] * len(jobs_df),
            "avg_score": 0.0,
            "reasoning": "Missing OPENAI_API_KEY",
        }
    client = OpenAI(api_key=api_key)
    messages = build_prompt(jobs_df, conf)
    try:
        response = client.responses.create(
            model="gpt-4o-mini",
            input=messages,
        )
        text_out = response.output_text  # type: ignore[attr-defined]
        data = extract_json(text_out)
    except Exception as e:
        return {
            "config_id": conf.id(),
            "job_scores": [0.0] * len(jobs_df),
            "avg_score": 0.0,
            "reasoning": f"Scoring error: {e}",
        }

    # Validate fields
    job_scores = data.get("job_scores") or []
    if not isinstance(job_scores, list):
        job_scores = []
    job_scores = [float(s) for s in job_scores[: len(jobs_df)]]
    if job_scores:
        avg_score = sum(job_scores) / len(job_scores)
    else:
        avg_score = 0.0
    return {
        "config_id": conf.id(),
        "job_scores": job_scores,
        "avg_score": float(data.get("avg_score", avg_score)),
        "reasoning": str(data.get("reasoning", ""))[:500],
    }


# ---- Main Runner ----
def run(max_configs: int, resume: bool = False, flush_every: int = 10, csv_path: str = "reports/config_scores.csv", arg_locations: str | None = None) -> List[ConfigResult]:
    configs = generate_configs(max_configs=max_configs, seed=int(os.getenv("SAMPLE_SEED", "42")), arg_locations=arg_locations)
    full_total = total_config_space(arg_locations)
    print(f"Generated {len(configs)} configs to test (full space={full_total}).")

    # Resume support: read existing CSV and skip config_ids
    existing_results: List[ConfigResult] = []
    seen_ids: set[str] = set()
    if resume and os.path.exists(csv_path):
        try:
            with open(csv_path, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    cid = row.get("config_id")
                    if cid:
                        seen_ids.add(cid)
                        try:
                            existing_results.append(
                                ConfigResult(
                                    config_id=cid,
                                    query=row.get("query", ""),
                                    sites=row.get("sites", ""),
                                    hours_old=int(row.get("hours_old", 0)),
                                    distance_miles=int(row.get("distance_miles", 0)),
                                    job_count=int(row.get("job_count", 0)),
                                    avg_score=float(row.get("avg_score", 0.0)),
                                    job_scores=[float(s) for s in row.get("job_scores", "").split(";") if s],
                                    reasoning=row.get("reasoning", ""),
                                )
                            )
                        except Exception:
                            pass
            if existing_results:
                print(f"Resume: Loaded {len(existing_results)} existing results; skipping {len(seen_ids)} configs.")
        except Exception as e:
            print(f"Resume load failed: {e}")

    results: List[ConfigResult] = existing_results
    processed = 0
    for idx, conf in enumerate(configs, start=1):
        cid = conf.id()
        if cid in seen_ids:
            continue
        print(f"\n[{idx}/{len(configs)}] Testing config: {cid}")
        df = run_scrape(conf)
        print(f"  -> Retrieved {len(df)} rows (capped at 2)")
        scoring = score_with_gpt(conf, df)
        result = ConfigResult(
            config_id=scoring["config_id"],
            query=conf.query,
            sites="+".join(conf.sites),
            hours_old=conf.hours_old,
            distance_miles=conf.distance_miles,
            job_count=len(df),
            avg_score=scoring["avg_score"],
            job_scores=[round(s, 2) for s in scoring["job_scores"]],
            reasoning=scoring["reasoning"],
            location=conf.location,
        )
        results.append(result)
        processed += 1
        print(
            f"  => AvgScore={result.avg_score:.2f} Scores={result.job_scores} Reasoning: {result.reasoning[:120]}"
        )
        if flush_every > 0 and processed % flush_every == 0:
            try:
                save_results(results, csv_path)
                print(f"  (Checkpoint saved after {processed} new configs)")
            except Exception as e:
                print(f"  ! Checkpoint save failed: {e}")
    return results


def save_results(results: Sequence[ConfigResult], path: str) -> None:
    if not results:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "config_id",
                "query",
                "sites",
                "hours_old",
                "distance_miles",
                "job_count",
                "location",
                "avg_score",
                "job_scores",
                "reasoning",
            ]
        )
        for r in results:
            writer.writerow(
                [
                    r.config_id,
                    r.query,
                    r.sites,
                    r.hours_old,
                    r.distance_miles,
                    r.job_count,
                    r.location,
                    f"{r.avg_score:.3f}",
                    ";".join(map(str, r.job_scores)),
                    r.reasoning,
                ]
            )
    print(f"Saved scores CSV: {path}")


def print_scoreboard(results: Sequence[ConfigResult], top_n: int = 15) -> None:
    if not results:
        print("No results to display.")
        return
    sorted_res = sorted(results, key=lambda r: r.avg_score, reverse=True)
    print("\n===== TOP CONFIGS =====")
    for r in sorted_res[:top_n]:
        print(
            f"Score {r.avg_score:5.2f} | jobs={r.job_count} | {r.query} | sites={r.sites} | h={r.hours_old} | d={r.distance_miles} | loc={r.location}\n    Reason: {r.reasoning[:140]}"
        )


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Test many job search configurations and GPT-grade them.")
    p.add_argument("--max-configs", type=int, default=int(os.getenv("MAX_CONFIGS", "30")), help="Maximum configs to evaluate (-1 for all)")
    p.add_argument("--all", action="store_true", help="Run the entire configuration space (overrides max-configs)")
    p.add_argument("--resume", action="store_true", help="Resume from existing CSV (skip already scored configs)")
    p.add_argument("--flush-every", type=int, default=10, help="Flush interim CSV every N processed new configs (0=disable)")
    p.add_argument("--no-csv", action="store_true", help="Do not save CSV even if SAVE_SCORES_CSV != 0")
    p.add_argument("--locations", type=str, default=None, help="Semicolon-separated list of locations to test (overrides LOCATIONS env)")
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if args.all:
        args.max_configs = -1
    results = run(
        max_configs=args.max_configs,
        resume=args.resume,
        flush_every=args.flush_every,
        arg_locations=args.locations,
    )
    print_scoreboard(results)
    if os.getenv("SAVE_SCORES_CSV", "1") not in {"0", "false", "no"} and not args.no_csv:
        save_results(results, "reports/config_scores.csv")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
