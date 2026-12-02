"""The router, reviewer and architect take their account from routing (tests/test_routing.py): policy, pins and
fallback to another account on a usage limit, a login error or an overload."""

import asyncio
import copy
import shutil
import subprocess

import pytest
from claude_agent_sdk import ResultMessage

from agentdesk import acctmgr, core

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
DS = {"name": "ds", "kind": "custom", "base_url": "https://ds.example/anthropic", "key_env": "TEST_DS_KEY_066", "key_file": "",
      "models": {"haiku": "ds-chat", "sonnet": "ds-chat", "opus": "ds-reasoner"}}
PLAN = {"summary": "s", "tasks": [{"title": "a", "goal": "g", "done_when": ["x"], "files": ["m.py"], "depends": []}]}
ROUTED = {"tier": "standard", "why": "two files", "brief": "do it"}
PASS = {"verdict": "pass", "problems": []}


def result(cost=0.1, error=False, text=None, structured=None):
    return ResultMessage(subtype="error_during_execution" if error else "success", duration_ms=1, duration_api_ms=1,
                         is_error=error, num_turns=1, session_id="s", total_cost_usd=cost,
                         usage={"input_tokens": 1000, "output_tokens": 100}, result=text, structured_output=structured)


def is_ds(options) -> bool:
    return options.env.get("ANTHROPIC_BASE_URL") == DS["base_url"]


@pytest.fixture
def cfg(monkeypatch):
    """core.settings() patched with an extra priced custom account "ds"; acctmgr health and usage readings isolated."""
    core._load_sdk()
    c = copy.deepcopy(core.settings())
    c["accounts"] = [a for a in c["accounts"] if a.get("name") == "default"] + [DS]
    c.pop("routing", None)
    c["pricing"] = {**c.get("pricing", {}), "ds-chat": {"input": 0.25, "output": 1.0}}
    monkeypatch.setattr(core, "settings", lambda: c)
    monkeypatch.setenv("TEST_DS_KEY_066", "sekret")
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
    for f in project.tasks_dir.glob("*.md"):
        f.unlink()


def prepare(proj, worktree=False):
    proj.tasks_dir.mkdir(parents=True, exist_ok=True)
    (proj.tasks_dir / "1.md").write_text('+++\nid = "1"\ntitle = "Add feature"\n+++\n\nDo the thing.\n', encoding="utf-8")
    task = next(t for t in core.load_tasks(proj) if t.id == "1")
    store = core.Store(proj)
    st = store.load()
    st["tasks"]["1"] = {"title": task.title}
    meter = core.Meter(proj, store, st)
    return task, store, meter, (core.ensure_worktree(proj, store, task, st) if worktree else None)


@pytest.fixture
def fake_query(monkeypatch):
    """core.query replaced: records the options; `fail` = how calls on ds fail (None: they succeed); `answer` = the JSON."""
    ctl = {"fail": None, "calls": [], "answer": ROUTED}

    async def query(prompt, options):
        ctl["calls"].append(options)
        if is_ds(options) and ctl["fail"] == "raise":
            raise RuntimeError("API Error: Claude AI usage limit reached")
        if is_ds(options) and ctl["fail"] == "result":
            yield result(cost=0, error=True, text="rate limit exceeded")
            return
        yield result(structured=ctl["answer"])

    core._load_sdk()
    monkeypatch.setattr(core, "query", query)
    return ctl


@pytest.fixture
def fake_client(monkeypatch):
    """core.ClaudeSDKClient replaced (the architect): records the options and queries of every session."""
    ctl = {"fail": None, "sessions": []}

    class Client:
        def __init__(self, options):
            self.s = {"options": options, "queries": []}
            ctl["sessions"].append(self.s)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def query(self, text):
            self.s["queries"].append(text)
            if is_ds(self.s["options"]) and ctl["fail"] == "raise":
                raise RuntimeError("API Error: Claude AI usage limit reached")

        async def receive_response(self):
            if is_ds(self.s["options"]) and ctl["fail"] == "result":
                yield result(cost=0, error=True, text="Claude AI usage limit reached|1900000000")
                return
            yield result(structured=PLAN)

    core._load_sdk()
    monkeypatch.setattr(core, "ClaudeSDKClient", Client)
    return ctl


def run_route(proj):
    task, store, meter, _ = prepare(proj)
    plan = asyncio.run(core.route(proj, store, task, meter))
    return plan, meter.state["tasks"]["1"]["runs"], proj.path("agentdesk.log").read_text(encoding="utf-8")


def run_review(proj):
    task, store, meter, wt = prepare(proj, worktree=True)
    verdict = asyncio.run(core.review_attempt(proj, store, task, wt, "summary", meter))
    return verdict, meter.state["tasks"]["1"].get("runs", []), proj.path("agentdesk.log").read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- legacy

def test_legacy_without_routing_uses_the_role_account(proj, cfg, fake_query):
    fake_query["answer"] = ROUTED
    plan, runs, _ = run_route(proj)
    assert plan["tier"] == "standard"
    assert not is_ds(fake_query["calls"][0]) and "account" not in runs[-1]
    fake_query["answer"] = PASS
    verdict, runs, _ = run_review(proj)
    assert verdict["verdict"] == "pass" and not is_ds(fake_query["calls"][1]) and runs[-1]["account"] == ""
    # a pinned role account under "fixed" is the one core.role_account gives
    cfg["router"]["account"] = "ds"
    cfg["review"]["account"] = "ds"
    fake_query["answer"] = ROUTED
    run_route(proj)
    assert is_ds(fake_query["calls"][-1])
    fake_query["answer"] = PASS
    verdict, runs, _ = run_review(proj)
    assert is_ds(fake_query["calls"][-1]) and runs[-1]["account"] == "ds"


