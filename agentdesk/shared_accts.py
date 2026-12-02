"""Shared accounts: the accounts the gateway lists in <DATA>/shared-accounts.json, merged into core's account lookups.

core imports this module only inside functions (this module imports core at the top)."""
from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path

from . import core

try:
    import fcntl
except ImportError:  # Windows: no lock
    fcntl = None

_CACHE: dict[str, tuple[int, int, dict]] = {}


def path() -> Path:
    return core.DATA / "shared-accounts.json"


def load() -> dict:
    p = path()
    try:
        st = p.stat()
    except OSError:
        return {}
    key = (st.st_mtime_ns, st.st_size)
    hit = _CACHE.get(str(p))
    if hit and hit[:2] == key:
        return hit[2]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    _CACHE[str(p)] = (key[0], key[1], data)
    return data


def user() -> str:
    return str(load().get("user") or "")


def state_dir() -> Path | None:
    d = load().get("state_dir")
    if not d:
        return None
    p = Path(str(d))
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return p if os.access(p, os.W_OK) else None


def _raw() -> list[dict]:
    accts = load().get("accounts")
    return [a for a in accts if isinstance(a, dict) and a.get("name")] if isinstance(accts, list) else []


def accounts() -> list[dict]:
    return [{**a, "shared": True} for a in _raw()]


def _personal_names() -> set:
    return {a.get("name") for a in core.settings().get("accounts", [])}


def is_shared(name) -> bool:
    return any(a.get("name") == name for a in _raw()) and name not in _personal_names()


def limit_usd(name) -> float | None:
    a = next((a for a in _raw() if a.get("name") == name), None)
    if a is None:
        return None
    try:
        v = a.get("user_limit_usd")
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _safe(name) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(name))


def _file(name) -> Path | None:
    d = state_dir()
    return None if d is None else d / f"{_safe(name)}.json"


def read_state(name) -> dict:
    f = _file(name)
    if f is None:
        return {}
    s = core.read_json(f, {})
    return s if isinstance(s, dict) else {}


def update_state(name, fn) -> dict:
    """Read-modify-write the state under an exclusive lock. fn(state) may mutate and return None, or return the new state."""
    f = _file(name)
    if f is None:
        s = {}
        r = fn(s)
        return r if isinstance(r, dict) else s
    with contextlib.ExitStack() as stack:
        if fcntl is not None:
            lk = stack.enter_context(open(f.with_name(f"{_safe(name)}.lock"), "a"))
            fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        s = read_state(name)
        r = fn(s)
        if isinstance(r, dict):
            s = r
        core.write_json(f, s, indent=2)
    return s


BALANCE_KEYS = ("name", "provider", "available", "currency", "total", "fetched_at", "error")


def read_balance(name) -> dict | None:
    """The provider balance the gateway last fetched for a shared account (<state_dir>/<name>.balance.json), or None."""
    d = state_dir()
    if d is None:
        return None
    try:  # not core.read_json: that would quarantine (rename) a file the gateway owns
        b = json.loads((d / f"{_safe(name)}.balance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(b, dict):
        return None
    return {k: b.get(k) for k in BALANCE_KEYS}
