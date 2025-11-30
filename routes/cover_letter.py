"""
Cover Letter routes blueprint.
"""

import base64
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
from flask import Blueprint, request, jsonify, current_app
from openai import OpenAI, OpenAIError

import latex_compiler

logger = logging.getLogger(__name__)

cover_letter_bp = Blueprint('cover_letter', __name__)

# Content limits
MAX_DESCRIPTION_LENGTH = 5000
MAX_COMPANY_NAME_LENGTH = 30
MAX_TITLE_LENGTH = 45

# Filename pattern for allowed CSV files
ALLOWED_CSV_PATTERN = re.compile(r'^jobs_[\w\-]+\.csv$')


def load_prompt_config(app) -> None:
    """Load prompt configuration into app config."""
    prompt_file = app.config['PERSONAL_DIR'] / "prompt.json"
    try:
        with open(prompt_file, "r", encoding="utf-8") as f:
            app.config['PROMPT_CONFIG'] = json.load(f)
            logger.info("Loaded prompt configuration from %s", prompt_file)
    except FileNotFoundError:
        logger.warning("Prompt config file not found: %s", prompt_file)
        app.config['PROMPT_CONFIG'] = {}
    except json.JSONDecodeError as e:
        logger.error("Invalid JSON in prompt config: %s", e)
        app.config['PROMPT_CONFIG'] = {}
    except PermissionError:
        logger.error("Permission denied reading prompt config: %s", prompt_file)
        app.config['PROMPT_CONFIG'] = {}


def sanitize_filename(filename: str) -> Optional[str]:
    """
    Sanitize filename to prevent directory traversal attacks.
    Returns None if the filename is invalid.
    """
    if not filename:
        return None
    
    # Remove any path components
    filename = Path(filename).name
    
    # Check against allowed pattern
    if not ALLOWED_CSV_PATTERN.match(filename):
        logger.warning("Invalid filename pattern rejected: %s", filename)
        return None
    
    return filename


def sanitize_for_filename(text: str, max_length: int) -> str:
    """Sanitize text for use in a filename."""
    # Remove or replace unsafe characters
    safe_text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', text)
    safe_text = safe_text.replace(' ', '_').replace('/', '-')
    return safe_text[:max_length]


def build_system_prompt(language: str, prompt_config: dict) -> str:
    """Build system prompt from configuration."""
    guidelines = prompt_config.get("coverLetterGuidelines", {})
    
    # Get language-specific settings
    lang_key = "german" if language == 'de' else "english"
    lang_adaptation = guidelines.get('languageAdaptation', {}).get(lang_key, {})
    
    # Core directive
    primary_directive = guidelines.get('primaryDirective', 
        'Write a cover letter using ONLY facts from the CV. Never invent or embellish.')
    
    # Language-specific details
    formality = lang_adaptation.get('formality', '')
    salutation = lang_adaptation.get('salutation', 'Dear Hiring Team,')
    closing = lang_adaptation.get('closing', 'Best regards,')
    conventions = lang_adaptation.get('conventions', [])
    
    # Writing principles
    principles = guidelines.get('writingPrinciples', [])
    
    # Structure
    structure = guidelines.get('structure', {})
    opening = structure.get('opening', '')
    body = structure.get('body', '')
    closing_structure = structure.get('closing', '')
    
    # Constraints
    constraints = guidelines.get('constraints', {})
    length = constraints.get('length', '280–350 words')
    output_format = constraints.get('format', 'Plain text only.')
    
    lang_name = "German" if language == 'de' else "English"
    
    return f"""You are an expert cover letter writer. Write in {lang_name}.

ABSOLUTE RULE: {primary_directive}

LANGUAGE & TONE ({lang_name.upper()}):
{formality}
{chr(10).join('• ' + c for c in conventions)}

WRITING PRINCIPLES:
{chr(10).join('• ' + p for p in principles)}

STRUCTURE:
• Opening: {opening}
• Body: {body}
• Closing: {closing_structure}

FORMAT:
• Salutation: {salutation}
• Sign-off: {closing}
• Length: {length}
• {output_format}
"""


