"""The worker's account comes from routing (tests/test_routing.py): policy, pins (tier, task header) and fallback to
another account when a call hits a usage limit, a login error or an overload."""

import asyncio
import copy
import shutil
import subprocess
import time

import pytest
from claude_agent_sdk import AssistantMessage, RateLimitEvent, ResultMessage, TextBlock
from claude_agent_sdk.types import RateLimitInfo

from agentdesk import acctmgr, core

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
DS = {"name": "ds", "kind": "custom", "base_url": "https://ds.example/anthropic", "key_env": "TEST_DS_KEY_065", "key_file": "",
      "models": {"haiku": "ds-chat", "sonnet": "ds-chat", "opus": "ds-reasoner"}}


def result(cost=0.1, error=False, text=None):
    return ResultMessage(subtype="error_during_execution" if error else "success", duration_ms=1, duration_api_ms=1,
                         is_error=error, num_turns=1, session_id="s-" + ("err" if error else "ok"), total_cost_usd=cost,
                         usage={"input_tokens": 1000, "output_tokens": 100}, result=text)


@pytest.fixture
def cfg(monkeypatch):
    """core.settings() patched with an extra custom account "ds" (priced); acctmgr health and usage readings isolated."""
    real = core.settings
    c = copy.deepcopy(real())
    c["accounts"] = [a for a in c["accounts"] if a.get("name") == "default"] + [DS]
    c.pop("routing", None)
    c["pricing"] = {**c.get("pricing", {}), "ds-chat": {"input": 0.25, "output": 1.0}}
    monkeypatch.setattr(core, "settings", lambda: c)
    monkeypatch.setenv("TEST_DS_KEY_065", "sekret")
    usage: dict = {}
    monkeypatch.setattr(core, "account_usage", lambda name: copy.deepcopy(usage.get(name, {})))
    monkeypatch.setattr(core, "save_account_usage", lambda name, u: usage.__setitem__(name, copy.deepcopy(u)))
    health = core.DATA / "accounts" / "health"
    shutil.rmtree(health, ignore_errors=True)
    yield c
    shutil.rmtree(health, ignore_errors=True)


@pytest.fixture
def proj(project):
    (project.repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=project.repo, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "init"], cwd=project.repo, check=True)
    yield project
    for f in project.tasks_dir.glob("*.md"):  # the project stays registered: leave no ready task for the auto-runner
        f.unlink()


def write_task(proj, account=None):
    head = 'id = "1"\ntitle = "Add feature"\n' + (f'account = "{account}"\n' if account else "")
    proj.tasks_dir.mkdir(parents=True, exist_ok=True)
    (proj.tasks_dir / "1.md").write_text(f"+++\n{head}+++\n\nDo the thing.\n", encoding="utf-8")


def prepare(proj, account=None):
    write_task(proj, account)
    task = next(t for t in core.load_tasks(proj) if t.id == "1")
    store = core.Store(proj)
    st = store.load()
    st["tasks"]["1"] = {"title": task.title}
    meter = core.Meter(proj, store, st)
    wt = core.ensure_worktree(proj, store, task, st)
    return task, store, meter, wt


def is_ds(options) -> bool:
    return options.env.get("ANTHROPIC_BASE_URL") == DS["base_url"]


@pytest.fixture
def fake(monkeypatch):
    """A fake ClaudeSDKClient: records (options, queries); `fail` = how calls on ds fail (None: they succeed)."""
    calls: list[dict] = []
    ctl = {"fail": None, "calls": calls}

    class Client:
        def __init__(self, options):
            self.call = {"options": options, "queries": []}
            calls.append(self.call)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def query(self, text):
            self.call["queries"].append(text)
            if is_ds(self.call["options"]) and ctl["fail"] == "raise":
                raise RuntimeError("API Error: Claude AI usage limit reached")

        async def receive_response(self):
            failing = is_ds(self.call["options"]) and ctl["fail"]
            if failing == "result":
                yield result(cost=0, error=True, text="Claude AI usage limit reached|1900000000")
                return
            if failing == "event":
                info = RateLimitInfo(status="rejected", utilization=1.0, rate_limit_type="five_hour",
                                     resets_at=int(time.time()) + 3600)
                yield RateLimitEvent(rate_limit_info=info, uuid="u", session_id="s-err")
                yield result(cost=0, error=True, text="rate limited")
                return
            yield AssistantMessage(content=[TextBlock(text="done")], model="m")
            yield result()

    monkeypatch.setattr(core, "ClaudeSDKClient", Client)
    monkeypatch.setattr(core, "run_gates", lambda *a, **k: (True, ""))
    monkeypatch.setattr(core, "changed_crates", lambda *a: [])
    monkeypatch.setattr(core, "network_delays", lambda: [])
    return ctl


