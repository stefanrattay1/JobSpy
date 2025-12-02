"""Utilities for building consistent cover-letter prompts."""

from __future__ import annotations

from typing import Any, Iterable, List


def _listify(value: Any) -> List[str]:
    """Normalize configuration values into a list of non-empty strings."""
    if isinstance(value, str):
        candidate = [value]
    elif isinstance(value, Iterable):
        candidate = list(value)
    else:
        return []

    normalized: List[str] = []
    for item in candidate:
        text = str(item).strip()
        if text:
            normalized.append(text)
    return normalized


def _section_bullets(items: List[str], indent: str = "- ") -> List[str]:
    """Return bullet-formatted lines for the given items."""
    return [f"{indent}{item}" for item in items]


def _structure_lines(opening: List[str], body: List[str], closing: List[str]) -> List[str]:
    """Create structured paragraph instructions."""
    lines: List[str] = []
    if opening:
        lines.append("- Opening:")
        lines.extend(f"  - {step}" for step in opening)
    if body:
        lines.append("- Body:")
        lines.extend(f"  - {step}" for step in body)
    if closing:
        lines.append("- Closing:")
        lines.extend(f"  - {step}" for step in closing)
    return lines


def build_cover_letter_system_prompt(prompt_config: dict, language: str) -> str:
    """Build a system prompt using shared guidelines for consistent output."""
    guidelines = prompt_config.get("coverLetterGuidelines", {})
    voice = guidelines.get("voice", {})
    content_focus = _listify(guidelines.get("contentFocus", []))
    writing_principles = _listify(guidelines.get("writingPrinciples", []))

    structure_cfg = guidelines.get("structure", {})
    opening_steps = _listify(structure_cfg.get("opening", []))
    body_steps = _listify(structure_cfg.get("body", []))
    closing_steps = _listify(structure_cfg.get("closing", []))

    constraints = guidelines.get("constraints", {})
    length_constraint = constraints.get("length", "Approximately one page.")
    format_constraint = constraints.get("format", "Plain text only.")
    signature_rule = constraints.get("signature", "")

    lang_key = "german" if language == "de" else "english"
    lang_name = "German" if language == "de" else "English"
    lang_adaptation = guidelines.get("languageAdaptation", {}).get(lang_key, {})

    salutation = lang_adaptation.get("salutation", "Dear Hiring Team,")
    closing_phrase = lang_adaptation.get("closing", "Best regards,")
    formality = lang_adaptation.get("formality", "Professional and cordial.")
    conventions = _listify(lang_adaptation.get("conventions", []))

    primary_directive = guidelines.get(
        "primaryDirective",
        "Write a tailored cover letter using only verifiable facts from the CV.",
    )

    lines: List[str] = [
        f"You are an expert cover letter writer. Write in {lang_name}.",
        "",
        f"ABSOLUTE RULE: {primary_directive}",
        "",
    ]

    voice_lines = [
        f"- Perspective: {voice.get('perspective', 'First-person singular')}",
        f"- Tone: {voice.get('tone', 'Confident, professional, and warm')}",
        f"- Style: {voice.get('style', 'Natural, human, and concise')}",
    ]
    lines.append("VOICE:")
    lines.extend(voice_lines)
    lines.append("")

    if content_focus:
        lines.append("CONTENT FOCUS:")
        lines.extend(_section_bullets(content_focus))
        lines.append("")

    lines.append(f"LANGUAGE & TONE ({lang_name.upper()}):")
    lines.append(f"- {formality}")
    if conventions:
        lines.extend(_section_bullets(conventions))
    lines.append("")

    if writing_principles:
        lines.append("WRITING PRINCIPLES:")
        lines.extend(_section_bullets(writing_principles))
        lines.append("")

    structure_lines = _structure_lines(opening_steps, body_steps, closing_steps)
    if structure_lines:
        lines.append("STRUCTURE:")
        lines.extend(structure_lines)
        lines.append("")

    format_lines = [
        f"- Salutation: {salutation}",
        f"- Closing: {closing_phrase}",
        f"- Length: {length_constraint}",
        f"- Output: {format_constraint}",
    ]
    if signature_rule:
        format_lines.append(f"- Signature rule: {signature_rule}")
    lines.append("OUTPUT REQUIREMENTS:")
    lines.extend(format_lines)
    lines.append("")

    lines.append(
        "Ensure the first sentence delivers a dynamic hook (no 'Hiermit bewerbe ich mich' or 'I am writing to apply')."
    )
    lines.append("Reference the provided job description keywords explicitly when mapping CV evidence.")
    lines.append("Respect the provided salutation and closing exactly once each.")

    return "\n".join(lines)
