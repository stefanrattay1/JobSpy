#!/usr/bin/env python3
"""
LaTeX Compiler Module

Compiles cover letters to PDF using LaTeX templates.
"""

import logging
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# Default paths (can be overridden)
SCRIPT_DIR = Path(__file__).parent
TEMPLATES_DIR = SCRIPT_DIR / "templates"
PERSONAL_DIR = SCRIPT_DIR / "personal"

LATEX_TEMPLATE_FILE = TEMPLATES_DIR / "cover_letter_template.tex"
SIGNATURE_FILE = PERSONAL_DIR / "Unterschrift.pdf"


def escape_latex(text: str) -> str:
    """Escape special LaTeX characters in text."""
    # Order matters - escape backslash first
    replacements = [
        ('\\', r'\textbackslash{}'),
        ('&', r'\&'),
        ('%', r'\%'),
        ('$', r'\$'),
        ('#', r'\#'),
        ('_', r'\_'),
        ('{', r'\{'),
        ('}', r'\}'),
        ('~', r'\textasciitilde{}'),
        ('^', r'\textasciicircum{}'),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    
    # Handle Unicode subscript and superscript characters
    unicode_replacements = [
        # Subscript numbers
        ('₀', r'$_0$'),
        ('₁', r'$_1$'),
        ('₂', r'$_2$'),
        ('₃', r'$_3$'),
        ('₄', r'$_4$'),
        ('₅', r'$_5$'),
        ('₆', r'$_6$'),
        ('₇', r'$_7$'),
        ('₈', r'$_8$'),
        ('₉', r'$_9$'),
        # Superscript numbers
        ('⁰', r'$^0$'),
        ('¹', r'$^1$'),
        ('²', r'$^2$'),
        ('³', r'$^3$'),
        ('⁴', r'$^4$'),
        ('⁵', r'$^5$'),
        ('⁶', r'$^6$'),
        ('⁷', r'$^7$'),
        ('⁸', r'$^8$'),
        ('⁹', r'$^9$'),
        # Common chemical/math symbols
        ('→', r'$\rightarrow$'),
        ('←', r'$\leftarrow$'),
        ('↔', r'$\leftrightarrow$'),
        ('±', r'$\pm$'),
        ('×', r'$\times$'),
        ('÷', r'$\div$'),
        ('≤', r'$\leq$'),
        ('≥', r'$\geq$'),
        ('≠', r'$\neq$'),
        ('≈', r'$\approx$'),
        ('∞', r'$\infty$'),
        ('°', r'$^\circ$'),
        # Greek letters commonly used
        ('α', r'$\alpha$'),
        ('β', r'$\beta$'),
        ('γ', r'$\gamma$'),
        ('δ', r'$\delta$'),
        ('μ', r'$\mu$'),
        ('π', r'$\pi$'),
        ('σ', r'$\sigma$'),
        ('Ω', r'$\Omega$'),
        # Common symbols
        ('•', r'\textbullet{}'),
        ('–', r'--'),
        ('—', r'---'),
        (''', r"'"),
        (''', r"'"),
        ('"', r"``"),
        ('"', r"''"),
        ('…', r'\ldots{}'),
        ('€', r'\texteuro{}'),
        ('£', r'\textsterling{}'),
        ('©', r'\textcopyright{}'),
        ('®', r'\textregistered{}'),
        ('™', r'\texttrademark{}'),
    ]
    for old, new in unicode_replacements:
        text = text.replace(old, new)
    
    return text


def parse_cover_letter(cover_letter: str, language: str = 'de') -> Tuple[str, str]:
    """
    Parse cover letter to extract salutation and body.
    Returns (salutation, body) tuple.
    """
    lines = cover_letter.strip().split('\n')
    
    # Common salutation patterns
    salutation_patterns = [
        r'^Sehr geehrte[r]?\s+',
        r'^Liebe[r]?\s+',
        r'^Guten Tag',
        r'^Dear\s+',
        r'^Hello',
        r'^Hi\s+',
    ]
    
    salutation = ""
    body_start_idx = 0
    
    # Find salutation line
    for i, line in enumerate(lines):
        line_stripped = line.strip()
        if not line_stripped:
            continue
        
        for pattern in salutation_patterns:
            if re.match(pattern, line_stripped, re.IGNORECASE):
                # Remove trailing comma if present
                salutation = line_stripped.rstrip(',')
                body_start_idx = i + 1
                break
        
        if salutation:
            break
    
    # If no salutation found, use default
    if not salutation:
        salutation = "Sehr geehrte Damen und Herren" if language == 'de' else "Dear Hiring Team"
    
    # Extract body (skip empty lines after salutation)
    body_lines = []
    started = False
    for line in lines[body_start_idx:]:
        if not started and not line.strip():
            continue
        started = True
        body_lines.append(line)
    
    # Remove closing signature lines (Mit freundlichen Grüßen, Best regards, etc.)
    closing_patterns = [
        r'^Mit freundlichen Grüßen',
        r'^Freundliche Grüße',
        r'^Beste Grüße',
        r'^Best regards',
        r'^Kind regards',
        r'^Sincerely',
        r'^Yours',
    ]
    
    # Find where closing starts - search from end for closing phrase
    closing_idx = len(body_lines)
    for i in range(len(body_lines) - 1, -1, -1):
        line_stripped = body_lines[i].strip()
        if not line_stripped:
            continue
        
        for pattern in closing_patterns:
            if re.match(pattern, line_stripped, re.IGNORECASE):
                closing_idx = i
                break
        
        # If we found a closing, stop searching
        if closing_idx != len(body_lines):
            break
    
    body = '\n'.join(body_lines[:closing_idx]).strip()
    
    return salutation, body


def check_latex_available() -> dict:
    """
    Check if LaTeX compilation is available.
    
    Returns:
        Dictionary with availability status and details.
    """
    pdflatex_path = shutil.which('pdflatex')
    signature_exists = SIGNATURE_FILE.exists()
    template_exists = LATEX_TEMPLATE_FILE.exists()
    
    return {
        "available": bool(pdflatex_path) and signature_exists and template_exists,
        "pdflatex_installed": bool(pdflatex_path),
        "pdflatex_path": pdflatex_path,
        "signature_exists": signature_exists,
        "template_exists": template_exists,
        "signature_path": str(SIGNATURE_FILE),
        "template_path": str(LATEX_TEMPLATE_FILE)
    }


def compile_to_pdf(
    cover_letter: str,
    job_title: str,
    language: str = 'de',
    template_file: Optional[Path] = None,
    signature_file: Optional[Path] = None
) -> Tuple[Optional[bytes], Optional[str]]:
    """
    Compile cover letter to PDF using LaTeX.
    
    Args:
        cover_letter: The cover letter text content.
        job_title: The job title for the subject line.
        language: Language code ('de' or 'en').
        template_file: Optional custom template path.
        signature_file: Optional custom signature path.
    
    Returns:
        Tuple of (pdf_bytes, error_message). If successful, error_message is None.
    """
    template_path = template_file or LATEX_TEMPLATE_FILE
    signature_path = signature_file or SIGNATURE_FILE
    
    # Check if pdflatex is available
    pdflatex_path = shutil.which('pdflatex')
    if not pdflatex_path:
        return None, "pdflatex not found. Please install a LaTeX distribution (e.g., TeX Live or MiKTeX)."
    
    # Check if template exists
    if not template_path.exists():
        return None, f"LaTeX template not found: {template_path}"
    
    # Check if signature file exists
    if not signature_path.exists():
        return None, f"Signature file not found: {signature_path}. Please add Unterschrift.pdf to the personal folder."
    
    try:
        # Read template
        with open(template_path, 'r', encoding='utf-8') as f:
            template = f.read()
        
        # Parse cover letter
        salutation, body = parse_cover_letter(cover_letter, language)
        
        # Format date
        if language == 'de':
            # German date format: 28. November 2025
            months_de = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
                        'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember']
            now = datetime.now()
            date_str = f"{now.day}. {months_de[now.month - 1]} {now.year}"
        else:
            date_str = datetime.now().strftime("%B %d, %Y")
        
        # Create subject line
        subject = f"Bewerbung als {job_title}" if language == 'de' else f"Application for {job_title}"
        
        # Escape LaTeX special characters
        salutation_escaped = escape_latex(salutation)
        body_escaped = escape_latex(body)
        subject_escaped = escape_latex(subject)
        
        # Convert newlines to LaTeX paragraph breaks
        # First normalize multiple newlines to double newlines (paragraph breaks)
        import re as regex
        body_escaped = regex.sub(r'\n{2,}', '\n\n', body_escaped)
        # Replace single newlines with space (let LaTeX wrap text naturally)
        # but preserve double newlines as paragraph breaks
        body_escaped = regex.sub(r'(?<!\n)\n(?!\n)', ' ', body_escaped)
        
        # Replace placeholders
        latex_content = template.replace('<<SUBJECT>>', subject_escaped)
        latex_content = latex_content.replace('<<DATE>>', date_str)
        latex_content = latex_content.replace('<<SALUTATION>>', salutation_escaped + ',\\\\')
        latex_content = latex_content.replace('<<BODY>>', body_escaped)
        
        # Create temporary directory for compilation
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)
            
            # Copy signature file to temp directory
            shutil.copy(signature_path, tmpdir_path / "Unterschrift.pdf")
            
            # Write LaTeX file
            tex_file = tmpdir_path / "cover_letter.tex"
            with open(tex_file, 'w', encoding='utf-8') as f:
                f.write(latex_content)
            
            # Run pdflatex twice (for references)
            for _ in range(2):
                result = subprocess.run(
                    [pdflatex_path, '-interaction=nonstopmode', '-halt-on-error', 'cover_letter.tex'],
                    cwd=tmpdir_path,
                    capture_output=True,
                    text=True,
                    timeout=60
                )
                
                if result.returncode != 0:
                    # Extract relevant error message from log
                    log_file = tmpdir_path / "cover_letter.log"
                    error_msg = "LaTeX compilation failed."
                    if log_file.exists():
                        with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
                            log_content = f.read()
                            # Find error lines
                            error_lines = []
                            for line in log_content.split('\n'):
                                if line.startswith('!') or 'Error' in line:
                                    error_lines.append(line)
                            if error_lines:
                                error_msg = "LaTeX error: " + '; '.join(error_lines[:3])
                    
                    logger.error("pdflatex failed: %s", result.stderr or error_msg)
                    return None, error_msg
            
            # Read generated PDF
            pdf_file = tmpdir_path / "cover_letter.pdf"
            if not pdf_file.exists():
                return None, "PDF file was not generated."
            
            with open(pdf_file, 'rb') as f:
                pdf_bytes = f.read()
            
            return pdf_bytes, None
            
    except subprocess.TimeoutExpired:
        return None, "LaTeX compilation timed out."
    except Exception as e:
        logger.exception("Error compiling LaTeX to PDF")
        return None, f"Compilation error: {str(e)}"


def set_paths(
    template_file: Optional[Path] = None,
    signature_file: Optional[Path] = None,
    personal_dir: Optional[Path] = None,
    templates_dir: Optional[Path] = None
) -> None:
    """
    Update the default paths used by the module.
    
    Args:
        template_file: Path to the LaTeX template file.
        signature_file: Path to the signature PDF file.
        personal_dir: Path to the personal directory.
        templates_dir: Path to the templates directory.
    """
    global LATEX_TEMPLATE_FILE, SIGNATURE_FILE, PERSONAL_DIR, TEMPLATES_DIR
    
    if templates_dir:
        TEMPLATES_DIR = Path(templates_dir)
    if personal_dir:
        PERSONAL_DIR = Path(personal_dir)
    if template_file:
        LATEX_TEMPLATE_FILE = Path(template_file)
    if signature_file:
        SIGNATURE_FILE = Path(signature_file)
