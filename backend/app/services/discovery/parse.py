"""Parsing and normalization shared by every source: ages, applicant counts, experience ranges,
dedupe keys, work modes and city matching."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.models.enums import WorkMode
from app.services.discovery.types import Applicants

# ---------- age ----------

_UNIT_HOURS = {"second": 1 / 3600, "minute": 1 / 60, "hour": 1, "day": 24, "week": 168, "month": 720}


def age_from_text(text: str | None) -> tuple[float, float] | None:
    """ "5 hours ago" -> (5, 6); "1 day ago" -> (24, 48); "Just now" -> (0, 1). None if unrecognised.

    The range covers everything the text could mean, so a filter on the minimum never drops a job
    that might still be inside the window."""
    if not text:
        return None
    t = text.strip().lower()
    if re.search(r"\b(just now|just posted|today|few (?:seconds|minutes) ago|moments? ago)\b", t):
        return (0.0, 24.0 if "today" in t else 1.0)
    if re.search(r"\byesterday\b", t):
        return (24.0, 48.0)
    m = re.search(r"(\d+|an?|one)\+?\s*(second|minute|hour|day|week|month)s?\b", t)
    if not m:
        return None
    n = 1 if m[1] in ("a", "an", "one") else int(m[1])
    unit = _UNIT_HOURS[m[2]]
    return (n * unit, (n + 1) * unit)


def age_from_datetime(posted: datetime, now: datetime | None = None) -> tuple[float, float]:
    now = now or datetime.now(UTC)
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=UTC)
    h = max((now - posted).total_seconds() / 3600, 0.0)
    return (h, h)


def age_from_date(day: date, tz: str = "Asia/Kolkata", now: datetime | None = None) -> tuple[float, float]:
    """A posting date without a time: anywhere from the end of that day to its start."""
    zone = ZoneInfo(tz)
    now = (now or datetime.now(UTC)).astimezone(zone)
    start = datetime.combine(day, time.min, zone)
    end = start + timedelta(days=1)
    to_h = lambda dt: max((now - dt).total_seconds() / 3600, 0.0)  # noqa: E731
    return (to_h(end), to_h(start))


def fmt_hours(h: float) -> str:
    if h < 1:
        return "under an hour"
    if h < 48:
        return f"{int(h)} h"
    return f"{int(h // 24)} days"


# ---------- applicants ----------


def applicants_from_text(text: str | None) -> Applicants | None:
    """LinkedIn and Naukri wording -> a range.

    "30 applicants" -> [30, 30]; "Over 200 applicants" -> [201, None];
    "Be among the first 25 applicants" -> [0, 24]; "Under 10 applicants" -> [0, 9]."""
    if not text:
        return None
    t = " ".join(text.split())
    low = t.lower()
    m = re.search(r"(\d[\d,]*)", low)
    if not m:
        return None
    n = int(m[1].replace(",", ""))
    if re.search(r"\b(over|more than)\b", low) or re.search(r"\d\+", low):
        return Applicants(n + 1 if "over" in low or "more than" in low else n, None, t)
    if re.search(r"\b(first|under|less than|fewer than)\b", low):
        return Applicants(0, max(n - 1, 0), t)
    return Applicants(n, n, t)


def applicants_exact(n: int | None, text: str | None = None) -> Applicants | None:
    return None if n is None else Applicants(n, n, text or f"{n} applicant{'' if n == 1 else 's'}")


# ---------- experience ----------


def experience_from_text(text: str | None) -> tuple[float | None, float | None]:
    """ "6-11 Yrs" -> (6, 11); "5+ years" -> (5, None); "Fresher" -> (0, 1)."""
    if not text:
        return (None, None)
    t = text.lower()
    if "fresher" in t or "entry level" in t:
        return (0.0, 1.0)
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*(?:\+\s*)?(?:yrs?|years?)", t):
        return (float(m[1]), float(m[2]))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:yrs?|years?)", t):
        return (float(m[1]), None)
    return (None, None)


# ---------- normalization and dedupe ----------

_COMPANY_SUFFIX = re.compile(
    r"\b(private|pvt|limited|ltd|llp|llc|inc|incorporated|corp|corporation|co|company|gmbh|plc|"
    r"technologies|technology|solutions|services|india|global)\b\.?",
    re.I,
)
_TITLE_NOISE = re.compile(
    r"\(.*?\)|\[.*?\]|[-|–—].*?(?:urgent|immediate|hiring|wfh|remote|walk[- ]?in).*$", re.I
)


def norm_company(name: str) -> str:
    n = _COMPANY_SUFFIX.sub(" ", name.lower())
    return re.sub(r"[^a-z0-9]+", " ", n).strip() or name.strip().lower()


def norm_title(title: str) -> str:
    t = _TITLE_NOISE.sub(" ", title.lower())
    return re.sub(r"[^a-z0-9+#]+", " ", t).strip()


def first_city(location: str | None) -> str:
    if not location:
        return ""
    city = re.split(r"[,/|;]| - ", location)[0]
    return canonical_city(city)


def dedupe_key(company: str, title: str, location: str | None) -> str:
    """The same job posted on several platforms becomes one `jobs` row."""
    return f"{norm_company(company)}|{norm_title(title)}|{first_city(location)}"[:400]


# ---------- location and work mode ----------

_CITY_ALIASES = {
    "bangalore": "bengaluru",
    "bengaluru": "bengaluru",
    "gurgaon": "gurugram",
    "gurugram": "gurugram",
    "bombay": "mumbai",
    "navi mumbai": "mumbai",
    "madras": "chennai",
    "calcutta": "kolkata",
    "new delhi": "delhi",
    "delhi ncr": "delhi",
    "ncr": "delhi",
    "noida": "noida",
    "greater noida": "noida",
    "trivandrum": "thiruvananthapuram",
    "mysore": "mysuru",
    "mangalore": "mangaluru",
    "poona": "pune",
    "cochin": "kochi",
    "vizag": "visakhapatnam",
    "baroda": "vadodara",
}


def canonical_city(name: str) -> str:
    n = re.sub(r"[^a-z ]+", " ", name.lower())
    n = re.sub(r"\b(urban|rural|district|city)\b", " ", n)
    n = " ".join(n.split())
    return _CITY_ALIASES.get(n, n)


def _with_canonical_names(text: str) -> str:
    """Lowercase, letters only, with every known old/alternate city name replaced by its canonical one."""
    t = " ".join(re.sub(r"[^a-z ]+", " ", text.lower()).split())
    for alias, canon in sorted(_CITY_ALIASES.items(), key=lambda kv: -len(kv[0])):
        t = re.sub(rf"\b{re.escape(alias)}\b", canon, t)
    return t


def location_matches(job_location: str | None, wanted: list[str]) -> bool:
    """True if any wanted city is named in the job's location, as a whole word: "Bengaluru East",
    "Greater Bengaluru Area" and "Bangalore Urban" all match Bengaluru; "Navi Mumbai" matches Mumbai."""
    if not job_location:
        return False
    places = _with_canonical_names(job_location)
    return any((city := canonical_city(w)) and re.search(rf"\b{re.escape(city)}\b", places) for w in wanted)


def detect_work_mode(*texts: str | None) -> WorkMode | None:
    blob = " ".join(t for t in texts if t).lower()
    if re.search(r"\bhybrid\b", blob):
        return WorkMode.hybrid
    if re.search(r"\b(remote|work from home|wfh)\b", blob):
        return WorkMode.remote
    if re.search(r"\b(on-?site|in office|work from office|wfo)\b", blob):
        return WorkMode.onsite
    return None


# ---------- descriptions ----------

_BLOCKS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}


def html_to_text(html: str | None) -> str | None:
    """Job description HTML -> readable text: one line per paragraph or list item ("• " for items),
    inline formatting kept inline ("We need <b>Python</b>." stays one line)."""
    if not html:
        return None
    from bs4 import BeautifulSoup
    from bs4.element import NavigableString, Tag

    soup = BeautifulSoup(html, "html.parser")
    for el in soup.find_all(True):
        if not isinstance(el, Tag) or el.name not in _BLOCKS:
            continue
        if el.name == "li":
            el.insert(0, NavigableString("• "))
        el.insert_before(NavigableString("\n"))
        el.insert_after(NavigableString("\n"))
    lines = [" ".join(line.split()) for line in soup.get_text().splitlines()]
    text = "\n".join(line for line in lines if line)
    return text or None
