"""
Job Data Output Generator
Creates nicely formatted Markdown and PDF reports from JobSpy data.
"""

import os
import csv
import pandas as pd
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
import re
import html
import json

# Reuse existing OpenAI client/model wiring from ai_sorter when available
try:
    from ai_sorter import DEFAULT_MODEL as AI_DEFAULT_MODEL  # gpt-5-mini by default
    from ai_sorter import _get_openai_client  # type: ignore
except Exception:  # pragma: no cover - optional import
    AI_DEFAULT_MODEL = "gpt-5-mini"
    _get_openai_client = None  # type: ignore

try:
    from weasyprint import HTML, CSS
    from weasyprint.text.fonts import FontConfiguration
    WEASYPRINT_AVAILABLE = True
except ImportError:
    WEASYPRINT_AVAILABLE = False


class JobReportGenerator:
    """Generates formatted reports from job scraping data."""
    
    def __init__(self, data: pd.DataFrame, output_dir: str = "reports"):
        """
        Initialize the report generator.
        
        Args:
            data: Pandas DataFrame containing job data
            output_dir: Directory to save reports (default: 'reports')
        """
        self.data = data
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
        # Track last AI overview error for user visibility
        self._last_ai_overview_error: Optional[str] = None
        
        # Clean and prepare data
        self._prepare_data()
    
    def _prepare_data(self):
        """Clean and prepare data for reporting."""
        # Drop exact duplicates early
        try:
            if 'job_url' in self.data.columns:
                self.data = self.data.drop_duplicates(subset=['job_url'], keep='first')
            comp_cols = [c for c in ['title', 'company_name', 'location', 'date_posted'] if c in self.data.columns]
            if comp_cols:
                self.data['__dedupe_key'] = self.data[comp_cols].astype(str).agg('|'.join, axis=1)
                self.data = self.data.drop_duplicates(subset=['__dedupe_key'], keep='first')
                self.data.drop(columns=['__dedupe_key'], inplace=True)
        except Exception:
            pass
        # If upstream provided only 'company' (JobSpy core mapping), mirror it into company_name for uniform downstream usage
        if 'company_name' not in self.data.columns and 'company' in self.data.columns:
            try:
                self.data['company_name'] = self.data['company']
            except Exception:
                # Fallback: create empty column
                self.data['company_name'] = None
    # Fill NaN values with appropriate defaults
        self.data = self.data.fillna({
            'title': 'No Title',
            'company_name': 'Unknown Company',
            'location': 'Location Not Specified',
            'description': 'No description available',
            'job_type': 'Not Specified',
            'date_posted': 'Not Specified',
            'job_url': '',
            'min_amount': 0,
            'max_amount': 0,
            'currency': 'USD',
            'interval': 'Not Specified',
            'company_industry': 'Not Specified',
            'is_remote': False,
            'job_level': 'Not Specified',
        })
        
        # If an explicit AI order exists, honor it and skip further resorting
        if '__ai_sort_order' in self.data.columns:
            try:
                self.data = self.data.sort_values(by=['__ai_sort_order']).reset_index(drop=True)
                return
            except Exception:
                pass

    # Sort globally: Prefer shortest public transport time, then car, then newest date
        cols = self.data.columns
        has_transit = 'transit_minutes' in cols
        has_drive = 'drive_minutes' in cols
        has_date = 'date_posted' in cols

        # Build helper sort columns (None -> large sentinel)
        if has_transit:
            self.data['__transit_sort'] = self.data['transit_minutes'].apply(
                lambda x: int(x) if pd.notna(x) else 10**9
            )
        if has_drive:
            self.data['__drive_sort'] = self.data['drive_minutes'].apply(
                lambda x: int(x) if pd.notna(x) else 10**9
            )

        try:
            if has_transit and has_drive and has_date:
                self.data = self.data.sort_values(
                    by=['__transit_sort', '__drive_sort', 'date_posted'],
                    ascending=[True, True, False]
                )
            elif has_transit and has_date:
                self.data = self.data.sort_values(
                    by=['__transit_sort', 'date_posted'],
                    ascending=[True, False]
                )
            elif has_drive and has_date:
                self.data = self.data.sort_values(
                    by=['__drive_sort', 'date_posted'],
                    ascending=[True, False]
                )
            elif has_transit:
                self.data = self.data.sort_values(
                    by=['__transit_sort'], ascending=[True]
                )
            elif has_drive:
                self.data = self.data.sort_values(
                    by=['__drive_sort'], ascending=[True]
                )
            elif has_date:
                self.data = self.data.sort_values(['date_posted'], ascending=[False])
        finally:
            # Drop helper columns if created
            for col in ['__transit_sort', '__drive_sort']:
                if col in self.data.columns:
                    self.data.drop(columns=[col], inplace=True)
    
    def _clean_html_from_description(self, text: str) -> str:
        """Clean description while preserving structure (paragraphs, bullets)."""
        if pd.isna(text) or text == '':
            return "No description available"

        s = str(text)
        # Map common HTML block elements to newlines before stripping tags
        replacements = [
            (r'(?i)<br\s*/?>', '\n'),
            (r'(?i)</p\s*>', '\n\n'),
            (r'(?i)<p[^>]*>', ''),
            (r'(?i)</div\s*>', '\n'),
            (r'(?i)<div[^>]*>', ''),
            (r'(?i)</h[1-6]\s*>', '\n\n'),
            (r'(?i)<h[1-6][^>]*>', ''),
            (r'(?i)</li\s*>', '\n'),
            (r'(?i)<li[^>]*>', '\n• '),
            (r'(?i)</ul\s*>', '\n'),
            (r'(?i)<ul[^>]*>', ''),
            (r'(?i)</ol\s*>', '\n'),
            (r'(?i)<ol[^>]*>', ''),
        ]
        for pat, rep in replacements:
            s = re.sub(pat, rep, s)

        # Strip remaining HTML
        s = re.sub(r'<[^>]+>', '', s)

        # Decode entities
        s = html.unescape(s)

        # Heuristics: inline bullet separators like " * " or " • " => newline bullets
        s = re.sub(r'\s\*\s+', '\n• ', s)  # avoid touching '**'
        s = re.sub(r'\s•\s+', '\n• ', s)

        # Normalize whitespace but preserve newlines
        s = s.replace('\r\n', '\n').replace('\r', '\n')
        # Trim spaces on each line
        s = "\n".join(line.strip() for line in s.split('\n'))
        # Collapse excessive blank lines
        s = re.sub(r'\n{3,}', '\n\n', s)

        return s.strip()

    def _format_description_markdown(self, text: str) -> str:
        """Convert cleaned description to nice Markdown (lists and paragraphs)."""
        lines = text.split('\n')
        out = []
        for ln in lines:
            t = ln.strip()
            if not t:
                out.append('')
                continue
            # Headings like '#### Title'
            m = re.match(r'^(#{2,6})\s*(.+)$', t)
            if m:
                out.append(f"#### {m.group(2).strip()}")
                continue
            # Bullets normalization
            if t.startswith('• '):
                out.append(f"- {t[2:].strip()}")
            elif t.startswith('* '):
                out.append(f"- {t[2:].strip()}")
            else:
                out.append(t)
        return "\n".join(out).strip()

    def _format_description_html(self, text: str) -> str:
        """Convert cleaned description to semantic HTML with paragraphs and lists."""
        lines = [ln.strip() for ln in text.split('\n')]
        parts: List[str] = []
        in_list = False
        para: List[str] = []

        def _inline_format(s: str) -> str:
            """Apply lightweight inline markdown (bold, italics, links) to already-clean text.

            Order: escape -> bold -> italics -> autolink. Intentionally minimal.
            """
            esc = html.escape(s)
            # Bold (**text**)
            esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
            # Italic (*text*) avoiding **bold** spans
            esc = re.sub(r"(?<!\*)\*(?!\*)([^*\n]{1,200}?)(?<!\s)\*(?!\*)", r"<em>\1</em>", esc)
            # Autolink http/https
            esc = re.sub(r"(https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+)", r"<a href='\1' target='_blank'>\1</a>", esc)
            return esc

        def flush_para():
            nonlocal para
            if para:
                raw = ' '.join(para)
                parts.append(f"<p>{_inline_format(raw)}</p>" if raw else "")
                para = []

        def open_list():
            nonlocal in_list
            if not in_list:
                flush_para()
                parts.append('<ul>')
                in_list = True

        def close_list():
            nonlocal in_list
            if in_list:
                parts.append('</ul>')
                in_list = False

        for ln in lines:
            if not ln:
                flush_para()
                close_list()
                continue
            # Headings like markdown #### or ###
            m = re.match(r'^(#{2,6})\s*(.+)$', ln)
            if m:
                flush_para()
                close_list()
                parts.append(f"<h4>{html.escape(m.group(2).strip())}</h4>")
                continue
            if ln.startswith(('• ', '* ', '- ')):
                open_list()
                item = ln[2:].strip()
                parts.append(f"<li>{_inline_format(item)}</li>")
            else:
                close_list()
                para.append(ln)

        flush_para()
        close_list()
        return "\n".join(parts)
    
    def _format_salary(self, row) -> str:
        """Format salary information from row data."""
        min_amount = row.get('min_amount', 0)
        max_amount = row.get('max_amount', 0)
        currency = row.get('currency', 'USD')
        interval = row.get('interval', 'Not Specified')
        
        if pd.isna(min_amount) or min_amount == 0:
            return "Salary not specified"
        
        if pd.isna(max_amount) or max_amount == 0 or min_amount == max_amount:
            return f"{currency} {min_amount:,.0f} {interval}"
        else:
            return f"{currency} {min_amount:,.0f} - {max_amount:,.0f} {interval}"
    
    def _format_company_info(self, row) -> str:
        """Format company information."""
        company_name = row.get('company_name') or row.get('company') or 'Unknown Company'
        company_industry = row.get('company_industry', '')

        if pd.isna(company_industry) or company_industry == 'Not Specified':
            return company_name
        else:
            return f"{company_name} ({company_industry})"
    
    def generate_markdown_report(self, filename: str = None) -> str:
        """
        Generate a comprehensive Markdown report.
        
        Args:
            filename: Output filename (default: auto-generated)
            
        Returns:
            Path to the generated file
        """
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"job_report_{timestamp}.md"
        
        filepath = self.output_dir / filename
        
    # Group data by site
        grouped_data = self.data.groupby('site')
        
        # Generate report content
        content = self._generate_markdown_content(grouped_data)
        
        # Write to file
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        
        return str(filepath)
    
    def _generate_markdown_content(self, grouped_data) -> str:
        """Generate the markdown content."""
        report_date = datetime.now().strftime("%B %d, %Y at %H:%M")
        total_jobs = len(self.data)
        
        # Get unique search parameters from the data
        search_locations = self.data['location'].unique()
        sites_used = self.data['site'].unique()
        
        content = f"""# Job Search Report
        
**Generated on:** {report_date}  
**Total Jobs Found:** {total_jobs}  
**Sites Searched:** {', '.join(sites_used)}  
**Locations:** {', '.join([str(loc) for loc in search_locations[:5]])}{'...' if len(search_locations) > 5 else ''}

---

## Summary by Site

"""
        
        # Add summary table
        summary_table = "| Site | Jobs Found | Avg. Salary Range |\n|------|------------|------------------|\n"
        
        for site_name, site_data in grouped_data:
            job_count = len(site_data)
            
            # Calculate average salary if available
            salary_data = site_data[
                (site_data['min_amount'].notna()) & 
                (site_data['min_amount'] > 0)
            ]
            
            if len(salary_data) > 0:
                avg_min = salary_data['min_amount'].mean()
                avg_max = salary_data['max_amount'].mean()
                currency = salary_data['currency'].iloc[0] if not salary_data.empty else 'USD'
                
                if avg_max > 0:
                    avg_salary = f"{currency} {avg_min:,.0f} - {avg_max:,.0f}"
                else:
                    avg_salary = f"{currency} {avg_min:,.0f}"
            else:
                avg_salary = "Not specified"
            
            summary_table += f"| {site_name.title()} | {job_count} | {avg_salary} |\n"
        
        content += summary_table + "\n---\n\n"
        
        # Add detailed job listings by site
        for site_name, site_data in grouped_data:
            content += f"## {site_name.title()} Jobs ({len(site_data)} found)\n\n"
            
            for idx, (_, job) in enumerate(site_data.iterrows(), 1):
                content += self._format_job_markdown(job, idx)
            
            content += "\n---\n\n"
        
        return content
    
    def _format_job_markdown(self, job, index: int) -> str:
        """Format a single job as markdown."""
        title = job.get('title', 'No Title')
        company_info = self._format_company_info(job)
        location = job.get('location', 'Location Not Specified')
        salary = self._format_salary(job)
        job_type = job.get('job_type', 'Not Specified')
        date_posted = job.get('date_posted', 'Not Specified')
        is_remote = job.get('is_remote', False)
        job_level = job.get('job_level', 'Not Specified')
        job_url = job.get('job_url', '')
        
        # Clean description (preserve structure) and render to Markdown
        description = self._format_description_markdown(
            self._clean_html_from_description(job.get('description', ''))
        )
        
        remote_badge = " 🏠 **Remote**" if is_remote else ""
        
        # Travel times if available
        drive = job.get('drive_minutes', None)
        transit = job.get('transit_minutes', None)
        commute_line = ""
        if pd.notna(drive) or pd.notna(transit):
            parts = []
            if pd.notna(drive):
                # Add explicit label so it's readable even if emojis don't render
                parts.append(f"🚗 Drive: {int(drive)} min")
            if pd.notna(transit):
                # Add explicit label so it's readable even if emojis don't render
                parts.append(f"🚆 Transit: {int(transit)} min")
            if parts:
                commute_line = "**Commute:** " + ", ".join(parts) + "  \n"

        markdown = f"""### {index}. {title}
        
**Company:** {company_info}  
**Location:** {location}{remote_badge}  
**Salary:** {salary}  
**Job Type:** {job_type}  
**Level:** {job_level}  
**Posted:** {date_posted}  
"""

        if job_url:
            markdown += f"**Apply:** [View Job]({job_url})  \n"
        if commute_line:
            markdown += commute_line
        else:
            details = job.get('commute_details', None)
            if isinstance(details, str) and details.strip():
                markdown += f"**Commute:** {details}  \n"

        markdown += f"""
**Description:**  
{description}

---

"""
        return markdown
    
    def generate_pdf_report(self, filename: str = None) -> str:
        """
        Generate a PDF report from the job data.
        
        Args:
            filename: Output filename (default: auto-generated)
            
        Returns:
            Path to the generated file
        """
        if not WEASYPRINT_AVAILABLE:
            raise ImportError("WeasyPrint is required for PDF generation. Install it with: pip install weasyprint")
        
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"job_report_{timestamp}.pdf"
        
        filepath = self.output_dir / filename
        
        # Generate HTML content
        html_content = self._generate_html_content()
        
        # Create PDF
        HTML(string=html_content).write_pdf(
            str(filepath),
            stylesheets=[CSS(string=self._get_pdf_styles())]
        )
        
        return str(filepath)

    def generate_html_snapshot(self, filename: str = None) -> str:
        """Generate and save the HTML content used for the PDF.

        Always writes an HTML file so the report can be inspected even if PDF tooling is missing.
        Returns the path to the generated HTML file.
        """
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"job_report_{timestamp}.html"
        filepath = self.output_dir / filename
        html_content = self._generate_html_content()
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(html_content)
        return str(filepath)
    
    def _generate_html_content(self) -> str:
        """Generate HTML content for PDF generation."""
        grouped_data = self.data.groupby('site')
        report_date = datetime.now().strftime("%B %d, %Y at %H:%M")
        total_jobs = len(self.data)
        sites_used = self.data['site'].unique()

        # Quick stats for the summary block
        remote_count = int(self.data['is_remote'].sum()) if 'is_remote' in self.data.columns else 0
        has_transit = 'transit_minutes' in self.data.columns
        avg_transit: Optional[int] = None
        med_transit: Optional[int] = None
        fastest_transit_row: Optional[pd.Series] = None
        if has_transit:
            try:
                transit_valid = self.data['transit_minutes'].dropna().astype(float)
                if len(transit_valid) > 0:
                    avg_transit = int(round(float(transit_valid.mean())))
                    med_transit = int(round(float(transit_valid.median())))
                    idx = transit_valid.idxmin()
                    fastest_transit_row = self.data.loc[idx]
            except Exception:
                pass

        doc = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>Job Search Report</title>