@cover_letter_bp.route("/jobs")
def api_jobs():
    """Get jobs from a CSV file."""
    filename = request.args.get("file")
    
    # Sanitize filename to prevent directory traversal
    safe_filename = sanitize_filename(filename)
    if not safe_filename:
        logger.warning("Rejected invalid filename: %s", filename)
        return jsonify({"error": "Invalid filename"}), 400
    
    filepath = current_app.config['REPORTS_DIR'] / safe_filename
    if not filepath.exists():
        logger.warning("File not found: %s", filepath)
        return jsonify({"error": "File not found"}), 404
    
    try:
        df = pd.read_csv(filepath)
        current_app.config['JOBS_CACHE'][safe_filename] = df
        
        jobs = []
        for idx, row in df.iterrows():
            # Safely get numeric travel time values
            drive_min = row.get("drive_minutes")
            transit_min = row.get("transit_minutes")
            
            # Convert to int if valid, otherwise None
            try:
                drive_min = int(drive_min) if pd.notna(drive_min) else None
            except (ValueError, TypeError):
                drive_min = None
            try:
                transit_min = int(transit_min) if pd.notna(transit_min) else None
            except (ValueError, TypeError):
                transit_min = None
            
            jobs.append({
                "originalIdx": idx,
                "title": str(row.get("title", "")),
                "company": str(row.get("company", "")),
                "location": str(row.get("location", "")),
                "site": str(row.get("site", "")),
                "date_posted": str(row.get("date_posted", "")),
                "job_url": str(row.get("job_url", "")),
                "description": str(row.get("description", ""))[:MAX_DESCRIPTION_LENGTH],
                "drive_minutes": drive_min,
                "transit_minutes": transit_min,
            })
        
        logger.info("Loaded %d jobs from %s", len(jobs), safe_filename)
        return jsonify({"jobs": jobs})
        
    except pd.errors.EmptyDataError:
        logger.error("Empty CSV file: %s", filepath)
        return jsonify({"error": "The CSV file is empty"}), 400
    except pd.errors.ParserError as e:
        logger.error("CSV parsing error in %s: %s", filepath, e)
        return jsonify({"error": "Failed to parse CSV file"}), 400
    except PermissionError:
        logger.error("Permission denied reading: %s", filepath)
        return jsonify({"error": "Permission denied"}), 403
    except OSError as e:
        logger.error("OS error reading %s: %s", filepath, e)
        return jsonify({"error": "Failed to read file"}), 500


