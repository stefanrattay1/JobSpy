#!/usr/bin/env python3
"""
Cover Letter Generator UI

This script provides a terminal-based UI to:
1. Select a job from available CSV reports
2. Detect job language (German/English)
3. Generate a cover letter using OpenAI API with the appropriate CV
4. Save the cover letter as a .txt file
"""

import os
import re
import json
import base64
from datetime import datetime
from pathlib import Path

import pandas as pd
from openai import OpenAI

try:
    import pyperclip
    CLIPBOARD_AVAILABLE = True
except ImportError:
    CLIPBOARD_AVAILABLE = False


# Paths
SCRIPT_DIR = Path(__file__).parent
PERSONAL_DIR = SCRIPT_DIR / "personal"
REPORTS_DIR = SCRIPT_DIR / "reports"
COVER_LETTERS_DIR = SCRIPT_DIR / "cover_letters"

PROMPT_FILE = PERSONAL_DIR / "prompt.json"
CV_EN_FILE = PERSONAL_DIR / "CV_en.pdf"
CV_DE_FILE = PERSONAL_DIR / "CV_de.pdf"


def load_prompt() -> dict:
    """Load the prompt configuration from JSON."""
    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def get_multiline_input(prompt: str) -> str:
    """Get multi-line input from user. Empty line to finish."""
    print(prompt)
    print("   (Enter an empty line to finish, or type on one line)")
    lines = []
    while True:
        line = input()
        if line == "":
            break
        lines.append(line)
        # If first line and no more input expected (single line), break
        if len(lines) == 1 and not line.endswith(","):
            # Give user a chance to continue or finish
            next_line = input()
            if next_line:
                lines.append(next_line)
            else:
                break
    return "\n".join(lines)


def sanitize_filename(text: str, max_length: int = 30) -> str:
    """Sanitize a string for use in a filename."""
    # Replace problematic characters
    sanitized = re.sub(r'[<>:"/\\|?*]', '-', str(text))
    # Replace spaces and multiple dashes
    sanitized = re.sub(r'\s+', '_', sanitized)
    sanitized = re.sub(r'-+', '-', sanitized)
    sanitized = re.sub(r'_+', '_', sanitized)
    # Remove leading/trailing special chars
    sanitized = sanitized.strip('-_')
    return sanitized[:max_length]


def get_csv_files() -> list[Path]:
    """Get all CSV files from the reports directory."""
    csv_files = list(REPORTS_DIR.glob("jobs_*.csv"))
    return sorted(csv_files, key=lambda x: x.stat().st_mtime, reverse=True)


def load_jobs_from_csv(csv_path: Path) -> pd.DataFrame:
    """Load jobs from a CSV file."""
    df = pd.read_csv(csv_path)
    return df


def detect_language(text: str) -> str:
    """
    Simple language detection based on common German words.
    Returns 'de' for German, 'en' for English.
    """
    german_indicators = [
        'und', 'die', 'der', 'das', 'ist', 'für', 'mit', 'auf', 'eine', 'einen',
        'wir', 'sie', 'sind', 'werden', 'haben', 'ihre', 'unser', 'unsere',
        'arbeit', 'stelle', 'aufgaben', 'anforderungen', 'kenntnisse',
        'erfahrung', 'bewerben', 'bewerbung', 'gmbh', 'unternehmen',
        'ingenieur', 'entwicklung', 'produktion', 'qualität', 'verantwortung'
    ]
    
    text_lower = text.lower()
    german_count = sum(1 for word in german_indicators if f" {word} " in f" {text_lower} ")
    
    # If more than 5 German indicators found, consider it German
    return 'de' if german_count > 5 else 'en'


def format_job_for_display(job: pd.Series, index: int) -> str:
    """Format a job entry for display in the selection menu."""
    title = job.get('title', 'N/A')
    company = job.get('company', 'N/A')
    location = job.get('location', 'N/A')
    date_posted = job.get('date_posted', 'N/A')
    
    # Truncate long titles
    if len(str(title)) > 50:
        title = str(title)[:47] + "..."
    if len(str(company)) > 30:
        company = str(company)[:27] + "..."
    
    return f"[{index:3d}] {title:<50} | {company:<30} | {location}"


