"""A tier or role can run on its own account (settings.toml `account = "<name>"`); no setting: the project's account."""

import asyncio
import copy
import subprocess
import tomllib

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from agentdesk import core

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
DS = {"name": "ds", "kind": "custom", "base_url": "https://ds.example/anthropic", "key_env": "TEST_DS_KEY_056", "key_file": "",
      "models": {"haiku": "ds-chat", "sonnet": "ds-chat", "opus": "ds-reasoner"}}


def result(cost=0.1):
    return ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s",
                         total_cost_usd=cost, usage={})


@pytest.fixture
def with_ds(monkeypatch):
    """core.settings() patched (the shared settings.toml is untouched): an extra account "ds" and a hook to set keys."""
    real = core.settings
    cfg = copy.deepcopy(real())
    cfg["accounts"] = [*cfg["accounts"], DS]
    monkeypatch.setattr(core, "settings", lambda: cfg)
    monkeypatch.setenv("TEST_DS_KEY_056", "sekret")
    return cfg


def test_role_account(project, with_ds):
    logs = []
    assert core.role_account(project, "", logs.append) == project.account
    assert core.role_account(project, None, logs.append) == project.account
    assert logs == []
    assert core.role_account(project, "ds", logs.append) == DS
    assert logs == []
    assert core.role_account(project, "nope", logs.append) == project.account
    assert len(logs) == 1 and "nope" in logs[0]
    assert core.role_account(project, "nope") == project.account  # no log function: no error


def test_options_account(project, with_ds):
    o = core.options(project, model="haiku", account=DS)
    assert o.env["ANTHROPIC_BASE_URL"] == DS["base_url"]
    assert o.env["ANTHROPIC_AUTH_TOKEN"] == "sekret"
    assert o.model == "ds-chat"
    plain = core.options(project, model="haiku")
    assert "ANTHROPIC_BASE_URL" not in plain.env and plain.model == "haiku"
    assert core.options(project, model="haiku", account=None).env == plain.env


def test_defaults_unchanged():
    d = tomllib.loads(core.DEFAULT_SETTINGS)
    assert "account" not in d["tiers"]["mechanical"] and "account" not in d["review"]
    assert core.review_cfg()["account"] == ""
    assert core.effort_ladder("mechanical") == [("mechanical", None), ("standard", "medium"), ("standard", "high"),
                                                ("hard", "high"), ("hard", "xhigh")]


@pytest.fixture
def proj(project):
    (project.repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=project.repo, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "init"], cwd=project.repo, check=True)
    return project


def prepare(proj):
    core.add_task(proj, "1", "Add feature", "Do the thing.")
    task = next(t for t in core.load_tasks(proj) if t.id == "1")
    store = core.Store(proj)
    st = store.load()
    st["tasks"]["1"] = {"title": task.title}
    meter = core.Meter(proj, store, st)
    wt = core.ensure_worktree(proj, store, task, st)
    return task, store, meter, wt


def test_work_uses_the_tier_account(proj, with_ds, monkeypatch):
    with_ds["tiers"]["mechanical"]["account"] = "ds"
    seen = []

    class Worker:
        def __init__(self, options):
            seen.append(options)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def query(self, text):
            pass

        async def receive_response(self):
            yield AssistantMessage(content=[TextBlock(text="done")], model="haiku")
            yield result()

    monkeypatch.setattr(core, "ClaudeSDKClient", Worker)
    monkeypatch.setattr(core, "run_gates", lambda *a, **k: (True, ""))
    monkeypatch.setattr(core, "changed_crates", lambda *a: [])
    task, store, meter, wt = prepare(proj)
    ok, _ = asyncio.run(core.work(proj, store, task, wt, "mechanical", "brief", meter))
    assert ok
    assert seen[0].env["ANTHROPIC_BASE_URL"] == DS["base_url"] and seen[0].model == "ds-chat"
    run = meter.state["tasks"]["1"]["runs"][-1]
    assert run["account"] == "ds" and run["tier"] == "mechanical" and run["model"] == "ds-chat"
    assert "ds-chat" in proj.path("agentdesk.log").read_text()
    start = [e for e in core.read_activity(proj, "1") if e["kind"] == "start" and e["role"] == "worker"]
    assert start and start[-1]["model"] == "ds-chat"
    # another tier without a setting stays on the project's account
    seen.clear()
    asyncio.run(core.work(proj, store, task, wt, "standard", "brief", meter))
    assert "ANTHROPIC_BASE_URL" not in seen[0].env and seen[0].model == "sonnet"
    assert meter.state["tasks"]["1"]["runs"][-1]["account"] == ""


def test_review_attempt_uses_the_review_account(proj, with_ds, monkeypatch):
    with_ds["review"]["account"] = "ds"
    assert core.review_cfg()["account"] == "ds"
    seen = []

    async def query(prompt, options):
        seen.append(options)
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s",
                            total_cost_usd=0.01, usage={}, structured_output={"verdict": "pass", "problems": []})

    monkeypatch.setattr(core, "query", query)
    task, store, meter, wt = prepare(proj)
    verdict = asyncio.run(core.review_attempt(proj, store, task, wt, "summary", meter))
    assert verdict["verdict"] == "pass"
    assert seen[0].env["ANTHROPIC_BASE_URL"] == DS["base_url"] and seen[0].model == "ds-chat"
    assert meter.state["tasks"]["1"]["runs"][-1]["account"] == "ds"
