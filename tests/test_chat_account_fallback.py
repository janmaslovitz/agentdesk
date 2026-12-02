"""Chat modes, the live Coworker and memory_call pick their account through routing.choose (conservative), and a reply
that fails on a usage limit is retried once on the other account."""

import asyncio
import copy
import shutil
import subprocess
import time

import pytest
from claude_agent_sdk import AssistantMessage, RateLimitEvent, RateLimitInfo, ResultMessage, TextBlock

from agentdesk import acctmgr, core, routing, server

REAL_MEMORY_CALL = server.memory_call  # conftest stubs it for every test

DS = {"name": "ds", "kind": "custom", "base_url": "https://ds.example/anthropic", "key_env": "TEST_DS_KEY_067", "key_file": "",
      "models": {"haiku": "ds-chat", "sonnet": "ds-chat", "opus": "ds-reasoner"}}
LIMIT = "You've hit your usage limit. Your limit resets at 5pm."


def set_cfg(monkeypatch, p, policy="prefer-cheap", coworker="", memory="", **cw):
    cfg = copy.deepcopy(core.settings())
    cfg["accounts"] = [p.account, DS]
    cfg.setdefault("memory", {})["account"] = memory
    cfg.setdefault("chat", {}).setdefault("coworker", {}).update({"account": coworker, **cw})
    if policy:
        cfg["routing"] = {"policy": policy}
    else:
        cfg.pop("routing", None)
    monkeypatch.setattr(core, "settings", lambda: cfg)
    monkeypatch.setenv("TEST_DS_KEY_067", "sekret")
    return cfg


@pytest.fixture(autouse=True)
def clean_health():
    shutil.rmtree(core.DATA / "accounts" / "health", ignore_errors=True)
    yield
    shutil.rmtree(core.DATA / "accounts" / "health", ignore_errors=True)


@pytest.fixture
def proj(project):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                   cwd=project.repo, check=True)
    core.save_account_usage(project.account["name"], {})
    return project


def result(total=0.1, error=False, text="", sid="s1"):
    return ResultMessage(subtype="error_during_execution" if error else "success", duration_ms=1, duration_api_ms=1, is_error=error,
                         num_turns=1, session_id=sid, total_cost_usd=total, usage={"input_tokens": 1, "output_tokens": 1}, result=text)


def say(text):
    return AssistantMessage(content=[TextBlock(text=text)], model="sonnet")


def rejected():
    return RateLimitEvent(rate_limit_info=RateLimitInfo(status="rejected", rate_limit_type="five_hour", utilization=1.0),
                          uuid="u", session_id="s")


class Fake:
    """Stands in for ClaudeSDKClient: each new client plays the next script; an Exception in it is raised."""
    made: list = []
    scripts: list = []

    def __init__(self, options):
        self.options, self.sent, self.closed = options, [], False
        Fake.made.append(self)

    async def connect(self):
        pass

    async def query(self, text):
        self.sent.append(text)

    async def receive_response(self):
        script = Fake.scripts.pop(0) if Fake.scripts else []
        for m in script:
            if isinstance(m, Exception):
                raise m
            yield m

    async def interrupt(self):
        pass

    async def disconnect(self):
        self.closed = True


@pytest.fixture
def fake(monkeypatch):
    Fake.made, Fake.scripts = [], []
    monkeypatch.setattr(server, "ClaudeSDKClient", Fake)
    return Fake


def is_ds(client):
    return client.options.env.get("ANTHROPIC_BASE_URL") == DS["base_url"]


def switch_notes(chat):
    return [m["text"] for m in chat.history if str(m.get("text", "")).startswith("switched to account")]


# ----------------------------------------------------------------------------- the choice

@pytest.mark.parametrize("mode", ["assistant", "coworker", "planner"])
def test_stays_on_the_project_account_while_available(proj, monkeypatch, fake, mode):
    set_cfg(monkeypatch, proj, full_access=False, live=False)
    core.set_chat_mode(proj, mode)
    fake.scripts = [[say("hi"), result()]]
    chat = server.Chat(server.LOOP, proj)
    assert chat.ask("x")["text"] == "hi"
    assert not is_ds(fake.made[0]) and chat.account_name == proj.account["name"]
    assert switch_notes(chat) == []


def test_coworker_pin_is_kept_while_available(proj, monkeypatch, fake):
    set_cfg(monkeypatch, proj, coworker="ds", full_access=False, live=False)
    core.set_chat_mode(proj, "coworker")
    fake.scripts = [[say("hi"), result()]]
    chat = server.Chat(server.LOOP, proj)
    chat.ask("x")
    assert is_ds(fake.made[0]) and chat.account_name == "ds"
    # the assistant never takes the coworker's pin
    core.set_chat_mode(proj, "assistant")
    chat.reset()
    fake.scripts = [[say("hi"), result()]]
    chat.ask("y")
    assert not is_ds(fake.made[-1]) and chat.account_name == proj.account["name"]


