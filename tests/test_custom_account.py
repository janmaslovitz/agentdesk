import tomllib
import urllib.request

import pytest

from agentdesk import core
from agentdesk.core import Project

CUSTOM = {"name": "deepseek", "kind": "custom", "base_url": "https://api.deepseek.com/anthropic",
          "key_env": "TEST_DS_KEY_053", "key_file": "",
          "models": {"haiku": "deepseek-chat", "sonnet": "deepseek-chat", "opus": "deepseek-reasoner"}}


def test_custom_env(monkeypatch):
    monkeypatch.setenv("TEST_DS_KEY_053", "sekret")
    env = core.account_env(CUSTOM)
    assert env["ANTHROPIC_BASE_URL"] == CUSTOM["base_url"]
    assert env["ANTHROPIC_AUTH_TOKEN"] == "sekret"
    assert env["ANTHROPIC_API_KEY"] == ""
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "deepseek-chat"
    assert env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "deepseek-chat"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "deepseek-reasoner"
    assert env["ANTHROPIC_SMALL_FAST_MODEL"] == "deepseek-chat"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    assert "CLAUDE_CONFIG_DIR" not in env


def test_missing_key(monkeypatch):
    monkeypatch.delenv("TEST_DS_KEY_053", raising=False)
    assert "ANTHROPIC_AUTH_TOKEN" not in core.account_env(CUSTOM)
    assert core.account_key(CUSTOM) == ""


def test_key_file(monkeypatch, tmp_path):
    f = tmp_path / ".env"
    f.write_text('# c\n\nOTHER=x\nexport TEST_DS_KEY_053="filekey"\n')
    acct = {**CUSTOM, "key_file": str(f)}
    monkeypatch.delenv("TEST_DS_KEY_053", raising=False)
    assert core.account_key(acct) == "filekey"
    assert core.account_env(acct)["ANTHROPIC_AUTH_TOKEN"] == "filekey"
    monkeypatch.setenv("TEST_DS_KEY_053", "envkey")
    assert core.account_key(acct) == "envkey"
    f.write_text("TEST_DS_KEY_053='q'\n")
    monkeypatch.delenv("TEST_DS_KEY_053")
    assert core.account_key(acct) == "q"
    assert core.account_key({**CUSTOM, "key_file": str(tmp_path / "nope")}) == ""


def test_other_kinds_unchanged(monkeypatch, tmp_path):
    monkeypatch.setenv("TEST_AK_053", "k")
    assert core.account_env({"kind": "api_key", "key_env": "TEST_AK_053"}) == {"ANTHROPIC_API_KEY": "k"}
    assert core.account_env({"kind": "api_key", "key_env": "NOPE_053"}) == {}
    assert core.account_env({"kind": "subscription", "config_dir": str(tmp_path)}) == {"CLAUDE_CONFIG_DIR": str(tmp_path)}
    assert core.account_env({"kind": "subscription", "config_dir": ""}) == {}


def test_predicates():
    assert core.is_custom(CUSTOM) and not core.is_custom({"kind": "api_key"})
    assert core.usage_capable({}) and core.usage_capable({"kind": "subscription"})
    assert not core.usage_capable({"kind": "api_key"}) and not core.usage_capable(CUSTOM)


def test_resolve_model():
    assert core.resolve_model(CUSTOM, "opus") == "deepseek-reasoner"
    assert core.resolve_model(CUSTOM, "other") == "other"
    assert core.resolve_model(CUSTOM, None) is None
    assert core.resolve_model({"kind": "subscription", "models": {"opus": "x"}}, "opus") == "opus"
    assert core.resolve_model({"kind": "api_key"}, "opus") == "opus"


def test_options_maps_model(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "settings", lambda: {"accounts": [CUSTOM]})
    p = Project("x", tmp_path, {"account": "deepseek"})
    o = core.options(p, model="opus")
    assert o.model == "deepseek-reasoner"
    assert o.env["ANTHROPIC_BASE_URL"] == CUSTOM["base_url"]


def test_no_usage_for_custom(monkeypatch):
    monkeypatch.setattr(core, "settings", lambda: {"accounts": [CUSTOM], "limits": {"usage_auto": True}})

    def boom(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(core.UsageUnavailable, match="custom-provider"):
        core.fetch_usage("deepseek")
    assert core.refresh_usage("deepseek", force=True) is None


def test_default_settings_accounts():
    data = tomllib.loads(core.DEFAULT_SETTINGS)
    assert [a["name"] for a in data["accounts"]] == ["default"]
