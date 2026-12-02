"""Editing and deleting `[[accounts]]` entries in DATA/settings.toml, and checking a custom account's connection.

No HTTP routes live here (server.py wires them up). Nothing here stores or returns a key value: accounts name the
environment variable (or dotenv file) that holds the key, and every message from check_connection has the key
redacted. Accounts inside the gateway-managed block are read-only: the gateway admin rewrites that block.
"""

from __future__ import annotations

import json
import os
import re
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from . import core

# Same strings as agentdesk/gateway/admin.py BEGIN/END (a test keeps them equal).
GATEWAY_BEGIN = "# >>> agentdesk-gateway accounts (managed by the admin cabinet; edits here are overwritten)\n"
GATEWAY_END = "# <<< agentdesk-gateway accounts\n"

TIERS = ("haiku", "sonnet", "opus")
DEFAULT_MODELS = {"haiku": "deepseek-chat", "sonnet": "deepseek-chat", "opus": "deepseek-reasoner"}
EDITABLE = {"custom": ("base_url", "key_env", "key_file", "models"), "api_key": ("key_env",), "subscription": ("config_dir",)}
HEADER = re.compile(r"\s*\[\[accounts\]\]\s*(#.*)?$")
MAX_MESSAGE = 300


# ----------------------------------------------------------------------------- reading the file

def _path() -> Path:
    return core.DATA / "settings.toml"


def _read(text: str | None = None) -> str:
    if text is not None:
        return text
    try:
        return _path().read_text(encoding="utf-8")
    except FileNotFoundError:
        core.settings()  # writes the defaults
        return _path().read_text(encoding="utf-8")


def _managed_span(text: str) -> tuple[int, int]:
    """(start, end) offsets of the gateway-managed block in `text`, or (-1, -1)."""
    a = text.find(GATEWAY_BEGIN)
    if a == -1:
        return -1, -1
    b = text.find(GATEWAY_END, a)
    return (a, b + len(GATEWAY_END)) if b != -1 else (a, len(text))


def _is_marker(line: str) -> bool:
    return line.startswith(GATEWAY_BEGIN.rstrip("\n")) or line.startswith(GATEWAY_END.rstrip("\n"))


def _blocks(text: str) -> list[dict]:
    """Every `[[accounts]]` block: {name, start, end, managed} as line indexes into text.splitlines(True).
    A block runs from its header to the next table header, a gateway marker or the end of the file."""
    lines = text.splitlines(True)
    a, b = _managed_span(text)
    out = []
    offset = 0
    offsets = []
    for ln in lines:
        offsets.append(offset)
        offset += len(ln)
    for i, ln in enumerate(lines):
        if not HEADER.match(ln):
            continue
        end = next((j for j in range(i + 1, len(lines)) if lines[j].lstrip().startswith("[") or _is_marker(lines[j])), len(lines))
        try:
            name = tomllib.loads("".join(lines[i:end])).get("accounts", [{}])[0].get("name")
        except tomllib.TOMLDecodeError:
            name = None
        if isinstance(name, str):
            out.append({"name": name, "start": i, "end": end, "managed": a != -1 and a <= offsets[i] < b})
    return out


def managed_names(text: str | None = None) -> set[str]:
    """Names of the accounts inside the gateway-managed block of settings.toml (or of `text`)."""
    try:
        text = _read(text)
    except OSError:
        return set()
    return {b["name"] for b in _blocks(text) if b["managed"]}


SHARED_ERR = "server account, read-only"


def _shared(name) -> bool:
    from . import shared_accts
    return shared_accts.is_shared(name)


def _find(name: str) -> dict | None:
    return next((a for a in core.settings().get("accounts", []) if a.get("name") == name), None)


# ----------------------------------------------------------------------------- validation and views