def test_unavailable_project_account_falls_back_by_policy(proj, monkeypatch, fake):
    set_cfg(monkeypatch, proj, full_access=False, live=False)
    core.set_chat_mode(proj, "coworker")
    acctmgr.mark_exhausted(proj.account["name"], reason="full")
    fake.scripts = [[say("hi"), result()]]
    chat = server.Chat(server.LOOP, proj)
    chat.ask("x")
    assert is_ds(fake.made[0]) and chat.account_name == "ds"
    assert "unavailable" in chat.decision.reason


# ----------------------------------------------------------------------------- failure -> retry on the other account

@pytest.mark.parametrize("mode", ["assistant", "coworker", "planner"])
@pytest.mark.parametrize("how", ["error_result", "exception", "rejected_event"])
def test_usage_limit_retries_on_the_other_account(proj, monkeypatch, fake, mode, how):
    set_cfg(monkeypatch, proj, full_access=False, live=False)
    core.set_chat_mode(proj, mode)
    first = {"error_result": [say("partial"), result(0.0, error=True, text=LIMIT)],
             "exception": [RuntimeError(LIMIT)],
             "rejected_event": [rejected()]}[how]
    fake.scripts = [first, [say("the answer"), result(0.2, sid="s2")]]
    chat = server.Chat(server.LOOP, proj)
    out = chat.ask("hello")
    assert out["text"] == "the answer"
    first_client, second = fake.made
    assert not is_ds(first_client) and is_ds(second)
    assert first_client.sent[-1] == second.sent[-1] and "hello" in second.sent[-1]
    assert first_client.closed and chat.account_name == "ds"
    h = acctmgr.health(proj.account["name"])
    assert not h["available"] and h["status"] == "exhausted"
    assert acctmgr.health("ds")["available"]
    assert switch_notes(chat) and switch_notes(chat)[0].startswith("switched to account ds: ")
    assert any(m.get("kind") == "progress" for m in chat.history)
    # the next message starts on the account that is available
    fake.scripts = [[say("again"), result(0.3, sid="s2")]]
    chat.ask("more")
    assert is_ds(fake.made[-1])


def test_retried_only_once(proj, monkeypatch, fake):
    set_cfg(monkeypatch, proj, full_access=False, live=False)
    core.set_chat_mode(proj, "coworker")
    fake.scripts = [[RuntimeError(LIMIT)], [RuntimeError(LIMIT)], [say("never"), result()]]
    chat = server.Chat(server.LOOP, proj)
    out = chat.ask("hello")
    assert len(fake.made) == 2 and out["text"].startswith("Error: ")
    assert len(switch_notes(chat)) == 1


def test_no_other_account_surfaces_the_error(proj, monkeypatch, fake):
    set_cfg(monkeypatch, proj, full_access=False, live=False)
    core.set_chat_mode(proj, "coworker")
    acctmgr.mark_exhausted("ds", reason="full")
    fake.scripts = [[RuntimeError(LIMIT)]]
    chat = server.Chat(server.LOOP, proj)
    out = chat.ask("hello")
    assert len(fake.made) == 1 and "usage limit" in out["text"] and switch_notes(chat) == []


def test_other_errors_are_not_retried(proj, monkeypatch, fake):
    set_cfg(monkeypatch, proj, full_access=False, live=False)
    core.set_chat_mode(proj, "coworker")
    fake.scripts = [[RuntimeError("something else broke")]]
    chat = server.Chat(server.LOOP, proj)
    out = chat.ask("hello")
    assert len(fake.made) == 1 and "something else broke" in out["text"]
    assert acctmgr.health(proj.account["name"])["available"]


def test_policy_fixed_changes_nothing(proj, monkeypatch, fake):
    set_cfg(monkeypatch, proj, policy=None, coworker="ds", full_access=False, live=False)
    core.set_chat_mode(proj, "coworker")
    fake.scripts = [[RuntimeError(LIMIT)]]
    chat = server.Chat(server.LOOP, proj)
    out = chat.ask("hello")
    assert len(fake.made) == 1 and is_ds(fake.made[0]) and "usage limit" in out["text"]
    assert switch_notes(chat) == [] and acctmgr.health("ds")["available"]  # not even marked


def test_legacy_coworker_options_use_account_for_role(proj, monkeypatch):
    set_cfg(monkeypatch, proj, policy=None, coworker="ds", full_access=False, live=False)
    chat = server.Chat(server.LOOP, proj)
    expect = core.account_env(core.account_for_role(proj, "coworker"))
    o = chat._coworker_options()
    assert all(o.env[k] == v for k, v in expect.items())
    assert chat._usage_account("coworker") == core.account_for_role(proj, "coworker")
    assert chat._usage_account("assistant") == proj.account


