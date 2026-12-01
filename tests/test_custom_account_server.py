"""Dashboard support for kind="custom" accounts: add_account, account_rows, usage loop, LoginFlow."""

import tomllib

import pytest

from agentdesk import core, server


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    core.settings()  # writes the default settings.toml into the temp home
    return tmp_path


def accounts(home):
    return tomllib.loads((home / "settings.toml").read_text(encoding="utf-8")).get("accounts", [])


def test_add_custom_writes_parseable_block(home):
    err = server.add_account("ds", "custom", "DEEPSEEK_API_KEY", "https://api.deepseek.com/anthropic",
                             {"haiku": "deepseek-chat", "opus": "deepseek-reasoner"}, "/home/me/.env")
    assert err is None
    a = next(x for x in accounts(home) if x["name"] == "ds")
    assert a == {"name": "ds", "kind": "custom", "base_url": "https://api.deepseek.com/anthropic", "key_env": "DEEPSEEK_API_KEY",
                 "key_file": "/home/me/.env", "models": {"haiku": "deepseek-chat", "opus": "deepseek-reasoner"}}
    assert (home / "settings.toml").read_text().index('name = "ds"') < (home / "settings.toml").read_text().index("[limits]")


def test_add_custom_defaults(home):
    assert server.add_account("ds2", "custom", "K_ENV", "http://localhost:8080") is None
    a = next(x for x in accounts(home) if x["name"] == "ds2")
    assert a["models"] == {"haiku": "deepseek-chat", "sonnet": "deepseek-chat", "opus": "deepseek-reasoner"}
    assert "key_file" not in a


@pytest.mark.parametrize("kw", [
    {"base_url": "http://example.com"},
    {"base_url": ""},
    {"value": "sk-ant-abc123"},
    {"value": "lowercase"},
    {"models": {"gpt": "x"}},
    {"models": {"haiku": "bad value!"}},
    {"key_file": "relative/.env"},
    {"key_file": "/a/b\n.env"},
])
def test_add_custom_rejects(home, kw):
    before = (home / "settings.toml").read_text()
    args = {"value": "DEEPSEEK_API_KEY", "base_url": "https://x.example/anthropic", **kw}
    err = server.add_account("bad", "custom", args.pop("value"), **args)
    assert isinstance(err, str) and err
    assert (home / "settings.toml").read_text() == before


def test_account_rows_custom(home, monkeypatch):
    server.add_account("ds", "custom", "TEST_DS_KEY_054", "https://x.example/anthropic")
    monkeypatch.delenv("TEST_DS_KEY_054", raising=False)
    row = next(r for r in server.account_rows() if r["name"] == "ds")
    assert row["ready"] is False and row["auto_error"] is None and row["email"] == ""
    assert row["where"] == "https://x.example/anthropic · key from $TEST_DS_KEY_054 (not set)"
    monkeypatch.setenv("TEST_DS_KEY_054", "secret")
    row = next(r for r in server.account_rows() if r["name"] == "ds")
    assert row["ready"] is True and row["where"] == "https://x.example/anthropic · key from $TEST_DS_KEY_054"


def test_usage_loop_skips_custom(home, monkeypatch):
    server.add_account("ds", "custom", "TEST_DS_KEY_054", "https://x.example/anthropic")
    seen = []
    monkeypatch.setattr(core, "refresh_usage", lambda name: seen.append(name))
    monkeypatch.setattr(server.QUIT, "wait", lambda t: server.QUIT.set() or True)
    try:
        server.usage_loop()
    finally:
        server.QUIT.clear()
    assert "ds" not in seen


def test_login_flow_rejects_custom(home):
    server.add_account("ds", "custom", "TEST_DS_KEY_054", "https://x.example/anthropic")
    with pytest.raises(ValueError):
        server.LoginFlow("ds")
