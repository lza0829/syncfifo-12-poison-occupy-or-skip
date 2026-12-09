"""Active poison-discipline resolution: env > marker file > default.

Mirrors the sibling ``policy.py`` convention, trimmed to this task. The
discipline is a *flippable* write-side choice; the marker file
``harness/policies/active`` records which one the console should present as
current. The choice never changes the stimulus — only how a bad byte is handled.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY_DIR = ROOT / "harness" / "policies"
ACTIVE = POLICY_DIR / "active"

POISON_OCCUPY = "poison_occupy"
POISON_SKIP = "poison_skip"
DEFAULT = POISON_OCCUPY

ALIASES = {
    "poison_occupy": POISON_OCCUPY,
    "occupy": POISON_OCCUPY,
    "poison_skip": POISON_SKIP,
    "skip": POISON_SKIP,
    "0": POISON_OCCUPY,
    "1": POISON_SKIP,
    "占位": POISON_OCCUPY,
    "占位毒丸": POISON_OCCUPY,
    "跳槽": POISON_SKIP,
    "跳槽不占": POISON_SKIP,
}


def normalize(name: str | None) -> str | None:
    if not name:
        return None
    return ALIASES.get(name.strip().lower()) or ALIASES.get(name.strip())


def active_policy() -> str:
    import os

    env = normalize(os.environ.get("POL_POLICY"))
    if env:
        return env
    if ACTIVE.is_file():
        got = normalize(ACTIVE.read_text(encoding="utf-8"))
        if got:
            return got
    return DEFAULT


def set_active(policy: str) -> str:
    got = normalize(policy)
    if not got:
        raise ValueError(f"未知处置纪律：{policy!r}")
    POLICY_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE.write_text(got + "\n", encoding="utf-8")
    return got


def pol_id(policy: str) -> int:
    return 1 if normalize(policy) == POISON_SKIP else 0


def other(policy: str) -> str:
    return POISON_OCCUPY if normalize(policy) == POISON_SKIP else POISON_SKIP
