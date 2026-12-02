"""Server-wide shared accounts: the `[[accounts]]` tables of server.toml.

The gateway validates them (`parse`), tells each instance which ones its user may use through
`<user home>/shared-accounts.json` (`instance_file`; never a key), and puts the key into the instance's environment
as AGENTDESK_SHARED_KEY_<NAME>. The original key variable and the key file never reach an instance.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .admin import BASE_URL, ENV_NAME, MODEL_ID, MODEL_TIERS, SECRET
from .users import ITEM, USERNAME

KINDS = ("custom", "api_key")
STRENGTHS = ("weak", "standard", "strong")
FILE_NAME = "shared-accounts.json"
ENV_PREFIX = "AGENTDESK_SHARED_KEY_"
FIELDS = {"name", "kind", "base_url", "key_env", "key_file", "models", "strength", "auto", "users",
          "user_limit_usd", "user_limits"}


def env_name(name: str) -> str:
    return ENV_PREFIX + re.sub(r"[^A-Z0-9]", "_", name.upper())


def _limit(v, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < 0 or v == float("inf"):
        raise ValueError(f"{what} must be a number >= 0")
    return float(v)


def _one(i: int, a) -> dict:
    if not isinstance(a, dict):
        raise ValueError(f"accounts[{i}] must be a table")
    name = a.get("name")
    if not isinstance(name, str) or not ITEM.fullmatch(name):
        raise ValueError(f"accounts[{i}]: name must be letters, digits, . _ - (up to 80)")
    w = f"account {name!r}"
    unknown = sorted(set(a) - FIELDS)
    if unknown:
        raise ValueError(f"{w}: unknown field {unknown[0]!r}")
    base_url = a.get("base_url", "")
    kind = a.get("kind") or ("custom" if base_url else "")
    if kind == "subscription":
        raise ValueError(f"{w}: a subscription account can't be shared (it belongs to one person's login); "
                         "use kind = \"custom\" or \"api_key\"")
    if kind not in KINDS:
        raise ValueError(f"{w}: kind must be \"custom\" or \"api_key\"")
    key_env = a.get("key_env")
    if not isinstance(key_env, str) or not ENV_NAME.fullmatch(key_env) or SECRET.search(key_env):
        raise ValueError(f"{w}: key_env must be the NAME of the environment variable that holds the key, not the key")
    out: dict = {"name": name, "kind": kind, "key_env": key_env}
    if kind == "custom":
        if not isinstance(base_url, str) or not BASE_URL.fullmatch(base_url) or len(base_url) > 300:
            raise ValueError(f"{w}: base_url must be https://... (or http://localhost / http://127.0.0.1)")
        out["base_url"] = base_url
    elif base_url:
        raise ValueError(f"{w}: base_url is only for kind = \"custom\"")
    key_file = a.get("key_file", "")
    if key_file:
        if (not isinstance(key_file, str) or not key_file.startswith("/") or len(key_file) > 400
                or any(ord(c) < 32 or ord(c) == 127 for c in key_file)):
            raise ValueError(f"{w}: key_file must be an absolute path")
        out["key_file"] = key_file
    models = a.get("models", {})
    if (not isinstance(models, dict) or not set(models) <= set(MODEL_TIERS)
            or not all(isinstance(v, str) and MODEL_ID.fullmatch(v) for v in models.values())):
        raise ValueError(f"{w}: models: only haiku, sonnet and opus, each a model id (letters, digits, . _ : / -)")
    out["models"] = dict(models)
    if a.get("strength") not in (None, *STRENGTHS):
        raise ValueError(f"{w}: strength must be weak, standard or strong")
    if a.get("strength"):
        out["strength"] = a["strength"]
    auto = a.get("auto", True)
    if not isinstance(auto, bool):
        raise ValueError(f"{w}: auto must be true or false")
    out["auto"] = auto
    users = a.get("users", [])
    if (not isinstance(users, list) or not all(isinstance(u, str) for u in users)
            or not all(u == "*" or USERNAME.fullmatch(u) for u in users)):
        raise ValueError(f"{w}: users must be a list of user names, or [\"*\"] for everyone")
    if "*" in users and len(users) > 1:
        raise ValueError(f"{w}: users = [\"*\"] can't be combined with names")
    out["users"] = list(users)
    out["user_limit_usd"] = None if a.get("user_limit_usd") is None else _limit(a["user_limit_usd"], f"{w}: user_limit_usd")
    limits = a.get("user_limits", {})
    if not isinstance(limits, dict) or not all(isinstance(u, str) and USERNAME.fullmatch(u) for u in limits):
        raise ValueError(f"{w}: user_limits is a table of user name = daily USD limit")
    out["user_limits"] = {u: _limit(v, f"{w}: user_limits.{u}") for u, v in limits.items()}
    return out


def parse(raw) -> list[dict]:
    """Validate the `[[accounts]]` array of tables. ValueError (a human message) on bad input."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise ValueError("accounts must be an array of tables ([[accounts]])")
    defs, seen = [], set()
    for i, a in enumerate(raw):
        d = _one(i, a)
        if d["name"] in seen:
            raise ValueError(f"account {d['name']!r} is defined twice")
        seen.add(d["name"])
        defs.append(d)
    return defs


def allowed(defs: list[dict], username: str) -> list[dict]:
    return [d for d in defs if "*" in d.get("users", []) or username in d.get("users", [])]


def _dotenv_value(path: str, name: str) -> str:
    try:
        text = Path(path).expanduser().read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        k, sep, v = line.partition("=")
        if sep and k.strip() == name:
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            return v
    return ""


