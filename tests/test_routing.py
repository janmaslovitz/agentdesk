import datetime as dt
import shutil
import tomllib

import pytest

from agentdesk import acctmgr, core, routing

NOW = dt.datetime(2030, 1, 1, 12, 0, 0)
DEFAULT = {"name": "default", "kind": "subscription"}
DS = {"name": "ds", "kind": "custom", "base_url": "http://x", "key_env": "ROUTING_TEST_KEY",
      "models": {"haiku": "ds-chat", "sonnet": "ds-chat"}}

st: dict = {}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    shutil.rmtree(core.DATA / "accounts" / "health", ignore_errors=True)
    monkeypatch.setenv("ROUTING_TEST_KEY", "k")
    st.clear()
    st.update({"accounts": [DEFAULT, DS], "pricing": {"ds-chat": {"input": 0.25, "output": 1.0}}})
    monkeypatch.setattr(core, "settings", lambda: st)
    monkeypatch.setattr(core, "account_usage", lambda name: {})
    yield
    shutil.rmtree(core.DATA / "accounts" / "health", ignore_errors=True)


def use(policy=None, **kw):
    st["routing"] = {**({"policy": policy} if policy else {}), **kw}


def exhaust(name):
    acctmgr.mark_exhausted(name, NOW + dt.timedelta(hours=1), "full")


def test_legacy_without_routing_table(project):
    assert routing.policy() == "fixed"
    exhaust("ds")
    for pinned in ("", "ds", "unknown"):
        d = routing.choose(project, "mechanical", tier="mechanical", model="haiku", pinned=pinned, now=NOW)
        assert d.account == core.role_account(project, pinned)
        assert d.policy == "fixed"
    assert routing.choose(project, "mechanical", pinned="ds", now=NOW).name == "ds"


def test_unknown_policy_is_fixed(project):
    use("nonsense")
    assert routing.policy() == "fixed"
    assert routing.choose(project, "hard", model="opus", pinned="ds", now=NOW).name == "ds"


def test_tier_based_choice(project):
    use("cheapest-capable")
    d = routing.choose(project, "mechanical", tier="mechanical", model="haiku", now=NOW)
    assert d.name == "ds" and d.resolved_model == "ds-chat" and d.candidates[0] == "ds"
    d = routing.choose(project, "hard", tier="hard", model="opus", now=NOW)
    assert d.name == "default" and "ds" not in d.candidates
    # serving the alias is not enough for the hard tier: ds is only "standard"
    d = routing.choose(project, "hard", tier="hard", model="sonnet", now=NOW)
    assert d.name == "default"


def test_fallback_and_next_after_failure(project):
    use("cheapest-capable")
    exhaust("ds")
    assert routing.choose(project, "mechanical", tier="mechanical", model="haiku", now=NOW).name == "default"

    shutil.rmtree(core.DATA / "accounts" / "health", ignore_errors=True)
    d = routing.choose(project, "mechanical", tier="mechanical", model="haiku")
    assert d.name == "ds"
    nxt = routing.next_after_failure(project, d, "rate_limit", "429 too many")
    assert nxt is not None and nxt.name == "default" and nxt.tried == ["ds"]
    assert acctmgr.health("ds")["status"] == "exhausted"
    assert routing.next_after_failure(project, nxt, "rate_limit") is None


def test_next_after_failure_fixed(project):
    d = routing.choose(project, "mechanical", model="haiku", pinned="ds")
    assert routing.next_after_failure(project, d, "overload") is None


def test_pinned_respected(project):
    use("prefer-cheap")
    d = routing.choose(project, "standard", tier="standard", model="sonnet", pinned="default", now=NOW)
    assert d.name == "default" and d.pinned
    exhaust("default")
    d = routing.choose(project, "standard", tier="standard", model="sonnet", pinned="default", now=NOW)
    assert d.name == "ds" and not d.pinned
    use("prefer-cheap", fallback=False)
    d = routing.choose(project, "standard", tier="standard", model="sonnet", pinned="default", now=NOW)
    assert d.name == "default" and d.reason == "pinned (unavailable)"


def test_conservative_keeps_project_account(project):
    use("prefer-cheap")
    assert project.account["name"] == "default"
    d = routing.choose(project, "coworker", model="sonnet", conservative=True, now=NOW)
    assert d.name == "default"
    assert routing.choose(project, "coworker", model="sonnet", now=NOW).name == "ds"
    exhaust("default")
    assert routing.choose(project, "coworker", model="sonnet", conservative=True, now=NOW).name == "ds"


def test_auto_false_dropped_unless_pinned(project):
    use("prefer-cheap")
    st["accounts"] = [DEFAULT, {**DS, "auto": False}]
    assert routing.choose(project, "mechanical", model="haiku", now=NOW).name == "default"
    assert routing.choose(project, "mechanical", model="haiku", pinned="ds", now=NOW).name == "ds"


def test_no_candidate_uses_configured(project):
    use("cheapest-capable")
    exhaust("ds")
    exhaust("default")
    d = routing.choose(project, "mechanical", model="haiku", pinned="ds", now=NOW)
    assert d.reason == routing.LEGACY_REASON and d.name == "ds"


def test_never_unservable(project):
    use("prefer-cheap")
    exhaust("default")
    d = routing.choose(project, "hard", tier="hard", model="opus", now=NOW)
    assert d.reason == routing.LEGACY_REASON  # ds can't serve opus


def test_min_strength_override(project):
    use("cheapest-capable", min_strength={"hard": "standard"})
    assert routing.choose(project, "hard", tier="hard", model="sonnet", now=NOW).name == "ds"


def test_log_decision(project):
    use("cheapest-capable")
    lines = []
    d = routing.choose(project, "mechanical", tier="mechanical", model="haiku", now=NOW)
    routing.log_decision(d, lines.append, task="T1")
    assert lines == [f"routing: mechanical/mechanical -> ds (ds-chat) policy=cheapest-capable reason={d.reason}"]
    rec = acctmgr.recent_decisions(1)[0]
    assert rec["account"] == "ds" and rec["task"] == "T1" and rec["project"] == project.slug
    assert rec["fallback_from"] is None and rec["model"] == "ds-chat"


def test_set_policy(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "DATA", tmp_path)
    accts = '[[accounts]]\nname = "default"\n\n[[accounts]]\nname = "ds"\nkind = "custom"\n'
    path = tmp_path / "settings.toml"
    path.write_text("[router]\nmodel = \"haiku\"\n\n" + accts, encoding="utf-8")
    assert routing.set_policy("bogus") is not None
    assert routing.set_policy(None) is not None
    assert "routing" not in path.read_text(encoding="utf-8")
    assert routing.set_policy("prefer-cheap") is None
    text = path.read_text(encoding="utf-8")
    assert tomllib.loads(text)["routing"]["policy"] == "prefer-cheap"
    assert accts in text
    assert routing.set_policy("fixed") is None
    text2 = path.read_text(encoding="utf-8")
    assert tomllib.loads(text2)["routing"]["policy"] == "fixed" and text2.count("[routing]") == 1
    assert accts in text2
