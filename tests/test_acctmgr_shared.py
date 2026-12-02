import datetime as dt
import json

import pytest

from agentdesk import acctmgr, core, shared_accts as sa

NOW = dt.datetime(2030, 1, 1, 12, 0, 0)
SECRET = "sk-shared-secret-value-123456"
KEY_ENV = "ACCTMGR_SHARED_TEST_KEY"


def _acct(name="team-x", limit=5, **kw):
    return {"name": name, "kind": "custom", "base_url": "http://x.invalid", "models": {"sonnet": "m1"},
            "key_env": KEY_ENV, "user_limit_usd": limit, **kw}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv(KEY_ENV, SECRET)
    st = {"accounts": [{"name": "sub"}], "routing": {}}
    monkeypatch.setattr(core, "settings", lambda: st)
    monkeypatch.setattr(core, "account_usage", lambda name: {})
    state = tmp_path / "state"
    health = core.DATA / "accounts" / "health"

    def login(user, limit=5, accts=None, state_dir=state):
        d = {"version": 1, "user": user, "accounts": accts if accts is not None else [_acct(limit=limit)]}
        if state_dir is not None:
            d["state_dir"] = str(state_dir)
        sa.path().write_text(json.dumps(d), encoding="utf-8")

    login("alice")
    yield login, state, health
    sa.path().unlink(missing_ok=True)
    if health.exists():
        for p in health.glob("team-x*.json"):
            p.unlink()


def _read(state, name="team-x"):
    return json.loads((state / f"{name}.json").read_text(encoding="utf-8"))


def test_accounts_and_is_shared(env):
    names = [a["name"] for a in acctmgr.accounts()]
    assert names.index("sub") < names.index("team-x")
    assert acctmgr.get("team-x")["shared"] is True
    assert acctmgr.is_shared("team-x") and not acctmgr.is_shared("sub")


def test_state_goes_to_state_dir(env):
    _login, state, health = env
    acctmgr.mark_failed("team-x", "overload", "busy", now=NOW)
    acctmgr.mark_exhausted("team-x", reason="limit", now=NOW)
    s = _read(state)
    assert s["cooldown_kind"] == "overload" and s["exhausted_reason"] == "limit" and s["errors"][0]["kind"] == "overload"
    assert not (health / "team-x.json").exists()
    assert acctmgr.health("team-x", NOW)["status"] == "exhausted"
    acctmgr.mark_failed("team-x", "rate_limit", "429 slow down", now=NOW)
    assert _read(state)["exhausted_reason"] == "429 slow down"
    acctmgr.mark_ok("team-x")
    assert "cooldown_until" not in _read(state)


def test_second_user_sees_same_state(env):
    login, state, _h = env
    acctmgr.mark_exhausted("team-x", until=NOW + dt.timedelta(hours=2), reason="shared limit", now=NOW)
    login("bob", limit=1)
    h = acctmgr.health("team-x", NOW)
    assert h["status"] == "exhausted" and h["reason"] == "shared limit" and not acctmgr.is_available("team-x", NOW)
    assert h["shared"] is True


def test_report_cost_per_user(env):
    login, state, _h = env
    acctmgr.report_cost("team-x", 1.5, now=NOW)
    acctmgr.report_cost("team-x", 0.5, now=NOW)
    login("bob")
    acctmgr.report_cost("team-x", 1.0, now=NOW)
    s = _read(state)
    day = NOW.date().isoformat()
    assert s["spent"][day] == 3.0
    assert s["spent_by_user"] == {"alice": {day: 2.0}, "bob": {day: 1.0}}
    h = acctmgr.health("team-x", NOW)
    assert h["spent_usd_today"] == 3.0 and h["user_spent_usd_today"] == 1.0 and h["user_limit_usd"] == 5.0


