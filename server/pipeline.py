"""Which pipeline writes a statement: Sage (Hirtz, Jafarrahmani et al., arXiv:2609.35790), the default, or the Formaliser
as it was. One choice for the whole installation, made in the gear and in force from the next formalisation;
`config/formaliser.toml`, which git ignores, as config/spending.toml is.

Sage is the default on the author's judgement: blind, the author preferred Sage's statement in all 7 claims of a bench
where there was a choice. The Formaliser stays a choice: it is 10 to 40 times faster, and it may be the better pipeline
with a stronger model, which is still to be measured."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHOICES = ("sage", "standard")
DEFAULT = "sage"
LABELS = {"sage": "Sage (Hirtz, Jafarrahmani et al., arXiv:2609.35790)", "standard": "the Formaliser (faster, one call)"}


def path() -> Path:
    return Path(os.environ.get("FORMALISER_FILE") or ROOT / "config" / "formaliser.toml")


def load() -> str:
    try:
        got = tomllib.loads(path().read_text()).get("pipeline")
    except (OSError, ValueError):
        return DEFAULT
    return got if got in CHOICES else DEFAULT


def save(choice: str) -> str:
    if choice not in CHOICES:
        raise ValueError(f"pipeline is one of {', '.join(CHOICES)}")
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'# the statement stage, chosen in the gear (server/pipeline.py)\npipeline = "{choice}"\n')
    return choice