</head>
<body>
    <div class=\"header\">
        <h1>Job Search Report</h1>
        <div class=\"report-meta\">
            <p><strong>Generated:</strong> {report_date}</p>
            <p><strong>Total Jobs:</strong> {total_jobs}</p>
            <p><strong>Sites:</strong> {', '.join(sites_used)}</p>
        </div>
    </div>
    
    <div class=\"quick-summary\">
        <h2>Quick Summary</h2>
        <ul>
            <li><strong>Remote roles:</strong> {remote_count}</li>
            {('<li><strong>Avg transit:</strong> ' + str(avg_transit) + ' min</li>') if avg_transit is not None else ''}
            {('<li><strong>Median transit:</strong> ' + str(med_transit) + ' min</li>') if med_transit is not None else ''}
            {('<li><strong>Fastest transit:</strong> ' + html.escape(str(fastest_transit_row.get('title',''))) + ' at ' + html.escape(str(fastest_transit_row.get('company_name',''))) + ' (' + str(int(fastest_transit_row.get('transit_minutes'))) + ' min)</li>') if fastest_transit_row is not None else ''}
        </ul>
    </div>
    {self._render_ai_overview_block()}
    
    <div class=\"summary\">
        <h2>Summary by Site</h2>
        <table class=\"summary-table\">
            <thead>
                <tr>
                    <th>Site</th>
                    <th>Jobs Found</th>
                    <th>Avg. Salary Range</th>
                </tr>
            </thead>
            <tbody>
