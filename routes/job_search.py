"""
Job Search routes blueprint - handles job search configuration and execution.
"""

import csv
import json
import logging
import os
import queue
import threading
import uuid
from datetime import datetime
from typing import Generator

import pandas as pd
from flask import Blueprint, request, jsonify, Response, current_app

logger = logging.getLogger(__name__)

job_search_bp = Blueprint('job_search', __name__)

# Global search state (thread-safe)
_search_sessions = {}
_search_lock = threading.Lock()


def get_default_config() -> dict:
    """Get default job search configuration."""
    return {
        "sites": ["indeed", "linkedin", "absolventa", "stepstone"],
        "queries": [
            #"process engineer",
            "chemical engineer",
            #"chemical engineering simulation",
            #"electrolyzer chemical engineer",
            "Verfahrenstechnik Simulation",
            "Verfahrenstechnik",
            #"process engineer python",
            #"process modeling engineer",
            #"hydrogen process engineer",
            #"electrolyzer process engineer",
            #"electrochemical process engineer",
            #"Prozessingenieur Simulation",
            #"Verfahrenstechnik Simulation",
        ],
        "locations": [
            "Düsseldorf, Germany",
            "Leverkusen, Germany",
            #"Dormagen, Germany",
            "Duisburg, Germany",
            "Cologne, Germany",
            # "Mülheim an der Ruhr, Germany",
            # "Oberhausen, Germany",
            # "Krefeld, Germany",
        ],
        "results_wanted": 40,
        "hours_old": 400,
        "distance_km": 40,
        "linkedin_fetch_description": True,
        "country_indeed": "Germany",
        "home_address": "Adersstraße 74, Düsseldorf, Germany",
        "max_drive_min": 45,
        "max_transit_min": 60,
        "ai_sort_enabled": True,
        "generate_reports": True,
    }


@job_search_bp.route("/config", methods=["GET"])
def get_config():
    """Get current job search configuration."""
    # Try to load from environment or use defaults
    config = get_default_config()
    
    # Override with environment variables if set
    if os.getenv("BEST_QUERIES"):
        config["queries"] = [q.strip() for q in os.getenv("BEST_QUERIES").split(",") if q.strip()]
    if os.getenv("LOCATIONS"):
        config["locations"] = [l.strip() for l in os.getenv("LOCATIONS").split(";") if l.strip()]
    if os.getenv("RESULTS_WANTED"):
        config["results_wanted"] = int(os.getenv("RESULTS_WANTED"))
    if os.getenv("HOURS_OLD"):
        config["hours_old"] = int(os.getenv("HOURS_OLD"))
    if os.getenv("DISTANCE_KM"):
        config["distance_km"] = int(os.getenv("DISTANCE_KM"))
    if os.getenv("HOME_ADDRESS"):
        config["home_address"] = os.getenv("HOME_ADDRESS")
    
    return jsonify(config)


@job_search_bp.route("/sites", methods=["GET"])
def get_available_sites():
    """Get list of available job sites."""
    sites = [
        {"id": "indeed", "name": "Indeed", "description": "Global job board"},
        {"id": "linkedin", "name": "LinkedIn", "description": "Professional network jobs"},
        {"id": "absolventa", "name": "Absolventa", "description": "German graduate job portal"},
        {"id": "stepstone", "name": "StepStone", "description": "Major German job portal"},
        {"id": "glassdoor", "name": "Glassdoor", "description": "Company reviews and jobs"},
        {"id": "google", "name": "Google Jobs", "description": "Google job aggregator"},
    ]
    return jsonify({"sites": sites})


