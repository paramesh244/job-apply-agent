"""Deterministic checks that a reworded bullet says nothing its cited master bullets don't.

They catch the common ways a rewrite adds facts: a number or currency amount that isn't in the
sources, a skill or tool the sources don't name, and capitalised names (companies, products,
places) that appear from nowhere. They're deliberately strict: a rewording that fails is replaced by
the original master bullet, which is always safe. The LLM judge (see `tailor.judge`) then checks
meaning, which these rules can't.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.services.discovery.jd import vocabulary
from app.services.profile.skills import basic_norm, normalize_skill

Vocab = dict[str, list[re.Pattern[str]]]

_NUMBER = re.compile(r"(?<![A-Za-z])\d+(?:[.,]\d+)*")
_CURRENCY = [
    (re.compile(r"\$|\busd\b|\bdollars?\b", re.I), "USD"),
    (re.compile(r"₹|\brs\.?(?=\s?\d)|\binr\b|\brupees?\b|\blakhs?\b|\bcrores?\b|\blpa\b", re.I), "INR"),
    (re.compile(r"€|\beur(?:os?)?\b", re.I), "EUR"),
    (re.compile(r"£|\bgbp\b|\bpounds? sterling\b", re.I), "GBP"),
]
_QUANTITY = re.compile(r"\d+(?:[.,]\d+)*[A-Za-z]{0,2}")  # 40, 2M, 10x, 5k
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#&']*[A-Za-z0-9+#]|[A-Za-z0-9]")
# Capitalised words that are never a claim on their own.
GENERIC = {
    "api", "apis", "ui", "ux", "ci", "cd", "qa", "sdk", "sdks", "kpi", "kpis", "sla", "slas", "roi", "mvp",
    "poc", "b2b", "b2c", "saas", "etl", "crud", "e2e", "i", "a", "an", "the", "and", "or", "of", "for",
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "january", "february", "march", "april", "june", "july", "august", "september", "october",
    "november", "december", "q1", "q2", "q3", "q4",
}  # fmt: skip


def _num(raw: str) -> str:
    s = raw.replace(",", "")
    try:
        return format(Decimal(s).normalize(), "f")
    except InvalidOperation:
        return s


def numbers(text: str) -> dict[str, str]:
    """normalized value -> how it was written ("1,200" and "1200" are the same number)."""
    return {_num(m[0]): m[0] for m in _NUMBER.finditer(text)}


def currencies(text: str) -> set[str]:
    return {code for pattern, code in _CURRENCY if pattern.search(text)}


def _stem(token: str) -> str:
    t = token.lower()
    t = t[:-2] if t.endswith("'s") else t
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def _notable(token: str, clause_start: bool) -> bool:
    """Looks like a name: capitalised mid-sentence, camelCase or ALLCAPS, letters mixed with digits
    (EC2, S3) or with . + # inside (Node.js, C++)."""
    if token.lower() in GENERIC or _QUANTITY.fullmatch(token):  # numbers are checked on their own
        return False
    strong = (
        any(c.isupper() for c in token[1:])
        or (any(c.isdigit() for c in token) and any(c.isalpha() for c in token))
        or any(c in ".+#&" for c in token)
    )
    return strong or (not clause_start and token[0].isupper())


def _clause_start(before: str) -> bool:
    b = before.rstrip(" \"'“‘")
    return not b or b[-1] in ".;:!?(–—•" or b.endswith(" -")


def _terms(text: str) -> list[str]:
    return [m[0] for m in _TOKEN.finditer(text) if _notable(m[0], _clause_start(text[: m.start()]))]


def skills_in(text: str, vocab: Vocab) -> dict[str, list[tuple[int, int]]]:
    """Skills from the vocabulary named in `text`, with where each appears."""
    found: dict[str, list[tuple[int, int]]] = {}
    for canon, patterns in vocab.items():
        spans = [m.span() for p in patterns for m in p.finditer(text)]
        if spans:
            found[canon] = spans
    return found


def _mask(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for a, b in spans:
        chars[a:b] = " " * (b - a)
    return "".join(chars)


class ClaimChecker:
    def __init__(self, vocab: Vocab):
        self.vocab = vocab

    def problems(self, claim: str, sources: str, extra: str = "") -> list[str]:
        """Why `claim` isn't backed by `sources`; empty when it is. `extra` holds names that may
        appear without being cited (the role's company and title, the project's name)."""
        out: list[str] = []
        backed = f"{sources}\n{extra}"

        source_nums = numbers(backed)
        for value, raw in numbers(claim).items():
            if value not in source_nums:
                out.append(f'The number "{raw}" isn\'t in the bullets it cites')

        missing_cur = currencies(claim) - currencies(backed)
        if missing_cur:
            out.append(
                f"Mentions an amount in {', '.join(sorted(missing_cur))}, which the bullets it cites don't"
            )

        claim_skills = skills_in(claim, self.vocab)
        source_skills = skills_in(backed, self.vocab)
        masked: list[tuple[int, int]] = []
        for canon, spans in claim_skills.items():
            if canon in source_skills:
                masked += spans
            else:
                out.append(
                    f'Mentions "{claim[spans[0][0] : spans[0][1]]}", which the bullets it cites don\'t'
                )
                masked += spans  # reported once, as a skill

        source_tokens = {_stem(t) for t in _TOKEN.findall(backed)}
        source_canon = {normalize_skill(t) for t in _TOKEN.findall(backed)}
        seen: set[str] = set()
        for term in _terms(_mask(claim, masked)):
            key = _stem(term)
            if key in seen or key in source_tokens or normalize_skill(term) in source_canon:
                continue
            seen.add(key)
            out.append(f'Mentions "{term}", which the bullets it cites don\'t')
        return out


def split_skill(name: str) -> list[str]:
    """ "AWS (Lambda, S3)" lists AWS, Lambda and S3."""
    base, _, inner = name.partition("(")
    parts = [base.strip(), *(x.strip(" )") for x in inner.split(","))]
    return [p for p in parts if p]


def build_vocab(names: list[str]) -> Vocab:
    return vocabulary([p for n in names for p in split_skill(n)])


def skill_backed(name: str, listed: set[str], master_text: str, vocab: Vocab) -> bool:
    """A skill may be listed if the master profile lists it, or names it in a bullet or summary."""
    canon = normalize_skill(name)
    if canon in listed:
        return True
    patterns = vocab.get(canon) or [
        re.compile(rf"(?<![\w.+#&-]){re.escape(basic_norm(name))}(?![\w+#&])", re.I)
    ]
    return any(p.search(master_text) for p in patterns)
