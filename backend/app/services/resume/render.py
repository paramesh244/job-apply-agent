"""Resume files: HTML from a Jinja2 template, PDF from that HTML through headless Chromium
(Playwright), and DOCX through python-docx. All three come from the same `TailoredResume`.

The template is single-column real text with standard headings, which applicant tracking systems
read reliably.
"""

from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.services.resume.model import TailoredResume

TEMPLATES = Path(__file__).parent / "templates"
DEFAULT_TEMPLATE = "ats_classic.html.j2"
SECTION_TITLES = {
    "summary": "Summary",
    "skills": "Skills",
    "experience": "Experience",
    "projects": "Projects",
    "education": "Education",
    "certifications": "Certifications",
}
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class RenderError(Exception):
    pass


@lru_cache
def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html", "j2"], default=True),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def template_name(path: str | None) -> str:
    """A known template file, else the default (template paths come from the database)."""
    if path and re.fullmatch(r"[a-z0-9_]+\.html\.j2", path) and (TEMPLATES / path).is_file():
        return path
    return DEFAULT_TEMPLATE


def month(value: str | None) -> str:
    if not value:
        return ""
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", value.strip())
    if m and 1 <= int(m[2]) <= 12:
        return f"{_MONTHS[int(m[2]) - 1]} {m[1]}"
    return value.strip()


def dates(start: str | None, end: str | None, current: bool) -> str:
    a, b = month(start), "Present" if current else month(end)
    return f"{a} – {b}" if a and b else a or b


def link_text(url: str) -> str:
    return re.sub(r"^(https?://)?(www\.)?", "", url.strip()).rstrip("/")


def _href(url: str | None) -> str | None:
    if not url:
        return None
    u = url.strip()
    if re.match(r"^https?://", u, re.I):
        return u
    if re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", u, re.I):
        return f"https://{u}"
    return None


def contact_parts(r: TailoredResume) -> list[dict[str, str | None]]:
    c = r.contact
    parts: list[dict[str, str | None]] = []
    if c.location:
        parts.append({"text": c.location, "href": None})
    if c.email:
        parts.append({"text": c.email, "href": f"mailto:{c.email}" if "@" in c.email else None})
    if c.phone:
        parts.append({"text": c.phone, "href": None})
    for link in c.links:
        parts.append({"text": link_text(link.url) or link.label, "href": _href(link.url)})
    return parts


def skill_groups(r: TailoredResume) -> list[tuple[str | None, list[str]]]:
    """Skills grouped by category in order of first appearance. One line when there's only one
    category (or none)."""
    groups: dict[str | None, list[str]] = {}
    for s in r.skills:
        groups.setdefault((s.category or "").strip() or None, []).append(s.name)
    if len(groups) <= 1:
        return [(None, [s.name for s in r.skills])] if r.skills else []
    return [(g or "Other", names) for g, names in groups.items()]


def render_html(r: TailoredResume, template: str | None = None) -> str:
    ctx: dict[str, Any] = {
        "r": r,
        "name": r.contact.name or "Resume",
        "contact": contact_parts(r),
        "skill_groups": skill_groups(r),
        "dates": dates,
        "link_text": link_text,
    }
    return _env().get_template(template_name(template)).render(**ctx)


async def html_to_pdf(html: str) -> bytes:
    """Print the HTML to an A4 PDF in headless Chromium. Nothing is fetched from the network."""
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright
    except ImportError as e:  # pragma: no cover - playwright is a dependency
        raise RenderError("Playwright isn't installed") from e
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page(java_script_enabled=False)
                await page.route("**/*", lambda route: route.abort())
                await page.set_content(html, wait_until="load")
                return await page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
            finally:
                await browser.close()
    except PlaywrightError as e:
        msg = str(e).splitlines()[0] if str(e) else type(e).__name__
        if "Executable doesn't exist" in str(e):
            msg = "Chromium isn't installed. Run `python -m playwright install chromium` in backend/.venv"
        raise RenderError(f"Couldn't make the PDF: {msg}") from e