"""

        # Add summary rows
        for site_name, site_data in grouped_data:
            job_count = len(site_data)

            # Calculate average salary (guard missing columns)
            if {'min_amount', 'max_amount', 'currency'}.issubset(site_data.columns):
                salary_data = site_data[
                    (site_data['min_amount'].notna()) &
                    (site_data['min_amount'] > 0)
                ]
            else:
                salary_data = pd.DataFrame([])

            if len(salary_data) > 0:
                avg_min = salary_data['min_amount'].mean()
                avg_max = salary_data['max_amount'].mean()
                currency = salary_data['currency'].iloc[0] if 'currency' in salary_data.columns and not salary_data.empty else 'USD'

                if avg_max > 0:
                    avg_salary = f"{currency} {avg_min:,.0f} - {avg_max:,.0f}"
                else:
                    avg_salary = f"{currency} {avg_min:,.0f}"
            else:
                avg_salary = "Not specified"

            doc += f"""
                <tr>
                    <td>{site_name.title()}</td>
                    <td>{job_count}</td>
                    <td>{avg_salary}</td>
                </tr>
"""

        doc += """
            </tbody>
        </table>
    </div>
"""

        # Add detailed job listings
        for site_name, site_data in grouped_data:
            doc += f"""
    <div class=\"site-section\">
        <h2>{site_name.title()} Jobs ({len(site_data)} found)</h2>