def resolve_key(d: dict) -> str:
    """The key: the environment variable key_env, else its line in the dotenv key_file, else the content of
    secret_file (an admin-managed account), else "". Never logged."""
    name = d.get("key_env") or ""
    key = os.environ.get(name, "") if name else ""
    if not key and name and d.get("key_file"):
        key = _dotenv_value(str(d["key_file"]), name)
    if not key and d.get("secret_file"):
        try:
            key = Path(str(d["secret_file"])).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            key = ""
    return key


def provider_of(d: dict) -> str:
    """'claude' | 'deepseek' | 'other': the stored provider of an admin account, else told from the def."""
    if d.get("provider") in ("claude", "deepseek", "other"):
        return d["provider"]
    from urllib.parse import urlsplit
    try:
        host = (urlsplit(str(d.get("base_url") or "")).hostname or "").lower()
    except ValueError:
        host = ""
    if host == "api.deepseek.com":
        return "deepseek"
    return "claude" if d.get("kind") == "api_key" else "other"


def state_dir(home: Path, cfg: dict) -> Path:
    return Path(cfg.get("shared_state_dir") or home / "shared-accounts")


def instance_file(defs: list[dict], username: str, state: Path) -> dict:
    """What an instance may know: the accounts of this user, the env variable that holds each key, the limit."""
    accounts = []
    for d in allowed(defs, username):
        limits = d.get("user_limits") or {}
        limit = limits.get(username, d.get("user_limit_usd"))
        a: dict = {"name": d["name"], "kind": d["kind"], "provider": provider_of(d)}
        if d["kind"] == "custom":
            a["base_url"] = d["base_url"]
        a["models"] = dict(d.get("models") or {})
        if d.get("strength"):
            a["strength"] = d["strength"]
        a.update(auto=bool(d.get("auto", True)), key_env=env_name(d["name"]),
                 user_limit_usd=None if limit is None else float(limit))
        accounts.append(a)
    return {"version": 1, "user": username, "state_dir": str(state), "accounts": accounts}


def write_instance_file(user_home: Path, data: dict) -> None:
    """<user home>/shared-accounts.json, atomically, mode 0644; removed when the user has no account."""
    target = Path(user_home) / FILE_NAME
    if not data.get("accounts"):
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, target)


def _when(v):
    """An ISO time or epoch seconds from a state file -> naive local datetime, or None."""
    import datetime as dt
    try:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return dt.datetime.fromtimestamp(v / 1000 if v > 1e11 else v)
        return dt.datetime.fromisoformat(str(v)).replace(tzinfo=None) if v else None
    except (ValueError, OverflowError, OSError):
        return None


def usage(state_dir, name: str, days: int = 30) -> dict:
    """Read-only view of <state_dir>/<name>.json (written by acctmgr): the current status and the spend per user,
    `today` and the last `days` days (`month`). A missing or bad file reads as an idle account with no spend."""
    import datetime as dt
    out: dict = {"status": "ok", "spent_by_user": {}, "tokens_by_user": {}, "totals_by_user": {},
                 "limits": {}}
    try:
        st = json.loads((Path(state_dir) / (re.sub(r"[^A-Za-z0-9_.-]", "_", str(name)) + ".json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(st, dict):
        return out
    now = dt.datetime.now()
    for key, status in (("exhausted_until", "exhausted"), ("cooldown_until", "cooldown")):
        t = _when(st.get(key))
        if t is not None and t > now:
            out["status"] = status
            out["until"] = t.isoformat(timespec="seconds")
            break
    today = now.date()
    first = today - dt.timedelta(days=max(int(days), 1) - 1)
    by = st.get("spent_by_user")
    for user, per_day in (by.items() if isinstance(by, dict) else ()):
        t_sum = m_sum = 0.0
        for day, usd in (per_day.items() if isinstance(per_day, dict) else ()):
            try:
                d, v = dt.date.fromisoformat(str(day)), float(usd or 0)
            except (TypeError, ValueError):
                continue
            if v != v or v < 0:
                continue
            if d == today:
                t_sum += v
            if first <= d <= today:
                m_sum += v
        out["spent_by_user"][str(user)] = {"today": round(t_sum, 6), "month": round(m_sum, 6)}
    def _n(v) -> int:
        try:
            return max(int(v or 0), 0)
        except (TypeError, ValueError):
            return 0

    tb = st.get("tokens_by_user")
    for user, per_day in (tb.items() if isinstance(tb, dict) else ()):
        row = {"today": {"input": 0, "output": 0}, "month": {"input": 0, "output": 0}}
        for day, v in (per_day.items() if isinstance(per_day, dict) else ()):
            try:
                d = dt.date.fromisoformat(str(day))
            except (TypeError, ValueError):
                continue
            if not isinstance(v, dict) or not first <= d <= today:
                continue
            for span in (("today", "month") if d == today else ("month",)):
                row[span]["input"] += _n(v.get("input"))
                row[span]["output"] += _n(v.get("output"))
        out["tokens_by_user"][str(user)] = row
    tot = st.get("totals_by_user")
    for user, t in (tot.items() if isinstance(tot, dict) else ()):
        if not isinstance(t, dict):
            continue
        try:
            usd = round(float(t.get("usd") or 0), 6)
        except (TypeError, ValueError):
            usd = 0.0
        out["totals_by_user"][str(user)] = {"usd": usd, "input": _n(t.get("input")), "output": _n(t.get("output")),
                                            "since": t.get("since") if isinstance(t.get("since"), str) else None}
    if isinstance(st.get("limits"), dict):
        out["limits"] = dict(st["limits"])
    return out