@cover_letter_bp.route("/generate", methods=["POST"])
def api_generate():
    """Generate cover letter."""
    data = request.json
    if not data:
        return jsonify({"error": "No JSON data provided"}), 400
    
    filename = data.get("file")
    job_idx = data.get("job_idx")
    language = data.get("language", "en")
    
    # Validate filename
    safe_filename = sanitize_filename(filename)
    if not safe_filename:
        return jsonify({"error": "Invalid filename"}), 400
    
    if safe_filename not in current_app.config['JOBS_CACHE']:
        logger.warning("Jobs not cached for file: %s", safe_filename)
        return jsonify({"error": "Please reload the jobs first"}), 400
    
    df = current_app.config['JOBS_CACHE'][safe_filename]
    
    # Validate job index
    if not isinstance(job_idx, int):
        return jsonify({"error": "Invalid job index type"}), 400
    if job_idx < 0 or job_idx >= len(df):
        return jsonify({"error": "Invalid job index"}), 400
    
    # Validate language
    if language not in ('en', 'de'):
        language = 'en'
    
    job = df.iloc[job_idx]
    
    # Select CV based on language
    personal_dir = current_app.config['PERSONAL_DIR']
    cv_path = personal_dir / ("CV_de.pdf" if language == 'de' else "CV_en.pdf")
    
    # Check CV file exists
    if not cv_path.exists():
        lang_name = "German" if language == 'de' else "English"
        logger.error("CV file not found: %s", cv_path)
        return jsonify({
            "error": f"{lang_name} CV not found. Please add {cv_path.name} to the personal folder."
        }), 404
    
    try:
        # Read CV as base64
        with open(cv_path, "rb") as f:
            cv_base64 = base64.standard_b64encode(f.read()).decode("utf-8")
        
        # Build job description
        job_description = f"""
JOB DETAILS:
- Title: {job.get('title', 'N/A')}
- Company: {job.get('company', 'N/A')}
- Location: {job.get('location', 'N/A')}
- Remote: {job.get('is_remote', 'N/A')}

JOB DESCRIPTION:
{job.get('description', 'No description available')}
"""
        
        system_prompt = build_system_prompt(language, current_app.config['PROMPT_CONFIG'])
        
        client = OpenAI()
        result = client.responses.create(
            model="gpt-5.1",
            input=[
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_file",
                            "filename": cv_path.name,
                            "file_data": f"data:application/pdf;base64,{cv_base64}"
                        },
                        {
                            "type": "input_text",
                            "text": f"Please write a cover letter for the following job based on my CV:\n\n{job_description} \n\n Remember that graduation is already in the past."
                        }
                    ]
                }
            ],
            reasoning={"effort": "high"},
            text={"verbosity": "low"},
        )
        
        # Build conversation history for potential edits
        conversation = [
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_file",
                        "filename": cv_path.name,
                        "file_data": f"data:application/pdf;base64,{cv_base64}"
                    },
                    {
                        "type": "input_text",
                        "text": f"Please write a cover letter for the following job based on my CV:\n\n{job_description} \n\n Remember that graduation is already in the past."
                    }
                ]
            },
            {
                "role": "assistant",
                "content": result.output_text
            }
        ]
        
        logger.info("Generated cover letter for job %d in %s", job_idx, safe_filename)
        return jsonify({
            "cover_letter": result.output_text,
            "conversation": conversation
        })
        
    except FileNotFoundError as e:
        logger.error("File not found during generation: %s", e)
        return jsonify({"error": "Required file not found"}), 404
    except PermissionError:
        logger.error("Permission denied reading CV: %s", cv_path)
        return jsonify({"error": "Permission denied reading CV file"}), 403
    except OpenAIError as e:
        logger.error("OpenAI API error: %s", e)
        return jsonify({"error": f"OpenAI API error: {str(e)}"}), 502
    except Exception as e:
        logger.exception("Unexpected error during cover letter generation")
        return jsonify({"error": "An unexpected error occurred"}), 500


@cover_letter_bp.route("/save", methods=["POST"])
def api_save():
    """Save cover letter to file."""
    data = request.json
    if not data:
        return jsonify({"error": "No JSON data provided"}), 400
    
    cover_letter = data.get("cover_letter")
    company = data.get("company", "unknown")
    title = data.get("title", "unknown")
    job_url = data.get("job_url", "")
    
    if not cover_letter:
        return jsonify({"error": "No cover letter provided"}), 400
    
    if not isinstance(cover_letter, str):
        return jsonify({"error": "Cover letter must be a string"}), 400
    
    # Sanitize filename components
    safe_company = sanitize_for_filename(company, MAX_COMPANY_NAME_LENGTH)
    safe_title = sanitize_for_filename(title, MAX_TITLE_LENGTH)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    filename = f"{safe_company}_{safe_title}_{timestamp}.txt"
    
    cover_letters_dir = current_app.config['COVER_LETTERS_DIR']
    
    try:
        # Ensure directory exists
        cover_letters_dir.mkdir(parents=True, exist_ok=True)
        
        filepath = cover_letters_dir / filename
        
        # Build file content with job URL header if available
        file_content = ""
        if job_url:
            file_content += f"Job URL: {job_url}\n"
            file_content += "-" * 50 + "\n\n"
        file_content += cover_letter
        
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(file_content)
        
        logger.info("Saved cover letter to: %s", filepath)
        return jsonify({"filepath": str(filepath)})
        
    except PermissionError:
        logger.error("Permission denied writing to: %s", cover_letters_dir)
        return jsonify({"error": "Permission denied writing cover letter"}), 403
    except OSError as e:
        logger.error("OS error saving cover letter: %s", e)
        return jsonify({"error": "Failed to save cover letter"}), 500