"""

            for idx, (_, job) in enumerate(site_data.iterrows(), 1):
                doc += self._format_job_html(job, idx)

            doc += """
    </div>
"""

        doc += """
</body>
</html>
"""
        return doc

    def _render_ai_overview_block(self) -> str:
        """Build an AI-written overview block for the HTML report, if AI is available.

        Returns an HTML string (including the wrapping <div>) or an empty string on failure.
        """
        try:
            text = self._generate_ai_overview_text()
            if not text:
                # Show a minimal placeholder so users know where the section would render.
                # Add concise error detail if available.
                detail = ''
                if getattr(self, '_last_ai_overview_error', None):
                    safe_err = html.escape(str(self._last_ai_overview_error)[:140])
                    detail = f"<br><span style=\"color:#b00;\">(Error: {safe_err})</span>"
                placeholder = (
                    "<p style=\"color:#888;\">AI overview is unavailable. Set OPENAI_KEY to enable a brief market summary." 
                    f"{detail}</p>"
                )
                return f"""
    <div class=\"ai-overview\">
        <h2>AI Overview</h2>
        {placeholder}
    </div>
"""
            html_body = self._ai_text_to_html(text)
            return f"""
    <div class=\"ai-overview\">
        <h2>AI Overview</h2>
        {html_body}
    </div>
