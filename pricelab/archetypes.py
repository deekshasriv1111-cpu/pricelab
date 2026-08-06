"""Feature archetypes: the token shape of a feature, loaded from YAML."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_ARCHETYPES_PATH = Path(__file__).resolve().parent.parent / "data" / "archetypes.yaml"


@dataclass(frozen=True)
class Archetype:
    id: str
    name: str
    input_tokens: float
    output_tokens: float
    cacheable_share: float
    retry_rate: float
    requests_per_user_month: float
    assumption: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cacheable_share": self.cacheable_share,
            "retry_rate": self.retry_rate,
            "requests_per_user_month": self.requests_per_user_month,
            "assumption": " ".join(self.assumption.split()),
        }


def load_archetypes(path: str | Path | None = None) -> dict[str, Archetype]:
    raw = yaml.safe_load(Path(path or DEFAULT_ARCHETYPES_PATH).read_text())
    out: dict[str, Archetype] = {}
    for entry in raw["archetypes"]:
        arch = Archetype(**entry)
        if not 0.0 <= arch.cacheable_share <= 1.0:
            raise ValueError(f"{arch.id}: cacheable_share must be in [0, 1]")
        if arch.retry_rate < 0:
            raise ValueError(f"{arch.id}: retry_rate must be >= 0")
        out[arch.id] = arch
    return out


def get_archetype(archetype_id: str, path: str | Path | None = None) -> Archetype:
    archetypes = load_archetypes(path)
    if archetype_id not in archetypes:
        raise SystemExit(
            f"unknown archetype '{archetype_id}' (known: {', '.join(sorted(archetypes))})"
        )
    return archetypes[archetype_id]
