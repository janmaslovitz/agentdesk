import datetime as dt
import json

import pytest

from agentdesk import acctmgr, core, routing, shared_accts as sa

KEY_ENV = "ROUTING_SHARED_TEST_KEY"
DEFAULT = {"name": "default", "kind": "subscription"}
PERS = {"name": "pers", "kind": "custom", "base_url": "http://p", "key_env": KEY_ENV, "models": {"sonnet": "m-p"}}
st: dict = {}


def shared(name="team", model="m-s", limit=None):
    a = {"name": name, "kind": "custom", "base_url": "http://s.invalid", "key_env": KEY_ENV, "models": {"sonnet": model}}
    if limit is not None:
        a["user_limit_usd"] = limit
    return a


def login(accts):
    sa.path().write_text(json.dumps({"version": 1, "user": "alice", "accounts": accts}), encoding="utf-8")


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "k")
    st.clear()
    st.update({"accounts": [DEFAULT, PERS], "pricing": {"m-p": {"input": 1.0, "output": 1.0},
                                                         "m-s": {"input": 0.5, "output": 0.5}}})
    monkeypatch.setattr(core, "settings", lambda: st)
    monkeypatch.setattr(core, "account_usage", lambda name: {})
    health = core.DATA / "accounts" / "health"
    yield
    sa.path().unlink(missing_ok=True)
    for n in ("team", "pers"):
        (health / f"{n}.json").unlink(missing_ok=True)


def use(policy):
    st["routing"] = {"policy": policy}


def test_cheaper_shared_beats_personal(project):
    use("cheapest-capable")
    login([shared()])
    d = routing.choose(project, "standard", tier="standard", model="sonnet")
    assert d.name == "team" and d.candidates.index("team") < d.candidates.index("pers")


def test_personal_wins_tie(project):
    use("cheapest-capable")
    login([shared(model="m-p")])
    d = routing.choose(project, "standard", tier="standard", model="sonnet")
    assert d.name == "pers" and d.candidates.index("pers") < d.candidates.index("team")


def test_personal_shadows_shared(project):
    login([shared(name="pers", model="m-s")])
    cands = [a for a in acctmgr.accounts() if a["name"] == "pers"]
    assert len(cands) == 1 and not cands[0].get("shared")
    use("cheapest-capable")
    d = routing.choose(project, "standard", tier="standard", model="sonnet")
    assert d.candidates.count("pers") == 1


@pytest.mark.parametrize("pol", ["cheapest-capable", "prefer-claude", "prefer-cheap"])
def test_user_limited_shared_skipped(project, pol):
    use(pol)
    login([shared(limit=1)])
    acctmgr.report_cost("team", 2.0)
    assert acctmgr.health("team")["status"] == "user_limit"
    d = routing.choose(project, "standard", tier="standard", model="sonnet")
    assert "team" not in d.candidates and d.name != "team"


def test_fixed_replaces_user_limited_shared(project):
    login([shared(limit=1)])
    acctmgr.report_cost("team", 2.0)
    st["tiers"] = {"standard": {"account": "team"}}
    msgs = []
    d = routing.choose(project, "standard", tier="standard", pinned="team", log=msgs.append)
    assert d.account == project.account
    assert d.reason == "user limit reached on team; using the project's account"
    assert any("user limit reached on team" in m for m in msgs)


def test_fixed_keeps_when_no_alternative(project, monkeypatch):
    login([shared(limit=1)])
    acctmgr.report_cost("team", 2.0)
    monkeypatch.setattr(acctmgr, "is_available", lambda name, now=None: False)
    msgs = []
    d = routing.choose(project, "standard", pinned="team", log=msgs.append)
    assert d.name == "team" and d.reason == "fixed (user limit reached on team)" and msgs


def test_fixed_without_shared_is_role_account(project):
    assert not sa.path().exists()
    for pinned in ("", "pers", "nope"):
        d = routing.choose(project, "standard", pinned=pinned)
        assert d.account == core.role_account(project, pinned) and d.reason == "fixed"


def test_next_after_failure_marks_shared(project):
    use("cheapest-capable")
    login([shared()])
    d = routing.choose(project, "standard", tier="standard", model="sonnet")
    assert d.name == "team"
    n = routing.next_after_failure(project, d, "rate_limit", "boom")
    assert acctmgr.health("team", dt.datetime.now())["status"] != "ok"
    assert n is not None and n.name != "team"
