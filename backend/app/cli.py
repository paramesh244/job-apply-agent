"""Admin CLI: `python -m app.cli <command>`.

Commands:
  gen-keys        Print fresh JOBPILOT_MASTER_KEY and JWT_SECRET values for .env
  seed            Insert skill aliases and the default resume template (idempotent)
"""

from __future__ import annotations

import asyncio
import secrets
import sys

from sqlalchemy.dialects.postgresql import insert

from app.db import dispose_engine, init_engine, session_factory
from app.models import ResumeTemplate, SkillAlias
from app.security.crypto import generate_master_key
from app.services.profile.skills import BUILTIN_ALIASES


def gen_keys() -> None:
    print(f"JOBPILOT_MASTER_KEY={generate_master_key()}")
    print(f"JWT_SECRET={secrets.token_urlsafe(48)}")


async def seed() -> None:
    init_engine()
    async with session_factory()() as s:
        await s.execute(
            insert(SkillAlias)
            .values([{"alias": a, "canonical": c} for a, c in BUILTIN_ALIASES.items()])
            .on_conflict_do_nothing()
        )
        await s.execute(
            insert(ResumeTemplate)
            .values(name="ATS Classic", template_path="ats_classic.html.j2", is_default=True)
            .on_conflict_do_nothing(index_elements=["name"])
        )
        await s.commit()
    await dispose_engine()
    print("seeded skill aliases and default resume template")


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "gen-keys":
        gen_keys()
    elif cmd == "seed":
        asyncio.run(seed())
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
