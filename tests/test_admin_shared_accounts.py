"""Admin view of the server.toml shared accounts and per-user spend (read-only)."""
import datetime as dt
import json

from agentdesk.gateway import shared_accounts
from test_admin import call, login
from test_gateway import Client, cheap_scrypt, fake_command, gw  # noqa: F401  (fixtures)

KEY = "sk-secret-value-123456"
KEY_FILE = "/etc/agentdesk/secret-keys.env"


def test_usage_missing_or_bad_file(tmp_path):
    u = shared_accounts.usage(tmp_path, "nope")
    assert u["status"] == "ok" and u["spent_by_user"] == {}
    (tmp_path / "bad.json").write_text("{not json")
    assert shared_accounts.usage(tmp_path, "bad")["spent_by_user"] == {}


def write_state(gw, name="team"):
    today = dt.date.today()
    old = today - dt.timedelta(days=100)
    (gw.shared_state / f"{name}.json").write_text(json.dumps({"spent_by_user": {
        "alice": {today.isoformat(): 1.5, (today - dt.timedelta(days=2)).isoformat(): 2.0, old.isoformat(): 9.0}}}))


def setup(gw, monkeypatch):
    monkeypatch.setenv("TEAM_KEY_ENV", KEY)
    gw.cfg["accounts"] = [{"name": "team", "kind": "api_key", "key_env": "TEAM_KEY_ENV", "key_file": KEY_FILE,
                           "models": {}, "auto": True, "users": ["*"], "user_limit_usd": 5.0,
                           "user_limits": {"alice": 3.0}, "strength": "strong"}]
    gw.shared_state.mkdir(parents=True, exist_ok=True)
    write_state(gw)


def test_admin_lists_accounts_with_spend(gw, monkeypatch):
    setup(gw, monkeypatch)
    st, j = call(login(gw, "bob"), "GET", "/admin/api/shared-accounts")
    assert st == 200
    a = next(x for x in j["accounts"] if x["name"] == "team")
    assert a["has_key"] is True and a["strength"] == "strong" and a["user_limits"] == {"alice": 3.0}
    assert a["user_limit_usd"] == 5.0 and a["users"] == ["*"] and a["status"] == "ok"
    assert a["spent_by_user"]["alice"] == {"today": 1.5, "month": 3.5}


def test_normal_user_gets_403(gw, monkeypatch):
    setup(gw, monkeypatch)
    assert call(login(gw, "alice"), "GET", "/admin/api/shared-accounts")[0] == 403


def test_response_has_no_secrets(gw, monkeypatch):
    setup(gw, monkeypatch)
    st, _r, out = login(gw, "bob").req("GET", "/admin/api/shared-accounts", b"")
    text = out.decode()
    assert st == 200 and KEY not in text and KEY_FILE not in text and "key_file" not in text and "TEAM_KEY_ENV" not in text
