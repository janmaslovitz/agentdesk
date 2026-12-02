"""Routing: which account a call runs on. Pure decisions on top of acctmgr (no SDK calls), so it can be unit-tested.

Settings: an optional [routing] table in settings.toml with `policy` (see POLICIES; missing or unknown = "fixed",
the legacy behaviour), `min_strength` (tier/role -> weakest acceptable account strength) and `fallback` (whether a
pinned account may be replaced while it is unavailable)."""

from __future__ import annotations

import datetime as dt
import logging
import tomllib
from dataclasses import dataclass, field

from . import acctmgr, core

POLICIES = ("fixed", "cheapest-capable", "prefer-claude", "prefer-cheap")
MIN_STRENGTH = {"mechanical": "weak", "standard": "standard", "hard": "strong", "router": "weak",
                "reviewer": "standard", "architect": "strong", "memory": "weak", "coworker": "standard"}
LEGACY_REASON = "no available account; using the configured one"

_log = logging.getLogger(__name__)
_warned: set[str] = set()


@dataclass
class Decision:
    account: dict
    name: str
    role: str
    tier: str | None
    model: str | None
    resolved_model: str | None
    policy: str
    pinned: bool
    reason: str
    candidates: list[str] = field(default_factory=list)
    tried: list[str] = field(default_factory=list)
    project: str | None = None  # the project's slug, for the decisions log


# ----------------------------------------------------------------------------- settings

def _cfg() -> dict:
    r = core.settings().get("routing")
    return r if isinstance(r, dict) else {}


def policy() -> str:
    v = _cfg().get("policy")
    if v is None or v in POLICIES:
        return v or "fixed"
    if str(v) not in _warned:
        _warned.add(str(v))
        _log.warning("settings: unknown routing policy %r; using 'fixed'", v)
    return "fixed"


def min_strength(key: str | None) -> str:
    table = _cfg().get("min_strength")
    table = table if isinstance(table, dict) else {}
    v = table.get(key) if key else None
    if v in acctmgr.STRENGTHS:
        return v
    return MIN_STRENGTH.get(key or "", "weak")


def fallback_allowed() -> bool:
    return bool(_cfg().get("fallback", True))


# ----------------------------------------------------------------------------- choice

def _serves(acct: dict, model: str | None) -> bool:
    return model is None or acctmgr.serves(acct, model)


def _strong_enough(acct: dict, need: str) -> bool:
    return acctmgr.STRENGTHS.index(acctmgr.strength(acct)) >= acctmgr.STRENGTHS.index(need)


def _price_key(acct: dict, model: str | None, idx: int):
    pr = acctmgr.price(acct, model or "sonnet")
    return (pr is None, pr if pr is not None else 0.0, idx)


def _ordered(pol: str, accts: list[dict], model: str | None, need: str) -> list[dict]:
    idx = {id(a): n for n, a in enumerate(accts)}
    if pol == "prefer-cheap":
        return sorted(accts, key=lambda a: (not (core.is_custom(a) or acctmgr.price(a, model or "sonnet") is not None),
                                            *_price_key(a, model, idx[id(a)])))
    strong = [a for a in accts if _strong_enough(a, need)]
    if pol == "prefer-claude":
        return sorted(strong, key=lambda a: (core.is_custom(a), idx[id(a)]))
    return sorted(strong, key=lambda a: _price_key(a, model, idx[id(a)]))