"""
        except Exception:
            return ""

    def _generate_ai_overview_text(self, sample_size: int = 60) -> Optional[str]:
        """Call the LLM to generate a concise overview of the jobs found.

        - Uses gpt-5-mini via the same OpenAI client setup as ai_sorter (if available).
        - Respects environment variables used by that module (OPENAI_KEY / OPENAI_API_KEY).
        - Returns the raw model text, or None if unavailable.
        """
        # Create client
        client = _get_openai_client() if callable(_get_openai_client) else None  # type: ignore
        if client is None:
            return None

        df = self.data
        n = len(df)
        # Basic aggregates for context
        sites = df['site'].value_counts().to_dict() if 'site' in df.columns else {}
        locations = df['location'].value_counts().head(8).to_dict() if 'location' in df.columns else {}
        remote_cnt = int(df['is_remote'].sum()) if 'is_remote' in df.columns else 0
        # Commute stats
        avg_t = med_t = None
        try:
            transit_valid = df['transit_minutes'].dropna().astype(float) if 'transit_minutes' in df.columns else []
            if len(transit_valid) > 0:
                avg_t = int(round(float(transit_valid.mean())))
                med_t = int(round(float(transit_valid.median())))
        except Exception:
            pass

        # Sample a subset (already globally sorted) to keep prompt small
        cols = ['title', 'company_name', 'location', 'site', 'is_remote', 'transit_minutes', 'date_posted']
        present_cols = [c for c in cols if c in df.columns]
        sample_records: List[Dict[str, Optional[str]]] = []
        for _, row in df.head(sample_size).iterrows():
            rec: Dict[str, Optional[str]] = {}
            for c in present_cols:
                v = row.get(c, None)
                # Normalize types for JSON
                if pd.isna(v):
                    v = None
                elif isinstance(v, (int, float)):
                    # keep as numeric
                    pass
                else:
                    v = str(v)[:200]
                rec[c] = v  # type: ignore
            sample_records.append(rec)

        system_msg = (
            "You are an expert career assistant. Write a crisp, executive-style overview of a set of scraped job "
            "postings. Keep it short (120–180 words). Start with a brief paragraph summarizing the market snapshot, "
            "then add 4–6 concise bullets of notable highlights (e.g., common roles, top locations/sites, remote share, "
            "commute insights). Avoid marketing fluff. No code fences."
        )
        user_ctx = {
            "total_jobs": n,
            "sites": sites,
            "top_locations": locations,
            "remote_count": remote_cnt,
            "avg_transit_minutes": avg_t,
            "median_transit_minutes": med_t,
            "sample_jobs": sample_records,
        }

        try:
            resp = client.responses.create(
                model=AI_DEFAULT_MODEL,
                instructions=system_msg,
                input="Context (JSON):\n" + json.dumps(user_ctx, ensure_ascii=False),
                store=False,
            )
            text = getattr(resp, 'output_text', '') or ''
            return text.strip() or None
        except Exception as e:
            # Record error for display in placeholder
            try:
                self._last_ai_overview_error = str(e)
            except Exception:
                self._last_ai_overview_error = "AI summary failed"
            return None

    def _ai_text_to_html(self, text: str) -> str:
        """Convert free-form AI text (possibly Markdown-ish) to clean HTML."""
        if not text:
            return ""
        # Escape first to avoid injection, then re-insert minimal formatting markers
        esc = html.escape(text)
        lines = [ln.strip() for ln in esc.split('\n')]

        # Identify bullets (lines starting with -, *, or • after escaping)
        paras: List[str] = []
        bullets: List[str] = []
        in_bullets = False
        for ln in lines:
            if not ln:
                continue
            if ln.startswith(('- ', '* ', '• ')):
                in_bullets = True
                bullets.append(html.escape(ln[2:].strip()))
            else:
                if in_bullets:
                    # paragraph after bullets; keep collecting
                    pass
                paras.append(ln)

        # Build HTML
        parts: List[str] = []
        if paras:
            # Merge the first few lines into one paragraph; keep it succinct
            first_para = ' '.join(paras)
            parts.append(f"<p>{first_para}</p>")
        if bullets:
            parts.append('<ul>')
            for b in bullets[:8]:
                parts.append(f"<li>{b}</li>")
            parts.append('</ul>')
        # If nothing matched, just return as a paragraph
        return "\n".join(parts) or f"<p>{esc}</p>"
    
    def _format_job_html(self, job, index: int) -> str:
        """Format a single job as HTML."""
        title = html.escape(str(job.get('title', 'No Title')))
        company_info = html.escape(self._format_company_info(job))
        location = html.escape(str(job.get('location', 'Location Not Specified')))
        salary = html.escape(self._format_salary(job))
        job_type = html.escape(str(job.get('job_type', 'Not Specified')))
        date_posted = html.escape(str(job.get('date_posted', 'Not Specified')))
        is_remote = job.get('is_remote', False)
        job_level = html.escape(str(job.get('job_level', 'Not Specified')))
        job_url = job.get('job_url', '')
        
        # Clean description (preserve structure) and render to HTML
        description_html = self._format_description_html(
            self._clean_html_from_description(job.get('description', ''))
        )
        
        remote_badge = '<span class="remote-badge">🏠 Remote</span>' if is_remote else ""
        
        apply_link = f'<p><strong>Apply:</strong> <a href="{job_url}" target="_blank">View Job</a></p>' if job_url else ""
        
        # Commute line for HTML
        drive = job.get('drive_minutes', None)
        transit = job.get('transit_minutes', None)
        commute_html = ""
        if pd.notna(drive) or pd.notna(transit):
            subparts = []
            if pd.notna(drive):
                # Include labels for accessibility and readability
                subparts.append(f'<span title="Driving">🚗 Drive: {int(drive)} min</span>')
            if pd.notna(transit):
                subparts.append(f'<span title="Public transit">🚆 Transit: {int(transit)} min</span>')
            if subparts:
                commute_html = f"<p><strong>Commute:</strong> {', '.join(subparts)}</p>"

        # Fallback details if no numeric times available
        details_fallback = ""
        if not commute_html:
            det = str(job.get('commute_details', '')).strip()
            if det:
                details_fallback = f"<p><strong>Commute:</strong> {html.escape(det)}</p>"

        return f"""
        <div class="job-card">
            <h3>{index}. {title} {remote_badge}</h3>
            <div class="job-meta">
                <p><strong>Company:</strong> {company_info}</p>
                <p><strong>Location:</strong> {location}</p>
                <p><strong>Salary:</strong> {salary}</p>
                <p><strong>Type:</strong> {job_type}</p>
                <p><strong>Level:</strong> {job_level}</p>
                <p><strong>Posted:</strong> {date_posted}</p>
                {apply_link}
                {commute_html}
                {details_fallback}
            </div>
            <div class="job-description">
                <strong>Description:</strong>
                {description_html}
            </div>
        </div>
