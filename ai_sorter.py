from __future__ import annotations

import json
import math
import os
import re
import contextlib
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

try:  # load env if available
    from dotenv import load_dotenv  # type: ignore

    load_dotenv()
except Exception:
    pass

# Default model for AI sorting
DEFAULT_MODEL = os.getenv("AI_SORT_MODEL", "gpt-5-mini")


def _best_commute_minutes(row: pd.Series) -> Optional[int]:
    """Return transit minutes only (sorting is transit-first by request).
    
    Args:
        row: A pandas Series representing a job row.
        
    Returns:
        The transit time in minutes, or None if unavailable.
    """
    t = row.get("transit_minutes")
    try:
        return None if pd.isna(t) else int(float(t))
    except (ValueError, TypeError):
        return None


def _compact_job_repr(row: pd.Series, rid: str) -> Dict[str, Any]:
    """Create a compact representation for the AI model to rank.""" 
    # Truncate description to control tokens
    desc = str(row.get("description", "") or "").strip()
    if len(desc) > 600:
        desc = desc[:600] + "…"
    salary = None
    try:
        min_amount = row.get("min_amount")
        max_amount = row.get("max_amount")
        currency = row.get("currency") or ""
        if pd.notna(min_amount) and float(min_amount) > 0:
            if pd.notna(max_amount) and float(max_amount) > 0:
                salary = f"{currency} {int(float(min_amount)):,} - {int(float(max_amount)):,}"
            else:
                salary = f"{currency} {int(float(min_amount)):,}"
    except Exception:
        pass
    # Normalize fit score to plain int (avoid numpy.int64 JSON issue)
    fit_val = row.get("__fit")
    try:
        if pd.isna(fit_val):  # type: ignore[arg-type]
            fit_val = None
        else:
            fit_val = int(fit_val)
    except Exception:
        fit_val = None

    best_commute = _best_commute_minutes(row)
    try:
        if best_commute is not None:
            best_commute = int(best_commute)
    except Exception:
        best_commute = None

    return {
        "id": rid,
        "title": str(row.get("title", ""))[:200],
        "company": str(row.get("company_name", ""))[:200],
        "location": str(row.get("location", ""))[:200],
        "is_remote": bool(row.get("is_remote", False)),
        "job_level": str(row.get("job_level", ""))[:100],
        "salary": salary,
        "url": str(row.get("job_url", ""))[:500],
        # Provide transit minutes explicitly for AI ranking
        "transit_minutes": best_commute,
        # Include candidate fit score if computed
        "fit_score": fit_val,
        "description": desc,
        "site": str(row.get("site", ""))[:50],
        "date_posted": str(row.get("date_posted", ""))[:50],
    }


def _default_prompt() -> str:
    # Allow runtime override (so you can tweak without code change)
    env_override = os.getenv("AI_SORT_PROMPT")
    if env_override:
        return env_override
    # Personalized prompt tuned to Stefan's CV (Process Engineering M.Sc. in progress; strengths:
    # COMSOL, gPROMS, Python data/ML (PyTorch, Optuna), electrochemical / process modeling, manufacturing exposure,
    # German (native) + English (fluent)). Emphasize realistic early‑career fit vs overly senior roles.
    return (
        "You are an expert career assistant optimizing job fit for candidate Stefan (M.Sc. Process "
        "Engineering in progress: COMSOL & gPROMS modeling, Python + ML (PyTorch/Optuna), electrochemical & process "
        "systems, data analysis, manufacturing internship experience; German native, fluent English). Rank the jobs "
        "from best to worst for THIS candidate. Strongly PREFER: titles with Junior, Graduate, Entry, Intern, Working "
        "Student, Student Assistant, Associate, or plain 'Process/Simulation/Modeling Engineer' without senior qualifiers; "
        "roles mentioning modeling, simulation, process optimization, electrochemistry, hydrogen/energy transition, data/ML, "
        "Python, COMSOL, gPROMS, automation, or analytics. Mild bonus for German language relevance. PENALIZE or push down: "
        "Senior/Lead/Principal/Head/Director/Manager roles, pure sales, generic business consulting, heavy management-only, "
        "or roles clearly requiring many years leadership. Within similar fit, prefer stronger learning potential, clearer scope, "
        "credible company, and shorter PUBLIC TRANSIT minutes (shorter is better as tie-breaker). Ignore any job clearly outside "
        "engineering/data/modeling domain. Provided fit_score (higher is better) may help break ties. Output ONLY a JSON array of the provided job ids in best order, no commentary."
    )


