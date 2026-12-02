import datetime as dt
import shutil

import pytest

from agentdesk import acctmgr, core

NOW = dt.datetime(2030, 1, 1, 12, 0, 0)
SUB = {"name": "sub"}
DS = {"name": "ds", "kind": "custom", "base_url": "http://x", "key_env": "ACCTMGR_TEST_KEY",
      "models": {"haiku": "ds-chat", "sonnet": "ds-chat"}}
API = {"name": "api", "kind": "api_key", "key_env": "ACCTMGR_TEST_API"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    shutil.rmtree(core.DATA / "accounts" / "health", ignore_errors=True)
    monkeypatch.delenv("ACCTMGR_TEST_KEY", raising=False)
    monkeypatch.delenv("ACCTMGR_TEST_API", raising=False)
    st = {"accounts": [SUB, DS, API], "pricing": {"ds-chat": {"input": 0.25, "output": 1.0}}, "routing": {}}
    monkeypatch.setattr(core, "settings", lambda: st)
    monkeypatch.setattr(core, "account_usage", lambda name: usage.get(name, {}))
    usage.clear()
    yield
    shutil.rmtree(core.DATA / "accounts" / "health", ignore_errors=True)


usage: dict = {}


def test_capabilities(monkeypatch):
    assert acctmgr.get("ds") is DS and acctmgr.get("nope") is None
    assert acctmgr.strength(SUB) == "strong" and acctmgr.strength(DS) == "standard"
    assert acctmgr.strength({**DS, "strength": "weak"}) == "weak"
    assert acctmgr.auto_ok(SUB) and not acctmgr.auto_ok({"name": "x", "auto": False})
    assert all(acctmgr.serves(SUB, a) for a in ("haiku", "sonnet", "opus", "claude-x"))
    assert acctmgr.serves(DS, "haiku") and not acctmgr.serves(DS, "opus")
    assert acctmgr.serves(DS, "ds-chat") and not acctmgr.serves(DS, "other")
    assert acctmgr.price(SUB, "opus") is None
    assert acctmgr.price(DS, "sonnet") == 1.25
    caps = acctmgr.capabilities(DS)
    assert caps["models"] == {"haiku": "ds-chat", "sonnet": "ds-chat", "opus": None}
    assert caps["prices"]["opus"] is None and not caps["has_key"]
    monkeypatch.setenv("ACCTMGR_TEST_KEY", "k")
    assert acctmgr.capabilities(DS)["has_key"]
    assert acctmgr.capabilities(SUB)["has_key"]


def test_exhausted_and_available(monkeypatch):
    monkeypatch.setenv("ACCTMGR_TEST_KEY", "k")
    until = NOW + dt.timedelta(hours=1)
    acctmgr.mark_exhausted("sub", until, "full")
    assert not acctmgr.is_available("sub", NOW)
    assert acctmgr.health("sub", NOW)["status"] == "exhausted"
    assert acctmgr.is_available("sub", until + dt.timedelta(seconds=1))
    assert "sub" not in [a["name"] for a in acctmgr.available(now=NOW)]
    assert "ds" in [a["name"] for a in acctmgr.available(["ds"], now=NOW)]


def test_default_exhaust_duration():
    acctmgr.mark_exhausted("sub", now=NOW)
    assert acctmgr.health("sub", NOW + dt.timedelta(minutes=59))["status"] == "exhausted"
    assert acctmgr.is_available("sub", NOW + dt.timedelta(minutes=61))


def test_rejected_reading():
    fut, past = NOW + dt.timedelta(hours=2), NOW - dt.timedelta(hours=2)
    usage["sub"] = {"rate_limits": {"five_hour": {"status": "rejected", "resets_at": fut.timestamp()}}}
    assert not acctmgr.is_available("sub", NOW)
    usage["sub"] = {"rate_limits": {"five_hour": {"status": "rejected", "resets_at": past.isoformat()}}}
    assert acctmgr.is_available("sub", NOW)
    usage["sub"] = {"rate_limits": {"x": {"status": "allowed", "utilization": 0.99, "resets_at": fut.isoformat()}}}
    assert not acctmgr.is_available("sub", NOW)
    usage["sub"] = {"rate_limits": {"x": {"status": "allowed", "utilization": 0.5, "resets_at": fut.isoformat()}}}
    assert acctmgr.is_available("sub", NOW)


def test_auth_cooldown_and_reset():
    acctmgr.mark_failed("sub", "auth", "401 bad", now=NOW)
    h = acctmgr.health("sub", NOW)
    assert h["status"] == "auth_failed" and not h["available"] and h["last_error"] == "401 bad"
    assert acctmgr.is_available("sub", NOW + dt.timedelta(minutes=61))
    acctmgr.mark_ok("sub")
    assert acctmgr.is_available("sub", NOW)
    acctmgr.mark_failed("sub", "overload", "529", now=NOW)
    assert acctmgr.health("sub", NOW)["status"] == "cooldown"
    assert acctmgr.is_available("sub", NOW + dt.timedelta(seconds=121))
    acctmgr.mark_failed("sub", "other", "weird", now=NOW)
    assert acctmgr.health("sub", NOW + dt.timedelta(seconds=121))["errors"][-1]["kind"] == "other"
    acctmgr.mark_failed("sub", "rate_limit", "429", now=NOW)
    assert acctmgr.health("sub", NOW)["status"] == "exhausted"


def test_errors_capped():
    for i in range(15):
        acctmgr.mark_failed("sub", "other", str(i), now=NOW)
    assert len(acctmgr.health("sub", NOW)["errors"]) == 10


def test_no_key(monkeypatch):
    assert acctmgr.health("ds", NOW)["status"] == "no_key"
    assert not acctmgr.is_available("ds", NOW)
    monkeypatch.setenv("ACCTMGR_TEST_KEY", "k")
    assert acctmgr.health("ds", NOW)["status"] == "ok"


def test_classify_error():
    c = acctmgr.classify_error
    assert c("You hit your usage limit") == "rate_limit" and c(Exception("HTTP 429")) == "rate_limit"
    assert c("Credit balance is too low") == "rate_limit" and c("quota exceeded") == "rate_limit"
    assert c("Invalid API key") == "auth" and c("Not logged in") == "auth" and c("OAuth token expired") == "auth"
    assert c("error 403") == "auth"
    assert c("API is overloaded") == "overload" and c("529") == "overload" and c("503 unavailable") == "overload"
    assert c("something else") is None and c(None) is None


def test_decisions_capped_newest_first():
    for i in range(210):
        acctmgr.record_decision({"i": i})
    r = acctmgr.recent_decisions(500)
    assert len(r) == 200 and r[0]["i"] == 209 and r[-1]["i"] == 10
    assert [d["i"] for d in acctmgr.recent_decisions(3)] == [209, 208, 207]


def test_report_cost_per_day():
    acctmgr.report_cost("sub", 0.5, NOW)
    acctmgr.report_cost("sub", 0.25, NOW)
    acctmgr.report_cost("sub", 3, NOW + dt.timedelta(days=1))
    assert acctmgr.health("sub", NOW)["spent_usd_today"] == 0.75
    assert acctmgr.health("sub", NOW + dt.timedelta(days=1))["spent_usd_today"] == 3
