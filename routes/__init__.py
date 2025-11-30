"""
Routes package for JobSpy web application.
"""

from .main import main_bp
from .cover_letter import cover_letter_bp, load_prompt_config
from .job_search import job_search_bp

__all__ = ['main_bp', 'cover_letter_bp', 'job_search_bp', 'load_prompt_config']