@job_search_bp.route("/start", methods=["POST"])
def start_search():
    """Start a new job search with the provided configuration."""
    config = request.json
    if not config:
        return jsonify({"error": "No configuration provided"}), 400
    
    # Validate required fields
    if not config.get("queries") or not config.get("locations"):
        return jsonify({"error": "Queries and locations are required"}), 400
    
    # Generate unique session ID
    session_id = str(uuid.uuid4())
    
    # Create message queue for this session
    msg_queue = queue.Queue()
    
    with _search_lock:
        _search_sessions[session_id] = {
            "queue": msg_queue,
            "status": "starting",
            "config": config,
            "started_at": datetime.now().isoformat(),
            "results": None,
            "error": None,
        }
    
    # Start search in background thread
    thread = threading.Thread(
        target=_run_search,
        args=(session_id, config, msg_queue, current_app._get_current_object()),
        daemon=True
    )
    thread.start()
    
    return jsonify({
        "session_id": session_id,
        "message": "Search started",
        "total_queries": len(config.get("queries", [])) * len(config.get("locations", []))
    })


def _run_search(session_id: str, config: dict, msg_queue: queue.Queue, app) -> None:
    """Execute job search in background thread."""
    with app.app_context():
        try:
            from jobspy import scrape_jobs
            from travel_time_filter_here import annotate_travel_times
            from ai_sorter import group_and_ai_sort_jobs
            
            sites = config.get("sites", ["indeed", "linkedin"])
            queries = config.get("queries", [])
            locations = config.get("locations", [])
            results_wanted = config.get("results_wanted", 70)
            hours_old = config.get("hours_old", 210)
            distance_km = config.get("distance_km", 40)
            distance_miles = int(distance_km / 1.60934)  # convert km to miles for API
            linkedin_fetch_description = config.get("linkedin_fetch_description", True)
            country_indeed = config.get("country_indeed", "Germany")
            home_address = config.get("home_address", "Düsseldorf, Germany")
            max_drive_min = config.get("max_drive_min", 45)
            max_transit_min = config.get("max_transit_min", 60)
            ai_sort_enabled = config.get("ai_sort_enabled", True)
            
            total_queries = len(queries) * len(locations)
            all_jobs_frames = []
            total_found = 0
            step = 0
            
            # Format sites list for display
            sites_display = ", ".join(s.capitalize() if s != "linkedin" else "LinkedIn" for s in sites)
            _send_progress(msg_queue, "info", f"Starting search across {len(sites)} sites: {sites_display}")
            _send_progress(msg_queue, "info", f"📋 {len(queries)} queries × {len(locations)} locations = {total_queries} searches")
            _send_progress(msg_queue, "info", f"⚙️ Settings: {results_wanted} results/query, {hours_old}h max age, {distance_km}km radius")
            
            with _search_lock:
                _search_sessions[session_id]["status"] = "searching"
            
            for loc_idx, loc in enumerate(locations, 1):
                _send_progress(msg_queue, "location", f"📍 Location {loc_idx}/{len(locations)}: {loc}")
                
                for q_idx, q in enumerate(queries, 1):
                    step += 1
                    progress_pct = int((step / total_queries) * 100)
                    _send_progress(
                        msg_queue, 
                        "query", 
                        f"🔎 [{step}/{total_queries}] Query: \"{q}\" → {sites_display}",
                        progress=progress_pct,
                        current_query=q,
                        current_location=loc
                    )
                    
                    try:
                        df = scrape_jobs(
                            site_name=sites,
                            search_term=q,
                            location=loc,
                            distance=distance_miles,
                            results_wanted=results_wanted,
                            hours_old=hours_old,
                            country_indeed=country_indeed,
                            description_format="markdown",
                            enforce_annual_salary=True,
                            linkedin_fetch_description=linkedin_fetch_description,
                            verbose=0,
                        )
                        
                        if len(df):
                            df['source_query'] = q
                            df['source_location'] = loc
                            all_jobs_frames.append(df)
                            total_found += len(df)
                            # Show breakdown by site
                            if 'site' in df.columns:
                                site_counts = df['site'].value_counts().to_dict()
                                breakdown = ", ".join(f"{s}: {c}" for s, c in site_counts.items())
                                _send_progress(msg_queue, "success", f"   ✓ Found {len(df)} jobs ({breakdown})", jobs_found=len(df))
                            else:
                                _send_progress(msg_queue, "success", f"   ✓ Found {len(df)} jobs", jobs_found=len(df))
                        else:
                            _send_progress(msg_queue, "result", f"   • No results from any site")
                            
                    except Exception as e:
                        _send_progress(msg_queue, "warning", f"   ⚠ Skipped due to error: {str(e)[:100]}")
            
            # Combine results - filter out empty DataFrames and drop all-NA columns to avoid FutureWarning
            if all_jobs_frames:
                non_empty_frames = [df for df in all_jobs_frames if not df.empty and len(df.columns) > 0]
                if non_empty_frames:
                    # Drop columns that are entirely NA from each frame before concat
                    cleaned_frames = [df.dropna(axis=1, how='all') for df in non_empty_frames]
                    cleaned_frames = [df for df in cleaned_frames if not df.empty]
                    if cleaned_frames:
                        jobs = pd.concat(cleaned_frames, ignore_index=True)
                    else:
                        jobs = pd.DataFrame()
                else:
                    jobs = pd.DataFrame()
            else:
                jobs = pd.DataFrame()
                _send_progress(msg_queue, "warning", "⚠️ No jobs retrieved from any query")
                with _search_lock:
                    _search_sessions[session_id]["status"] = "completed"
                    _search_sessions[session_id]["results"] = {"count": 0, "file": None}
                _send_progress(msg_queue, "complete", "Search completed with no results", jobs_total=0)
                return
            
            _send_progress(msg_queue, "info", f"🧩 Aggregated {total_found} raw rows")
            
            # Deduplicate
            with _search_lock:
                _search_sessions[session_id]["status"] = "deduplicating"
            
            before = len(jobs)
            if 'job_url' in jobs.columns:
                jobs = jobs.drop_duplicates(subset=['job_url'], keep='first')
            
            comp_cols = [c for c in ['title', 'company_name', 'location', 'date_posted'] if c in jobs.columns]
            if comp_cols:
                jobs['__dedupe_key'] = jobs[comp_cols].astype(str).agg('|'.join, axis=1)
                jobs = jobs.drop_duplicates(subset=['__dedupe_key'], keep='first').drop(columns=['__dedupe_key'])
            
            after = len(jobs)
            removed = before - after
            if removed > 0:
                _send_progress(msg_queue, "info", f"🧹 Removed {removed} duplicates, keeping {after} unique jobs")
            
            # Travel time annotation
            with _search_lock:
                _search_sessions[session_id]["status"] = "annotating_travel"
            
            _send_progress(msg_queue, "info", "🧭 Annotating travel times...")
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            reports_dir = app.config['REPORTS_DIR']
            csv_path = reports_dir / f"jobs_multi_locations_with_times_{timestamp}.csv"
            
            try:
                jobs = annotate_travel_times(
                    jobs,
                    home_address=home_address,
                    country_bias="DE",
                    departure_time=None,
                    max_drive_min=max_drive_min,
                    max_transit_min=max_transit_min,
                )
                _send_progress(msg_queue, "info", "✓ Travel times annotated")
            except Exception as e:
                _send_progress(msg_queue, "warning", f"⚠ Travel time annotation failed: {str(e)[:100]}")
            
            # AI sorting
            if ai_sort_enabled and not jobs.empty:
                with _search_lock:
                    _search_sessions[session_id]["status"] = "ai_sorting"
                
                _send_progress(msg_queue, "info", "🤖 Applying AI-based ranking...")
                try:
                    jobs = group_and_ai_sort_jobs(jobs)
                    _send_progress(msg_queue, "info", "✓ AI ranking applied")
                except Exception as e:
                    _send_progress(msg_queue, "warning", f"⚠ AI sorting failed: {str(e)[:100]}")
            
            # Save results
            with _search_lock:
                _search_sessions[session_id]["status"] = "saving"
            
            _send_progress(msg_queue, "info", "💾 Saving results...")
            
            try:
                reports_dir.mkdir(parents=True, exist_ok=True)
                jobs.to_csv(
                    csv_path,
                    quoting=csv.QUOTE_NONNUMERIC,
                    escapechar="\\",
                    index=False,
                )
                _send_progress(msg_queue, "info", f"✓ Saved to {csv_path.name}")
            except Exception as e:
                _send_progress(msg_queue, "error", f"Failed to save CSV: {str(e)}")
            
            # Complete
            with _search_lock:
                _search_sessions[session_id]["status"] = "completed"
                _search_sessions[session_id]["results"] = {
                    "count": len(jobs),
                    "file": csv_path.name,
                    "path": str(csv_path)
                }
            
            _send_progress(
                msg_queue, 
                "complete", 
                f"🎉 Search complete! Found {len(jobs)} unique jobs.",
                jobs_total=len(jobs),
                file=csv_path.name
            )
            
        except Exception as e:
            logger.exception("Search failed")
            with _search_lock:
                _search_sessions[session_id]["status"] = "error"
                _search_sessions[session_id]["error"] = str(e)
            _send_progress(msg_queue, "error", f"Search failed: {str(e)}")


