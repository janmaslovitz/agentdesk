"""Roles: every agent role is a named unit that can be given its own account in settings.toml."""

import asyncio
import copy
import subprocess
import tomllib

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from agentdesk import core
from agentdesk.gateway import admin

KEYS = ["router", "mechanical", "standard", "hard", "reviewer", "architect", "memory", "coworker"]
TABLES = ["router", "tiers.mechanical", "tiers.standard", "tiers.hard", "review", "architect", "memory", "chat.coworker"]
DS = {"name": "ds", "kind": "custom", "base_url": "https://ds.example/anthropic", "key_env": "TEST_DS_KEY_058",
      "key_file": "", "models": {"haiku": "ds-chat", "sonnet": "ds-chat", "opus": "ds-reasoner"}}
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A temporary DATA home whose settings.toml has the default account plus a custom "ds" one."""
    monkeypatch.setattr(core, "DATA", tmp_path / "data")
    core.settings()
    path = core.DATA / "settings.toml"
    path.write_text(path.read_text(encoding="utf-8") + f"""
[[accounts]]
name = "ds"
kind = "custom"
base_url = "https://ds.example/anthropic"
key_env = "TEST_DS_KEY_058"
models = {{ haiku = "ds-chat", sonnet = "ds-chat", opus = "ds-reasoner" }}
""", encoding="utf-8")
    return path


def rows(p=None):
    return {r["key"]: r for r in core.role_rows(p)}


def test_roles_order_and_keys():
    assert [r["key"] for r in core.ROLES] == KEYS
    assert [r["table"] for r in core.ROLES] == TABLES
    assert all(r["label"] for r in core.ROLES)
    assert [r["key"] for r in core.role_rows()] == KEYS


def test_defaults_have_commented_account_lines():
    d = core.DEFAULT_SETTINGS
    assert "memory" in tomllib.loads(d)
    for t in ("tiers.standard", "tiers.hard", "chat.coworker", "memory"):
        body = d.split(f"[{t}]", 1)[1].split("\n[", 1)[0]
        assert '# account = ""' in body
    assert "account" not in tomllib.loads(d)["memory"]


def test_role_account_name(home):
    assert core.role_account_name("hard") == ""
    assert core.set_role_accounts({"hard": "ds"}) is None
    assert core.role_account_name("hard") == "ds"
    with pytest.raises(ValueError):
        core.role_account_name("nope")


def test_account_for_role(home, project):
    assert core.account_for_role(project, "hard") == project.account
    core.set_role_accounts({"hard": "ds"})
    assert core.account_for_role(project, "hard")["name"] == "ds"
    assert core.account_for_role(project, "standard") == project.account


def test_role_rows_without_project(home):
    r = rows()
    assert r["mechanical"]["model"] == "haiku" and r["mechanical"]["account"] == ""
    assert r["mechanical"]["effective_account"] is None and r["mechanical"]["resolved_model"] == "haiku"
    assert r["memory"]["model"] == core.chat_settings("assistant")["model"]
    assert r["coworker"]["model"] == core.chat_settings("coworker")["model"]
    assert r["reviewer"]["model"] == core.settings()["review"]["model"]
    core.set_role_accounts({"standard": "ds"})
    r = rows()
    assert r["standard"]["known"] and r["standard"]["effective_account"] == "ds"
    assert r["standard"]["model"] == "sonnet" and r["standard"]["resolved_model"] == "ds-chat"


def test_role_rows_with_project(home, project):
    core.set_role_accounts({"standard": "ds"})
    r = rows(project)
    assert r["standard"]["effective_account"] == "ds" and r["standard"]["resolved_model"] == "ds-chat"
    assert r["hard"]["effective_account"] == project.account["name"]
    assert r["memory"]["model"] == core.chat_settings(core.chat_mode(project))["model"]


def test_role_rows_unknown_account(home, project):
    path = home
    path.write_text(core._set_toml_key(path.read_text(encoding="utf-8"), "tiers.hard", "account", '"ghost"'), encoding="utf-8")
    h = rows(project)["hard"]
    assert h["account"] == "ghost" and h["known"] is False
    assert h["effective_account"] == project.account["name"]
    assert h["resolved_model"] == core.resolve_model(project.account, h["model"])


def test_set_role_accounts_edits_text(home):
    before = home.read_text(encoding="utf-8")
    assert '# account = ""   # empty: the project\'s account\nnext = "hard"' in before
    assert core.set_role_accounts({"standard": "ds", "memory": "ds", "router": "ds"}) is None
    text = home.read_text(encoding="utf-8")
    d = tomllib.loads(text)
    assert d["tiers"]["standard"]["account"] == "ds" and d["memory"]["account"] == "ds" and d["router"]["account"] == "ds"
    assert d["tiers"]["standard"]["model"] == "sonnet" and d["tiers"]["standard"]["next"] == "hard"
    # the commented line of [tiers.standard] was replaced, other comments kept
    std = text.split("[tiers.standard]", 1)[1].split("\n[", 1)[0]
    assert 'account = "ds"' in std and "# account" not in std
    assert "before moving up a tier" in std
    assert "# AgentDesk settings." in text and "# Runs: up to max_parallel" in text
    assert text.count("# account") == before.count("# account") - 3  # standard, memory and router comment lines replaced


def test_set_role_accounts_appends_memory_table_and_clears(home):
    text = home.read_text(encoding="utf-8").replace("[memory]\n", "[memory_gone]\n")
    home.write_text(text, encoding="utf-8")
    assert "memory" not in tomllib.loads(text)
    assert core.set_role_accounts({"memory": "ds"}) is None
    assert tomllib.loads(home.read_text(encoding="utf-8"))["memory"]["account"] == "ds"
    assert core.role_account_name("memory") == "ds"
    assert core.set_role_accounts({"memory": "", "hard": "ds"}) is None
    d = tomllib.loads(home.read_text(encoding="utf-8"))
    assert d["memory"]["account"] == "" and d["tiers"]["hard"]["account"] == "ds"
    assert core.role_account_name("memory") == ""


def test_set_role_accounts_rejects_without_writing(home):
    before = home.read_text(encoding="utf-8")
    assert core.set_role_accounts({"standard": "ds", "nobody": "ds"})
    assert core.set_role_accounts({"standard": "ds", "hard": "missing"})
    assert home.read_text(encoding="utf-8") == before
    with pytest.raises(ValueError):
        core.role_account_name("nobody")


def test_sync_accounts_keeps_role_assignments(home):
    assert core.set_role_accounts({"standard": "ds", "coworker": "ds", "memory": "ds"}) is None
    user = home.parent
    admin.sync_accounts(user, ["gw"], [{"name": "gw", "kind": "subscription", "config_dir": "/x"}])
    d = tomllib.loads(home.read_text(encoding="utf-8"))
    assert admin.BEGIN in home.read_text(encoding="utf-8")
    assert d["tiers"]["standard"]["account"] == "ds" and d["chat"]["coworker"]["account"] == "ds"
    assert d["memory"]["account"] == "ds"
    assert "gw" in [a["name"] for a in d["accounts"]]
    admin.sync_accounts(user, [], [])  # block removed again, assignments stay
    d = tomllib.loads(home.read_text(encoding="utf-8"))
    assert admin.BEGIN not in home.read_text(encoding="utf-8") and d["tiers"]["standard"]["account"] == "ds"


@pytest.fixture
def with_ds(monkeypatch):
    cfg = copy.deepcopy(core.settings())
    cfg["accounts"] = [*cfg["accounts"], DS]
    monkeypatch.setattr(core, "settings", lambda: cfg)
    monkeypatch.setenv("TEST_DS_KEY_058", "sekret")
    return cfg


def test_effort_ladder_unchanged_with_tier_accounts(with_ds):
    before = core.effort_ladder("mechanical")
    for t in with_ds["tiers"].values():
        t["account"] = "ds"
    assert core.effort_ladder("mechanical") == before


def test_work_on_hard_uses_the_hard_account(project, with_ds, monkeypatch):
    with_ds["tiers"]["hard"]["account"] = "ds"
    (project.repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=project.repo, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "init"], cwd=project.repo, check=True)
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
            yield AssistantMessage(content=[TextBlock(text="done")], model="opus")
            yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                                session_id="s", total_cost_usd=0.1, usage={})

    monkeypatch.setattr(core, "ClaudeSDKClient", Worker)
    monkeypatch.setattr(core, "run_gates", lambda *a, **k: (True, ""))
    monkeypatch.setattr(core, "changed_crates", lambda *a: [])
    core.add_task(project, "1", "Add feature", "Do the thing.")
    task = next(t for t in core.load_tasks(project) if t.id == "1")
    store = core.Store(project)
    st = store.load()
    st["tasks"]["1"] = {"title": task.title}
    meter = core.Meter(project, store, st)
    wt = core.ensure_worktree(project, store, task, st)
    ok, _ = asyncio.run(core.work(project, store, task, wt, "hard", "brief", meter))
    assert ok
    assert seen[0].env["ANTHROPIC_BASE_URL"] == DS["base_url"] and seen[0].model == "ds-reasoner"
    assert meter.state["tasks"]["1"]["runs"][-1]["account"] == "ds"
