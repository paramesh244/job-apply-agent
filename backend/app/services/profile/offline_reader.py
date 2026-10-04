"""Rule-based resume reader: no AI, no network, no cost (RESUME_READER=offline).

It works on the resume's text line by line: find the section headings (Experience, Skills, ...),
then read each section with simple patterns for dates, bullet points, "Title - Company, City" lines
and "Category: a, b, c" skill lists. That handles typical single-column resumes well. Multi-column
or heavily designed layouts can lose their reading order when turned into text, so the user always
checks and corrects the result in the profile editor.

Like the AI reader, it only copies what is in the resume: nothing is invented or reworded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlparse

from app.services.profile.schema import (
    ParsedResume,
    PCertification,
    PContact,
    PEducation,
    PExperience,
    PLink,
    PProject,
    PSkill,
)

# ---------- sections ----------

SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": (
        "summary",
        "professional summary",
        "career summary",
        "profile",
        "professional profile",
        "profile summary",
        "about",
        "about me",
        "objective",
        "career objective",
    ),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "employment history",
        "work history",
        "career history",
        "relevant experience",
        "internships",
        "internship",
    ),
    "skills": (
        "skills",
        "technical skills",
        "key skills",
        "core skills",
        "core competencies",
        "skills & tools",
        "skills and tools",
        "technologies",
        "tech stack",
        "tools & technologies",
        "technical expertise",
        "competencies",
        "skill set",
        "skillset",
    ),
    "projects": (
        "projects",
        "personal projects",
        "key projects",
        "academic projects",
        "selected projects",
        "side projects",
        "notable projects",
    ),
    "education": (
        "education",
        "academic background",
        "academics",
        "educational background",
        "education & training",
        "qualifications",
        "academic qualifications",
        "educational qualifications",
    ),
    "certifications": (
        "certifications",
        "certificates",
        "certification",
        "licenses & certifications",
        "licenses and certifications",
        "courses",
        "courses & certifications",
        "certifications & courses",
    ),
    # Read past but not kept: the profile schema has no place for these.
    "other": (
        "achievements",
        "awards",
        "honors",
        "honours",
        "awards & achievements",
        "languages",
        "interests",
        "hobbies",
        "publications",
        "volunteering",
        "volunteer experience",
        "extracurricular activities",
        "activities",
        "references",
        "declaration",
        "personal details",
        "strengths",
        "leadership",
    ),
}
_HEADINGS = {alias: section for section, aliases in SECTION_ALIASES.items() for alias in aliases}


def _heading(line: str) -> str | None:
    key = re.sub(r"\s+", " ", re.sub(r"[^a-z& ]", "", line.lower())).strip()
    return _HEADINGS.get(key) if key and len(key.split()) <= 5 else None


# ---------- text helpers ----------

# Bullet glyphs, including the private-use code points Symbol/Wingdings fonts produce in PDFs.
_BULLET = re.compile(r"^\s*(?:[•●▪◦‣∙·○■□➢➤►✓✔❖\-–—*-]|\d{1,2}[.)](?=\s))\s*")
_END_PUNCT = (".", "!", "?", ";", ":")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _join(a: str, b: str) -> str:
    """Join a line that wrapped: "LLM-" + "based" -> "LLM-based"."""
    if a.endswith(("-", "/")) and not a.endswith((" -", " /")):
        return a + b
    return f"{a} {b}"


def _strip_bullet(line: str) -> tuple[bool, str]:
    m = _BULLET.match(line)
    return (True, _clean(line[m.end() :])) if m else (False, _clean(line))


# ---------- dates ----------

_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1
    )
}
_DATE = (
    rf"(?:{_MONTH}\.?,?\s*'?\d{{4}}|{_MONTH}\.?\s*'\d{{2}}|\d{{1,2}}\s*[/.-]\s*\d{{4}}"
    rf"|\d{{4}}\s*[/.-]\s*\d{{1,2}}(?!\d)|(?:19|20)\d{{2}})"
)
_PRESENT = r"(?:present|current|currently|now|today|till date|till now|to date|ongoing)"
_RANGE = re.compile(
    rf"\(?(?<![\w])(?P<start>{_DATE})\s*(?:-|–|—|to|till|until)\s*(?P<end>{_DATE}|{_PRESENT})(?![\w])\)?",
    re.I,
)
_SINGLE = re.compile(rf"\(?(?<![\w])(?P<d>{_DATE})(?![\w])\)?", re.I)


def _norm_date(s: str) -> str | None:
    """'Feb 2026' -> '2026-02', '03/2019' -> '2019-03', '2020' -> '2020'. None if not a real date."""
    s = s.strip().lower().rstrip(".")
    year: int
    month: int | None = None
    if m := re.match(rf"({_MONTH})\.?,?\s*'?(\d{{2,4}})$", s):
        month, year = _MONTHS[m[1][:3]], int(m[2])
        if year < 100:
            year += 2000 if year <= date.today().year % 100 else 1900
    elif m := re.match(r"(\d{1,2})\s*[/.-]\s*(\d{4})$", s):
        month, year = int(m[1]), int(m[2])
    elif m := re.match(r"(\d{4})\s*[/.-]\s*(\d{1,2})$", s):
        year, month = int(m[1]), int(m[2])
    elif m := re.match(r"(\d{4})$", s):
        year = int(m[1])
    else:
        return None
    if not 1950 <= year <= 2100 or (month is not None and not 1 <= month <= 12):
        return None
    return f"{year:04d}-{month:02d}" if month else f"{year:04d}"


@dataclass
class _Dates:
    start: str | None = None
    end: str | None = None
    current: bool = False


def _take_range(line: str) -> tuple[_Dates | None, str]:
    """Find a date range; return it and the line without it."""
    for m in _RANGE.finditer(line):
        start = _norm_date(m["start"])
        present = re.fullmatch(_PRESENT, m["end"].strip(), re.I) is not None
        end = None if present else _norm_date(m["end"])
        if start and (present or end):
            return _Dates(start, end, present), _tidy(line[: m.start()] + " " + line[m.end() :])
    return None, line


def _take_date(line: str) -> tuple[str | None, str]:
    for m in _SINGLE.finditer(line):
        if d := _norm_date(m["d"]):
            return d, _tidy(line[: m.start()] + " " + line[m.end() :])
    return None, line


def _tidy(s: str) -> str:
    """Drop separators left dangling after removing a date or URL."""
    s = _clean(s)
    s = re.sub(r"\(\s*\)", "", s)
    return _clean(re.sub(r"^[\s|,–—-]+|[\s|,–—:-]+$", "", s))


def _months(d: str, *, end: bool) -> int:
    y, _, m = d.partition("-")
    return int(y) * 12 + (int(m) if m else (12 if end else 1))


# ---------- contact ----------

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_URL = re.compile(
    r"(?:https?://|www\.)[^\s|,;<>()]+|\b(?:linkedin\.com|github\.com|gitlab\.com)/[^\s|,;<>()]+", re.I
)
_LINK_LABELS = (
    ("linkedin.com", "LinkedIn"),
    ("github.com", "GitHub"),
    ("gitlab.com", "GitLab"),
    ("leetcode.com", "LeetCode"),
    ("medium.com", "Medium"),
    ("kaggle.com", "Kaggle"),
    ("stackoverflow.com", "Stack Overflow"),
    ("behance.net", "Behance"),
    ("dribbble.com", "Dribbble"),
    ("twitter.com", "Twitter"),
    ("x.com", "X"),
)
_LINK_WORDS = re.compile(r"^(linkedin|github|gitlab|portfolio|website|blog|leetcode|twitter|medium)$", re.I)


def _norm_url(url: str) -> str:
    url = url.strip().rstrip(".,;")
    return url if re.match(r"https?://", url, re.I) else f"https://{url}"


def _link(url: str) -> PLink:
    host = (urlparse(url).hostname or "").lower()
    label = next((lbl for dom, lbl in _LINK_LABELS if host == dom or host.endswith(f".{dom}")), "Website")
    return PLink(label=label, url=url)


# ---------- experience and projects ----------

_TITLE_WORDS = re.compile(
    r"\b(developer|engineer|engineering|manager|analyst|intern|internship|designer|consultant|lead|architect"
    r"|scientist|specialist|administrator|officer|associate|director|head|executive|programmer|tester|qa|sde"
    r"|sre|devops|founder|co-founder|cto|ceo|vp|president|coordinator|trainee|fellow|researcher|assistant"
    r"|technician|representative|accountant|writer|editor|teacher|professor|lecturer|instructor)\b",
    re.I,
)
_ORG_WORDS = re.compile(
    r"\b(pvt|private|ltd|limited|inc|llc|llp|corp|corporation|company|co|technologies|technology|solutions"
    r"|labs|systems|software|services|group|gmbh|university|college|institute)\b",
    re.I,
)
_HEAD_SEP = re.compile(r"\s+(?:\||–|—|-|at|@)\s+")


def _looks_like_location(s: str) -> bool:
    words = s.split()
    return (
        0 < len(words) <= 4
        and re.fullmatch(r"[A-Za-zÀ-ÿ .'-]+", s) is not None
        and not _TITLE_WORDS.search(s)
        and not _ORG_WORDS.search(s)
        and all(w[0].isupper() for w in words if w[0].isalpha())
    )


def _title_like(line: str) -> bool:
    words = line.split()
    caps = sum(1 for w in words if w[0].isupper() or w[0].isdigit())
    return len(words) <= 8 and "," not in line and not line.endswith(_END_PUNCT) and caps >= 0.6 * len(words)


@dataclass
class _Entry:
    head: list[str] = field(default_factory=list)
    dates: _Dates | None = None
    bullets: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)


def _entries(lines: list[str]) -> list[_Entry]:
    """Group a section into entries: header lines (title, company, dates) followed by bullets."""
    out: list[_Entry] = []
    cur: _Entry | None = None

    def new() -> _Entry:
        nonlocal cur
        cur = _Entry()
        out.append(cur)
        return cur

    for raw in lines:
        is_bullet, line = _strip_bullet(raw)
        if not line:
            continue  # a bullet glyph on its own line
        urls = [_norm_url(u) for u in _URL.findall(line)]
        if is_bullet:
            (cur or new()).bullets.append(line)
            continue
        dates, rest = _take_range(line)
        if dates:
            # A dated line starts a new entry, unless it completes a header that has no dates yet.
            e = cur if cur and not cur.bullets and cur.dates is None else new()
            e.dates = dates
            if rest:
                e.head.append(rest)
            e.urls += urls
            continue
        if cur and cur.bullets:
            prev = cur.bullets[-1]
            unfinished = not prev.endswith(_END_PUNCT)
            if line[0].islower() or (unfinished and not _title_like(line)) or line.endswith("."):
                cur.bullets[-1] = _join(prev, line)
                continue
            new()
        elif cur is None:
            new()
        assert cur is not None
        if len(cur.head) < 3 and len(line.split()) <= 14 and not line.endswith("."):
            cur.head.append(line)
            cur.urls += urls
        else:
            cur.bullets.append(line)  # a paragraph-style description instead of bullets
    return [e for e in out if e.head or e.bullets]


def _split_head(head: list[str]) -> list[str]:
    parts: list[str] = []
    for line in head:
        line = _tidy(_URL.sub("", line))
        parts += [p.strip() for p in _HEAD_SEP.split(line) if p.strip()]
    return parts


def _role(e: _Entry) -> tuple[str, str, str | None]:
    """(title, company, location) from header lines like "Backend Developer - Acme Pvt Ltd, Pune"."""
    parts = _split_head(e.head)
    if not parts:
        return "", "", None
    title_i = next((i for i, p in enumerate(parts) if _TITLE_WORDS.search(p) and not _ORG_WORDS.search(p)), 0)
    title = parts.pop(title_i)
    company = parts.pop(0) if parts else ""
    location = next((p for p in parts if _looks_like_location(p)), None)
    if location is None:
        for which in ("company", "title"):
            value = company if which == "company" else title
            head, sep, tail = value.rpartition(", ")
            if sep and head and _looks_like_location(tail):
                location = tail
                if which == "company":
                    company = head
                else:
                    title = head
                break
    return title, company, location


def _skills_in(texts: list[str], skills: list[str]) -> list[str]:
    """Skills from the Skills section that a role or project's own text mentions."""
    blob = " ".join(texts)
    found = []
    for name in skills:
        base = name.split("(")[0].strip()
        if not base:
            continue
        # Also match common short forms: "React" for "React.js", "LLM" for "LLMs".
        variants = {base, re.sub(r"\.?js$", "", base, flags=re.I)}
        if base.endswith("s") and base[:-1].isupper():
            variants.add(base[:-1])
        for v in variants:
            flags = 0 if len(v) <= 2 else re.I  # "Go", "R", "C" only as written
            if v and re.search(rf"(?<![\w]){re.escape(v)}(?![\w])", blob, flags):
                found.append(base)
                break
    return list(dict.fromkeys(found))