def render_docx(r: TailoredResume) -> bytes:
    import docx
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Mm(15))
    sec.top_margin = sec.bottom_margin = Mm(14)
    text_width = Mm(180)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.space_before = Pt(0)
    grey = RGBColor(0x3A, 0x3A, 0x3A)

    def para(space_before: float = 0, space_after: float = 0) -> Any:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(space_before)
        p.paragraph_format.space_after = Pt(space_after)
        return p

    def heading(text: str) -> None:
        p = para(11, 4)
        run = p.add_run(text.upper())
        run.bold = True
        run.font.size = Pt(11)
        border = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for k, v in {"val": "single", "sz": "6", "space": "1", "color": "8A8A8A"}.items():
            bottom.set(qn(f"w:{k}"), v)
        border.append(bottom)
        p._p.get_or_add_pPr().append(border)

    def entry_head(left: list[tuple[str, bool]], right: str, space_before: float = 4) -> None:
        p = para(space_before)
        p.paragraph_format.tab_stops.add_tab_stop(text_width, WD_TAB_ALIGNMENT.RIGHT)
        p.paragraph_format.keep_with_next = True
        for text, bold in left:
            p.add_run(text).bold = bold
        if right:
            p.add_run("\t" + right).font.color.rgb = grey

    def bullets(items: list[str]) -> None:
        for text in items:
            p = doc.add_paragraph(text, style="List Bullet")
            p.paragraph_format.space_after = Pt(1)

    name = para(0, 2).add_run(r.contact.name or "Resume")
    name.bold = True
    name.font.size = Pt(19)
    if parts := contact_parts(r):
        run = para(0, 2).add_run(" | ".join(str(c["text"]) for c in parts))
        run.font.size = Pt(9.5)
        run.font.color.rgb = grey

    for section in r.section_order:
        if section == "summary" and r.summary:
            heading(SECTION_TITLES[section])
            para().add_run(r.summary)
        elif section == "skills" and r.skills:
            heading(SECTION_TITLES[section])
            for group, names in skill_groups(r):
                p = para(0, 1)
                if group:
                    p.add_run(f"{group}: ").bold = True
                p.add_run(", ".join(names))
        elif section == "experience" and r.experience:
            heading(SECTION_TITLES[section])
            for i, e in enumerate(r.experience):
                where = f", {e.company}" + (f", {e.location}" if e.location else "")
                entry_head(
                    [(e.title, True), (where, False)], dates(e.start, e.end, e.current), 0 if i == 0 else 5
                )
                bullets([b.text for b in e.bullets])
        elif section == "projects" and r.projects:
            heading(SECTION_TITLES[section])
            for i, p in enumerate(r.projects):
                entry_head(
                    [(p.name, True), (f" | {link_text(p.url)}" if p.url else "", False)],
                    "",
                    0 if i == 0 else 5,
                )
                bullets([b.text for b in p.bullets])
        elif section == "education" and r.education:
            heading(SECTION_TITLES[section])
            for i, d in enumerate(r.education):
                title = ", ".join(filter(None, [d.degree, d.field])) or d.institution
                rest = (f", {d.institution}" if (d.degree or d.field) else "") + (
                    f" | {d.grade}" if d.grade else ""
                )
                entry_head([(title, True), (rest, False)], dates(d.start, d.end, False), 0 if i == 0 else 3)
        elif section == "certifications" and r.certifications:
            heading(SECTION_TITLES[section])
            for c in r.certifications:
                entry_head(
                    [(c.name, True), (f", {c.issuer}" if c.issuer else "", False)],
                    dates(None, c.date, False),
                    0,
                )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def file_name(r: TailoredResume, company: str, ext: str) -> str:
    base = f"{r.contact.name or 'Resume'} - {company}" if company else (r.contact.name or "Resume")
    safe = re.sub(r"[^A-Za-z0-9 ._-]+", "", base).strip(" .-")[:120] or "Resume"
    return f"{safe}.{ext}"