def _candidate_fit_score(row: pd.Series) -> int:
    """Heuristic score for Stefan early-career process/modeling profile.

    Higher is better. Uses title + description keywords; penalizes seniority.
    Range is unbounded positive but typically within -20..+40.
    """
    title = (str(row.get("title", "")) or "").lower()
    desc = (str(row.get("description", "")) or "").lower()
    text = title + "\n" + desc

    score = 0
    # Strong positive keywords
    for kw, val in [
        ("junior", 6), ("graduate", 6), ("entry", 5), ("working student", 7), ("student assistant", 7),
        ("intern", 5), ("process engineer", 5), ("verfahrenstechnik", 5), ("prozessingenieur", 5),
        ("simulation", 4), ("modeling", 5), ("modellierung", 5), ("digital twin", 4),
        ("comsol", 6), ("gproms", 6), ("python", 4), ("machine learning", 4), ("pytorch", 3), ("optuna", 3),
        ("electrochem", 5), ("hydrogen", 4), ("energy", 2), ("data analysis", 4), ("optimization", 4),
        ("analytics", 3), ("ml", 2), ("automation", 2), ("process optimization", 6),
    ]:
        if kw in text:
            score += val

    # Mild language bonus
    if any(k in text for k in ["german", "deutsch"]):
        score += 2

    # Penalize senior / misaligned roles
    for kw, val in [
        ("senior", -8), ("lead", -9), ("principal", -10), ("head of", -10), ("director", -10),
        ("manager", -6), ("team lead", -8), ("consultant", -3), ("sales", -6), ("recruiter", -20),
        ("business development", -6), ("account manager", -12), ("architect", -5),
    ]:
        if kw in title:  # stronger penalization for title occurrence
            score += val
        elif kw in desc:
            score += int(val * 0.5)

    # If clearly software dev heavy w/out process context, small penalty
    if ("software engineer" in title or "full stack" in title) and not ("process" in text or "simulation" in text):
        score -= 5

    return score


