"""
Saved Jobs routes blueprint - handles saving and retrieving liked/saved jobs.
"""

import json
import logging
import re
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any
from urllib.parse import unquote

from flask import Blueprint, jsonify, request, current_app

logger = logging.getLogger(__name__)

saved_jobs_bp = Blueprint('saved_jobs', __name__)


def sanitize_id(text: str) -> str:
    """Sanitize a string to be URL-safe for use as an ID.
    
    Replaces problematic characters with underscores.
    """
    # Replace characters that cause URL issues: & ? / # % and others
    sanitized = re.sub(r'[&?/#%+\\]', '_', text)
    # Replace multiple consecutive underscores with single
    sanitized = re.sub(r'_+', '_', sanitized)
    return sanitized


def get_saved_jobs_file() -> Path:
    """Get the path to the saved jobs file.
    
    Returns:
        Path to the saved_jobs.json file in the cache directory.
    """
    cache_dir = current_app.config['CACHE_DIR']
    return cache_dir / "saved_jobs.json"


def load_saved_jobs() -> List[Dict[str, Any]]:
    """Load saved jobs from file.
    
    Returns:
        List of saved job dictionaries.
    """
    saved_file = get_saved_jobs_file()
    if saved_file.exists():
        try:
            with open(saved_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                logger.debug("Loaded %d saved jobs from %s", len(data), saved_file)
                return data
        except json.JSONDecodeError as e:
            logger.error("Failed to parse saved jobs file: %s", e)
            return []
        except IOError as e:
            logger.error("Failed to read saved jobs file: %s", e)
            return []
    return []


def save_jobs_to_file(jobs: List[Dict[str, Any]]) -> None:
    """Save jobs to file.
    
    Args:
        jobs: List of job dictionaries to save.
    """
    saved_file = get_saved_jobs_file()
    saved_file.parent.mkdir(parents=True, exist_ok=True)
    with open(saved_file, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, indent=2, ensure_ascii=False)
    logger.debug("Saved %d jobs to %s", len(jobs), saved_file)


@saved_jobs_bp.route("/saved-jobs", methods=["GET"])
def get_saved_jobs():
    """Get all saved jobs."""
    try:
        jobs = load_saved_jobs()
        return jsonify({"jobs": jobs, "count": len(jobs)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@saved_jobs_bp.route("/saved-jobs", methods=["POST"])
def save_job():
    """Save a job to the liked/saved list."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No data provided"}), 400
        
        # Generate URL-safe ID by sanitizing company and title
        company = sanitize_id(data.get('company', 'unknown'))
        title = sanitize_id(data.get('title', 'unknown'))
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        generated_id = f"{company}_{title}_{timestamp}"
        
        # Required fields
        job_data = {
            "id": data.get("id") or generated_id,
            "title": data.get("title", ""),
            "company": data.get("company", ""),
            "location": data.get("location", ""),
            "job_url": data.get("job_url", ""),
            "description": data.get("description", ""),
            "site": data.get("site", ""),
            "date_posted": data.get("date_posted", ""),
            "drive_minutes": data.get("drive_minutes", 0),
            "transit_minutes": data.get("transit_minutes", 0),
            "saved_at": datetime.now().isoformat(),
            "source_file": data.get("source_file", "")
        }
        
        # Load existing jobs
        jobs = load_saved_jobs()
        
        # Check if already saved (by job_url or id)
        for existing in jobs:
            if job_data.get("job_url") and existing.get("job_url") == job_data["job_url"]:
                return jsonify({"error": "Job already saved", "already_saved": True}), 409
        
        # Add new job
        jobs.insert(0, job_data)  # Add to beginning of list
        save_jobs_to_file(jobs)
        
        return jsonify({"success": True, "job": job_data, "count": len(jobs)})
    
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@saved_jobs_bp.route("/saved-jobs/check", methods=["POST"])
def check_saved_status():
    """Check if a job is already saved (by job_url)."""
    try:
        data = request.get_json()
        job_url = data.get("job_url", "")
        
        if not job_url:
            return jsonify({"saved": False})
        
        jobs = load_saved_jobs()
        is_saved = any(j.get("job_url") == job_url for j in jobs)
        
        return jsonify({"saved": is_saved})
    
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@saved_jobs_bp.route("/saved-jobs/clear", methods=["DELETE"])
def clear_saved_jobs():
    """Clear all saved jobs."""
    try:
        save_jobs_to_file([])
        return jsonify({"success": True, "count": 0})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@saved_jobs_bp.route("/saved-jobs/<job_id>", methods=["DELETE"])
def remove_saved_job(job_id):
    """Remove a job from the saved list."""
    try:
        # URL decode the job_id to handle special characters
        decoded_job_id = unquote(job_id)
        logger.debug("Attempting to remove job with id: %s (decoded: %s)", job_id, decoded_job_id)
        
        jobs = load_saved_jobs()
        
        # Find and remove the job - check both original and decoded versions
        original_count = len(jobs)
        jobs = [j for j in jobs if j.get("id") != job_id and j.get("id") != decoded_job_id 
                and j.get("job_url") != job_id and j.get("job_url") != decoded_job_id]
        
        if len(jobs) == original_count:
            logger.warning("Job not found. Looking for id: %s or %s. Available ids: %s", 
                          job_id, decoded_job_id, [j.get("id") for j in load_saved_jobs()])
            return jsonify({"error": "Job not found"}), 404
        
        save_jobs_to_file(jobs)
        
        return jsonify({"success": True, "count": len(jobs)})
    
    except Exception as e:
        logger.error("Error removing saved job: %s", e)
        return jsonify({"error": str(e)}), 500