def select_csv_file(csv_files: list[Path]) -> Path | None:
    """Let user select a CSV file."""
    print("\n" + "=" * 80)
    print("📁 Available Job Report Files")
    print("=" * 80)
    
    for i, csv_file in enumerate(csv_files, 1):
        # Get file stats
        mtime = datetime.fromtimestamp(csv_file.stat().st_mtime)
        size_kb = csv_file.stat().st_size / 1024
        print(f"  [{i}] {csv_file.name}")
        print(f"      Last modified: {mtime.strftime('%Y-%m-%d %H:%M')} | Size: {size_kb:.1f} KB")
    
    print("\n  [0] Exit")
    print("-" * 80)
    
    while True:
        try:
            choice = input("\n👉 Select a file (number): ").strip()
            if choice == '0':
                return None
            idx = int(choice) - 1
            if 0 <= idx < len(csv_files):
                return csv_files[idx]
            print("❌ Invalid selection. Please try again.")
        except ValueError:
            print("❌ Please enter a valid number.")


def select_job(jobs: pd.DataFrame) -> pd.Series | None:
    """Let user select a job from the dataframe."""
    print("\n" + "=" * 80)
    print(f"📋 Found {len(jobs)} jobs in the file")
    print("=" * 80)
    
    # Show jobs in pages of 20
    page_size = 20
    current_page = 0
    total_pages = (len(jobs) - 1) // page_size + 1
    
    while True:
        start_idx = current_page * page_size
        end_idx = min(start_idx + page_size, len(jobs))
        
        print(f"\n📄 Page {current_page + 1}/{total_pages} (showing jobs {start_idx + 1}-{end_idx})")
        print("-" * 80)
        
        for i in range(start_idx, end_idx):
            print(format_job_for_display(jobs.iloc[i], i + 1))
        
        print("-" * 80)
        print("Commands: [number] Select job | [n] Next page | [p] Previous page | [s] Search | [0] Back")
        
        choice = input("\n👉 Your choice: ").strip().lower()
        
        if choice == '0':
            return None
        elif choice == 'n' and current_page < total_pages - 1:
            current_page += 1
        elif choice == 'p' and current_page > 0:
            current_page -= 1
        elif choice == 's':
            search_term = input("🔍 Enter search term: ").strip().lower()
            if search_term:
                # Search in title and company
                mask = (
                    jobs['title'].astype(str).str.lower().str.contains(search_term, na=False) |
                    jobs['company'].astype(str).str.lower().str.contains(search_term, na=False)
                )
                matching_jobs = jobs[mask]
                if len(matching_jobs) > 0:
                    print(f"\n🔎 Found {len(matching_jobs)} matching jobs:")
                    for idx in matching_jobs.index[:20]:  # Show max 20 results
                        print(format_job_for_display(jobs.loc[idx], idx + 1))
                else:
                    print("❌ No jobs found matching your search.")
        else:
            try:
                idx = int(choice) - 1
                if 0 <= idx < len(jobs):
                    return jobs.iloc[idx]
                print("❌ Invalid job number.")
            except ValueError:
                print("❌ Invalid input. Please try again.")


def read_pdf_as_base64(pdf_path: Path) -> str:
    """Read a PDF file and return its base64-encoded content."""
    with open(pdf_path, "rb") as f:
        return base64.standard_b64encode(f.read()).decode("utf-8")


def build_system_prompt(prompt_config: dict, language: str) -> str:
    """Build the system prompt from the configuration."""
    guidelines = prompt_config.get("coverLetterGuidelines", {})
    
    lang_instruction = (
        "Write the cover letter in German." if language == 'de' 
        else "Write the cover letter in English."
    )
    
    system_prompt = f"""You are an expert cover letter writer. {lang_instruction}

Follow these guidelines:

VOICE:
- Perspective: {guidelines.get('voice', {}).get('perspective', 'First person')}
- Tone: {guidelines.get('voice', {}).get('tone', 'Friendly, professional and confident')}
- Style: {guidelines.get('voice', {}).get('style', 'Natural, human and conversational')}

CONTENT FOCUS:
{chr(10).join('- ' + item for item in guidelines.get('contentFocus', []))}

LENGTH: {guidelines.get('length', 'Approximately one page')}

STRUCTURE:
Opening: {', '.join(guidelines.get('structure', {}).get('opening', []))}
Body: {', '.join(guidelines.get('structure', {}).get('body', []))}
Fit Paragraph: {guidelines.get('structure', {}).get('fitParagraph', '')}
Closing: {guidelines.get('structure', {}).get('closing', '')}

OUTPUT: {guidelines.get('output', 'Provide only the cover letter text without explanations.')}
"""
    return system_prompt