def _get_openai_client():
    """Create an OpenAI client if possible; return None when unavailable."""
    api_key = os.getenv("OPENAI_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    try:
        from openai import OpenAI  # type: ignore

        return OpenAI(api_key=api_key)
    except Exception:
        return None


def _extract_json_array(text: str) -> Optional[List[str]]:
    """Extract a JSON array of strings/ids from the model output."""
    try:
        # Prefer strict parse first
        data = json.loads(text)
        if isinstance(data, list):
            return [str(x) for x in data]
    except Exception:
        pass
    # Fallback: find first [ ... ] block
    m = re.search(r"\[[\s\S]*\]", text)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        if isinstance(data, list):
            return [str(x) for x in data]
    except Exception:
        return None
    return None


def _ai_rank_ids(items: List[Dict[str, Any]], model: str, prompt: Optional[str]) -> Optional[List[str]]:
    """Rank job id strings using the OpenAI Responses API.

    Parameters:
        items: List of compact job dictionaries (each must include an 'id').
        model: Model name to use (defaults handled by caller / DEFAULT_MODEL).
        prompt: Optional override for the default ranking prompt instructions.

    Returns:
        Ordered list of id strings or None on failure/unavailability.
    """
    if not items:
        return []

    client = _get_openai_client()
    if client is None:
        print("[AI SORT] No OpenAI client available (missing API key?)")
        return None

    # Keep payload small; if an exceptionally large list sneaks in, truncate (AI will still return subset ordering)
    MAX_ITEMS = 60
    sliced = items[:MAX_ITEMS]
    payload = {"jobs": sliced}

    instructions = prompt or _default_prompt()

    print(f"[AI SORT] Sending {len(sliced)} jobs to {model} for ranking...")

    try:
        resp = client.responses.create(
            model=model,
            instructions=instructions,
            input="JOBS JSON:\n" + json.dumps(payload, ensure_ascii=False),
            store=True,
        )
        text = getattr(resp, "output_text", "") or ""
        ids = _extract_json_array(text)
        if ids is None:
            print(f"[AI SORT] Failed to parse response. Raw output (first 500 chars): {text[:500] if text else 'Empty response'}")
        else:
            print(f"[AI SORT] Successfully ranked {len(ids)} jobs")
        return ids
    except Exception as e:  # Non-fatal; we fall back to deterministic ordering.
        msg = str(e)
        print(f"[AI SORT] Ranking skipped: {e.__class__.__name__}: {msg}")
        # Try to extract more details from the exception
        if hasattr(e, 'response'):
            try:
                resp_obj = e.response
                print(f"[AI SORT] Response status: {getattr(resp_obj, 'status_code', 'N/A')}")
                print(f"[AI SORT] Response headers: {dict(getattr(resp_obj, 'headers', {}))}")
                resp_text = getattr(resp_obj, 'text', None) or getattr(resp_obj, 'content', b'').decode('utf-8', errors='replace')
                print(f"[AI SORT] Response body (first 500 chars): {resp_text[:500] if resp_text else 'Empty'}")
            except Exception as inner_e:
                print(f"[AI SORT] Could not extract response details: {inner_e}")
        if hasattr(e, 'body'):
            print(f"[AI SORT] Error body: {e.body}")
        if hasattr(e, 'message'):
            print(f"[AI SORT] Error message: {e.message}")
        return None


def group_and_ai_sort_jobs(
    df: pd.DataFrame,
    model: str = DEFAULT_MODEL,
    prompt: Optional[str] = None,
) -> pd.DataFrame:
    """
    Group jobs into low/medium/large commute categories (by thirds) and use AI to rank within each.

    - Uses min(transit_minutes, drive_minutes) as the commute metric.
    - Jobs without any time go to the 'large' category.
    - Within each category, attempts AI ranking by returning an array of row ids.
    - Adds columns: 'commute_category' in {low, medium, large} and '__ai_sort_order'.
    """
    if df is None or df.empty:
        return df

    df = df.copy().reset_index(drop=True)
    n = len(df)

    # Pre-compute candidate fit heuristic for fallback + AI context
    try:
        df["__fit"] = df.apply(_candidate_fit_score, axis=1)
    except Exception:
        df["__fit"] = 0

    # Compute best commute
    commute_list: List[Optional[int]] = df.apply(_best_commute_minutes, axis=1).tolist()
    df["__best_commute"] = commute_list

    # Split into non-null and missing
    nonnull_idx = [i for i, v in enumerate(commute_list) if pd.notna(v)]
    missing_idx = [i for i, v in enumerate(commute_list) if pd.isna(v)]

    # Targets by near-equal thirds
    base = n // 3
    rem = n % 3
    target_sizes = [base + (1 if i < rem else 0) for i in range(3)]  # [low, med, large]

    # Sort non-null by commute asc
    nonnull_idx_sorted = sorted(nonnull_idx, key=lambda i: int(float(commute_list[i])))

    # Allocate indices
    low_count_target = target_sizes[0]
    med_count_target = target_sizes[1]
    large_count_target = target_sizes[2]

    low_ids = nonnull_idx_sorted[:low_count_target]
    remaining = nonnull_idx_sorted[low_count_target:]
    med_ids = remaining[:med_count_target]
    remaining = remaining[med_count_target:]

    # Large gets remaining non-null needed to hit target, plus all missing
    needed_for_large = max(large_count_target - len(missing_idx), 0)
    large_ids = remaining[:needed_for_large]
    overflow = remaining[needed_for_large:]
    # Any overflow non-null (if missing > target) goes to large too
    large_ids.extend(overflow)
    large_ids.extend(missing_idx)

    # Build AI ranking per category
    def rank_category(idxs: List[int], category_name: str = "unknown") -> List[int]:
        if not idxs:
            return []
        # Build payload with stable ids
        items: List[Dict[str, Any]] = []
        id_map: Dict[str, int] = {}
        for i in idxs:
            rid = f"row_{i}"
            id_map[rid] = i
            items.append(_compact_job_repr(df.loc[i], rid))

        print(f"[AI SORT] Ranking {len(idxs)} jobs in '{category_name}' category...")
        ids = _ai_rank_ids(items, model=model, prompt=prompt)
        if not ids:
            print(f"[AI SORT] Using fallback deterministic sort for '{category_name}' category")
            # Fallback deterministic sort: newest date, then best commute, then title
            sub = df.loc[idxs].copy()
            # Normalize date for ordering (if available)
            if "date_posted" in sub.columns:
                try:
                    sub["__dt"] = pd.to_datetime(sub["date_posted"], errors="coerce")
                except Exception:
                    sub["__dt"] = pd.NaT
            else:
                sub["__dt"] = pd.NaT
            sub["__comm"] = sub["__best_commute"].apply(lambda x: int(float(x)) if pd.notna(x) else 10**9)
            # Incorporate fit score (desc) ahead of date to favor personal alignment over recency
            if "__fit" not in sub.columns:
                sub["__fit"] = 0
            sub = sub.sort_values(by=["__fit", "__dt", "__comm", "title"], ascending=[False, False, True, True])
            ordered = sub.index.tolist()
            return ordered
        ordered_idx: List[int] = []
        seen = set()
        for rid in ids:
            i = id_map.get(str(rid))
            if i is not None and i not in seen:
                seen.add(i)
                ordered_idx.append(i)
        # Append any missing ones in original order
        for i in idxs:
            if i not in seen:
                ordered_idx.append(i)
        return ordered_idx

    print(f"[AI SORT] Starting AI ranking for {n} total jobs (low: {len(low_ids)}, medium: {len(med_ids)}, large: {len(large_ids)})")
    low_ordered = rank_category(low_ids, "low")
    med_ordered = rank_category(med_ids, "medium")
    large_ordered = rank_category(large_ids, "large")
    print(f"[AI SORT] Completed ranking all categories")

    # Assign category and order
    category = [None] * n
    order = [None] * n
    k = 0
    for i in low_ordered:
        category[i] = "low"
        order[i] = k
        k += 1
    for i in med_ordered:
        category[i] = "medium"
        order[i] = k
        k += 1
    for i in large_ordered:
        category[i] = "large"
        order[i] = k
        k += 1

    df["commute_category"] = category
    df["__ai_sort_order"] = order

    # Final sort by our order
    df = df.sort_values("__ai_sort_order").reset_index(drop=True)
    # Cleanup helper
    if "__best_commute" in df.columns:
        try:
            df.drop(columns=["__best_commute"], inplace=True)
        except Exception:
            pass
    # Keep fit column for downstream inspection, but allow removal if user sets env var
    if os.getenv("DROP_FIT_COL", "0").strip() in {"1", "true", "yes"}:
        with contextlib.suppress(Exception):
            df.drop(columns=["__fit"], inplace=True)
    return df
