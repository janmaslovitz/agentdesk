import datetime as dt
import io
import json
import os
import stat
import urllib.error

from agentdesk.gateway import admin as admin_mod, balance

KEY = "sk-secretkey1234567890abcdef"


class FakeGw:
    def __init__(self, tmp_path, defs):
        self.home = tmp_path
        self.cfg = {"balance_cache_seconds": 300}
        self.shared_state = tmp_path / "state"
        self._defs = defs

    def shared_defs(self):
        return self._defs


class Opener:
    def __init__(self, total="12.50", fail=None):
        self.calls, self.total, self.fail = [], total, fail

    def open(self, req, timeout=None):
        self.calls.append((req.full_url, req.get_header("Authorization"), timeout))
        if self.fail:
            raise urllib.error.HTTPError(req.full_url, 401, f"bad {KEY}", {}, io.BytesIO(b""))
        body = {"is_available": True, "balance_infos": [
            {"currency": "CNY", "total_balance": self.total, "granted_balance": "0", "topped_up_balance": self.total}]}
        return io.BytesIO(json.dumps(body).encode())


class Clock:
    def __init__(self):
        self.t = dt.datetime(2026, 1, 1, 12, 0, 0)

    def __call__(self):
        return self.t


def setup(tmp_path, monkeypatch, defs=None, **kw):
    monkeypatch.setenv("DS_KEY", KEY)
    defs = defs if defs is not None else [{"name": "ds", "kind": "custom", "key_env": "DS_KEY",
                                           "base_url": "https://api.deepseek.com/anthropic"}]
    gw = FakeGw(tmp_path, defs)
    op, clock = kw.pop("opener", None) or Opener(), Clock()
    return gw, op, clock, balance.Balances(gw, opener=op, now=clock)


def test_fetch_cache_and_refetch(tmp_path, monkeypatch):
    gw, op, clock, b = setup(tmp_path, monkeypatch)
    b.tick(); b.wait()
    assert len(op.calls) == 1
    url, auth, timeout = op.calls[0]
    assert url == "https://api.deepseek.com/user/balance" and auth == f"Bearer {KEY}" and timeout == 10.0
    b.tick(); b.wait()
    assert len(op.calls) == 1
    clock.t += dt.timedelta(seconds=301)
    b.tick(); b.wait()
    assert len(op.calls) == 2


def test_file_contract_and_no_key(tmp_path, monkeypatch):
    gw, op, clock, b = setup(tmp_path, monkeypatch)
    b.tick(); b.wait()
    p = gw.shared_state / "ds.balance.json"
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o640
    text = p.read_text()
    assert KEY not in text
    v = json.loads(text)
    assert v == {"name": "ds", "provider": "deepseek", "available": True, "currency": "CNY", "total": 12.5,
                 "fetched_at": "2026-01-01T12:00:00", "error": None}
    assert b.get("ds") == v


def test_error_keeps_old_total(tmp_path, monkeypatch):
    gw, op, clock, b = setup(tmp_path, monkeypatch)
    b.tick(); b.wait()
    op.fail = True
    clock.t += dt.timedelta(seconds=301)
    b.tick(); b.wait()
    v = b.get("ds")
    assert v["total"] == 12.5 and v["currency"] == "CNY"
    assert v["error"] and KEY not in v["error"]
    assert KEY not in (gw.shared_state / "ds.balance.json").read_text()


def test_other_providers_not_fetched(tmp_path, monkeypatch):
    defs = [{"name": "cl", "kind": "api_key", "key_env": "DS_KEY"},
            {"name": "ot", "kind": "custom", "key_env": "DS_KEY", "base_url": "https://example.com/x"}]
    gw, op, clock, b = setup(tmp_path, monkeypatch, defs)
    b.tick(); b.wait()
    assert op.calls == [] and b.get("cl") is None and b.get("ot") is None


def test_admin_row_has_balance(tmp_path, monkeypatch):
    gw, op, clock, b = setup(tmp_path, monkeypatch)
    gw.balances = b
    b.tick(); b.wait()
    ad = admin_mod.Admin.__new__(admin_mod.Admin)
    ad.gw = gw
    rows = ad.shared_accounts()
    assert rows[0]["balance"]["total"] == 12.5