def _send_progress(msg_queue: queue.Queue, event_type: str, message: str, **kwargs) -> None:
    """Send progress update to the message queue."""
    data = {
        "type": event_type,
        "message": message,
        "timestamp": datetime.now().isoformat(),
        **kwargs
    }
    msg_queue.put(data)


@job_search_bp.route("/progress/<session_id>")
def stream_progress(session_id: str):
    """Stream search progress via Server-Sent Events."""
    with _search_lock:
        if session_id not in _search_sessions:
            return jsonify({"error": "Session not found"}), 404
        session = _search_sessions[session_id]
        msg_queue = session["queue"]
    
    def generate() -> Generator[str, None, None]:
        while True:
            try:
                # Wait for next message with timeout
                msg = msg_queue.get(timeout=30)
                yield f"data: {json.dumps(msg)}\n\n"
                
                # Check if search is complete
                if msg.get("type") in ("complete", "error"):
                    break
                    
            except queue.Empty:
                # Send heartbeat to keep connection alive
                yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
    
    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no'
        }
    )


@job_search_bp.route("/status/<session_id>")
def get_status(session_id: str):
    """Get current status of a search session."""
    with _search_lock:
        if session_id not in _search_sessions:
            return jsonify({"error": "Session not found"}), 404
        
        session = _search_sessions[session_id]
        return jsonify({
            "session_id": session_id,
            "status": session["status"],
            "started_at": session["started_at"],
            "results": session.get("results"),
            "error": session.get("error"),
        })


@job_search_bp.route("/cancel/<session_id>", methods=["POST"])
def cancel_search(session_id: str):
    """Cancel an ongoing search (marks it as cancelled)."""
    with _search_lock:
        if session_id not in _search_sessions:
            return jsonify({"error": "Session not found"}), 404
        
        session = _search_sessions[session_id]
        if session["status"] in ("completed", "error", "cancelled"):
            return jsonify({"message": "Search already finished", "status": session["status"]})
        
        session["status"] = "cancelled"
        _send_progress(session["queue"], "cancelled", "Search cancelled by user")
    
    return jsonify({"message": "Search cancelled", "session_id": session_id})


@job_search_bp.route("/cleanup", methods=["POST"])
def cleanup_sessions():
    """Clean up old search sessions."""
    with _search_lock:
        completed = [sid for sid, s in _search_sessions.items() 
                    if s["status"] in ("completed", "error", "cancelled")]
        for sid in completed:
            del _search_sessions[sid]
    
    return jsonify({"cleaned": len(completed)})