@cover_letter_bp.route("/edit", methods=["POST"])
def api_edit():
    """Edit cover letter based on user instructions while maintaining context."""
    data = request.json
    if not data:
        return jsonify({"error": "No JSON data provided"}), 400
    
    conversation = data.get("conversation")
    instruction = data.get("instruction")
    
    if not conversation:
        return jsonify({"error": "No conversation context provided"}), 400
    
    if not instruction:
        return jsonify({"error": "No edit instruction provided"}), 400
    
    if not isinstance(instruction, str):
        return jsonify({"error": "Edit instruction must be a string"}), 400
    
    if not isinstance(conversation, list):
        return jsonify({"error": "Conversation must be a list"}), 400
    
    # Add the edit instruction to the conversation
    conversation.append({
        "role": "user",
        "content": f"Please revise the cover letter based on the following instructions:\n\n{instruction}"
    })
    
    try:
        client = OpenAI()
        result = client.responses.create(
            model="gpt-5.1",
            input=conversation,
            reasoning={"effort": "medium"},
            text={"verbosity": "low"},
        )
        
        updated_letter = result.output_text
        
        # Add the assistant's response to the conversation
        conversation.append({
            "role": "assistant",
            "content": updated_letter
        })
        
        logger.info("Edited cover letter based on instruction: %s", instruction[:50])
        return jsonify({
            "cover_letter": updated_letter,
            "conversation": conversation
        })
        
    except OpenAIError as e:
        logger.error("OpenAI API error during edit: %s", e)
        return jsonify({"error": f"OpenAI API error: {str(e)}"}), 502
    except Exception as e:
        logger.exception("Unexpected error during cover letter edit")
        return jsonify({"error": "An unexpected error occurred"}), 500


@cover_letter_bp.route("/compile-pdf", methods=["POST"])
def api_compile_pdf():
    """Compile cover letter to PDF using LaTeX."""
    try:
        data = request.json
    except Exception as e:
        logger.error("Failed to parse JSON request: %s", e)
        return jsonify({"error": f"Invalid JSON: {str(e)}"}), 400
    
    if not data:
        return jsonify({"error": "No JSON data provided"}), 400
    
    cover_letter = data.get("cover_letter")
    title = data.get("title", "Position")
    language = data.get("language", "de")
    company = data.get("company", "unknown")
    
    if not cover_letter:
        return jsonify({"error": "No cover letter provided"}), 400
    
    if not isinstance(cover_letter, str):
        return jsonify({"error": "Cover letter must be a string"}), 400
    
    # Log the cover letter content for debugging
    logger.debug("Compiling PDF for company=%s, title=%s, language=%s", company, title, language)
    logger.debug("Cover letter length: %d characters", len(cover_letter))
    
    # Validate language
    if language not in ('en', 'de'):
        language = 'de'
    
    try:
        # Compile PDF using latex_compiler module
        pdf_bytes, error = latex_compiler.compile_to_pdf(cover_letter, title, language)
    except Exception as e:
        logger.exception("Exception during PDF compilation")
        return jsonify({"error": f"Compilation exception: {str(e)}"}), 500
    
    if error:
        logger.error("PDF compilation failed: %s", error)
        return jsonify({"error": error}), 500
    
    # Save PDF to cover_letters directory
    safe_company = sanitize_for_filename(company, MAX_COMPANY_NAME_LENGTH)
    safe_title = sanitize_for_filename(title, MAX_TITLE_LENGTH)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    filename = f"{safe_company}_{safe_title}_{timestamp}.pdf"
    
    cover_letters_dir = current_app.config['COVER_LETTERS_DIR']
    
    try:
        cover_letters_dir.mkdir(parents=True, exist_ok=True)
        filepath = cover_letters_dir / filename
        
        with open(filepath, 'wb') as f:
            f.write(pdf_bytes)
        
        logger.info("Saved PDF cover letter to: %s", filepath)
        
        # Return PDF as base64 for download
        pdf_base64 = base64.b64encode(pdf_bytes).decode('utf-8')
        
        return jsonify({
            "filepath": str(filepath),
            "filename": filename,
            "pdf_base64": pdf_base64
        })
        
    except PermissionError:
        logger.error("Permission denied writing PDF to: %s", cover_letters_dir)
        return jsonify({"error": "Permission denied writing PDF"}), 403
    except OSError as e:
        logger.error("OS error saving PDF: %s", e)
        return jsonify({"error": "Failed to save PDF"}), 500