def build_job_description(job: pd.Series) -> str:
    """Build the job description text from a job entry."""
    return f"""
JOB DETAILS:
- Title: {job.get('title', 'N/A')}
- Company: {job.get('company', 'N/A')}
- Location: {job.get('location', 'N/A')}
- Remote: {job.get('is_remote', 'N/A')}

JOB DESCRIPTION:
{job.get('description', 'No description available')}
"""


def generate_cover_letter(job: pd.Series, prompt_config: dict, language: str) -> tuple[str, list]:
    """Generate a cover letter using OpenAI API.
    
    Returns:
        tuple: (cover_letter_text, conversation_history)
    """
    client = OpenAI()
    
    # Select the appropriate CV
    cv_path = CV_DE_FILE if language == 'de' else CV_EN_FILE
    
    # Build the job description
    job_description = build_job_description(job)
    
    # Build the system prompt
    system_prompt = build_system_prompt(prompt_config, language)
    
    # Read CV as base64
    cv_base64 = read_pdf_as_base64(cv_path)
    
    print(f"\n🤖 Generating cover letter using GPT-5.1...")
    print(f"   Language: {'German' if language == 'de' else 'English'}")
    print(f"   CV used: {cv_path.name}")
    
    # Build the conversation history for potential follow-ups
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
                    "text": f"Please write a cover letter for the following job based on my CV:\n\n{job_description}"
                }
            ]
        }
    ]
    
    try:
        result = client.responses.create(
            model="gpt-5.1",
            input=conversation,
            reasoning={"effort": "medium"},
            text={"verbosity": "low"},
        )
        
        cover_letter = result.output_text
        
        # Remove all newlines to create continuous text (saves space in PDF)
        cover_letter = re.sub(r'\n+', ' ', cover_letter)
        # Clean up any multiple spaces
        cover_letter = re.sub(r' {2,}', ' ', cover_letter).strip()
        
        # Add the assistant's response to conversation history
        conversation.append({
            "role": "assistant",
            "content": cover_letter
        })
        
        return cover_letter, conversation
    except Exception as e:
        print(f"❌ Error generating cover letter: {e}")
        raise


def edit_cover_letter(conversation: list, edit_instruction: str) -> tuple[str, list]:
    """Edit the cover letter based on user instructions while keeping all context.
    
    Args:
        conversation: The existing conversation history with context
        edit_instruction: The user's editing instruction
        
    Returns:
        tuple: (updated_cover_letter, updated_conversation)
    """
    client = OpenAI()
    
    # Add the edit instruction to conversation
    conversation.append({
        "role": "user",
        "content": f"Please revise the cover letter based on the following instructions:\n\n{edit_instruction}"
    })
    
    print(f"\n🤖 Editing cover letter based on your instructions...")
    
    try:
        result = client.responses.create(
            model="gpt-5.1",
            input=conversation,
            reasoning={"effort": "medium"},
            text={"verbosity": "low"},
        )
        
        updated_letter = result.output_text
        
        # Remove all newlines to create continuous text (saves space in PDF)
        updated_letter = re.sub(r'\n+', ' ', updated_letter)
        # Clean up any multiple spaces
        updated_letter = re.sub(r' {2,}', ' ', updated_letter).strip()
        
        # Add the new response to conversation history
        conversation.append({
            "role": "assistant",
            "content": updated_letter
        })
        
        return updated_letter, conversation
    except Exception as e:
        print(f"❌ Error editing cover letter: {e}")
        raise


def save_cover_letter(cover_letter: str, job: pd.Series) -> Path:
    """Save the cover letter to a text file."""
    # Create cover letters directory if it doesn't exist
    COVER_LETTERS_DIR.mkdir(exist_ok=True)
    
    # Generate filename with sanitized components
    company = sanitize_filename(job.get('company', 'unknown'))
    title = sanitize_filename(job.get('title', 'unknown'))
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    filename = f"cover_letter_{company}_{title}_{timestamp}.txt"
    filepath = COVER_LETTERS_DIR / filename
    
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(cover_letter)
    
    return filepath


def copy_to_clipboard(text: str) -> bool:
    """Copy text to clipboard. Returns True if successful."""
    if not CLIPBOARD_AVAILABLE:
        return False
    try:
        pyperclip.copy(text)
        return True
    except Exception:
        return False