# ----------------------------------------------------------------------------- the rate-limit reading goes to the account in use

def test_rate_limit_reading_recorded_on_the_account_in_use(proj, monkeypatch, fake):
    set_cfg(monkeypatch, proj, full_access=False, live=False)
    core.set_chat_mode(proj, "coworker")
    acctmgr.mark_exhausted(proj.account["name"], reason="full")
    seen = []
    monkeypatch.setattr(core, "record_rate_limit", lambda acct, info: seen.append(acct))
    ev = RateLimitEvent(rate_limit_info=RateLimitInfo(status="allowed", utilization=0.2), uuid="u", session_id="s")
    fake.scripts = [[ev, say("hi"), result()]]
    server.Chat(server.LOOP, proj).ask("x")
    assert seen == ["ds"]


# ----------------------------------------------------------------------------- the live Coworker

def wait(cond, t=5.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class LiveFake:
    made: list = []
    script: list = []

    def __init__(self, options):
        self.options, self.sent, self.closed = options, [], False
        self.q: asyncio.Queue = asyncio.Queue()
        LiveFake.made.append(self)

    async def connect(self):
        pass

    async def query(self, text):
        self.sent.append(text)
        for m in (LiveFake.script.pop(0) if LiveFake.script else []):
            await self.q.put(m)

    async def receive_messages(self):
        while True:
            m = await self.q.get()
            if m is None:
                return
            yield m

    async def interrupt(self):
        pass

    async def disconnect(self):
        self.closed = True
        await self.q.put(None)


@pytest.fixture
def live(proj, monkeypatch):
    LiveFake.made, LiveFake.script = [], []
    monkeypatch.setattr(server, "ClaudeSDKClient", LiveFake)
    core.set_chat_mode(proj, "coworker")
    c = server.Chat(server.LOOP, proj)
    yield c
    c.reset()


def live_texts(chat):
    return [m["text"] for m in chat.history if m.get("kind") == "live" and m.get("text")]


def test_live_options_stay_then_fall_back(proj, live, monkeypatch):
    set_cfg(monkeypatch, proj, full_access=True, live=True)
    assert not is_ds(type("C", (), {"options": live._live_options()}))
    assert live.account_name == proj.account["name"]
    acctmgr.mark_exhausted(proj.account["name"], reason="full")
    assert is_ds(type("C", (), {"options": live._live_options()})) and live.account_name == "ds"


@pytest.mark.parametrize("first", ["rejected_event", "error_result"])
def test_live_failure_resends_on_the_other_account(proj, live, monkeypatch, first):
    set_cfg(monkeypatch, proj, full_access=True, live=True)
    LiveFake.script = [[rejected()] if first == "rejected_event" else [result(0.0, error=True, text=LIMIT)],
                       [say("live answer"), result(0.1, sid="s2")]]
    assert live.start("do it") == {"started": True, "live": True}
    assert wait(lambda: "live answer" in live_texts(live) and not live.busy)
    one, two = LiveFake.made
    assert not is_ds(one) and is_ds(two) and one.closed
    assert one.sent == ["do it"] and two.sent == ["do it"]
    assert live.account_name == "ds" and switch_notes(live)
    assert acctmgr.health(proj.account["name"])["status"] == "exhausted"


# ----------------------------------------------------------------------------- memory_call

def run_memory(proj, monkeypatch):
    seen = []
    core._load_sdk()
    monkeypatch.setattr(server, "memory_call", REAL_MEMORY_CALL)

    async def fake_query(prompt, options):
        seen.append(options)
        yield result(0.0, text="ok")

    monkeypatch.setattr(core, "query", fake_query)
    assert asyncio.run(server.memory_call(proj, "haiku", "x")) == "ok"
    return seen[-1]


def test_memory_call_keeps_its_account_then_falls_back(proj, monkeypatch):
    set_cfg(monkeypatch, proj, memory="ds")
    assert run_memory(proj, monkeypatch).env["ANTHROPIC_BASE_URL"] == DS["base_url"]
    set_cfg(monkeypatch, proj, memory="")
    assert run_memory(proj, monkeypatch).env.get("ANTHROPIC_BASE_URL") != DS["base_url"]
    acctmgr.mark_exhausted(proj.account["name"], reason="full")
    o = run_memory(proj, monkeypatch)
    assert o.env["ANTHROPIC_BASE_URL"] == DS["base_url"] and o.model == "ds-chat"


def test_memory_account_is_the_role_account_under_fixed(proj, monkeypatch):
    set_cfg(monkeypatch, proj, policy=None, memory="ds")
    acctmgr.mark_exhausted("ds", reason="full")
    assert server.memory_account(proj, "haiku") == core.account_for_role(proj, "memory")
    assert routing.policy() == "fixed"
