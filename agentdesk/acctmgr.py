"""Account manager: every configured account, its capabilities and its live health. Pure Python, no network calls.

Health state lives in data/accounts/health/<name>.json (a subfolder, so data/accounts/<name>.json keeps meaning
"usage readings"). Keys are never read into or written to the state. All times are naive local datetimes."""

from __future__ import annotations

import datetime as dt
import json
import os
import re

from . import core

STRENGTHS = ("weak", "standard", "strong")
ALIASES = ("haiku", "sonnet", "opus")
MAX_DECISIONS = 200
MAX_ERRORS = 10


def _now(now: dt.datetime | None) -> dt.datetime:
    return now if now is not None else dt.datetime.now()


def _iso(t: dt.datetime) -> str:
    return t.isoformat(timespec="seconds")


def _parse(v) -> dt.datetime | None:
    """Epoch seconds (or ms) or an ISO string -> naive local datetime; None if unusable."""
    if v is None or isinstance(v, bool):
        return None
    try:
        if isinstance(v, (int, float)) or re.fullmatch(r"\d+(\.\d+)?", str(v).strip()):
            x = float(v)
            if x > 1e11:
                x /= 1000
            return dt.datetime.fromtimestamp(x)
        t = dt.datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def _routing() -> dict:
    r = core.settings().get("routing")
    return r if isinstance(r, dict) else {}


def _num(key: str, default: float) -> float:
    try:
        return float(_routing().get(key, default))
    except (TypeError, ValueError):
        return default


# ----------------------------------------------------------------------------- accounts and capabilities

def accounts() -> list[dict]:
    return [a for a in (core.settings().get("accounts") or []) if isinstance(a, dict)]


def get(name: str) -> dict | None:
    for a in accounts():
        if a.get("name") == name:
            return a
    return None


def strength(acct: dict) -> str:
    s = acct.get("strength")
    if s in STRENGTHS:
        return s
    return "standard" if core.is_custom(acct) else "strong"


def auto_ok(acct: dict) -> bool:
    return bool(acct.get("auto", True))


def serves(acct: dict, alias: str) -> bool:
    if not core.is_custom(acct):
        return True
    models = acct.get("models") or {}
    if alias in ALIASES:
        return bool(models.get(alias))
    return alias in models.values()


def price(acct: dict, alias: str) -> float | None:
    model = core.resolve_model(acct, alias)
    row = core.price_table().get(model) if model else None
    if not isinstance(row, dict):
        return None
    try:
        return float(row.get("input", 0) or 0) + float(row.get("output", 0) or 0)
    except (TypeError, ValueError):
        return None


def _has_key(acct: dict) -> bool:
    if core.is_custom(acct):
        return core.account_key(acct) != ""
    if acct.get("kind") == "api_key":
        return bool(os.environ.get(acct.get("key_env") or ""))
    return True


def capabilities(acct: dict) -> dict:
    models = {}
    for a in ALIASES:
        models[a] = core.resolve_model(acct, a) if serves(acct, a) else None
    return {"name": acct.get("name"), "kind": acct.get("kind") or "subscription", "strength": strength(acct),
            "auto": auto_ok(acct), "models": models,
            "prices": {a: (price(acct, a) if models[a] else None) for a in ALIASES},
            "has_key": _has_key(acct)}


# ----------------------------------------------------------------------------- errors

_RATE = ("usage limit", "rate limit", "rate_limit", "429", "quota", "credit balance", "too many requests")
_AUTH = ("401", "403", "invalid api key", "invalid x-api-key", "authentication", "not logged in", "oauth token", "unauthorized")
_OVERLOAD = ("overloaded", "529", "503")


def classify_error(exc_or_text) -> str | None:
    text = str(exc_or_text or "").lower()
    for kind, words in (("rate_limit", _RATE), ("auth", _AUTH), ("overload", _OVERLOAD)):
        if any(w in text for w in words):
            return kind
    return None


# ----------------------------------------------------------------------------- persisted state

def _state_path(name: str):
    return core.DATA / "accounts" / "health" / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', str(name))}.json"


def _load(name: str) -> dict:
    s = core.read_json(_state_path(name), {})
    return s if isinstance(s, dict) else {}


def _save(name: str, state: dict) -> None:
    core.write_json(_state_path(name), state, indent=2)


def _readings(name: str) -> list[tuple[dict, dt.datetime]]:
    """The rate-limit readings that say 'exhausted', with their reset time (any reading, future or not, is returned)."""
    out = []
    rl = core.account_usage(name).get("rate_limits") or {}
    if not isinstance(rl, dict):
        return out
    limit = _num("exhaust_at", 0.98)
    for r in rl.values():
        if not isinstance(r, dict):
            continue
        u = r.get("utilization")
        full = str(r.get("status", "")).lower() == "rejected" or (isinstance(u, (int, float)) and u >= limit)
        t = _parse(r.get("resets_at"))
        if full and t is not None:
            out.append((r, t))
    return out