def test_spent_by_user_keeps_31_days(env):
    _login, state, _h = env
    for i in range(35):
        acctmgr.report_cost("team-x", 1, now=NOW + dt.timedelta(days=i))
    assert len(_read(state)["spent_by_user"]["alice"]) == 31


def test_user_limit(env):
    login, state, _h = env
    acctmgr.report_cost("team-x", 4.99, now=NOW)
    assert acctmgr.is_available("team-x", NOW)
    acctmgr.report_cost("team-x", 0.01, now=NOW)
    h = acctmgr.health("team-x", NOW)
    assert h["status"] == "user_limit" and not h["available"] and not acctmgr.is_available("team-x", NOW)
    assert h["until"] == "2030-01-02T00:00:00"
    assert h["reason"] == "your daily limit on this server account is reached"
    assert acctmgr.health("team-x", NOW + dt.timedelta(days=1))["available"]
    assert "team-x" not in [a["name"] for a in acctmgr.available(now=NOW)]
    login("bob", limit=100)
    acctmgr.report_cost("team-x", 1, now=NOW)
    assert acctmgr.is_available("team-x", NOW)
    login("alice", limit=None)
    assert acctmgr.is_available("team-x", NOW)


def test_check_order(env):
    _login, _s, _h = env
    acctmgr.report_cost("team-x", 10, now=NOW)
    acctmgr.mark_failed("team-x", "auth", "x", now=NOW)
    assert acctmgr.health("team-x", NOW)["status"] == "auth_failed"
    acctmgr.mark_exhausted("team-x", now=NOW)
    assert acctmgr.health("team-x", NOW)["status"] == "exhausted"


def test_no_key_comes_first(env, monkeypatch):
    acctmgr.report_cost("team-x", 10, now=NOW)
    monkeypatch.delenv(KEY_ENV)
    assert acctmgr.health("team-x", NOW)["status"] == "no_key"


def test_personal_account_with_same_name(env, monkeypatch):
    _login, state, health = env
    st = {"accounts": [{"name": "team-x"}], "routing": {}}
    monkeypatch.setattr(core, "settings", lambda: st)
    assert not acctmgr.is_shared("team-x")
    acctmgr.mark_exhausted("team-x", reason="mine", now=NOW)
    acctmgr.report_cost("team-x", 1, now=NOW)
    assert not (state / "team-x.json").exists()
    p = health / "team-x.json"
    assert json.loads(p.read_text())["exhausted_reason"] == "mine"
    assert "spent_by_user" not in json.loads(p.read_text())
    h = acctmgr.health("team-x", NOW)
    assert "shared" not in h and "user_limit_usd" not in h


@pytest.mark.parametrize("how", ["none", "unwritable"])
def test_state_dir_fallback(env, tmp_path, how):
    login, state, health = env
    if how == "none":
        login("alice", state_dir=None)
    else:
        blocker = tmp_path / "blocker"
        blocker.write_text("x")
        login("alice", state_dir=blocker / "sub")
    acctmgr.mark_exhausted("team-x", reason="local", now=NOW)
    acctmgr.report_cost("team-x", 5, now=NOW)
    s = json.loads((health / "team-x.json").read_text())
    assert s["exhausted_reason"] == "local" and s["spent_by_user"]["alice"][NOW.date().isoformat()] == 5
    assert not (state / "team-x.json").exists()
    assert acctmgr.health("team-x", NOW)["status"] == "exhausted"


def test_state_never_has_key(env):
    _login, state, _h = env
    acctmgr.mark_failed("team-x", "auth", f"401 bad key {SECRET} for user", now=NOW)
    acctmgr.mark_failed("team-x", "rate_limit", f"429 quota {SECRET}", now=NOW)
    acctmgr.report_cost("team-x", 1, now=NOW)
    text = (state / "team-x.json").read_text(encoding="utf-8")
    assert SECRET not in text and "[redacted]" in text
    assert SECRET not in json.dumps(acctmgr.health("team-x", NOW))
