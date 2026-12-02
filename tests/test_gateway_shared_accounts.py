import json
import os
import stat

import pytest

from agentdesk.gateway import app, config, shared_accounts as sa
from agentdesk.gateway.instances import InstanceManager

KEY = "tok-0123456789-secret-value"


def acct(**kw):
    d = {"name": "team-glm", "base_url": "https://api.example.com/anthropic", "key_env": "TEAM_GLM_KEY",
         "models": {"sonnet": "glm-4.6"}, "users": ["alice"]}
    d.update(kw)
    return d


def test_parse_valid_and_defaults():
    [d] = sa.parse([acct(strength="strong", user_limit_usd=5, user_limits={"alice": 7.5}, key_file="/etc/k.env")])
    assert d["kind"] == "custom" and d["auto"] is True and d["strength"] == "strong"
    assert d["user_limit_usd"] == 5.0 and d["user_limits"] == {"alice": 7.5} and d["key_file"] == "/etc/k.env"
    [k] = sa.parse([{"name": "k", "kind": "api_key", "key_env": "MY_KEY", "users": ["*"]}])
    assert k["kind"] == "api_key" and "base_url" not in k
    [n] = sa.parse([acct()])
    assert n["user_limit_usd"] is None
    assert sa.parse([{"name": "x", "base_url": "https://h.example", "key_env": "K"}])[0]["users"] == []


@pytest.mark.parametrize("bad, text", [
    ({"name": "a/b"}, "name"),
    ({"kind": "subscription"}, "subscription"),
    ({"base_url": "http://evil.example"}, "base_url"),
    ({"key_env": "sk-ant-abcdef123456"}, "key_env"),
    ({"key_env": "has space"}, "key_env"),
    ({"models": {"gpt": "x"}}, "models"),
    ({"models": {"sonnet": "bad id"}}, "models"),
    ({"user_limit_usd": -1}, "user_limit_usd"),
    ({"user_limits": {"alice": -0.5}}, "user_limits"),
    ({"strength": "huge"}, "strength"),
    ({"auto": "yes"}, "auto"),
    ({"users": "alice"}, "users"),
    ({"key_file": "relative.env"}, "key_file"),
])
def test_parse_rejects(bad, text):
    with pytest.raises(ValueError) as e:
        sa.parse([acct(**bad)])
    assert text in str(e.value)


def test_parse_rejects_duplicate_name():
    with pytest.raises(ValueError, match="twice"):
        sa.parse([acct(), acct()])


def test_allowed():
    defs = sa.parse([acct(name="a", users=["alice"]), acct(name="b", users=["*"]), acct(name="c", users=[])])
    assert [d["name"] for d in sa.allowed(defs, "alice")] == ["a", "b"]
    assert [d["name"] for d in sa.allowed(defs, "bob")] == ["b"]


def test_env_name():
    assert sa.env_name("team-glm.2") == "AGENTDESK_SHARED_KEY_TEAM_GLM_2"


def test_resolve_key_env_then_file(tmp_path, monkeypatch):
    f = tmp_path / "k.env"
    f.write_text(f"# c\nexport TEAM_GLM_KEY='{KEY}'\n")
    [d] = sa.parse([acct(key_file=str(f))])
    monkeypatch.delenv("TEAM_GLM_KEY", raising=False)
    assert sa.resolve_key(d) == KEY
    monkeypatch.setenv("TEAM_GLM_KEY", "from-env")
    assert sa.resolve_key(d) == "from-env"
    monkeypatch.delenv("TEAM_GLM_KEY")
    assert sa.resolve_key(acct(key_file=str(tmp_path / "none"))) == ""


def test_state_dir(tmp_path):
    assert sa.state_dir(tmp_path, {}) == tmp_path / "shared-accounts"
    assert sa.state_dir(tmp_path, {"shared_state_dir": "/x/y"}).as_posix() == "/x/y"