# ---------- skills ----------


def _split_items(text: str) -> list[str]:
    """Split on , ; | • but not inside parentheses: "AWS (Lambda, S3), Docker" -> 2 items."""
    items, buf, depth = [], "", 0
    for ch in text:
        depth += (ch in "([") - (ch in ")]")
        if depth <= 0 and ch in ",;|•·":
            items.append(buf)
            buf, depth = "", 0
        else:
            buf += ch
    items.append(buf)
    out = []
    for item in items:
        item = re.sub(r"^(?:and|&)\s+", "", _clean(item)).rstrip(".")
        if item and len(item) <= 60:
            out.append(item)
    return out


def _skills(lines: list[str]) -> list[PSkill]:
    found: dict[str, PSkill] = {}
    category: str | None = None
    prev_open = False
    for raw in lines:
        _, line = _strip_bullet(raw)
        if not line:
            continue
        m = re.match(r"^([^:,]{2,40}):\s*(.*)$", line)
        if m:
            category, text = _clean(m[1]), m[2]
        else:
            category, text = (category if prev_open else None), line
        prev_open = line.endswith(",")
        for name in _split_items(text):
            found.setdefault(name.lower(), PSkill(name=name, category=category))
    return list(found.values())


# ---------- education and certifications ----------

_DEGREE = re.compile(
    r"\b(bachelor|master|doctor|b\.?\s?tech|m\.?\s?tech|b\.?\s?sc|m\.?\s?sc|bca|mca|mba|bba|b\.?\s?com|m\.?\s?com"
    r"|ph\.?\s?d|diploma|associate degree|high school|higher secondary|senior secondary|secondary school"
    r"|class (?:x|xii|10|12)|ssc|hsc|sslc|puc|pre-university|a-levels|llb|mbbs"
    r"|b\.\s?[aes]\.?|m\.\s?[aes]\.?)(?![\w])",
    re.I,
)
_INSTITUTION = re.compile(
    r"\b(university|college|institute|school|academy|iit|nit|iiit|polytechnic|vidyalaya|campus)\b", re.I
)
_GRADE = re.compile(
    r"\(?\b(?:cgpa|gpa|cpi|sgpa|percentage|grade|score)\b\s*[:\-]?\s*[\d.]+\s*(?:/\s*[\d.]+)?\)?"
    r"|\(?\b\d{1,2}(?:\.\d+)?\s?%\)?",
    re.I,
)