@cover_letter_bp.route("/check-latex")
def api_check_latex():
    """Check if LaTeX is available on the system."""
    return jsonify(latex_compiler.check_latex_available())


@cover_letter_bp.route("/generate-from-saved", methods=["POST"])
def api_generate_from_saved():
    """Generate cover letter from a saved job (not from CSV)."""
    data = request.json
    if not data:
        return jsonify({"error": "No JSON data provided"}), 400
    
    job = data.get("job")
    language = data.get("language", "en")
    
    if not job:
        return jsonify({"error": "No job data provided"}), 400
    
    # Validate language
    if language not in ('en', 'de'):
        language = 'en'
    
    # Select CV based on language
    personal_dir = current_app.config['PERSONAL_DIR']
    cv_path = personal_dir / ("CV_de.pdf" if language == 'de' else "CV_en.pdf")
    
    # Check CV file exists
    if not cv_path.exists():
        lang_name = "German" if language == 'de' else "English"
        logger.error("CV file not found: %s", cv_path)
        return jsonify({
            "error": f"{lang_name} CV not found. Please add {cv_path.name} to the personal folder."
        }), 404
    
    try:
        # Read CV as base64
        with open(cv_path, "rb") as f:
            cv_base64 = base64.standard_b64encode(f.read()).decode("utf-8")
        
        # Build job description
        job_description = f"""
JOB DETAILS:
- Title: {job.get('title', 'N/A')}
- Company: {job.get('company', 'N/A')}
- Location: {job.get('location', 'N/A')}

JOB DESCRIPTION:
{job.get('description', 'No description available')}
"""
        
        system_prompt = build_system_prompt(language, current_app.config['PROMPT_CONFIG'])
        
        client = OpenAI()
        result = client.responses.create(
            model="gpt-5.1",
            input=[
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_file",
                            "filename": cv_path.name,
                            "file_data": f"data:application/pdf;base64,{cv_base64}"
                        },
                        {
                            "type": "input_text",
                            "text": f"Please write a cover letter for the following job based on my CV:\n\n{job_description} \n\n Remember that graduation is already in the past."
                        }
                    ]
                }
            ],
            reasoning={"effort": "high"},
            text={"verbosity": "low"},
        )
        
        # Build conversation history for potential edits
        conversation = [
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_file",
                        "filename": cv_path.name,
                        "file_data": f"data:application/pdf;base64,{cv_base64}"
                    },
                    {
                        "type": "input_text",
                        "text": f"Please write a cover letter for the following job based on my CV:\n\n{job_description} \n\n Remember that graduation is already in the past."
                    }
                ]
            },
            {
                "role": "assistant",
                "content": result.output_text
            }
        ]
        
        logger.info("Generated cover letter for saved job: %s at %s", 
                   job.get('title', 'unknown'), job.get('company', 'unknown'))
        return jsonify({
            "cover_letter": result.output_text,
            "conversation": conversation
        })
        
    except FileNotFoundError as e:
        logger.error("File not found during generation: %s", e)
        return jsonify({"error": "Required file not found"}), 404
    except PermissionError:
        logger.error("Permission denied reading CV: %s", cv_path)
        return jsonify({"error": "Permission denied reading CV file"}), 403
    except OpenAIError as e:
        logger.error("OpenAI API error: %s", e)
        return jsonify({"error": f"OpenAI API error: {str(e)}"}), 502
    except Exception as e:
        logger.exception("Unexpected error during cover letter generation")
        return jsonify({"error": "An unexpected error occurred"}), 500
