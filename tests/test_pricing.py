"""Custom-account calls are costed from the [pricing] table in settings, not from the CLI's Anthropic-priced total."""

import asyncio
import copy
import subprocess
import tomllib

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from agentdesk import core

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
DS = {"name": "ds", "kind": "custom", "base_url": "https://ds.example/anthropic", "key_env": "TEST_DS_KEY_057", "key_file": "",
      "models": {"haiku": "deepseek-chat", "sonnet": "deepseek-chat", "opus": "deepseek-reasoner"}}
USAGE = {"input_tokens": 1_000_000, "output_tokens": 500_000, "cache_read_input_tokens": 2_000_000, "cache_creation_input_tokens": 100_000}
EXPECTED = 0.28 * 1 + 0.42 * 0.5 + 0.028 * 2 + 0.28 * 0.1  # 0.574


def result(cost=0.5, usage=None):
    return ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s",
                         total_cost_usd=cost, usage=USAGE if usage is None else usage)


@pytest.fixture
def with_ds(monkeypatch):
    real = core.settings
    cfg = copy.deepcopy(real())
    cfg["accounts"] = [*cfg["accounts"], DS]
    monkeypatch.setattr(core, "settings", lambda: cfg)
    monkeypatch.setenv("TEST_DS_KEY_057", "sekret")
    return cfg


def test_default_settings_pricing():
    assert "СВЕРИТЬ ПРАЙС" in core.DEFAULT_SETTINGS
    d = tomllib.loads(core.DEFAULT_SETTINGS)["pricing"]
    for m in ("deepseek-chat", "deepseek-reasoner", "deepseek-flash"):
        assert d[m] == {"input": 0.28, "cache_read": 0.028, "cache_write": 0.28, "output": 0.42}


def test_priced_cost(with_ds):
    toks = core.usage_tokens(USAGE)
    assert core.priced_cost("deepseek-chat", toks) == round(EXPECTED, 6)
    assert core.priced_cost("nope", toks) is None
    # the values come from settings
    with_ds["pricing"]["deepseek-chat"]["output"] = 1.0
    assert core.priced_cost("deepseek-chat", {"output": 1_000_000}) == 1.0
    assert core.price_table() is with_ds["pricing"]


def test_call_cost(with_ds):
    msg = result()
    assert core.call_cost(DS, "haiku", msg) == round(EXPECTED, 6)
    assert core.call_cost({"name": "default", "kind": "subscription"}, "haiku", msg) == 0.5
    assert core.call_cost({"name": "k", "kind": "api_key"}, "deepseek-chat", msg) == 0.5
    assert core.call_cost({**DS, "models": {"haiku": "unpriced-model"}}, "haiku", msg) == 0.5


def test_meter_see_cost(project):
    store = core.Store(project)
    meter = core.Meter(project, store, store.load())
    meter.see(result(0.25), cost=0.01)
    assert meter.state["spent_usd"] == 0.01
    assert meter.state["tokens"]["input"] == 1_000_000
    meter.see(result(0.25))
    assert meter.state["spent_usd"] == 0.26


@pytest.fixture
def proj(project):
    (project.repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=project.repo, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "init"], cwd=project.repo, check=True)
    return project


def test_work_records_priced_cost(proj, with_ds, monkeypatch):
    with_ds["tiers"]["mechanical"]["account"] = "ds"
    with_ds["tiers"]["mechanical"]["model"] = "haiku"

    class Worker:
        def __init__(self, options):
            pass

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
    core.add_task(proj, "1", "Add feature", "Do the thing.")
    task = next(t for t in core.load_tasks(proj) if t.id == "1")
    store = core.Store(proj)
    st = store.load()
    st["tasks"]["1"] = {"title": task.title}
    meter = core.Meter(proj, store, st)
    wt = core.ensure_worktree(proj, store, task, st)
    assert asyncio.run(core.work(proj, store, task, wt, "mechanical", "brief", meter))[0]
    run = meter.state["tasks"]["1"]["runs"][-1]
    assert run["cost_usd"] == round(EXPECTED, 6) and run["cost_source"] == "pricing"
    assert meter.state["spent_usd"] == round(EXPECTED, 4)
    # the same on the default account: the SDK cost, no cost_source
    asyncio.run(core.work(proj, store, task, wt, "standard", "brief", meter))
    run = meter.state["tasks"]["1"]["runs"][-1]
    assert run["cost_usd"] == 0.5 and "cost_source" not in run
