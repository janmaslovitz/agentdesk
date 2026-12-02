"""Shared accounts the admin manages in the cabinet (next to the read-only `[[accounts]]` of server.toml).

Definitions: `<home>/shared-accounts.json` ({"version": 1, "accounts": [...]}); each def has the shape of
shared_accounts.parse() output plus `provider`, `source: "admin"` and the internal `secret_file`.
Keys: `<home>/secrets/<name>.key` (folder 0700, file 0600). A key is write-only: it is never returned, logged or
written anywhere else; it reaches an instance only as AGENTDESK_SHARED_KEY_<NAME> in its environment at start.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from . import shared_accounts as sa
from .users import ITEM, write_atomic

FILE_NAME = "shared-accounts.json"
SECRETS_DIR = "secrets"
MAX_KEY = 4096

# Provider templates (the admin UI reads them): the admin's own base_url / models override the template's.
PROVIDERS: dict[str, dict] = {
    "claude": {"kind": "api_key", "base_url": "", "models": {}},
    "deepseek": {"kind": "custom", "base_url": "https://api.deepseek.com/anthropic",
                 "models": {"haiku": "deepseek-chat", "sonnet": "deepseek-chat", "opus": "deepseek-reasoner"}},
    "other": {"kind": "custom", "base_url": "", "models": {}},
}


class SharedStoreError(ValueError):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(name))


class SharedStore:
    def __init__(self, home: Path):
        self.home = Path(home)
        self.path = self.home / FILE_NAME
        self.secrets = self.home / SECRETS_DIR
        self._lock = threading.Lock()

    # -- reading
    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:
            raise SharedStoreError(f"{self.path} can't be read: {e}", 503)
        rows = data.get("accounts") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return []
        return [a for a in rows if isinstance(a, dict) and ITEM.fullmatch(str(a.get("name", "")))
                and a.get("kind") in sa.KINDS]

    def list(self) -> list[dict]:
        out = []
        for a in sorted(self._load(), key=lambda a: a["name"]):
            a = dict(a)
            a.update(source="admin", key_env=sa.env_name(a["name"]), secret_file=str(self.secret_path(a["name"])))
            if a.get("provider") not in PROVIDERS:
                a["provider"] = sa.provider_of(a)
            out.append(a)
        return out

    def get(self, name: str) -> dict | None:
        return next((a for a in self.list() if a["name"] == name), None)

    def secret_path(self, name: str) -> Path:
        return self.secrets / (safe_name(name) + ".key")

    # -- writing
    def _write(self, rows: list[dict]) -> None:
        keep = [{k: v for k, v in a.items() if k not in ("key", "source")} for a in sorted(rows, key=lambda a: a["name"])]
        write_atomic(self.path, json.dumps({"version": 1, "accounts": keep}, indent=2, ensure_ascii=False))

    def _write_key(self, name: str, key: str) -> None:
        self.secrets.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.secrets, 0o700)
        target = self.secret_path(name)
        tmp = target.with_name(target.name + ".tmp")
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(key + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)

    def put(self, d: dict, by: str = "", reserved=()) -> dict:
        """Create or update one account from `d` (see the module doc); returns the stored def (without a key).
        `reserved`: names that may not be used (the server.toml accounts) -> 409."""
        name = d.get("name")
        if not isinstance(name, str) or not ITEM.fullmatch(name):
            raise SharedStoreError("account names are letters, digits, . _ - (up to 80)")
        if name in set(reserved):
            raise SharedStoreError(f"{name!r} is already an account in server.toml; choose another name", 409)
        provider = d.get("provider") or "other"
        if provider not in PROVIDERS:
            raise SharedStoreError("provider must be claude, deepseek or other")
        tpl = PROVIDERS[provider]
        key = d.get("key") or ""
        if not isinstance(key, str):
            raise SharedStoreError("the key must be text")
        key = key.strip()
        if len(key) > MAX_KEY or any(ord(c) < 32 or ord(c) == 127 for c in key):
            raise SharedStoreError("the key must be one line of text")
        models = d.get("models") or {}
        if not isinstance(models, dict):
            raise SharedStoreError("models: only haiku, sonnet and opus, each a model id (letters, digits, . _ : / -)")
        raw: dict = {"name": name, "kind": tpl["kind"], "key_env": "AGENTDESK_SHARED_KEY",
                     "models": {**tpl["models"], **{k: v for k, v in models.items() if v}},
                     "users": d.get("users") if d.get("users") is not None else [],
                     "user_limits": d.get("user_limits") or {}}
        if tpl["kind"] == "custom":
            raw["base_url"] = d.get("base_url") or tpl["base_url"]
            if not raw["base_url"]:
                raise SharedStoreError(f"account {name!r}: base_url is required for this provider")
        elif d.get("base_url"):
            raise SharedStoreError(f"account {name!r}: a Claude account has no base_url")
        if d.get("strength"):
            raw["strength"] = d["strength"]
        if d.get("user_limit_usd") is not None:
            raw["user_limit_usd"] = d["user_limit_usd"]
        try:
            out = sa._one(0, raw)
        except ValueError as e:
            raise SharedStoreError(str(e))
        out.update(key_env=sa.env_name(name), provider=provider, secret_file=str(self.secret_path(name)))
        with self._lock:
            rows = self._load()
            old = next((a for a in rows if a["name"] == name), None)
            if old is None and not key:
                raise SharedStoreError("a new account needs its key")
            if key:
                self._write_key(name, key)
            elif not self.secret_path(name).is_file():
                raise SharedStoreError("this account has no stored key: give the key")
            out.update(updated=time.strftime("%Y-%m-%dT%H:%M:%S"), updated_by=str(by or ""))
            self._write([a for a in rows if a["name"] != name] + [out])
        return self.get(name) or {}

    def delete(self, name: str) -> bool:
        with self._lock:
            rows = self._load()
            keep = [a for a in rows if a["name"] != name]
            if len(keep) == len(rows):
                return False
            self._write(keep)
            self.secret_path(name).unlink(missing_ok=True)
        return True