@dataclass
class _Edu:
    degree: str | None = None
    institution: str | None = None
    dates: _Dates | None = None
    year: str | None = None
    grade: str | None = None


def _education(lines: list[str]) -> list[PEducation]:
    out: list[_Edu] = []
    cur: _Edu | None = None
    for raw in lines:
        _, line = _strip_bullet(raw)
        if not line:
            continue
        dates, line = _take_range(line)
        year = None
        if not dates:
            year, line = _take_date(line)
        grade = None
        if g := _GRADE.search(line):
            grade = _clean(g.group(0).strip("()"))
            line = _tidy(line[: g.start()] + " " + line[g.end() :])
        is_degree = bool(line and _DEGREE.search(line))
        is_inst = bool(line and _INSTITUTION.search(line)) and not is_degree
        if cur is None or (is_degree and cur.degree) or (is_inst and cur.institution):
            cur = _Edu()
            out.append(cur)
        if is_degree and _INSTITUTION.search(line):
            # "B.Tech in CS, IIT Bombay" on one line: split at the institution part.
            parts = [p.strip() for p in re.split(r",\s+|\s+[|–—-]\s+", line) if p.strip()]
            inst_i = next(
                (i for i, p in enumerate(parts) if _INSTITUTION.search(p) and not _DEGREE.search(p)), None
            )
            if inst_i:
                cur.degree = cur.degree or ", ".join(parts[:inst_i])
                cur.institution = cur.institution or ", ".join(parts[inst_i:])
                line = ""
        if line:
            if is_degree and not cur.degree:
                cur.degree = line
            elif not cur.institution and (is_inst or cur.degree):
                cur.institution = line
            elif not cur.degree:
                cur.degree = line
        cur.dates = cur.dates or dates
        cur.year = cur.year or year
        cur.grade = cur.grade or grade

    result = []
    for e in out:
        if not (e.degree or e.institution):
            continue
        degree, field_ = e.degree, None
        if degree:
            head, sep, tail = degree.partition(" in ")
            if not sep:
                head, sep, tail = degree.partition(" - ")
            if sep and head and tail:
                degree, field_ = head.strip(), tail.strip()
        result.append(
            PEducation(
                institution=e.institution or "",
                degree=degree,
                field=field_,
                start=e.dates.start if e.dates else None,
                end=(e.dates.end if e.dates else None) or e.year,
                grade=e.grade,
            )
        )
    return result


