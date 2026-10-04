"""Skill name normalization. Built-in aliases are merged with rows from `skill_aliases`."""

from __future__ import annotations

import re

BUILTIN_ALIASES: dict[str, str] = {
    "js": "javascript",
    "ecmascript": "javascript",
    "es6": "javascript",
    "ts": "typescript",
    "reactjs": "react",
    "react.js": "react",
    "react js": "react",
    "nextjs": "next.js",
    "next js": "next.js",
    "vuejs": "vue",
    "vue.js": "vue",
    "angularjs": "angular",
    "node": "node.js",
    "nodejs": "node.js",
    "node js": "node.js",
    "expressjs": "express",
    "express.js": "express",
    "py": "python",
    "python3": "python",
    "golang": "go",
    "c sharp": "c#",
    "csharp": "c#",
    "dotnet": ".net",
    "postgres": "postgresql",
    "psql": "postgresql",
    "mongo": "mongodb",
    "k8s": "kubernetes",
    "gcp": "google cloud",
    "google cloud platform": "google cloud",
    "amazon web services": "aws",
    "ms azure": "azure",
    "microsoft azure": "azure",
    "ml": "machine learning",
    "dl": "deep learning",
    "nlp": "natural language processing",
    "llm": "large language models",
    "llms": "large language models",
    "genai": "generative ai",
    "gen ai": "generative ai",
    "sklearn": "scikit-learn",
    "scikit learn": "scikit-learn",
    "tf": "tensorflow",
    "hf": "hugging face",
    "huggingface": "hugging face",
    "tailwindcss": "tailwind css",
    "tailwind": "tailwind css",
    "rest api": "rest",
    "restful": "rest",
    "restful apis": "rest",
    "ci/cd": "ci/cd",
    "cicd": "ci/cd",
    "gh actions": "github actions",
    "fast api": "fastapi",
    "springboot": "spring boot",
    "rag": "retrieval-augmented generation",
}

_WS = re.compile(r"\s+")


def basic_norm(name: str) -> str:
    return _WS.sub(" ", name.strip().lower()).strip(" .,;:")


def normalize_skill(name: str, extra_aliases: dict[str, str] | None = None) -> str:
    n = basic_norm(name)
    if extra_aliases and n in extra_aliases:
        return extra_aliases[n]
    return BUILTIN_ALIASES.get(n, n)


def normalize_skills(names: list[str], extra_aliases: dict[str, str] | None = None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        n = normalize_skill(name, extra_aliases)
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out