"""
    
    def _get_pdf_styles(self) -> str:
        """Get CSS styles for PDF generation."""
        return """
        @page {
            margin: 2cm;
            size: A4;
        }
        
        body {
            font-family: 'Arial', sans-serif;
            font-size: 11pt;
            line-height: 1.4;
            color: #333;
        }
        
        .header {
            text-align: center;
            margin-bottom: 30px;
            border-bottom: 2px solid #3498db;
            padding-bottom: 20px;
        }
        
        .header h1 {
            color: #2c3e50;
            margin-bottom: 10px;
            font-size: 24pt;
        }
        
        .report-meta p {
            margin: 5px 0;
            font-size: 10pt;
            color: #666;
        }
        
        .summary {
            margin-bottom: 30px;
        }

        .quick-summary {
            margin-bottom: 20px;
            padding: 10px 12px;
            border: 1px solid #bdc3c7;
            background-color: #f8fbff;
        }

        .quick-summary h2 {
            color: #2c3e50;
            margin-top: 0;
            border-bottom: 1px solid #ecf0f1;
            padding-bottom: 4px;
        }

        .quick-summary ul {
            margin: 8px 0 0 18px;
        }
        
        .summary h2 {
            color: #2c3e50;
            border-bottom: 1px solid #bdc3c7;
            padding-bottom: 5px;
        }

        .ai-overview {
            margin: 16px 0 28px 0;
            padding: 12px 14px;
            border: 1px solid #dfe6e9;
            background: #fbfcff;
        }

        .ai-overview h2 {
            color: #2c3e50;
            margin-top: 0;
            border-bottom: 1px solid #ecf0f1;
            padding-bottom: 4px;
        }
        
        .summary-table {
            width: 100%;
            border-collapse: collapse;
            margin-bottom: 20px;
        }
        
        .summary-table th,
        .summary-table td {
            border: 1px solid #bdc3c7;
            padding: 8px;
            text-align: left;
        }
        
        .summary-table th {
            background-color: #ecf0f1;
            font-weight: bold;
        }
        
        .site-section {
            page-break-before: always;
        }
        
        .site-section h2 {
            color: #2c3e50;
            border-bottom: 2px solid #3498db;
            padding-bottom: 5px;
            margin-bottom: 20px;
        }
        
        .job-card {
            border: 1px solid #bdc3c7;
            border-radius: 5px;
            padding: 15px;
            margin-bottom: 20px;
            background-color: #fafafa;
            page-break-inside: avoid;
        }
        
        .job-card h3 {
            color: #2c3e50;
            margin-top: 0;
            margin-bottom: 10px;
            font-size: 14pt;
        }
        
        .remote-badge {
            background-color: #27ae60;
            color: white;
            padding: 2px 6px;
            border-radius: 3px;
            font-size: 8pt;
            margin-left: 10px;
        }
        
        .job-meta p {
            margin: 3px 0;
            font-size: 10pt;
        }
        
        .job-description {
            margin-top: 10px;
            padding-top: 10px;
            border-top: 1px solid #ecf0f1;
        }
        
        .job-description p {
            font-size: 9pt;
            color: #555;
            margin: 5px 0;
        }
        
        a {
            color: #3498db;
            text-decoration: none;
        }
        
        a:hover {
            text-decoration: underline;
        }
        """
    
    def generate_enhanced_csv(self, filename: str = None) -> str:
        """
        Generate an enhanced CSV with better formatting.
        
        Args:
            filename: Output filename (default: auto-generated)
            
        Returns:
            Path to the generated file
        """
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"job_data_enhanced_{timestamp}.csv"
        
        filepath = self.output_dir / filename
        
        # Create enhanced version of the data
        enhanced_data = self.data.copy()
        
        # Add formatted columns
        enhanced_data['formatted_salary'] = enhanced_data.apply(self._format_salary, axis=1)
        enhanced_data['formatted_company'] = enhanced_data.apply(self._format_company_info, axis=1)
        enhanced_data['clean_description'] = enhanced_data['description'].apply(self._clean_html_from_description)
        enhanced_data['remote_status'] = enhanced_data['is_remote'].apply(lambda x: 'Remote' if x else 'On-site')
        
        # Select and reorder columns for better readability
        columns_order = [
            'title', 'formatted_company', 'location', 'remote_status',
            'formatted_salary', 'job_type', 'job_level', 'date_posted',
            'site', 'job_url', 'clean_description',
            # Travel time columns (if present)
            'drive_minutes', 'transit_minutes',
            'acceptable_by_drive', 'acceptable_by_transit', 'commute_details', 'home_address'
        ]
        
        # Only include columns that exist in the data
        available_columns = [col for col in columns_order if col in enhanced_data.columns]
        enhanced_data = enhanced_data[available_columns]
        
        # Save to CSV
        enhanced_data.to_csv(filepath, index=False, quoting=csv.QUOTE_NONNUMERIC, escapechar="\\")
        
        return str(filepath)
    
    def generate_all_reports(self, base_name: str = None, include_csv: bool = True) -> Dict[str, str]:
        """
        Generate all report formats.
        
        Args:
            base_name: Base name for files (default: auto-generated)
            
        Returns:
            Dictionary with report types and their file paths
        """
        # Always apply a single timestamp across all outputs for consistency
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        if base_name is None:
            base_name = "job_report"
        # Avoid double timestamping if user already passed something ending with _YYYYMMDD_HHMMSS
        # Simple pattern check length 15 chars after last underscore
        try:
            tail = base_name.rsplit('_', 2)[-1]
            if not (len(tail) == 15 and tail[0:8].isdigit() and tail[9:].isdigit() and tail[8] == '_'):
                base_name = f"{base_name}_{ts}"
        except Exception:
            base_name = f"{base_name}_{ts}"

        reports: Dict[str, str] = {}

        # Generate Markdown report
        try:
            reports['markdown'] = self.generate_markdown_report(f"{base_name}.md")
            print(f"✅ Markdown report generated: {reports['markdown']}")
        except Exception as e:
            print(f"❌ Error generating Markdown report: {e}")

        # Generate PDF report
        try:
            if WEASYPRINT_AVAILABLE:
                reports['pdf'] = self.generate_pdf_report(f"{base_name}.pdf")
                print(f"✅ PDF report generated: {reports['pdf']}")
            else:
                print("⚠️  PDF generation skipped (WeasyPrint not available)")
        except Exception as e:
            print(f"❌ Error generating PDF report: {e}")
        # Always emit an HTML snapshot for inspection/test
        try:
            reports['html'] = self.generate_html_snapshot(f"{base_name}.html")
            print(f"🧪 HTML snapshot generated: {reports['html']}")
        except Exception as e:
            print(f"❌ Error generating HTML snapshot: {e}")

        # Generate enhanced CSV (optional)
        if include_csv:
            try:
                reports['csv'] = self.generate_enhanced_csv(f"{base_name}.csv")
                print(f"✅ Enhanced CSV generated: {reports['csv']}")
            except Exception as e:
                print(f"❌ Error generating CSV report: {e}")

        return reports


def save_jobs_with_style(jobs_df: pd.DataFrame, base_filename: str = "job_search_results", include_csv: bool = True) -> Dict[str, str]:
    """
    Convenience function to generate styled reports from job data.
    
    Args:
        jobs_df: Pandas DataFrame with job data
        base_filename: Base name for output files
        
    Returns:
        Dictionary with report types and file paths
    """
    if jobs_df.empty:
        print("⚠️  No job data to generate reports from")
        return {}
    
    generator = JobReportGenerator(jobs_df)
    return generator.generate_all_reports(base_filename, include_csv=include_csv)


if __name__ == "__main__":
    # Example usage
    print("Job Report Generator")
    print("This module provides enhanced reporting capabilities for JobSpy data.")
    print("Import and use save_jobs_with_style() function in your main script.")