def check_fields(kind: str, value: str, base_url: str = "", models: dict | None = None, key_file: str = "") -> str | None:
    """The rules of server.add_account for the fields of an account; an error text or None. `value` is the env var
    NAME (custom, api_key) or the login folder (subscription)."""
    if kind == "custom":
        base_url, key_file = str(base_url or "").strip(), str(key_file or "").strip()
        if not isinstance(value, str) or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", value):
            return "give the NAME of an environment variable holding the key (e.g. DEEPSEEK_API_KEY), not the key itself"
        if not (base_url.startswith("https://") or base_url.startswith(("http://localhost", "http://127.0.0.1"))) or re.search(r"[\x00-\x20\x7f\"\\]", base_url):
            return "the base URL must start with https:// (or http://localhost / http://127.0.0.1)"
        if models is None or models == "":
            models = {}
        if not isinstance(models, dict):
            return "models must be a table of haiku/sonnet/opus ids"
        if set(models) - set(TIERS):
            return "models may only set haiku, sonnet and opus"
        for v in models.values():
            if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,80}", v):
                return "model ids use letters, digits and . _ : / - (up to 80 characters)"
        if key_file and (not os.path.isabs(key_file) or re.search(r"[\x00-\x1f\x7f]", key_file)):
            return "the key file must be an absolute path"
    elif kind == "api_key":
        if not isinstance(value, str) or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", value):
            return "give the name of an environment variable holding the key, e.g. ANTHROPIC_API_KEY_WORK"
    elif kind == "subscription":
        if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f]", value):
            return "the login folder must be a path"
    else:
        return f"unknown account kind {kind!r}"
    return None


def public_view(name: str) -> dict | None:
    """What the dashboard may show of an account. Never the key: only whether it is set."""
    if _shared(name):
        raise ValueError(SHARED_ERR)
    a = _find(name)
    if a is None:
        return None
    return {
        "name": name,
        "kind": a.get("kind") or "subscription",
        "managed": name in managed_names(),
        "key_env": str(a.get("key_env") or ""),
        "key_set": bool(core.account_key(a)),
        "base_url": str(a.get("base_url") or ""),
        "key_file": str(a.get("key_file") or ""),
        "models": dict(a.get("models") or {}),
        "config_dir": str(a.get("config_dir") or ""),
    }


# ----------------------------------------------------------------------------- editing

def _set_key(lines: list[str], key: str, value: str | None) -> list[str]:
    """`lines` (one block, without its trailing blank/comment lines) with `key` set to the TOML text `value`
    (None removes it). An existing line is replaced in place; a new key goes after the last line."""
    pat = re.compile(rf"\s*{re.escape(key)}\s*=")
    at = next((i for i, ln in enumerate(lines) if pat.match(ln)), None)
    if at is None:
        if value is None:
            return lines
        nl = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
        if not lines[-1].endswith("\n"):
            lines[-1] += nl
        return lines + [f"{key} = {value}{nl}"]
    if value is None:
        return lines[:at] + lines[at + 1:]
    nl = "\r\n" if lines[at].endswith("\r\n") else ("\n" if lines[at].endswith("\n") else "")
    lines[at] = f"{key} = {value}{nl}"
    return lines


def _split_tail(block: list[str]) -> tuple[list[str], list[str]]:
    """The block's own lines and the blank/comment lines at its end (they stay where they are)."""
    n = len(block)
    while n > 1 and (not block[n - 1].strip() or block[n - 1].lstrip().startswith("#")):
        n -= 1
    return block[:n], block[n:]


def _models_inline(models: dict) -> str:
    return "{ " + ", ".join(f"{k} = {core.toml_str(models[k])}" for k in TIERS if k in models) + " }"