def _exhausted_until(name: str, state: dict, now: dt.datetime) -> tuple[dt.datetime | None, str]:
    best, why = None, ""
    t = _parse(state.get("exhausted_until"))
    if t and t > now:
        best, why = t, state.get("exhausted_reason") or "marked exhausted"
    for _r, t in _readings(name):
        if t > now and (best is None or t > best):
            best, why = t, "usage limit reached"
    return best, why


def health(name: str, now: dt.datetime | None = None) -> dict:
    now = _now(now)
    st = _load(name)
    acct = get(name)
    errors = [e for e in (st.get("errors") or []) if isinstance(e, dict)][-MAX_ERRORS:]
    spent = float((st.get("spent") or {}).get(now.date().isoformat(), 0) or 0)
    status, until, reason = "ok", None, ""
    cool = _parse(st.get("cooldown_until"))
    exh, exh_why = _exhausted_until(name, st, now)
    if acct is not None and not _has_key(acct) and acct.get("kind") in ("custom", "api_key"):
        status, reason = "no_key", "no API key configured"
    elif exh is not None:
        status, until, reason = "exhausted", exh, exh_why
    elif cool is not None and cool > now:
        status = "auth_failed" if st.get("cooldown_kind") == "auth" else "cooldown"
        until, reason = cool, st.get("cooldown_reason") or status
    return {"name": name, "available": status == "ok", "status": status, "until": _iso(until) if until else None,
            "reason": reason, "last_error": errors[-1].get("detail") if errors else None,
            "errors": errors, "spent_usd_today": round(spent, 6)}


def is_available(name: str, now: dt.datetime | None = None) -> bool:
    return health(name, now)["available"]


def available(names=None, now: dt.datetime | None = None) -> list[dict]:
    return [a for a in accounts() if (names is None or a.get("name") in names) and is_available(a.get("name"), now)]


def mark_exhausted(name: str, until: dt.datetime | None = None, reason: str = "", now: dt.datetime | None = None) -> None:
    now = _now(now)
    if until is None:
        future = [t for _r, t in _readings(name) if t > now]
        until = min(future) if future else now + dt.timedelta(minutes=_num("exhausted_default_min", 60))
    st = _load(name)
    st["exhausted_until"] = _iso(until)
    st["exhausted_reason"] = reason or "usage limit reached"
    _save(name, st)


def mark_failed(name: str, kind: str, detail: str = "", now: dt.datetime | None = None) -> None:
    now = _now(now)
    st = _load(name)
    errs = [e for e in (st.get("errors") or []) if isinstance(e, dict)]
    errs.append({"at": _iso(now), "kind": kind, "detail": str(detail)[:500]})
    st["errors"] = errs[-MAX_ERRORS:]
    if kind == "rate_limit":
        _save(name, st)
        mark_exhausted(name, reason=str(detail)[:200] or "rate limit", now=now)
        return
    if kind == "auth":
        st["cooldown_until"] = _iso(now + dt.timedelta(minutes=_num("auth_cooldown_min", 60)))
        st["cooldown_kind"], st["cooldown_reason"] = "auth", "authentication failed"
    elif kind == "overload":
        st["cooldown_until"] = _iso(now + dt.timedelta(seconds=_num("overload_cooldown_s", 120)))
        st["cooldown_kind"], st["cooldown_reason"] = "overload", "provider overloaded"
    _save(name, st)


def mark_ok(name: str) -> None:
    st = _load(name)
    for k in ("cooldown_until", "cooldown_kind", "cooldown_reason"):
        st.pop(k, None)
    _save(name, st)


def report_cost(name: str, usd: float, now: dt.datetime | None = None) -> None:
    day = _now(now).date().isoformat()
    st = _load(name)
    spent = st.get("spent") if isinstance(st.get("spent"), dict) else {}
    spent[day] = round(float(spent.get(day, 0) or 0) + float(usd or 0), 6)
    st["spent"] = dict(sorted(spent.items())[-30:])
    _save(name, st)


# ----------------------------------------------------------------------------- routing decisions log

def _decisions_path():
    return core.DATA / "accounts" / "health" / "decisions.jsonl"


def record_decision(d: dict) -> None:
    p = _decisions_path()
    lines = recent_lines()
    lines.append(json.dumps(d, ensure_ascii=False, default=str))
    _write(p, lines[-MAX_DECISIONS:])


def _write(p, lines: list[str]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    core.write_atomic(p, "\n".join(lines) + "\n")


def recent_lines() -> list[str]:
    try:
        return [ln for ln in _decisions_path().read_text(encoding="utf-8").splitlines() if ln.strip()]
    except (OSError, ValueError):
        return []


def recent_decisions(n: int = 20) -> list:
    out = []
    for ln in reversed(recent_lines()):
        if len(out) >= n:
            break
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out