def test_instance_file_contract_and_no_secrets(tmp_path, monkeypatch):
    f = tmp_path / "secret-keys.env"
    f.write_text(f"TEAM_GLM_KEY={KEY}\n")
    monkeypatch.setenv("TEAM_GLM_KEY", KEY)
    defs = sa.parse([acct(users=["alice", "bob"], key_file=str(f), strength="weak", user_limit_usd=3,
                          user_limits={"bob": 0}),
                     {"name": "k", "kind": "api_key", "key_env": "OTHER_KEY", "users": ["bob"]}])
    data = sa.instance_file(defs, "alice", tmp_path / "st")
    assert data == {"version": 1, "user": "alice", "state_dir": str(tmp_path / "st"), "accounts": [{
        "name": "team-glm", "kind": "custom", "provider": "other", "base_url": "https://api.example.com/anthropic",
        "models": {"sonnet": "glm-4.6"}, "strength": "weak", "auto": True,
        "key_env": "AGENTDESK_SHARED_KEY_TEAM_GLM", "user_limit_usd": 3.0}]}
    bob = sa.instance_file(defs, "bob", tmp_path / "st")
    assert [a["user_limit_usd"] for a in bob["accounts"]] == [0.0, None]
    assert "base_url" not in bob["accounts"][1] and "strength" not in bob["accounts"][1]
    text = json.dumps(bob) + json.dumps(data)
    for secret in (KEY, str(f), "TEAM_GLM_KEY\"", "OTHER_KEY"):
        assert secret not in text
    assert '"TEAM_GLM_KEY"' not in text


def test_write_instance_file(tmp_path):
    data = sa.instance_file(sa.parse([acct()]), "alice", tmp_path)
    sa.write_instance_file(tmp_path, data)
    p = tmp_path / "shared-accounts.json"
    assert json.loads(p.read_text()) == data
    assert stat.S_IMODE(p.stat().st_mode) == 0o644
    sa.write_instance_file(tmp_path, sa.instance_file(sa.parse([acct()]), "bob", tmp_path))
    assert not p.exists()
    sa.write_instance_file(tmp_path, {"accounts": []})  # nothing to remove: no error


class FakeMgr(InstanceManager):
    pass


def make_gw(tmp_path, accounts_toml):
    home = tmp_path / "srv"
    home.mkdir()
    (home / "server.toml").write_text('host = "127.0.0.1"\nport = 0\ndisk_reserve_gb = 0\n' + accounts_toml)
    cfg = config.load(home)
    mgr = InstanceManager(home, cfg, command=lambda *a: ["true"])
    return app.Gateway(home, cfg, instances=mgr), home


TOML = f'''
[[accounts]]
name = "team-glm"
base_url = "https://api.example.com/anthropic"
key_env = "TEAM_GLM_KEY"
users = ["alice"]
user_limit_usd = 4.0
'''


def test_prepare_instance_allowed_and_not(tmp_path, monkeypatch):
    monkeypatch.setenv("TEAM_GLM_KEY", KEY)
    g, home = make_gw(tmp_path, TOML)
    assert g.shared_state.is_dir() and stat.S_IMODE(g.shared_state.stat().st_mode) == 0o770
    ah, bh = tmp_path / "alice", tmp_path / "bob"
    ah.mkdir(), bh.mkdir()
    hidden_a = g.prepare_instance("alice", ah)
    hidden_b = g.prepare_instance("bob", bh)
    data = json.loads((ah / "shared-accounts.json").read_text())
    assert data["accounts"][0]["name"] == "team-glm" and data["accounts"][0]["user_limit_usd"] == 4.0
    assert not (bh / "shared-accounts.json").exists()
    assert "TEAM_GLM_KEY" in hidden_a and "TEAM_GLM_KEY" in hidden_b
    assert "AGENTDESK_SHARED_KEY_TEAM_GLM" not in hidden_a and "AGENTDESK_SHARED_KEY_TEAM_GLM" in hidden_b
    assert g.instances.extra_env("alice", ah)["AGENTDESK_SHARED_KEY_TEAM_GLM"] == KEY
    assert "AGENTDESK_SHARED_KEY_TEAM_GLM" not in g.instances.extra_env("bob", bh)
    audit = (home / "audit.log").read_text()
    assert "team-glm" in audit and KEY not in audit


def test_no_accounts_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("TEAM_GLM_KEY", raising=False)
    g, home = make_gw(tmp_path, "")
    uh = tmp_path / "alice"
    uh.mkdir()
    hidden = g.prepare_instance("alice", uh)
    assert not (uh / "shared-accounts.json").exists()
    assert not any(k.startswith("AGENTDESK_SHARED_KEY_") for k in g.instances.extra_env("alice", uh))
    assert not any("SHARED" in k or k == "TEAM_GLM_KEY" for k in hidden)
    assert not g.shared_state.exists()


def test_config_load_rejects_bad_accounts(tmp_path):
    home = tmp_path / "srv"
    home.mkdir()
    (home / "server.toml").write_text('[[accounts]]\nname = "x"\nkind = "subscription"\n')
    with pytest.raises(SystemExit, match="subscription"):
        config.load(home)
    (home / "server.toml").write_text(TOML)
    assert config.load(home)["accounts"][0]["name"] == "team-glm"
    assert "# [[accounts]]" in config.EXAMPLE
