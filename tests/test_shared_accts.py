import json
import threading

import pytest

from agentdesk import core, shared_accts as sa


def _acct(name="team-x", **kw):
    return {"name": name, "kind": "custom", "base_url": "http://x.invalid", "models": {"sonnet": "m1"},
            "strength": 2, "auto": False, "key_env": "AGENTDESK_SHARED_KEY_TEAMX", "user_limit_usd": 5, **kw}


@pytest.fixture
def shared(tmp_path):
    def write(accounts, state=True):
        d = {"version": 1, "user": "me", "accounts": accounts}
        if state:
            d["state_dir"] = str(tmp_path / "state")
        sa.path().write_text(json.dumps(d), encoding="utf-8")
    yield write
    sa.path().unlink(missing_ok=True)


def test_load_and_accounts(shared):
    assert sa.load() == {} or not sa.path().exists()
    shared([_acct()])
    assert sa.user() == "me"
    a = sa.accounts()
    assert a[0]["shared"] is True and a[0]["name"] == "team-x"
    assert "shared" not in sa.load()["accounts"][0]
    assert sa.is_shared("team-x") and sa.limit_usd("team-x") == 5.0
    assert sa.limit_usd("nope") is None


def test_unreadable_file(shared):
    sa.path().write_text("{nope", encoding="utf-8")
    assert sa.load() == {} and sa.accounts() == []


def test_personal_wins(shared):
    personal = core.settings()["accounts"][0]["name"]
    shared([_acct(personal), _acct()])
    assert not sa.is_shared(personal)
    names = [a["name"] for a in core.all_accounts()]
    assert names[: len(core.settings()["accounts"])] == [a["name"] for a in core.settings()["accounts"]]
    assert names.count(personal) == 1 and "team-x" in names
    assert not core.account(personal).get("shared")


def test_lookup_and_roles(shared, monkeypatch):
    shared([_acct()])
    assert core.account("team-x")["shared"] is True
    assert core.account("zzz-unknown").get("shared") is None
    assert core.role_account(None, "team-x")["name"] == "team-x"
    monkeypatch.setattr(core, "write_atomic", lambda *a, **k: None)
    assert core.set_role_accounts({"router": "team-x"}) is None
    assert core.set_role_accounts({"router": "zzz-unknown"})
    monkeypatch.setenv("AGENTDESK_SHARED_KEY_TEAMX", "fake-secret-value-123")
    assert core.account_key(core.account("team-x")) == "fake-secret-value-123"
    assert "fake-secret-value-123" in core.account_env(core.account("team-x")).values()
    assert "fake-secret-value-123" not in core._redact("token fake-secret-value-123 here")


def test_no_file_unchanged():
    sa.path().unlink(missing_ok=True)
    assert core.all_accounts() == core.settings()["accounts"]
    assert all(r["known"] for r in core.role_rows() if not r["account"])


def test_state(shared):
    assert sa.read_state("missing") == {}
    shared([_acct()])
    assert sa.read_state("missing") == {}

    def bump(s):
        s["n"] = s.get("n", 0) + 1

    ts = [threading.Thread(target=lambda: [sa.update_state("team/x", bump) for _ in range(10)]) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sa.read_state("team/x")["n"] == 50
    assert (sa.state_dir() / "team_x.json").exists()
