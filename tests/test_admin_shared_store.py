"""Admin-managed shared accounts: the shared store, its routes, the instance files and the env of an instance."""
import json
import stat

import pytest

from agentdesk.gateway import shared_accounts as sa
from agentdesk.gateway.shared_store import PROVIDERS, SharedStore, SharedStoreError
from test_admin import call, login
from test_gateway import Client, cheap_scrypt, fake_command, gw  # noqa: F401  (fixtures)

KEY = "dsk-0123456789abcdef-secret"
NEW_KEY = "dsk-fedcba9876543210-other"
SERVER = {"name": "team", "kind": "api_key", "key_env": "TEAM_KEY_ENV", "models": {}, "auto": True,
          "users": ["*"], "user_limit_usd": None, "user_limits": {}}


def all_text(gw) -> str:
    """Every file the key must never reach: audit log, state dir, every user's instance file, the store file."""
    parts = [(gw.home / "audit.log").read_text(errors="replace")]
    for f in (gw.home / "shared-accounts.json", *gw.home.glob("users/*/shared-accounts.json")):
        if f.is_file():
            parts.append(f.read_text())
    if gw.shared_state.is_dir():
        parts += [f.read_text(errors="replace") for f in gw.shared_state.rglob("*") if f.is_file()]
    return "\n".join(parts)


def test_deepseek_create_edit_delete(gw):
    bob = login(gw, "bob")
    answers = []
    st, j = call(bob, "POST", "/admin/api/shared-accounts",
                 {"name": "deep", "provider": "deepseek", "users": "alice", "user_limit_usd": "2.5", "key": KEY})
    answers.append(json.dumps(j))
    assert st == 200 and j["ok"] and "restart_needed" in j, j
    d = gw.admin.shared_store.get("deep")
    assert d["base_url"] == PROVIDERS["deepseek"]["base_url"] == "https://api.deepseek.com/anthropic"
    assert d["models"] == {"haiku": "deepseek-chat", "sonnet": "deepseek-chat", "opus": "deepseek-reasoner"}
    assert d["kind"] == "custom" and d["provider"] == "deepseek" and d["source"] == "admin"
    assert d["key_env"] == sa.env_name("deep") and d["user_limit_usd"] == 2.5
    secrets = gw.home / "secrets"
    key_file = secrets / "deep.key"
    assert stat.S_IMODE(secrets.stat().st_mode) == 0o700 and stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert key_file.read_text().strip() == KEY
    stored = json.loads((gw.home / "shared-accounts.json").read_text())
    assert stored["version"] == 1 and stored["accounts"][0]["secret_file"] == str(key_file)

    # the listing: new row keys, no secret
    st, _r, out = bob.req("GET", "/admin/api/shared-accounts", b"")
    answers.append(out.decode())
    row = next(a for a in json.loads(out)["accounts"] if a["name"] == "deep")
    assert row["source"] == "admin" and row["editable"] is True and row["provider"] == "deepseek"
    assert row["has_key"] is True and row["models"]["opus"] == "deepseek-reasoner"
    assert row["base_url"] == "https://api.deepseek.com/anthropic"
    assert "tokens_by_user" in row and "totals_by_user" in row
    for k in ("key", "key_file", "secret_file", "key_env"):
        assert k not in row

    # the instance side
    alice = json.loads((gw.home / "users" / "alice" / "shared-accounts.json").read_text())
    a = next(x for x in alice["accounts"] if x["name"] == "deep")
    assert a["provider"] == "deepseek" and a["key_env"] == "AGENTDESK_SHARED_KEY_DEEP"
    for k in ("secret_file", "key_file", "key"):
        assert k not in a
    assert all(x["name"] != "deep" for x in sa.allowed(gw.shared_defs(), "bob"))
    assert gw.shared_env("alice")["AGENTDESK_SHARED_KEY_DEEP"] == KEY
    assert "AGENTDESK_SHARED_KEY_DEEP" not in gw.shared_env("bob")
    assert gw.shared_state.is_dir()

    # edit without a key: the key file is unchanged; a custom model overrides the template
    before = key_file.stat().st_mtime_ns
    st, j = call(bob, "POST", "/admin/api/shared-accounts/deep",
                 {"provider": "deepseek", "users": "alice,bob", "model_opus": "deepseek-chat", "key": ""})
    answers.append(json.dumps(j))
    assert st == 200, j
    assert key_file.stat().st_mtime_ns == before and key_file.read_text().strip() == KEY
    d = gw.admin.shared_store.get("deep")
    assert d["models"]["opus"] == "deepseek-chat" and d["users"] == ["alice", "bob"]
    assert gw.shared_env("bob")["AGENTDESK_SHARED_KEY_DEEP"] == KEY
    assert any(x["name"] == "deep" for x in
               json.loads((gw.home / "users" / "bob" / "shared-accounts.json").read_text())["accounts"])
    assert KEY not in all_text(gw)

    # a new key replaces the old one
    st, j = call(bob, "POST", "/admin/api/shared-accounts", {"name": "deep", "provider": "deepseek", "users": "alice",
                                                                "key": NEW_KEY})
    answers.append(json.dumps(j))
    assert st == 200 and key_file.read_text().strip() == NEW_KEY
    assert not (gw.home / "users" / "bob" / "shared-accounts.json").exists() or all(
        x["name"] != "deep" for x in json.loads((gw.home / "users" / "bob" / "shared-accounts.json").read_text())["accounts"])

    # delete: the key file is gone, the instance file no longer lists it
    st, j = call(bob, "POST", "/admin/api/shared-accounts/deep/delete")
    answers.append(json.dumps(j))
    assert st == 200 and j["ok"] and "restart_needed" in j
    assert not key_file.exists() and gw.admin.shared_store.get("deep") is None
    p = gw.home / "users" / "alice" / "shared-accounts.json"
    assert not p.exists() or all(x["name"] != "deep" for x in json.loads(p.read_text())["accounts"])
    assert call(bob, "POST", "/admin/api/shared-accounts/deep/delete")[0] == 404
    audit = (gw.home / "audit.log").read_text()
    assert "shared account saved" in audit and "shared account removed" in audit
    for secret in (KEY, NEW_KEY):
        assert secret not in all_text(gw) and all(secret not in x for x in answers)