def run_work(proj, tier="mechanical", account=None):
    task, store, meter, wt = prepare(proj, account)
    ok, summary = asyncio.run(core.work(proj, store, task, wt, tier, "brief", meter))
    return ok, meter.state["tasks"]["1"]["runs"]


def test_task_header_account(proj):
    write_task(proj, "ds")
    assert next(t for t in core.load_tasks(proj) if t.id == "1").account == "ds"
    write_task(proj)
    assert next(t for t in core.load_tasks(proj) if t.id == "1").account is None


def test_legacy_without_routing(proj, cfg, fake):
    ok, runs = run_work(proj)
    assert ok
    assert len(fake["calls"]) == 1 and not is_ds(fake["calls"][0]["options"])
    assert runs[-1]["account"] == "" and runs[-1]["routing"] == "fixed"  # the old value: empty = the project's account
    # a tier account under "fixed" keeps its configured name too
    cfg["tiers"]["mechanical"]["account"] = "ds"
    ok, runs = run_work(proj)
    assert ok and is_ds(fake["calls"][-1]["options"]) and runs[-1]["account"] == "ds"


def test_legacy_failure_does_not_switch(proj, cfg, fake):
    cfg["tiers"]["mechanical"]["account"] = "ds"
    fake["fail"] = "result"
    run_work(proj)
    assert len(fake["calls"]) == 1 and is_ds(fake["calls"][0]["options"])


def test_cheapest_capable_runs_mechanical_on_ds(proj, cfg, fake):
    cfg["routing"] = {"policy": "cheapest-capable"}
    ok, runs = run_work(proj)
    assert ok
    o = fake["calls"][0]["options"]
    assert o.env["ANTHROPIC_BASE_URL"] == DS["base_url"] and o.model == "ds-chat"
    assert runs[-1]["account"] == "ds" and runs[-1]["model"] == "ds-chat" and runs[-1]["routing"]
    assert acctmgr.health("ds")["spent_usd_today"] > 0  # the priced call is reported against ds
    start = [e for e in core.read_activity(proj, "1") if e["kind"] == "start" and e["role"] == "worker"]
    assert start[-1]["account"] == "ds"
    assert "routing: worker/mechanical -> ds" in proj.path("agentdesk.log").read_text(encoding="utf-8")


@pytest.mark.parametrize("how", ["result", "raise", "event"])
def test_fallback_after_usage_limit(proj, cfg, fake, how):
    cfg["routing"] = {"policy": "cheapest-capable"}
    fake["fail"] = how
    ok, runs = run_work(proj)
    assert ok
    assert [is_ds(c["options"]) for c in fake["calls"]] == [True, False]
    retry = fake["calls"][1]
    assert retry["options"].resume is None  # a fresh session on the new account
    assert retry["queries"][0].startswith(fake["calls"][0]["queries"][0]) and "interrupted" in retry["queries"][0]
    assert runs[-1]["account"] == "default" and runs[-1]["attempt"] == 1  # the switch used up no attempt
    assert acctmgr.health("ds")["status"] == "exhausted"
    log = proj.path("agentdesk.log").read_text(encoding="utf-8")
    assert "routing: worker/mechanical -> ds" in log and "routing: worker/mechanical -> default" in log
    assert any(e["kind"] == "fallback" for e in core.read_activity(proj, "1"))


def test_pinned_task_account(proj, cfg, fake):
    cfg["routing"] = {"policy": "prefer-cheap"}
    ok, runs = run_work(proj, account="default")
    assert ok and not is_ds(fake["calls"][0]["options"]) and runs[-1]["account"] == "default"
    # without the pin, prefer-cheap would have taken ds
    ok, runs = run_work(proj)
    assert is_ds(fake["calls"][-1]["options"]) and runs[-1]["account"] == "ds"


def test_meter_records_against_the_given_account(proj, cfg):
    store = core.Store(proj)
    meter = core.Meter(proj, store, store.load())
    info = RateLimitInfo(status="rejected", utilization=1.0, rate_limit_type="five_hour", resets_at=int(time.time()) + 3600)
    meter.see(RateLimitEvent(rate_limit_info=info, uuid="u", session_id="s"), acct="ds")
    assert core.account_usage("ds")["rate_limits"]["five_hour"]["status"] == "rejected"
    assert acctmgr.health("ds")["status"] == "exhausted"
    assert acctmgr.health("default")["status"] == "ok"
    meter.see(result(cost=0.5), cost=0.25, acct="ds")
    assert acctmgr.health("ds")["spent_usd_today"] == pytest.approx(0.25)