def test_legacy_failure_does_not_switch(proj, cfg, fake_query):
    cfg["router"]["account"] = "ds"
    fake_query["fail"] = "result"
    plan, runs, _ = run_route(proj)
    assert len(fake_query["calls"]) == 1 and plan["why"] == "router gave no usable answer"


# ----------------------------------------------------------------------------- policy

def test_cheapest_capable_router_reviewer_on_ds_architect_on_default(proj, cfg, fake_query, fake_client):
    cfg["routing"] = {"policy": "cheapest-capable"}
    plan, runs, log = run_route(proj)
    assert plan["tier"] == "standard"
    o = fake_query["calls"][0]
    assert is_ds(o) and o.model == "ds-chat"
    assert runs[-1]["account"] == "ds" and runs[-1]["tier"] == "router"
    assert acctmgr.health("ds")["spent_usd_today"] > 0  # the priced call is reported against ds
    assert "routing: router/- -> ds" in log
    start = [e for e in core.read_activity(proj, "1") if e["kind"] == "start" and e["role"] == "router"]
    assert start[-1]["account"] == "ds"

    fake_query["answer"] = PASS
    verdict, runs, log = run_review(proj)
    assert verdict["verdict"] == "pass"
    o = fake_query["calls"][-1]
    assert is_ds(o) and o.model == "ds-chat"
    assert runs[-1]["account"] == "ds" and runs[-1]["tier"] == "review"
    assert "routing: reviewer/- -> ds" in log
    start = [e for e in core.read_activity(proj, "1") if e["kind"] == "start" and e["role"] == "reviewer"]
    assert start[-1]["account"] == "ds"

    view = asyncio.run(core.architect(proj, "Build the thing"))
    assert view["by"] == "architect"
    o = fake_client["sessions"][0]["options"]
    assert not is_ds(o) and o.model == core.settings()["architect"]["model"]
    assert "routing: architect/- -> default" in proj.path("agentdesk.log").read_text(encoding="utf-8")
    start = [e for e in core.read_activity(proj, "_architect") if e["kind"] == "start"]
    assert start[-1]["account"] == "default"


def test_exhausted_ds_router_runs_on_default(proj, cfg, fake_query):
    cfg["routing"] = {"policy": "cheapest-capable"}
    acctmgr.mark_exhausted("ds", reason="test")
    plan, runs, _ = run_route(proj)
    assert not is_ds(fake_query["calls"][0]) and runs[-1]["account"] == "default"


def test_pinned_router_account(proj, cfg, fake_query):
    cfg["routing"] = {"policy": "cheapest-capable"}
    cfg["router"]["account"] = "default"
    _, runs, _ = run_route(proj)
    assert not is_ds(fake_query["calls"][0]) and runs[-1]["account"] == "default"


# ----------------------------------------------------------------------------- fallback

@pytest.mark.parametrize("how", ["result", "raise"])
def test_router_falls_back_after_a_limit(proj, cfg, fake_query, how):
    cfg["routing"] = {"policy": "cheapest-capable"}
    fake_query["fail"] = how
    plan, runs, log = run_route(proj)
    assert plan["tier"] == "standard" and plan["why"] == "two files"
    assert [is_ds(o) for o in fake_query["calls"]] == [True, False]
    assert runs[-1]["account"] == "default"
    assert acctmgr.health("ds")["status"] == "exhausted"
    assert "routing: router/- -> ds" in log and "routing: router/- -> default" in log
    assert any(e["kind"] == "fallback" for e in core.read_activity(proj, "1"))


@pytest.mark.parametrize("how", ["result", "raise"])
def test_reviewer_falls_back_after_a_limit(proj, cfg, fake_query, how):
    cfg["routing"] = {"policy": "cheapest-capable"}
    fake_query["answer"] = {"verdict": "fix", "problems": ["x is missing"], "instructions": "add x"}
    fake_query["fail"] = how
    verdict, runs, _ = run_review(proj)
    assert verdict["verdict"] == "fix"  # the verdict of the second account, not a silent pass
    assert [is_ds(o) for o in fake_query["calls"]] == [True, False]
    assert runs[-1]["account"] == "default"


def test_review_failure_still_counts_as_pass(proj, cfg, monkeypatch):
    cfg["routing"] = {"policy": "cheapest-capable"}

    async def broken(prompt, options):
        raise RuntimeError("API Error: Claude AI usage limit reached")
        yield

    core._load_sdk()
    monkeypatch.setattr(core, "query", broken)
    verdict, _, log = run_review(proj)
    assert verdict == {"verdict": "pass", "problems": []} and "review skipped" in log


@pytest.mark.parametrize("how", ["result", "raise"])
def test_architect_falls_back_after_a_limit(proj, cfg, fake_client, how):
    cfg["routing"] = {"policy": "prefer-cheap"}
    fake_client["fail"] = how
    view = asyncio.run(core.architect(proj, "Build the thing"))
    assert view["by"] == "architect"
    assert [is_ds(s["options"]) for s in fake_client["sessions"]] == [True, False]
    assert fake_client["sessions"][1]["queries"][0] == fake_client["sessions"][0]["queries"][0]  # the whole task again
    assert acctmgr.health("ds")["status"] == "exhausted"
