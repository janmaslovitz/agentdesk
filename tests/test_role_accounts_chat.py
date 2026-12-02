"""Memory calls and the chat Coworker run on their role accounts; assistant and planner stay on the project's."""

import asyncio
import copy

import pytest
from claude_agent_sdk import ResultMessage

from agentdesk import core, server

REAL_MEMORY_CALL = server.memory_call  # conftest stubs it for every test

DS = {"name": "ds", "kind": "custom", "base_url": "https://ds.example/anthropic", "key_env": "TEST_DS_KEY_059", "key_file": "",
      "models": {"haiku": "ds-chat", "sonnet": "ds-chat", "opus": "ds-reasoner"}}


def set_roles(monkeypatch, memory="", coworker="", **cw):
    cfg = copy.deepcopy(core.settings())
    cfg["accounts"] = [*cfg["accounts"], DS]
    cfg.setdefault("memory", {})["account"] = memory
    cfg.setdefault("chat", {}).setdefault("coworker", {}).update({"account": coworker, **cw})
    monkeypatch.setattr(core, "settings", lambda: cfg)
    monkeypatch.setenv("TEST_DS_KEY_059", "sekret")


@pytest.fixture
def proj(project):
    return project


def test_memory_call_account(proj, monkeypatch):
    seen = []
    core._load_sdk()
    monkeypatch.setattr(server, "memory_call", REAL_MEMORY_CALL)

    async def fake_query(prompt, options):
        seen.append(options)
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                            session_id="s", total_cost_usd=0.0, usage={}, result="ok")

    monkeypatch.setattr(core, "query", fake_query)
    set_roles(monkeypatch, memory="ds")
    asyncio.run(server.memory_call(proj, "haiku", "x"))
    assert seen[-1].env["ANTHROPIC_BASE_URL"] == DS["base_url"]
    assert seen[-1].model == "ds-chat"
    set_roles(monkeypatch, memory="")
    asyncio.run(server.memory_call(proj, "haiku", "x"))
    assert seen[-1].env.get("ANTHROPIC_BASE_URL") != DS["base_url"]
    set_roles(monkeypatch, memory="nope")
    asyncio.run(server.memory_call(proj, "haiku", "x"))
    assert seen[-1].env.get("ANTHROPIC_BASE_URL") != DS["base_url"]


@pytest.mark.parametrize("full", [True, False])
def test_coworker_options_account(proj, monkeypatch, full):
    set_roles(monkeypatch, coworker="ds", full_access=full, live=False)
    chat = server.Chat(server.LOOP, proj)
    o = chat._coworker_options()
    assert o.env["ANTHROPIC_BASE_URL"] == DS["base_url"]
    assert o.model == "ds-chat" or o.model.startswith("ds-")
    set_roles(monkeypatch, coworker="", full_access=full, live=False)
    assert chat._coworker_options().env.get("ANTHROPIC_BASE_URL") != DS["base_url"]
    set_roles(monkeypatch, coworker="nope", full_access=full, live=False)
    assert chat._coworker_options().env.get("ANTHROPIC_BASE_URL") != DS["base_url"]


def test_live_options_account(proj, monkeypatch):
    set_roles(monkeypatch, coworker="ds", full_access=True, live=True)
    chat = server.Chat(server.LOOP, proj)
    assert chat._live_options().env["ANTHROPIC_BASE_URL"] == DS["base_url"]
    set_roles(monkeypatch, coworker="", full_access=True, live=True)
    assert chat._live_options().env.get("ANTHROPIC_BASE_URL") != DS["base_url"]


def test_assistant_planner_unchanged(proj, monkeypatch):
    set_roles(monkeypatch, coworker="ds")
    chat = server.Chat(server.LOOP, proj)
    for o in (chat._assistant_options(), chat._planner_options()):
        assert o.env.get("ANTHROPIC_BASE_URL") != DS["base_url"]


def test_usage_account(proj, monkeypatch):
    set_roles(monkeypatch, coworker="ds")
    chat = server.Chat(server.LOOP, proj)
    assert chat._usage_account("coworker")["name"] == "ds"
    assert chat._usage_account("assistant") == proj.account
    assert chat._usage_account("planner") == proj.account
    set_roles(monkeypatch, coworker="nope")
    assert chat._usage_account("coworker") == proj.account