def _certifications(lines: list[str]) -> list[PCertification]:
    items: list[str] = []
    for raw in lines:
        is_bullet, line = _strip_bullet(raw)
        if not line:
            continue
        if items and not is_bullet and (line[0].islower() or items[-1].endswith(("-", ",", "&", "/"))):
            items[-1] = _join(items[-1], line)
        else:
            items.append(line)
    out = []
    for item in items:
        when, text = _take_date(item)
        m = re.search(r"\s+(?:[|–—-]|by|from)\s+", text)
        name, issuer = (text[: m.start()], text[m.end() :]) if m else (text, "")
        name = _tidy(name)
        if name:
            out.append(PCertification(name=name, issuer=_tidy(issuer) or None, date=when))
    return out


# ---------- whole resume ----------


def read_resume(text: str, links: list[str] | None = None, *, today: date | None = None) -> ParsedResume:
    today = today or date.today()
    lines = [ln.rstrip() for ln in text.replace("\r", "\n").split("\n")]

    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw in lines:
        stripped = _clean(raw)
        if not stripped:
            continue
        section = _heading(stripped)
        inline = None
        if section is None and (m := re.match(r"^([A-Za-z &]{3,40}):\s*(\S.*)$", stripped)):
            # "Skills: Python, Go" on one line. Inside Skills, "Languages: Go" is a category.
            section = _heading(m[1]) if current != "skills" else None
            inline = m[2] if section else None
            if section == current:
                section, inline = None, None
        if current == "skills" and section == "other" and stripped.lower().rstrip(":") == "languages":
            section = None  # a "Languages" sub-heading in Skills means programming languages
        if section:
            current = section
            sections.setdefault(current, [])
            if inline:
                sections[current].append(inline)
            continue
        sections.setdefault(current, []).append(raw)

    contact = _contact(sections["header"], links or [], text)
    skills = _skills(sections.get("skills", []))
    skill_names = [s.name for s in skills]

    experience = []
    for e in _entries(sections.get("experience", [])):
        title, company, location = _role(e)
        d = e.dates or _Dates()
        experience.append(
            PExperience(
                title=title,
                company=company,
                location=location,
                start=d.start,
                end=d.end,
                current=d.current,
                bullets=e.bullets,
                skills=_skills_in([*e.head, *e.bullets], skill_names),
            )
        )

    projects = []
    for e in _entries(sections.get("projects", [])):
        parts = _split_head(e.head)
        name = parts[0] if parts else (e.bullets[0][:80] if e.bullets else "")
        tech = [s for p in parts[1:] for s in _split_items(p) if "," in p]
        bullets = []
        for b in e.bullets:
            if m := re.match(
                r"^(?:tech(?:nologies|nology)?(?: stack| used)?|tools|stack|built with)\s*:\s*(.+)$", b, re.I
            ):
                tech += _split_items(m[1])
            else:
                bullets.append(b)
        projects.append(
            PProject(
                name=name,
                url=e.urls[0] if e.urls else None,
                bullets=bullets,
                skills=list(dict.fromkeys(tech + _skills_in([*e.head, *bullets], skill_names))),
            )
        )
    project_urls = {p.url for p in projects if p.url}
    contact.links = [ln for ln in contact.links if ln.url not in project_urls]

    summary_lines = [_strip_bullet(raw)[1] for raw in sections.get("summary", [])]
    summary = _clean(" ".join(x for x in summary_lines if x)) or None
    if summary:
        summary = re.sub(r"(\w)- (\w)", r"\1-\2", summary)  # "AI- powered" from a wrapped line

    return ParsedResume(
        contact=contact,
        summary=summary,
        skills=skills,
        experience=experience,
        projects=projects,
        education=_education(sections.get("education", [])),
        certifications=_certifications(sections.get("certifications", [])),
        total_years_experience=_total_years(summary, experience, today),
    )