def main():
    """Main entry point for the cover letter generator."""
    print("\n" + "=" * 80)
    print("📝 COVER LETTER GENERATOR")
    print("=" * 80)
    
    # Check for required files
    if not PROMPT_FILE.exists():
        print(f"❌ Prompt file not found: {PROMPT_FILE}")
        return
    
    if not CV_EN_FILE.exists():
        print(f"❌ English CV not found: {CV_EN_FILE}")
        return
    
    if not CV_DE_FILE.exists():
        print(f"❌ German CV not found: {CV_DE_FILE}")
        return
    
    # Check for OpenAI API key
    if not os.getenv("OPENAI_API_KEY"):
        print("❌ OPENAI_API_KEY environment variable not set.")
        print("   Please set it: export OPENAI_API_KEY='your-api-key'")
        return
    
    # Load prompt configuration
    prompt_config = load_prompt()
    print("✅ Loaded prompt configuration")
    
    # Get available CSV files
    csv_files = get_csv_files()
    if not csv_files:
        print(f"❌ No job CSV files found in {REPORTS_DIR}")
        return
    
    print(f"✅ Found {len(csv_files)} job report files")
    
    while True:
        # Select CSV file
        selected_csv = select_csv_file(csv_files)
        if selected_csv is None:
            print("\n👋 Goodbye!")
            break
        
        print(f"\n📂 Loading jobs from: {selected_csv.name}")
        jobs = load_jobs_from_csv(selected_csv)
        print(f"   Loaded {len(jobs)} jobs")
        
        while True:
            # Select job
            selected_job = select_job(jobs)
            if selected_job is None:
                break  # Go back to file selection
            
            # Display selected job details
            print("\n" + "=" * 80)
            print("📌 SELECTED JOB")
            print("=" * 80)
            print(f"Title:    {selected_job.get('title', 'N/A')}")
            print(f"Company:  {selected_job.get('company', 'N/A')}")
            print(f"Location: {selected_job.get('location', 'N/A')}")
            print(f"Posted:   {selected_job.get('date_posted', 'N/A')}")
            print(f"URL:      {selected_job.get('job_url', 'N/A')}")
            
            # Get job description and detect language
            description = str(selected_job.get('description', ''))
            detected_lang = detect_language(description)
            
            print(f"\n🌐 Detected language: {'German' if detected_lang == 'de' else 'English'}")
            
            # Ask for confirmation
            print("\n" + "-" * 80)
            lang_choice = input(f"Use detected language ({detected_lang})? [y/n/e(nglish)/d(eutsch)]: ").strip().lower()
            
            if lang_choice == 'n':
                continue  # Go back to job selection
            elif lang_choice == 'e':
                detected_lang = 'en'
            elif lang_choice == 'd':
                detected_lang = 'de'
            
            # Generate cover letter
            try:
                cover_letter, conversation = generate_cover_letter(selected_job, prompt_config, detected_lang)
                
                # Track edit history for undo functionality
                edit_history = [cover_letter]
                edit_count = 0
                
                # Quick edit shortcuts
                quick_edits = {
                    '1': 'Make it shorter and more concise',
                    '2': 'Make it more enthusiastic and energetic',
                    '3': 'Make it more formal and professional',
                    '4': 'Emphasize technical skills more',
                    '5': 'Add a stronger opening hook',
                    '6': 'Strengthen the closing paragraph',
                }
                
                # Cover letter editing loop
                while True:
                    # Display preview with edit count
                    print("\n" + "=" * 80)
                    edit_indicator = f" (edited {edit_count}x)" if edit_count > 0 else ""
                    print(f"📄 COVER LETTER PREVIEW{edit_indicator}")
                    print("=" * 80)
                    print(cover_letter[:1000] + "..." if len(cover_letter) > 1000 else cover_letter)
                    print("=" * 80)
                    
                    # Ask what to do next
                    print("\nOptions:")
                    print("  [s] Save cover letter")
                    print("  [c] Copy to clipboard" + ("" if CLIPBOARD_AVAILABLE else " (unavailable)"))
                    print("  [e] Edit/refine with AI")
                    print("  [q] Quick edits (shortcuts)")
                    print("  [u] Undo last edit" + (f" ({len(edit_history)-1} available)" if len(edit_history) > 1 else " (none available)"))
                    print("  [f] Show full letter")
                    print("  [r] Regenerate from scratch")
                    print("  [n] Skip (don't save)")
                    
                    action = input("\n👉 Your choice: ").strip().lower()
                    
                    if action == 's':
                        filepath = save_cover_letter(cover_letter, selected_job)
                        print(f"\n✅ Cover letter saved to: {filepath}")
                        # Also offer to copy
                        if CLIPBOARD_AVAILABLE:
                            if input("📋 Also copy to clipboard? [y/n]: ").strip().lower() == 'y':
                                if copy_to_clipboard(cover_letter):
                                    print("✅ Copied to clipboard!")
                        break
                    
                    elif action == 'c':
                        if copy_to_clipboard(cover_letter):
                            print("\n✅ Copied to clipboard!")
                        else:
                            print("\n❌ Clipboard not available. Install pyperclip: pip install pyperclip")
                    
                    elif action == 'e':
                        print("\n" + "-" * 80)
                        print("✏️  Enter your editing instructions:")
                        print("   Examples: 'make it shorter', 'emphasize Python experience',")
                        print("   'add more enthusiasm', 'remove the second paragraph'")
                        print("-" * 80)
                        edit_instruction = input("\n📝 Instructions: ").strip()
                        
                        if edit_instruction:
                            try:
                                cover_letter, conversation = edit_cover_letter(conversation, edit_instruction)
                                edit_history.append(cover_letter)
                                edit_count += 1
                                print("\n✅ Cover letter updated!")
                            except Exception as e:
                                print(f"\n❌ Failed to edit: {e}")
                                if input("🔄 Retry? [y/n]: ").strip().lower() == 'y':
                                    try:
                                        cover_letter, conversation = edit_cover_letter(conversation, edit_instruction)
                                        edit_history.append(cover_letter)
                                        edit_count += 1
                                        print("\n✅ Cover letter updated!")
                                    except Exception as e2:
                                        print(f"\n❌ Retry failed: {e2}")
                        else:
                            print("❌ No instructions provided.")
                    
                    elif action == 'q':
                        print("\n" + "-" * 80)
                        print("⚡ QUICK EDIT SHORTCUTS")
                        print("-" * 80)
                        for key, desc in quick_edits.items():
                            print(f"  [{key}] {desc}")
                        print("  [0] Cancel")
                        print("-" * 80)
                        
                        quick_choice = input("\n👉 Select quick edit: ").strip()
                        if quick_choice in quick_edits:
                            try:
                                cover_letter, conversation = edit_cover_letter(conversation, quick_edits[quick_choice])
                                edit_history.append(cover_letter)
                                edit_count += 1
                                print(f"\n✅ Applied: {quick_edits[quick_choice]}")
                            except Exception as e:
                                print(f"\n❌ Failed to apply quick edit: {e}")
                        elif quick_choice != '0':
                            print("❌ Invalid selection.")
                    
                    elif action == 'u':
                        if len(edit_history) > 1:
                            edit_history.pop()  # Remove current
                            cover_letter = edit_history[-1]
                            edit_count = max(0, edit_count - 1)
                            # Also remove last exchange from conversation
                            if len(conversation) >= 2:
                                conversation.pop()  # Remove assistant response
                                conversation.pop()  # Remove user edit request
                            print("\n↩️  Reverted to previous version!")
                        else:
                            print("\n❌ No previous version to revert to.")
                    
                    elif action == 'f':
                        print("\n" + "=" * 80)
                        print("📄 FULL COVER LETTER")
                        print("=" * 80)
                        print(cover_letter)
                        print("=" * 80)
                        print(f"\n📊 Length: {len(cover_letter)} characters, ~{len(cover_letter.split())} words")
                        input("\nPress Enter to continue...")
                    
                    elif action == 'r':
                        if input("\n⚠️  This will discard all edits. Continue? [y/n]: ").strip().lower() == 'y':
                            print("\n🔄 Regenerating cover letter...")
                            cover_letter, conversation = generate_cover_letter(selected_job, prompt_config, detected_lang)
                            edit_history = [cover_letter]
                            edit_count = 0
                            print("✅ New cover letter generated!")
                    
                    elif action == 'n':
                        if edit_count > 0:
                            if input(f"\n⚠️  Discard {edit_count} edit(s)? [y/n]: ").strip().lower() != 'y':
                                continue
                        print("⏭️  Skipping save.")
                        break
                    
                    else:
                        print("❌ Invalid option. Please try again.")
                
                # Ask to continue
                continue_choice = input("\n🔄 Generate another cover letter? [y/n]: ").strip().lower()
                if continue_choice != 'y':
                    print("\n👋 Goodbye!")
                    return
                    
            except Exception as e:
                print(f"\n❌ Failed to generate cover letter: {e}")
                input("Press Enter to continue...")


if __name__ == "__main__":
    main()
