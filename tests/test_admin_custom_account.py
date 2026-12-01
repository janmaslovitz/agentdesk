"""Custom-provider accounts in the gateway: validation, public view, settings.toml sync, env filtering."""
import tomllib
from types import SimpleNamespace

import pytest

from agentdesk.gateway import admin as admin_mod
from agentdesk.gateway import app as gwapp

GOOD = dict(base_url="https://api.example.com/anthropic", key_env="EXAMPLE_KEY",
            models={"haiku": "m-small", "opus": "vendor/m-big:1.0"}, key_file="/etc/keys/example")


def store(tmp_path):
    return admin_mod.AccountStore(tmp_path)


def test_put_round_trip(tmp_path):
    s = store(tmp_path)
    s.put("ex", "custom", **GOOD)
    row = next(a for a in s.list() if a["name"] == "ex")
    assert row == {"name": "ex", "kind": "custom", **GOOD}
    pub = next(a for a in s.public() if a["name"] == "ex")
    assert pub["base_url"] == GOOD["base_url"] and pub["key_env"] == "EXAMPLE_KEY" and pub["models"] == GOOD["models"]


@pytest.mark.parametrize("over", [
    {"key_env": "sk-ant-abcdefghijklmnop"}, {"key_env": "sk-" + "a" * 30}, {"key_env": "has space"},
    {"base_url": "http://example.com"}, {"base_url": "ftp://x"}, {"base_url": ""},
    {"models": {"gpt": "x"}}, {"models": {"haiku": "bad value!"}}, {"models": {"haiku": "a" * 81}},
    {"key_file": "relative/path"}, {"key_file": "/a\nb"},
])
def test_put_rejects(tmp_path, over):
    with pytest.raises(admin_mod.AdminError):
        store(tmp_path).put("ex", "custom", **{**GOOD, **over})


def test_put_accepts_localhost(tmp_path):
    s = store(tmp_path)
    s.put("a", "custom", key_env="K", base_url="http://localhost:8080/v1")
    s.put("b", "custom", key_env="K", base_url="http://127.0.0.1:9")


def test_sync_parses(tmp_path):
    s = store(tmp_path)
    s.put("ex", "custom", **GOOD)
    s.put("plain", "api_key", key_env="PLAIN_KEY")
    admin_mod.sync_accounts(tmp_path / "u", ["ex", "plain"], s.list())
    d = tomllib.loads((tmp_path / "u" / "settings.toml").read_text(encoding="utf-8"))
    by = {a["name"]: a for a in d["accounts"]}
    assert by["ex"] == {"name": "ex", "kind": "custom", **GOOD}
    assert by["plain"] == {"name": "plain", "kind": "api_key", "key_env": "PLAIN_KEY"}


def test_sync_without_key_file_or_models(tmp_path):
    s = store(tmp_path)
    s.put("ex", "custom", key_env="K", base_url="https://h.example")
    admin_mod.sync_accounts(tmp_path / "u", ["ex"], s.list())
    a = tomllib.loads((tmp_path / "u" / "settings.toml").read_text(encoding="utf-8"))["accounts"][0]
    assert "key_file" not in a and a["models"] == {}


def test_prepare_instance_filters_custom_env(tmp_path):
    s = store(tmp_path)
    s.put("mine", "custom", key_env="MINE_KEY", base_url="https://h.example")
    s.put("other", "custom", key_env="OTHER_KEY", base_url="https://h.example")
    fake = SimpleNamespace(
        users=SimpleNamespace(prune_projects=lambda *a: None, get=lambda n: {"accounts": ["mine"]}),
        storage=SimpleNamespace(write_policy=lambda *a: None),
        admin=SimpleNamespace(accounts=s))
    out = gwapp.Gateway.prepare_instance(fake, "alice", tmp_path / "home")
    assert "OTHER_KEY" in out and "MINE_KEY" not in out