def choose(p, role: str, *, tier: str | None = None, model: str | None = None, pinned: str = "",
           conservative: bool = False, exclude=(), log=None, now: dt.datetime | None = None) -> Decision:
    pol = policy()
    tried = [str(x) for x in exclude]

    def make(acct: dict, reason: str, cands: list[str]) -> Decision:
        name = str(acct.get("name") or "")
        return Decision(account=acct, name=name, role=role, tier=tier, model=model,
                        resolved_model=core.resolve_model(acct, model), policy=pol,
                        pinned=bool(pinned) and name == pinned, reason=reason, candidates=cands, tried=list(tried),
                        project=getattr(p, "slug", None))

    if pol == "fixed":
        acct = core.role_account(p, pinned, log)
        name = acct.get("name")
        if name and acctmgr.is_shared(name) and acctmgr.health(name, now).get("status") == "user_limit":
            own = p.account
            if own.get("name") != name and acctmgr.is_available(own.get("name"), now):
                reason = f"user limit reached on {name}; using the project's account"
                if log:
                    log(f"routing: {reason}")
                return make(own, reason, [])
            if log:
                log(f"routing: user limit reached on {name}; no other account available, keeping it")
            return make(acct, f"fixed (user limit reached on {name})", [])
        return make(acct, "fixed", [])

    pin = acctmgr.get(pinned) if pinned else None
    if pinned and pin is None and log:
        log(f"settings: unknown account {pinned!r} for a tier or role; choosing by policy {pol}")
    keep = pin if pin is not None else (p.account if conservative else None)
    keep_name = keep.get("name") if keep is not None else None

    def ok(a: dict) -> bool:
        return a.get("name") not in tried and _serves(a, model) and acctmgr.is_available(a.get("name"), now)

    pool = [a for a in acctmgr.accounts() if ok(a) and (acctmgr.auto_ok(a) or a.get("name") == pinned)]
    ordered = _ordered(pol, pool, model, min_strength(tier or role))
    cands = [a.get("name") for a in ordered]

    if keep is not None and ok(keep):
        return make(keep, "pinned" if pin is not None else "conservative: keeping the project's account", cands)
    if keep is not None:
        if pin is not None and not fallback_allowed():
            if keep_name not in tried and _serves(keep, model):
                return make(keep, "pinned (unavailable)", cands)
            return make(core.role_account(p, pinned), LEGACY_REASON, cands)
        rest = [a for a in ordered if a.get("name") != keep_name]
        if rest:
            return make(rest[0], f"{keep_name} unavailable; fallback by {pol}", cands)
    elif ordered:
        return make(ordered[0], f"{pol}: first of {len(ordered)}", cands)
    return make(core.role_account(p, pinned), LEGACY_REASON, cands)


def next_after_failure(p, decision: Decision, error_kind: str, detail: str = "", log=None) -> Decision | None:
    """Mark the account that just failed and choose again without it (and without those tried before)."""
    acctmgr.mark_failed(decision.name, error_kind, detail)
    if decision.policy == "fixed" or policy() == "fixed":
        return None
    excl = [*decision.tried, decision.name]
    pinned = decision.name if decision.pinned else ""
    d = choose(p, decision.role, tier=decision.tier, model=decision.model, pinned=pinned, exclude=excl, log=log)
    if d.reason == LEGACY_REASON or d.name in excl:
        return None
    return d


def log_decision(decision: Decision, log=None, task=None) -> None:
    line = (f"routing: {decision.role}/{decision.tier or '-'} -> {decision.name} ({decision.resolved_model or '-'}) "
            f"policy={decision.policy} reason={decision.reason}")
    if log:
        log(line)
    proj, tid = decision.project, task
    if isinstance(task, dict):
        proj, tid = task.get("project") or proj, task.get("id")
    elif task is not None and not isinstance(task, str):
        tid = getattr(task, "id", str(task))
    acctmgr.record_decision({
        "at": dt.datetime.now().isoformat(timespec="seconds"), "project": proj, "task": tid,
        "role": decision.role, "tier": decision.tier, "account": decision.name, "model": decision.resolved_model,
        "policy": decision.policy, "pinned": decision.pinned, "reason": decision.reason,
        "fallback_from": decision.tried[-1] if decision.tried else None,
    })


# ----------------------------------------------------------------------------- settings editing

def set_policy(value) -> str | None:
    """Write `policy` under [routing] in settings.toml. Returns an error text (and writes nothing) or None."""
    if not isinstance(value, str) or value not in POLICIES:
        return f"unknown routing policy {value!r}; choose one of {', '.join(POLICIES)}"
    path = core.DATA / "settings.toml"
    if not path.exists():
        core.settings()
    text = path.read_text(encoding="utf-8")
    text = core._set_toml_key(text, "routing", "policy", core.toml_str(value))
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return f"settings.toml would not be valid: {e}"
    core.write_atomic(path, text)
    return None