def _contact(header: list[str], links: list[str], full_text: str) -> PContact:
    lines = [_clean(x) for x in header if _clean(x)]
    name = None
    for line in lines[:4]:
        if (
            not _EMAIL.search(line)
            and not _URL.search(line)
            and not re.search(r"\d", line)
            and 1 <= len(line.split()) <= 5
            and len(line) <= 60
            and "|" not in line
        ):
            name = line.title() if line.isupper() and len(line) > 3 else line
            break

    email = m.group(0) if (m := _EMAIL.search(full_text)) else None
    phone = None
    for line in lines:
        for m in _PHONE.finditer(line):
            digits = re.sub(r"\D", "", m.group(0))
            if 8 <= len(digits) <= 15 and not _RANGE.search(m.group(0)):
                phone = _clean(m.group(0))
                break
        if phone:
            break

    location = None
    for line in lines:
        if not (_EMAIL.search(line) or _PHONE.search(line) or "|" in line):
            continue
        for token in re.split(r"\s*[|•·●▪]\s*|\s{2,}", line):
            token = re.sub(r"^(?:location|address)\s*:\s*", "", token.strip(), flags=re.I)
            if (
                token
                and token != name
                and not _EMAIL.search(token)
                and not _PHONE.search(token)
                and not _URL.search(token)
                and not _LINK_WORDS.match(token)
                and not _TITLE_WORDS.search(token)
                and len(token.split(",")) <= 3
                and re.fullmatch(r"[A-Za-zÀ-ÿ ,.'-]+", token)
                and len(token.split()) <= 5
            ):
                location = token
                break
        if location:
            break

    urls = [_norm_url(u) for u in links if not u.lower().startswith(("mailto:", "tel:"))]
    urls += [_norm_url(u) for line in lines for u in _URL.findall(line)]
    seen: set[str] = set()
    unique = []
    for u in urls:
        key = u.lower().rstrip("/")
        if key not in seen:
            seen.add(key)
            unique.append(u)
    return PContact(
        name=name, email=email, phone=phone, location=location, links=[_link(u) for u in unique[:10]]
    )


def _total_years(summary: str | None, experience: list[PExperience], today: date) -> float | None:
    # Prefer the resume's own claim ("2.5 years of experience") over arithmetic on the dates.
    if summary and (m := re.search(r"(\d{1,2}(?:\.\d)?)\+?\s*(?:years|yrs)", summary, re.I)):
        return float(m[1])
    now = today.year * 12 + today.month
    spans = sorted(
        (_months(e.start, end=False), now if e.current or not e.end else _months(e.end, end=True))
        for e in experience
        if e.start
    )
    if not spans:
        return None
    total, (lo, hi) = 0, spans[0]
    for s, t in spans[1:]:
        if s > hi:
            total += hi - lo
            lo, hi = s, t
        else:
            hi = max(hi, t)
    total += hi - lo
    return round(max(total, 1) / 12, 1)
