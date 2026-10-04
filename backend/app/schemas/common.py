from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def clean_str_list(values: list[str], *, max_items: int = 50, max_len: int = 120) -> list[str]:
    """Strip, drop empties, de-duplicate case-insensitively (keeping first spelling), bound sizes."""
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        v = " ".join(str(v).split())
        if not v:
            continue
        if len(v) > max_len:
            raise ValueError(f"item too long (max {max_len} chars): {v[:30]}...")
        key = v.lower()
        if key not in seen:
            seen.add(key)
            out.append(v)
    if len(out) > max_items:
        raise ValueError(f"too many items (max {max_items})")
    return out
