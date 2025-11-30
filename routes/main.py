"""
Main routes blueprint - handles the main page and shared functionality.
"""

import re
from datetime import datetime
from pathlib import Path

from flask import Blueprint, render_template, current_app

main_bp = Blueprint('main', __name__)

# Filename pattern for allowed CSV files
ALLOWED_CSV_PATTERN = re.compile(r'^jobs_[\w\-]+\.csv$')


def get_csv_files() -> list:
    """Get list of available CSV files with metadata."""
    reports_dir = current_app.config['REPORTS_DIR']
    try:
        csv_files = sorted(
            reports_dir.glob("jobs_*.csv"), 
            key=lambda x: x.stat().st_mtime, 
            reverse=True
        )
        result = []
        for f in csv_files:
            mtime = datetime.fromtimestamp(f.stat().st_mtime)
            result.append({
                "name": f.name,
                "display": f"{f.name} ({mtime.strftime('%Y-%m-%d %H:%M')})"
            })
        return result
    except PermissionError:
        return []
    except OSError:
        return []


@main_bp.route("/")
def index():
    """Render main page with tabs."""
    csv_files = get_csv_files()
    return render_template("index.html", csv_files=csv_files)
