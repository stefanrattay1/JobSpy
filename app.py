#!/usr/bin/env python3
"""
JobSpy Web Application

A unified web interface for:
1. Job Search - Configure and run job searches with real-time progress
2. Cover Letter Generator - Generate cover letters for found jobs

This is the main entry point for the Flask application.
"""

import logging
import os
import signal
import subprocess
from flask import Flask

from config import (
    CACHE_DIR,
    COVER_LETTERS_DIR,
    DEBUG_MODE,
    LOG_DATE_FORMAT,
    LOG_FORMAT,
    PERSONAL_DIR,
    REPORTS_DIR,
    SCRIPT_DIR,
    SERVER_HOST,
    SERVER_PORT,
    ensure_directories,
)

# =============================================================================
# Logging Configuration
# =============================================================================

logging.basicConfig(
    level=logging.DEBUG if DEBUG_MODE else logging.INFO,
    format=LOG_FORMAT,
    datefmt=LOG_DATE_FORMAT,
)
logger = logging.getLogger(__name__)


# =============================================================================
# Application Factory
# =============================================================================

def create_app() -> Flask:
    """Create and configure the Flask application."""
    ensure_directories()
    app = Flask(__name__, template_folder='templates')
    
    # Store application configuration
    app.config['SCRIPT_DIR'] = SCRIPT_DIR
    app.config['PERSONAL_DIR'] = PERSONAL_DIR
    app.config['REPORTS_DIR'] = REPORTS_DIR
    app.config['COVER_LETTERS_DIR'] = COVER_LETTERS_DIR
    app.config['CACHE_DIR'] = CACHE_DIR
    
    # Application state
    app.config['JOBS_CACHE'] = {}
    app.config['PROMPT_CONFIG'] = {}
    app.config['SEARCH_PROGRESS'] = {}  # Track job search progress
    
    # Register blueprints
    from routes.cover_letter import cover_letter_bp, load_prompt_config
    from routes.job_search import job_search_bp
    from routes.main import main_bp
    from routes.saved_jobs import saved_jobs_bp
    
    app.register_blueprint(main_bp)
    app.register_blueprint(cover_letter_bp, url_prefix='/api/v1')
    app.register_blueprint(job_search_bp, url_prefix='/api/v1/search')
    app.register_blueprint(saved_jobs_bp, url_prefix='/api/v1')
    
    # Load prompt configuration
    load_prompt_config(app)
    
    return app


# =============================================================================
# Startup Checks
# =============================================================================

def kill_process_on_port(port: int) -> None:
    """Kill any process running on the specified port."""
    try:
        # Try to find process using the port
        result = subprocess.run(
            ['lsof', '-ti', f':{port}'],
            capture_output=True,
            text=True,
            timeout=5
        )
        
        if result.returncode == 0 and result.stdout.strip():
            pids = result.stdout.strip().split('\n')
            for pid in pids:
                if pid:
                    try:
                        logger.info(f"Killing process {pid} on port {port}")
                        os.kill(int(pid), signal.SIGTERM)
                        print(f"✓ Cleared port {port} (killed PID {pid})")
                    except ProcessLookupError:
                        pass
                    except Exception as e:
                        logger.warning(f"Could not kill process {pid}: {e}")
    except FileNotFoundError:
        # lsof not available, try alternative method
        try:
            result = subprocess.run(
                ['fuser', '-k', f'{port}/tcp'],
                capture_output=True,
                timeout=5
            )
            if result.returncode == 0:
                print(f"✓ Cleared port {port}")
        except Exception:
            logger.debug(f"Could not check/clear port {port}")
    except Exception as e:
        logger.debug(f"Could not check port {port}: {e}")


def check_required_files() -> list:
    """Check for required files and return list of missing ones."""
    missing = []
    
    prompt_file = PERSONAL_DIR / "prompt.json"
    cv_en_file = PERSONAL_DIR / "CV_en.pdf"
    cv_de_file = PERSONAL_DIR / "CV_de.pdf"
    
    if not prompt_file.exists():
        missing.append(f"Prompt config: {prompt_file}")
    if not cv_en_file.exists():
        missing.append(f"English CV: {cv_en_file}")
    if not cv_de_file.exists():
        missing.append(f"German CV: {cv_de_file}")
    
    return missing


def check_api_key() -> bool:
    """Check if OpenAI API key is configured."""
    return bool(os.getenv("OPENAI_API_KEY"))


# =============================================================================
# Main Entry Point
# =============================================================================

def main():
    """Main entry point."""
    # Kill any process already using the port
    kill_process_on_port(SERVER_PORT)
    
    # Check required files (warnings only, not blocking)
    missing = check_required_files()
    if missing:
        logger.warning("Some optional files are missing:")
        for m in missing:
            logger.warning("  - %s", m)
        print("\n⚠️  Some optional files are missing (cover letter generation may not work):")
        for m in missing:
            print(f"   - {m}")
    
    # Check API key
    if not check_api_key():
        logger.warning("OPENAI_API_KEY environment variable not set")
        print("\n⚠️  Warning: OPENAI_API_KEY not set!")
        print("   Set it with: export OPENAI_API_KEY='your-key'")
    
    # Create and run app
    app = create_app()
    
    print("\n" + "=" * 50)
    print("🔍 JobSpy Web Application")
    print("=" * 50)
    print(f"\n🌐 Open your browser at: http://{SERVER_HOST}:{SERVER_PORT}")
    print("\n   Features:")
    print("   • Job Search - Find and filter jobs with real-time progress")
    print("   • Cover Letter Generator - Create personalized cover letters")
    print("\n   Press Ctrl+C to stop the server\n")
    
    logger.info("Starting server on %s:%d", SERVER_HOST, SERVER_PORT)
    app.run(host=SERVER_HOST, port=SERVER_PORT, debug=DEBUG_MODE, threaded=True)


if __name__ == "__main__":
    main()
