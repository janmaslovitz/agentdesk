"""Server mode (behind the gateway): non-admins get a read-only accounts API with card data. Desktop is unchanged."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from agentdesk import acctmgr, core, server, shared_accts

SECRET = "sk-secret-value-082-ZZZ"
ENV = "TEST_KEY_ENV_082"
TOKEN = "gw-token-082"
DENIED = {"error": "accounts are managed by the server administrator"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    monkeypatch.setenv(ENV, SECRET)
    core.settings()
    state = tmp_path / "state"
    accts = [{"name": "team82", "kind": "custom", "provider": "deepseek", "base_url": "https://x.example/a",
              "key_env": ENV, "models": {"sonnet": "m1"}, "user_limit_usd": 5}]
    (tmp_path / "shared-accounts.json").write_text(json.dumps(
        {"version": 1, "user": "u", "state_dir": str(state), "accounts": accts}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None, role=None, token=True):
        headers = {"Content-Type": "application/json"}
        if token:
            headers[server.GATEWAY_HEADER] = TOKEN
        if role:
            headers["X-AgentDesk-Role"] = role
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}",
                                     data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            r = urllib.request.urlopen(req)
            code, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        assert SECRET not in raw.decode()
        return code, json.loads(raw)

    yield call, tmp_path, state
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def gateway(monkeypatch):
    monkeypatch.setattr(server, "GUARD", server.Guard(token=TOKEN))


def snapshot(tmp_path):
    return {str(f.relative_to(tmp_path)): f.read_bytes() for f in tmp_path.rglob("*")
            if f.is_file() and f.name != "shared-accounts.json" and "state" not in f.parts}


POSTS = [("/api/accounts", {"name": "n82", "kind": "api_key", "value": "SOME_ENV"}),
         ("/api/accounts/n82/edit", {"key_env": "OTHER"}),
         ("/api/accounts/n82/delete", {"confirm": True}),
         ("/api/accounts/n82/usage", {"percent": 10}),
         ("/api/accounts/n82/login", {}),
         ("/api/accounts/n82/login/code", {"code": "x"}),
         ("/api/accounts/n82/login/cancel", {}),
         ("/api/roles", {"accounts": {"reviewer": "team82"}}),
         ("/api/roles", {"policy": "prefer-cheap"}),
         ("/api/roles", {"reset": "team82"})]


@pytest.mark.parametrize("role", ["user", "", "Admin", "admin "])
def test_non_admin_refused_and_nothing_changes(env, gateway, role):
    call, tmp_path, _ = env
    before = snapshot(tmp_path)
    for path, body in POSTS:
        assert call(path, body, role=role or None) == (403, DENIED), path
    assert snapshot(tmp_path) == before
    assert call("/api/accounts/team82/test", {}, role="user")[0] != 403  # /test stays allowed


def test_admin_works(env, gateway):
    call, tmp_path, _ = env
    assert call("/api/accounts", {"name": "n82", "kind": "api_key", "value": "SOME_ENV"}, role="admin") == (200, {"ok": True})
    assert call("/api/accounts/n82/usage", {"percent": 10}, role="admin")[0] in (200, 400)
    assert call("/api/accounts/n82/edit", {"key_env": "OTHER_ENV"}, role="admin")[0] != 403
    code, r = call("/api/roles", {"policy": "prefer-cheap"}, role="admin")
    assert code == 200 and r["can_manage"] is True and r["multi_user"] is True
    assert call("/api/accounts/n82/delete", {"confirm": True}, role="admin")[0] != 403


def test_desktop_unchanged_and_header_ignored(env):
    call, tmp_path, _ = env
    # no gateway token configured: everything is allowed, whatever the (untrusted) role header says
    assert call("/api/accounts", {"name": "d82", "kind": "api_key", "value": "SOME_ENV"}, token=False, role="user") == (200, {"ok": True})
    code, r = call("/api/roles", {"policy": "prefer-cheap"}, token=False, role="user")
    assert code == 200 and r["can_manage"] is True and r["multi_user"] is False


def test_get_allowed_for_users(env, gateway):
    call, _, _ = env
    code, r = call("/api/roles", role="user")
    assert code == 200 and r["can_manage"] is False and r["multi_user"] is True
    assert call("/api/roles", role="admin")[1]["can_manage"] is True
    assert call("/api/version", role="user")[0] == 200


def test_card(env, gateway):
    call, tmp_path, state = env
    state.mkdir()
    (state / "team82.balance.json").write_text(json.dumps(
        {"name": "team82", "provider": "deepseek", "available": True, "currency": "CNY", "total": 12.5,
         "fetched_at": "2026-12-02T10:00:00", "error": None, "api_key": SECRET}))
    r = call("/api/roles", role="user")[1]
    row = next(a for a in r["accounts"] if a["name"] == "team82")
    c = row["card"]
    assert c["provider"] == "deepseek" and c["status_text"] == "Ready"
    assert c["limit"] == {"user_limit_usd": 5.0, "left_usd": pytest.approx(5.0 - c["spent"]["today_usd"])}
    assert c["balance"] == {"name": "team82", "provider": "deepseek", "available": True, "currency": "CNY",
                            "total": 12.5, "fetched_at": "2026-12-02T10:00:00", "error": None}
    assert c["plan"] is None and "today_usd" in c["spent"] and isinstance(c["counts_tokens"], bool)
    assert not {"api_key", "key_file", "key_env"} & set(json.dumps(r).replace('"', " ").split()) and ENV not in json.dumps(r)


def test_personal_card_provider():
    mk = lambda **k: {"name": "p82", **k}
    assert server._provider(mk(kind="subscription")) == "claude"
    assert server._provider(mk(kind="api_key")) == "claude"
    assert server._provider(mk(kind="custom", base_url="https://api.deepseek.com/anthropic")) == "deepseek"
    assert server._provider(mk(kind="custom", base_url="https://other.example/x")) == "other"


def test_status_text():
    t = server._status_text
    assert t({"status": "ok"}) == "Ready"
    assert t({"status": "cooldown", "until": "2026-12-02T14:30:00"}) == "Resting until 14:30 after a rate limit"
    assert t({"status": "user_limit"}).startswith("Your daily limit is used up")
    assert t({"status": "no_key", "shared": True}) == "No API key on the server"
    assert t({"status": "auth_failed"}) == "Login failed"


def test_read_balance_tolerates_missing_and_bad(env):
    _, tmp_path, state = env
    assert shared_accts.read_balance("team82") is None  # no file
    state.mkdir(exist_ok=True)
    f = state / "team82.balance.json"
    f.write_text("{not json")
    assert shared_accts.read_balance("team82") is None
    assert f.exists()  # a bad file is left alone
    f.write_text("[1, 2]")
    assert shared_accts.read_balance("team82") is None
    f.write_text(json.dumps({"total": 3, "api_key": "x"}))
    b = shared_accts.read_balance("team82")
    assert b["total"] == 3 and "api_key" not in b