def test_restart_needed_lists_running_allowed_users(gw):
    alice, bob = login(gw, "alice"), login(gw, "bob")
    assert alice.req("GET", "/whoami")[0] == 200  # alice's instance runs
    st, j = call(bob, "POST", "/admin/api/shared-accounts", {"name": "k", "provider": "claude", "users": "*", "key": KEY})
    assert st == 200 and "alice" in j["restart_needed"]
    st, j = call(bob, "POST", "/admin/api/shared-accounts/k", {"provider": "claude", "users": "*"})
    assert st == 200 and j["restart_needed"] == []  # same users, same key: nothing to restart
    assert "alice" in call(bob, "POST", "/admin/api/shared-accounts/k/delete")[1]["restart_needed"]


def test_validation(gw):
    bob = login(gw, "bob")
    base = {"name": "x", "provider": "other", "base_url": "https://llm.example/anthropic", "users": "*", "key": KEY}
    for bad in ({"key": ""}, {"provider": "openai"}, {"base_url": ""}, {"base_url": "http://evil.example"},
                {"users": "Not A User"}, {"user_limit_usd": "-1"}, {"strength": "huge"}, {"model_sonnet": "bad id"},
                {"name": "a/b"}, {"provider": "claude"}):
        st, j = call(bob, "POST", "/admin/api/shared-accounts", {**base, **bad})
        assert st == 400, (bad, j)
        assert KEY not in json.dumps(j)
    assert call(bob, "POST", "/admin/api/shared-accounts", base)[0] == 200
    assert call(bob, "POST", "/admin/api/shared-accounts/x", {"name": "y", "provider": "other",
                                                               "base_url": "https://llm.example"})[0] == 400
    assert call(bob, "POST", "/admin/api/shared-accounts/nope", {"provider": "claude"})[0] == 404


def test_server_toml_accounts_are_read_only(gw, monkeypatch):
    monkeypatch.setenv("TEAM_KEY_ENV", "sk-server-key-1234567890")
    gw.cfg["accounts"] = [dict(SERVER)]
    bob = login(gw, "bob")
    st, j = call(bob, "POST", "/admin/api/shared-accounts/team", {"provider": "claude", "users": "*", "key": KEY})
    assert st == 403 and "server.toml" in j["error"]
    st, j = call(bob, "POST", "/admin/api/shared-accounts/team/delete")
    assert st == 403 and "server.toml" in j["error"]
    st, j = call(bob, "POST", "/admin/api/shared-accounts", {"name": "team", "provider": "claude", "users": "*", "key": KEY})
    assert st == 409
    assert not (gw.home / "secrets" / "team.key").exists()
    rows = call(bob, "GET", "/admin/api/shared-accounts")[1]["accounts"]
    row = next(a for a in rows if a["name"] == "team")
    assert row["source"] == "server" and row["editable"] is False and row["provider"] == "claude"
    assert KEY not in all_text(gw)


@pytest.mark.parametrize("method,path", [
    ("GET", "/admin/api/shared-accounts"), ("POST", "/admin/api/shared-accounts"),
    ("POST", "/admin/api/shared-accounts/x"), ("POST", "/admin/api/shared-accounts/x/delete"),
])
def test_non_admin_gets_403(gw, method, path):
    st, _ = call(login(gw, "alice"), method, path, {"name": "x", "provider": "claude", "users": "*", "key": KEY}
                 if method == "POST" else None)
    assert st == 403
    assert not (gw.home / "secrets" / "x.key").exists()


def test_role_header_is_trusted(gw):
    for name, role in (("alice", "user"), ("bob", "admin")):
        st, _, body = login(gw, name).req("GET", "/headers", headers={"X-AgentDesk-Role": "admin" if role == "user" else "user"})
        seen = {k.lower(): v for k, v in json.loads(body).items()}
        assert st == 200 and seen["x-agentdesk-role"] == role


def test_store_unit(tmp_path):
    s = SharedStore(tmp_path)
    with pytest.raises(SharedStoreError) as e:
        s.put({"name": "team", "provider": "claude", "users": ["*"], "key": KEY}, "bob", reserved={"team"})
    assert e.value.code == 409
    d = s.put({"name": "c", "provider": "claude", "users": ["*"], "key": KEY}, "bob")
    assert d["kind"] == "api_key" and "base_url" not in d and sa.resolve_key(d) == KEY
    assert s.secret_path("c") == tmp_path / "secrets" / "c.key"
    assert [x["name"] for x in s.list()] == ["c"]
    assert s.delete("c") and not s.delete("c") and not s.secret_path("c").exists()


def test_provider_of():
    assert sa.provider_of({"kind": "custom", "base_url": "https://api.deepseek.com/anthropic"}) == "deepseek"
    assert sa.provider_of({"kind": "api_key"}) == "claude"
    assert sa.provider_of({"kind": "custom", "base_url": "https://api.example.com"}) == "other"
    assert sa.provider_of({"kind": "custom", "base_url": "https://x", "provider": "deepseek"}) == "deepseek"