def update_account(name: str, fields: dict) -> str | None:
    """Change an existing account in settings.toml, rewriting only its own `[[accounts]]` block. Name and kind stay.
    custom: base_url, key_env, key_file, models; api_key: key_env; subscription: config_dir. Error text or None."""
    if _shared(name):
        return SHARED_ERR
    if not isinstance(fields, dict):
        return "fields must be a table"
    text = _read()
    block = next((b for b in _blocks(text) if b["name"] == name), None)
    cur = _find(name)
    if block is None or cur is None:
        return f"no account {name!r}"
    if block["managed"] or name in managed_names(text):
        return f"{name!r} is managed by the gateway admin and can't be edited here"
    kind = cur.get("kind") or "subscription"
    fields = dict(fields)
    for k in ("name", "kind"):
        if k in fields:
            if fields.pop(k) != (name if k == "name" else kind):
                return f"the {k} of an account can't be changed"
    allowed = EDITABLE.get(kind)
    if allowed is None:
        return f"unknown account kind {kind!r}"
    bad = [k for k in fields if k not in allowed]
    if bad:
        return f"a {kind} account has no {bad[0]!r} setting to change"

    new = {k: fields[k] for k in allowed if k in fields}
    if kind == "custom":
        base_url = str(new.get("base_url", cur.get("base_url", "")) or "").strip()
        key_file = str(new.get("key_file", cur.get("key_file", "")) or "").strip()
        key_env = new.get("key_env", cur.get("key_env", ""))
        models = new.get("models", cur.get("models") or {})
        err = check_fields("custom", key_env, base_url, models, key_file)
        if err:
            return err
        if "base_url" in new:
            new["base_url"] = base_url
        if "key_file" in new:
            new["key_file"] = key_file
        if "models" in new:
            new["models"] = dict(models or {}) or dict(DEFAULT_MODELS)
    elif kind == "api_key":
        err = check_fields("api_key", new.get("key_env", cur.get("key_env", "")))
        if err:
            return err
    else:
        folder = new.get("config_dir", cur.get("config_dir", ""))
        err = check_fields("subscription", folder)
        if err:
            return err
        if "config_dir" in new and folder:
            try:
                Path(folder).expanduser().mkdir(parents=True, exist_ok=True)
            except OSError as e:
                return f"can't create the login folder: {e}"
            new["config_dir"] = Path(folder).as_posix()

    lines = text.splitlines(True)
    own, tail = _split_tail(lines[block["start"]:block["end"]])
    for k, v in new.items():
        if v == cur.get(k) or (k in ("key_file", "base_url") and v == str(cur.get(k) or "")):
            continue
        if k == "models":
            own = _set_key(own, k, _models_inline(v))
        elif k == "key_file" and not v:
            own = _set_key(own, k, None)
        else:
            own = _set_key(own, k, core.toml_str(str(v)))
    out = "".join(lines[:block["start"]] + own + tail + lines[block["end"]:])
    if out == text:
        return None
    try:
        tomllib.loads(out)
    except tomllib.TOMLDecodeError as e:
        return f"settings.toml would not be valid: {e}"
    core.write_atomic(_path(), out)
    return None


# ----------------------------------------------------------------------------- deleting

def account_uses(name: str) -> dict:
    """What points at an account: {roles: [role keys], projects: [slugs]}."""
    roles = []
    for r in core.ROLES:
        try:
            if core.role_account_name(r["key"]) == name:
                roles.append(r["key"])
        except ValueError:
            pass
    projects = [p.slug for p in core.projects() if p.cfg.get("account") == name]
    return {"roles": roles, "projects": projects}


def delete_account(name: str, confirm: bool = False) -> dict:
    """Remove an account's block. Role assignments that point at it are reset to "" (the project's account);
    projects are only reported (they keep the name and fall back as they do for any unknown account)."""
    if _shared(name):
        return {"ok": False, "error": SHARED_ERR}
    text = _read()
    block = next((b for b in _blocks(text) if b["name"] == name), None)
    if block is None or _find(name) is None:
        return {"ok": False, "error": f"no account {name!r}"}
    if block["managed"]:
        return {"ok": False, "error": f"{name!r} is managed by the gateway admin and can't be deleted here"}
    if len(core.settings().get("accounts", [])) <= 1:
        return {"ok": False, "error": "this is the only account; add another one first"}
    used = account_uses(name)
    if (used["roles"] or used["projects"]) and not confirm:
        return {"ok": False, "needs_confirm": True, "used_by": used,
                "error": f"{name!r} is in use (roles: {', '.join(used['roles']) or 'none'}; "
                         f"projects: {', '.join(used['projects']) or 'none'}); confirm to delete it anyway"}
    if used["roles"]:
        err = core.set_role_accounts({r: "" for r in used["roles"]})
        if err:
            return {"ok": False, "error": err}
        text = _read()
        block = next((b for b in _blocks(text) if b["name"] == name), None)
        if block is None:
            return {"ok": False, "error": f"no account {name!r}"}
    lines = text.splitlines(True)
    own, _tail = _split_tail(lines[block["start"]:block["end"]])
    start, end = block["start"], block["start"] + len(own)
    if start > 0 and not lines[start - 1].strip() and (end >= len(lines) or not lines[end].strip() or lines[end].lstrip().startswith("[")):
        start -= 1  # the blank line that set the block apart goes with it
    out = "".join(lines[:start] + lines[end:])
    try:
        tomllib.loads(out)
    except tomllib.TOMLDecodeError as e:
        return {"ok": False, "error": f"settings.toml would not be valid: {e}"}
    core.write_atomic(_path(), out)
    return {"ok": True, "cleared_roles": used["roles"]}


