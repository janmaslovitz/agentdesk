"""HTTP routes for the account manager and the role table. No network: check_connection is stubbed."""
import json
import threading
import tomllib
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from agentdesk import acct_admin, core, server
from agentdesk.gateway import admin as gw

SECRET = "sk-secret-value-061-XYZ"
ENV = "TEST_KEY_ENV_061"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    monkeypatch.setenv(ENV, SECRET)
    core.settings()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    seen = []

    def call(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(req)
            code, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        seen.append(raw.decode())
        assert SECRET not in raw.decode()
        return code, json.loads(raw)

    yield call
    srv.shutdown()
    srv.server_close()


def add(name="ds"):
    assert server.add_account(name, "custom", ENV, "https://x.example/anthropic", {"sonnet": "m-one"}) is None


def test_roles_get_and_set(api, tmp_path):
    add()
    code, r = api("/api/roles")
    assert code == 200 and r["ok"]
    assert any(a["name"] == "ds" and a["kind"] == "custom" and a["managed"] is False for a in r["accounts"])
    assert {"router", "reviewer"} <= {x["key"] for x in r["roles"]}
    assert api("/api/roles?p=no-such-slug-061")[1]["ok"]
    code, r = api("/api/roles", {"accounts": {"reviewer": "ds"}})
    assert code == 200 and r["ok"]
    assert tomllib.loads((tmp_path / "settings.toml").read_text())["review"]["account"] == "ds"
    row = next(x for x in api("/api/roles")[1]["roles"] if x["key"] == "reviewer")
    assert row["account"] == "ds" and row["effective_account"] == "ds"
    assert row["resolved_model"] == core.resolve_model(core.account("ds"), row["model"])
    assert "ds" == next(a for a in server.account_rows() if a["name"] == "ds")["name"]
    assert "reviewer" in next(a for a in server.account_rows() if a["name"] == "ds")["roles"]


def test_roles_set_errors(api):
    _, r = api("/api/roles", {"accounts": {"reviewer": "nope"}})
    assert r["ok"] is False and r["error"]
    _, r = api("/api/roles", {"accounts": {"zzz": ""}})
    assert r["ok"] is False
    assert api("/api/roles", {})[1]["ok"] is False


def test_account_get_edit_delete(api):
    add()
    add("ds2")
    code, r = api("/api/accounts/ds")
    assert code == 200 and r["ok"] and r["account"]["name"] == "ds" and r["account"]["key_set"] is True
    assert api("/api/accounts/missing")[0] == 404
    code, r = api("/api/accounts/ds/edit", {"base_url": "https://y.example/anthropic", "models": {"sonnet": "m-two"}})
    assert code == 200 and r == {"ok": True}
    assert api("/api/accounts/ds")[1]["account"]["base_url"] == "https://y.example/anthropic"
    assert "error" in api("/api/accounts/ds/edit", {"base_url": "http://example.com"})[1]
    api("/api/roles", {"accounts": {"hard": "ds"}})
    code, r = api("/api/accounts/ds/delete", {})
    assert code == 200 and r["needs_confirm"] is True and "hard" in r["used_by"]["roles"]
    assert api("/api/accounts/ds")[0] == 200
    code, r = api("/api/accounts/ds/delete", {"confirm": True})
    assert code == 200 and r["ok"]
    assert api("/api/accounts/ds")[0] == 404


def test_managed_account(api, tmp_path):
    add()
    gw.sync_accounts(tmp_path, ["gwacct"], [{"name": "gwacct", "kind": "api_key", "key_env": ENV}])
    assert api("/api/accounts/gwacct")[1]["account"]["managed"] is True
    assert "managed" in api("/api/accounts/gwacct/edit", {"key_env": "OTHER_ENV"})[1]["error"]
    code, r = api("/api/accounts/gwacct/delete", {"confirm": True})
    assert code == 200 and r["ok"] is False and "managed" in r["error"]
    assert next(a for a in api("/api/roles")[1]["accounts"] if a["name"] == "gwacct")["managed"] is True
    assert next(a for a in server.account_rows() if a["name"] == "gwacct")["managed"] is True


def test_connection_test(api, monkeypatch):
    add()
    calls = []
    monkeypatch.setattr(acct_admin, "check_connection", lambda name: calls.append(name) or {"ok": True, "status": 200, "message": "ok", "ms": 1})
    code, r = api("/api/accounts/ds/test", {})
    assert code == 200 and r["ok"] and calls == ["ds"]


def test_existing_routes_still_work(api):
    add()
    assert api("/api/accounts/ds/usage", {"percent": 10})[0] == 200
    assert api("/api/accounts/missing/usage", {"percent": 10})[0] == 404
    assert api("/api/accounts", {"name": "n2", "kind": "api_key", "value": "lower"})[1]["error"]
    assert api("/api/accounts", {"name": "n3", "kind": "api_key", "value": "N3_KEY"})[1] == {"ok": True}
