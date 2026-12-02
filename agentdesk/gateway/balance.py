"""Cached provider balance of the shared accounts (DeepSeek `/user/balance`).

Only the server asks, with the account's key; the answer is cached in `<shared_state>/<name>.balance.json`
(mode 0640) for the instances to read. The key never reaches the file, a log or an answer.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import urllib.request
from pathlib import Path

from . import shared_accounts as sa
from .admin import redact

URL = "https://api.deepseek.com/user/balance"
TIMEOUT = 10.0


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(name))


class Balances:
    def __init__(self, gw, ttl: float | None = None, opener=None, now=None):
        self.gw = gw
        cfg = getattr(gw, "cfg", None) or {}
        self.ttl = float(ttl if ttl is not None else cfg.get("balance_cache_seconds", 300))
        self.opener = opener or urllib.request.build_opener()
        self.now = now or dt.datetime.now
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def _state(self) -> Path:
        gw = self.gw
        return Path(getattr(gw, "shared_state", None) or sa.state_dir(gw.home, gw.cfg))

    def _path(self, name: str) -> Path:
        return self._state() / (_safe(name) + ".balance.json")

    def get(self, name: str) -> dict | None:
        try:
            v = json.loads(self._path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return v if isinstance(v, dict) else None

    def _fresh(self, name: str) -> bool:
        v = self.get(name)
        try:
            at = dt.datetime.fromisoformat(v["fetched_at"])
        except (TypeError, KeyError, ValueError):
            return False
        return (self.now() - at).total_seconds() < self.ttl

    def due(self) -> list[dict]:
        return [d for d in self.gw.shared_defs() if sa.provider_of(d) == "deepseek" and not self._fresh(d["name"])]

    def tick(self) -> None:
        """Start a background refresh of the stale deepseek accounts (at most one in flight)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            todo = self.due()
            if not todo:
                return
            self._thread = threading.Thread(target=self._run, args=(todo,), name="balances", daemon=True)
            self._thread.start()

    def wait(self, timeout: float = 30.0) -> None:
        t = self._thread
        if t is not None:
            t.join(timeout)

    def _run(self, defs: list[dict]) -> None:
        for d in defs:
            try:
                self.refresh(d)
            except Exception:  # never let the refresh thread die; nothing about the key is logged
                pass

    def fetch(self, key: str) -> dict:
        req = urllib.request.Request(URL, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
        with self.opener.open(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8"))
        infos = data.get("balance_infos") or []
        info = infos[0] if infos and isinstance(infos[0], dict) else {}
        return {"available": bool(data.get("is_available")), "currency": str(info.get("currency") or ""),
                "total": float(info.get("total_balance") or 0)}

    def refresh(self, d: dict) -> dict:
        name = d["name"]
        key = sa.resolve_key(d)
        old = self.get(name) or {}
        res = {"name": name, "provider": "deepseek", "available": bool(old.get("available", False)),
               "currency": old.get("currency", ""), "total": float(old.get("total", 0.0)),
               "fetched_at": self.now().replace(microsecond=0).isoformat(), "error": None}
        try:
            if not key:
                raise ValueError("no key")
            res.update(self.fetch(key))
        except Exception as e:
            res["error"] = redact(f"{type(e).__name__}: {e}", key)[:200]
        self._write(name, res)
        return res

    def _write(self, name: str, data: dict) -> None:
        p = self._path(name)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.chmod(tmp, 0o640)
            os.replace(tmp, p)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
