"""Shared (server) accounts in the instance API: listed without secrets, read-only."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from agentdesk import acct_admin, core, server, shared_accts

SECRET = "sk-fake-shared-value-075-QQQ"
ENV = "AGENTDESK_SHARED_KEY_TEAM075"
URL = "https://shared-provider-075.example/anthropic"
ALLOWED_ROLES = {"name", "shared", "managed", "strength", "health", "card"}
ALLOWED_ROWS = ALLOWED_ROLES | {"roles", "where", "ready"}


def _write(tmp_path, names=("team75",)):
    accts = [{"name": n, "kind": "custom", "base_url": URL, "key_env": ENV, "models": {"sonnet": "m1"},
              "user_limit_usd": 5} for n in names]
    (tmp_path / "shared-accounts.json").write_text(json.dumps({"version": 1, "user": "u", "accounts": accts}))


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    monkeypatch.setenv(ENV, SECRET)
    core.settings()
    _write(tmp_path)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(req)
            code, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        return code, json.loads(raw)

    yield call
    srv.shutdown()
    srv.server_close()


def _no_secrets(obj):
    text = json.dumps(obj)
    assert SECRET not in text and URL not in text and ENV not in text


def test_roles_lists_shared_row_only_allowed_keys(api):
    code, r = api("/api/roles")
    assert code == 200
    row = next(a for a in r["accounts"] if a["name"] == "team75")
    assert set(row) == ALLOWED_ROLES and row["shared"] is True and row["managed"] is True
    assert row["health"]["user_limit_usd"] == 5 and "user_spent_usd_today" in row["health"]
    _no_secrets(r)
    other = next(a for a in r["accounts"] if a["name"] != "team75")
    assert {"name", "kind", "managed"} <= set(other) and "shared" not in other


def test_account_rows_shared(api):
    rows = server.account_rows()
    row = next(a for a in rows if a["name"] == "team75")
    assert set(row) == ALLOWED_ROWS and row["where"] == "server account" and row["ready"] is True
    _no_secrets(rows)


def test_shared_not_ready_without_key(api, monkeypatch):
    monkeypatch.delenv(ENV)
    assert next(a for a in server.account_rows() if a["name"] == "team75")["ready"] is False


def test_assign_shared_to_role(api):
    code, r = api("/api/roles", {"accounts": {"reviewer": "team75"}})
    assert code == 200 and r["ok"]
    assert "reviewer" in next(a for a in server.account_rows() if a["name"] == "team75")["roles"]
    _no_secrets(r)


def test_reset_refused(api):
    _, r = api("/api/roles", {"reset": "team75"})
    assert r["ok"] is False and r["error"] == "team75 is a server account; ask the server administrator"


def test_edit_delete_test_get_refused(api):
    _, r = api("/api/accounts/team75/edit", {"base_url": "https://evil.example"})
    assert "server account, read-only" in r["error"]
    _, r = api("/api/accounts/team75/delete", {"confirm": True})
    assert "server account, read-only" in r["error"]
    _, r = api("/api/accounts/team75/test", {})
    assert "server account, read-only" in r["message"]
    code, r = api("/api/accounts/team75")
    assert code == 403 and "read-only" in r["error"]
    for fn in (lambda: acct_admin.update_account("team75", {"key_env": "X"}),
               lambda: acct_admin.delete_account("team75", True),
               lambda: acct_admin.check_connection("team75")):
        assert "server account, read-only" in json.dumps(fn())


def test_personal_same_name_is_normal(api, tmp_path):
    note = api("/api/accounts", {"name": "team75", "kind": "custom", "value": ENV, "base_url": "https://mine.example",
                                 "models": {"sonnet": "m"}})[1]
    assert note["ok"] and "server account" in note["note"]
    assert not shared_accts.is_shared("team75")
    rows = [a for a in server.account_rows() if a["name"] == "team75"]
    assert len(rows) == 1 and "shared" not in rows[0] and rows[0]["kind"] == "custom"
    roles = [a for a in api("/api/roles")[1]["accounts"] if a["name"] == "team75"]
    assert len(roles) == 1 and "shared" not in roles[0]
    assert api("/api/accounts/team75")[0] == 200
    assert api("/api/accounts/team75/edit", {"key_env": ENV})[1].get("ok") is True
