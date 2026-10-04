"""Offline job-description reading: which skills a job asks for (required vs nice-to-have) and how
many years of experience. No AI: a skill vocabulary plus section headings like "Good to have".

The vocabulary is common tech skills, the user's own skills and the platform's skill tags, so the
match can say both which of the user's skills a job wants and which skills the user is missing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.discovery.parse import experience_from_text
from app.services.profile.skills import BUILTIN_ALIASES, basic_norm, normalize_skill

COMMON_SKILLS = [
    # languages
    "python",
    "java",
    "javascript",
    "typescript",
    "go",
    "rust",
    "c++",
    "c#",
    "kotlin",
    "swift",
    "scala",
    "ruby",
    "php",
    "r",
    "sql",
    "bash",
    "dart",
    "elixir",
    "perl",
    "matlab",
    "objective-c",
    # web and backend
    "react",
    "next.js",
    "vue",
    "angular",
    "svelte",
    "redux",
    "html",
    "css",
    "tailwind css",
    "sass",
    "node.js",
    "express",
    "nestjs",
    "django",
    "flask",
    "fastapi",
    "spring",
    "spring boot",
    "hibernate",
    "dotnet",
    "asp.net",
    "laravel",
    "rails",
    "graphql",
    "rest",
    "grpc",
    "websocket",
    "microservices",
    "jquery",
    "webpack",
    "vite",
    # data
    "postgresql",
    "mysql",
    "mongodb",
    "redis",
    "elasticsearch",
    "cassandra",
    "dynamodb",
    "sqlite",
    "oracle",
    "sql server",
    "kafka",
    "rabbitmq",
    "spark",
    "hadoop",
    "airflow",
    "snowflake",
    "bigquery",
    "dbt",
    "pandas",
    "numpy",
    "tableau",
    "power bi",
    "etl",
    "data modeling",
    # cloud and ops
    "aws",
    "azure",
    "google cloud",
    "docker",
    "kubernetes",
    "terraform",
    "ansible",
    "jenkins",
    "github actions",
    "ci/cd",
    "linux",
    "nginx",
    "prometheus",
    "grafana",
    "lambda",
    "ec2",
    "s3",
    "serverless",
    "helm",
    # ai/ml
    "machine learning",
    "deep learning",
    "natural language processing",
    "computer vision",
    "pytorch",
    "tensorflow",
    "scikit-learn",
    "keras",
    "hugging face",
    "large language models",
    "generative ai",
    "retrieval-augmented generation",
    "langchain",
    "llamaindex",
    "openai",
    "prompt engineering",
    "mlops",
    "vector databases",
    "transformers",
    "fine-tuning",
    # mobile
    "android",
    "ios",
    "react native",
    "flutter",
    # practices and tools
    "git",
    "jira",
    "agile",
    "scrum",
    "tdd",
    "unit testing",
    "selenium",
    "cypress",
    "jest",
    "pytest",
    "system design",
    "data structures",
    "algorithms",
    "oop",
    "design patterns",
    "figma",
]

_NICE_HEADING = re.compile(
    r"\b(nice[- ]to[- ]have|good[- ]to[- ]have|preferred|bonus|desirable|added advantage|plus points?|"
    r"optional|would be a plus|is a plus)\b",
    re.I,
)
_REQ_HEADING = re.compile(
    r"\b(requirements?|required|must[- ]have|qualifications?|what you('ll)? need|skills|you have|"
    r"responsibilities|what you('ll)? do|about the role|key skills)\b",
    re.I,
)
_SENIORITY = re.compile(
    r"\b(intern|junior|jr|associate|senior|sr|lead|principal|staff|head|manager|director)\b", re.I
)


@dataclass
class JDAnalysis:
    required: list[str] = field(default_factory=list)
    nice: list[str] = field(default_factory=list)
    min_years: float | None = None
    max_years: float | None = None
    seniority: str | None = None


# Names that are also everyday words only match their usual capitalisation: "Go", "R".
_CASE_SENSITIVE = {"go": "Go", "r": "R"}


def _pattern(term: str) -> re.Pattern[str]:
    flags = 0 if term in _CASE_SENSITIVE.values() else re.I
    return re.compile(rf"(?<![\w.+#&-]){re.escape(term)}(?![\w+#&]|\.\w)", flags)


def vocabulary(extra: list[str]) -> dict[str, list[re.Pattern[str]]]:
    """canonical skill -> patterns for every spelling we know (canonical, aliases, as listed)."""
    spellings: dict[str, set[str]] = {}
    for name in [*COMMON_SKILLS, *extra]:
        if not name or not name.strip():
            continue
        canon = normalize_skill(name)
        spellings.setdefault(canon, set()).update({canon, basic_norm(name)})
    for alias, canon in BUILTIN_ALIASES.items():
        if canon in spellings and len(alias) > 2 and alias != "node":  # "ts", "py", "node": ambiguous
            spellings[canon].add(alias)
    out: dict[str, list[re.Pattern[str]]] = {}
    for canon, names in spellings.items():
        terms = {n for n in names if len(n) > 1 or n in _CASE_SENSITIVE}
        out[canon] = [_pattern(_CASE_SENSITIVE.get(n, n)) for n in terms]
    return out


def analyse(
    description: str | None, *, title: str = "", tags: list[str] | None = None, known: list[str] | None = None
) -> JDAnalysis:
    """Read the skills and experience a job asks for. `known` adds the user's own skills to the
    vocabulary; `tags` are the platform's skill tags (Naukri), counted as required when they're real
    skills (Naukri also tags domains like "Banking and Finance")."""
    vocab = vocabulary(known or [])
    required: dict[str, None] = {}
    nice: dict[str, None] = {}
    section_nice = False
    min_years = max_years = None

    for raw in (description or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        short = len(line.split()) <= 6
        if short and _NICE_HEADING.search(line):
            section_nice = True
            continue
        if short and _REQ_HEADING.search(line) and line.rstrip(":").strip():
            section_nice = False
        line_nice = section_nice or bool(_NICE_HEADING.search(line))
        if min_years is None and re.search(r"experience|exp\b", line, re.I):
            lo, hi = experience_from_text(line)
            if lo is not None and lo <= 30:
                min_years, max_years = lo, hi
        for canon, patterns in vocab.items():
            if any(p.search(line) for p in patterns):
                (nice if line_nice else required)[canon] = None

    for tag in tags or []:
        if (canon := normalize_skill(tag)) in vocab:
            required[canon] = None
    nice_only = [s for s in nice if s not in required]
    m = _SENIORITY.search(title)
    seniority = {"jr": "junior", "sr": "senior"}.get(m[1].lower(), m[1].lower()) if m else None
    return JDAnalysis(list(required), nice_only, min_years, max_years, seniority)