# ----------------------------------------------------------------------------- connection check

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the key headers must not travel to another address."""

    def redirect_request(self, *a, **kw):
        return None


def _default_opener(req: urllib.request.Request, timeout: float):
    return urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout)


def _clean(text: str, key: str) -> str:
    if key:
        text = text.replace(key, "***")
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_MESSAGE else text[:MAX_MESSAGE - 1] + "…"


def _body(resp, key: str) -> str:
    try:
        try:
            raw = resp.read(4096)
        except TypeError:
            raw = resp.read()
    except Exception:
        return ""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    return _clean(str(raw or ""), key)


def check_connection(name: str, opener=None, timeout: float = 15) -> dict:
    """One light request to a custom account's provider. {ok, status, message, ms}; the key is never in the message."""
    t0 = time.monotonic()

    def result(ok: bool, status, message: str, key: str = "") -> dict:
        return {"ok": ok, "status": status, "message": _clean(message, key), "ms": int((time.monotonic() - t0) * 1000)}

    if _shared(name):
        return result(False, None, SHARED_ERR)
    a = _find(name)
    if a is None:
        return result(False, None, f"no account {name!r}")
    if not core.is_custom(a):
        return result(False, None, "only custom-provider accounts can be checked here")
    key = core.account_key(a)
    if not key:
        return result(False, None, f"the key is not set (${a.get('key_env') or 'KEY_ENV'})")
    base = str(a.get("base_url") or "").strip().rstrip("/")
    if not base:
        return result(False, None, "the account has no base URL")
    models = a.get("models") or {}
    model = models.get("haiku") or models.get("sonnet") or models.get("opus")
    if not model:
        return result(False, None, "the account has no model ids", key)
    body = _json({"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]})
    try:
        req = urllib.request.Request(
            base + "/v1/messages", data=body, method="POST",
            headers={"content-type": "application/json", "x-api-key": key, "Authorization": f"Bearer {key}",
                     "anthropic-version": "2023-06-01"})
        resp = (opener or _default_opener)(req, timeout)
    except urllib.error.HTTPError as e:
        return _http_result(result, e.code, _body(e, key), key)
    except urllib.error.URLError as e:
        return result(False, None, f"can't reach the provider: {e.reason}", key)
    except TimeoutError:
        return result(False, None, "the provider did not answer in time", key)
    except Exception as e:  # noqa: BLE001 - any failure is a message, never a traceback
        return result(False, None, f"request failed: {type(e).__name__}: {e}", key)
    status = getattr(resp, "status", None)
    if status is None:
        try:
            status = resp.getcode()
        except Exception:
            status = None
    text = _body(resp, key)
    try:
        resp.close()
    except Exception:
        pass
    return _http_result(result, status, text, key)


def _json(obj) -> bytes:
    return json.dumps(obj).encode("utf-8")


def _http_result(result, status, text: str, key: str) -> dict:
    if isinstance(status, int) and 200 <= status < 300:
        return result(True, status, f"connected (HTTP {status})", key)
    if status in (401, 403):
        return result(False, status, "the key was rejected", key)
    return result(False, status, f"HTTP {status}: {text}" if text else f"HTTP {status}", key)
