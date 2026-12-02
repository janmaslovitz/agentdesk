import datetime as dt
import json

import pytest
from claude_agent_sdk import ResultMessage

from agentdesk import acctmgr, core, shared_accts as sa
from agentdesk.gateway import shared_accounts as gw

NOW = dt.datetime(2030, 1, 10, 12, 0, 0)
DAY = "2030-01-10"
KEY_ENV = "ACCTMGR_TOKENS_TEST_KEY"
TOK = {"input": 10, "output": 5, "cache_read": 100, "cache_write": 1}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv(KEY_ENV, "sk-x-123456789")
    st = {"accounts": [{"name": "sub-tok"}], "routing": {}}
    monkeypatch.setattr(core, "settings", lambda: st)
    monkeypatch.setattr(core, "account_usage", lambda name: {})
    monkeypatch.setattr(core, "DATA", tmp_path / "data")
    state = tmp_path / "state"
    acct = {"name": "team-tok", "kind": "custom", "base_url": "http://x.invalid", "models": {"sonnet": "m1"},
            "key_env": KEY_ENV}
    sa.path().parent.mkdir(parents=True, exist_ok=True)
    sa.path().write_text(json.dumps({"version": 1, "user": "alice", "state_dir": str(state), "accounts": [acct]}),
                         encoding="utf-8")
    yield state
    sa.path().unlink(missing_ok=True)


def _read(state):
    return json.loads((state / "team-tok.json").read_text(encoding="utf-8"))


def test_personal_tokens_and_summary(env):
    acctmgr.report_tokens("sub-tok", TOK, now=NOW)
    acctmgr.report_tokens("sub-tok", {"input": 1, "output": 1}, now=NOW)
    acctmgr.report_cost("sub-tok", 0.5, now=NOW)
    st = acctmgr._load("sub-tok")
    assert st["tokens"] == {DAY: {"input": 112, "output": 6}}
    assert st["spent"] == {DAY: 0.5} and "totals_by_user" not in st and "tokens_by_user" not in st
    s = acctmgr.spend_summary("sub-tok", NOW)
    assert s["today_usd"] == s["month_usd"] == s["total_usd"] == 0.5
    assert s["tokens_today"] == s["tokens_month"] == s["tokens_total"] == {"input": 112, "output": 6}
    assert s["since"] is None
    assert acctmgr.spend_summary("sub-tok", NOW + dt.timedelta(days=40))["tokens_month"] == {"input": 0, "output": 0}


def test_tokens_keep_30_days(env):
    for i in range(35):
        acctmgr.report_tokens("sub-tok", {"input": 1}, now=NOW + dt.timedelta(days=i))
    assert len(acctmgr._load("sub-tok")["tokens"]) == 30


def test_shared_tokens_and_cost(env):
    acctmgr.report_cost("team-tok", 0.25, now=NOW)
    acctmgr.report_tokens("team-tok", TOK, now=NOW)
    s = _read(env)
    assert s["spent"] == {DAY: 0.25}
    assert s["spent_by_user"] == {"alice": {DAY: 0.25}}
    assert s["tokens"] == {DAY: {"input": 111, "output": 5}}
    assert s["tokens_by_user"] == {"alice": {DAY: {"input": 111, "output": 5}}}
    assert s["totals_by_user"] == {"alice": {"usd": 0.25, "input": 111, "output": 5, "since": DAY}}
    sm = acctmgr.spend_summary("team-tok", NOW)
    assert sm["today_usd"] == 0.25 and sm["total_usd"] == 0.25 and sm["since"] == DAY
    assert sm["tokens_total"] == {"input": 111, "output": 5}
    h = acctmgr.health("team-tok", NOW)
    assert h["user_tokens_today"] == {"input": 111, "output": 5} and h["user_spent_usd_today"] == 0.25
    assert "user_tokens_today" not in acctmgr.health("sub-tok", NOW)


def test_gateway_usage(env):
    acctmgr.report_cost("team-tok", 0.25, now=dt.datetime.now())
    acctmgr.report_tokens("team-tok", TOK, now=dt.datetime.now())
    u = gw.usage(env, "team-tok", 30)
    assert u["spent_by_user"] == {"alice": {"today": 0.25, "month": 0.25}}
    assert u["tokens_by_user"] == {"alice": {"today": {"input": 111, "output": 5}, "month": {"input": 111, "output": 5}}}
    day = dt.date.today().isoformat()
    assert u["totals_by_user"] == {"alice": {"usd": 0.25, "input": 111, "output": 5, "since": day}}


def test_gateway_usage_bad_or_missing(tmp_path):
    u = gw.usage(tmp_path, "nope", 30)
    assert u["tokens_by_user"] == {} and u["totals_by_user"] == {} and u["spent_by_user"] == {}
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    u = gw.usage(tmp_path, "bad", 30)
    assert u["tokens_by_user"] == {} and u["totals_by_user"] == {}
    (tmp_path / "odd.json").write_text(json.dumps({"tokens_by_user": [1], "totals_by_user": {"a": 5}}), encoding="utf-8")
    u = gw.usage(tmp_path, "odd", 30)
    assert u["tokens_by_user"] == {} and u["totals_by_user"] == {}


def test_meter_books_tokens_for_zero_cost(monkeypatch):
    calls = []
    monkeypatch.setattr(core, "_acct_health", lambda fn, *a, **kw: calls.append((fn, a)))

    class Store:
        def save(self, s):
            pass

    m = core.Meter.__new__(core.Meter)
    m.acct, m.state, m.store = "sub-tok", {}, Store()
    msg = ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                        session_id="s", total_cost_usd=0, usage={"input_tokens": 7, "output_tokens": 3})
    m.see(msg)
    assert [c[0] for c in calls] == ["report_tokens"]
    assert calls[0][1][0] == "sub-tok" and calls[0][1][1]["input"] == 7 and calls[0][1][1]["output"] == 3
