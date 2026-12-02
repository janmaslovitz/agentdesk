"""acct_admin: editing and deleting [[accounts]] entries, and the connection check of a custom account."""

import io
import tomllib
import urllib.error

import pytest

from agentdesk import acct_admin as aa
from agentdesk import core, server
from agentdesk.gateway import admin as gw

SECRET = "sk-test-SECRET-0123456789abcdef"
KEY_ENV = "TEST_ACCT_ADMIN_KEY_060"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    monkeypatch.delenv(KEY_ENV, raising=False)
    core.settings()  # writes the default settings.toml
    return tmp_path


def text(home):
    return (home / "settings.toml").read_text(encoding="utf-8")


def parsed(home):
    return tomllib.loads(text(home))


def acct(home, name):
    return next(a for a in parsed(home)["accounts"] if a["name"] == name)


def add_all(home):
    assert server.add_account("ds", "custom", KEY_ENV, "https://ds.example/anthropic", {"haiku": "ds-chat"}, "/etc/ds.env") is None
    assert server.add_account("work", "api_key", "WORK_KEY_060") is None
    assert server.add_account("sub", "subscription", str(home / "logins" / "sub")) is None


def block_of(txt, name):
    """The raw lines of one account block (header .. before the next header)."""
    lines = txt.splitlines(True)
    i = next(n for n, ln in enumerate(lines) if ln.strip() == f'name = "{name}"') - 1
    j = next((n for n in range(i + 1, len(lines)) if lines[n].startswith("[")), len(lines))
    return i, j, lines


def without_block(txt, name):
    i, j, lines = block_of(txt, name)
    return "".join(lines[:i] + lines[j:])


def managed(home, *defs):
    gw.sync_accounts(home, [d["name"] for d in defs], list(defs))


# ----------------------------------------------------------------------------- constants, views

def test_markers_equal_gateway():
    assert aa.GATEWAY_BEGIN == gw.BEGIN and aa.GATEWAY_END == gw.END


def test_managed_names(home):
    add_all(home)
    assert "ds" not in aa.managed_names()
    managed(home, {"name": "gwacct", "kind": "api_key", "key_env": "GW_KEY_060"},
            {"name": "gwcustom", "kind": "custom", "base_url": "https://g.example", "key_env": "GW_K", "models": {"haiku": "m"}})
    assert {"gwacct", "gwcustom"} <= aa.managed_names()
    assert not ({"ds", "work", "sub", "default"} & aa.managed_names())
    assert aa.managed_names("") == set()


def test_public_view_never_has_the_key(home, monkeypatch):
    add_all(home)
    monkeypatch.setenv(KEY_ENV, SECRET)
    v = aa.public_view("ds")
    assert v == {"name": "ds", "kind": "custom", "managed": False, "key_env": KEY_ENV, "key_set": True,
                 "base_url": "https://ds.example/anthropic", "key_file": "/etc/ds.env",
                 "models": {"haiku": "ds-chat"}, "config_dir": ""}
    assert SECRET not in repr(v)
    monkeypatch.delenv(KEY_ENV)
    assert aa.public_view("ds")["key_set"] is False
    assert aa.public_view("work")["kind"] == "api_key"
    assert aa.public_view("sub")["config_dir"].endswith("sub")
    assert aa.public_view("nope") is None


def test_public_view_managed_flag(home):
    managed(home, {"name": "gwacct", "kind": "api_key", "key_env": "GW_KEY_060"})
    assert aa.public_view("gwacct")["managed"] is True


def test_check_fields_rules():
    ok = dict(base_url="https://x.example/a", models={"haiku": "m-1"}, key_file="/a/.env")
    assert aa.check_fields("custom", "DEEPSEEK_API_KEY", **ok) is None
    assert aa.check_fields("custom", "http_key", **ok).startswith("give the NAME")
    assert aa.check_fields("custom", "K", **{**ok, "base_url": "http://example.com"}).startswith("the base URL")
    assert aa.check_fields("custom", "K", **{**ok, "base_url": "http://localhost:8080"}) is None
    assert "haiku, sonnet and opus" in aa.check_fields("custom", "K", **{**ok, "models": {"gpt": "x"}})
    assert "model ids" in aa.check_fields("custom", "K", **{**ok, "models": {"haiku": "bad value!"}})
    assert "absolute" in aa.check_fields("custom", "K", **{**ok, "key_file": "rel/.env"})
    assert aa.check_fields("api_key", "WORK_KEY") is None
    assert aa.check_fields("api_key", "sk-ant-abc").startswith("give the name")
    assert aa.check_fields("subscription", "") is None


# ----------------------------------------------------------------------------- update_account

def test_update_custom(home):
    add_all(home)
    before = text(home)
    err = aa.update_account("ds", {"base_url": "https://new.example/anthropic", "key_env": "NEW_KEY_060",
                                   "key_file": "", "models": {"haiku": "h2", "opus": "o2"}})
    assert err is None
    a = acct(home, "ds")
    assert a == {"name": "ds", "kind": "custom", "base_url": "https://new.example/anthropic", "key_env": "NEW_KEY_060",
                 "models": {"haiku": "h2", "opus": "o2"}}
    assert 'models = { haiku = "h2", opus = "o2" }' in text(home)
    assert without_block(text(home), "ds") == without_block(before, "ds")


def test_update_custom_partial_keeps_the_rest(home):
    add_all(home)
    assert aa.update_account("ds", {"key_file": "/new/path.env"}) is None
    a = acct(home, "ds")
    assert a["key_file"] == "/new/path.env" and a["models"] == {"haiku": "ds-chat"} and a["base_url"] == "https://ds.example/anthropic"
    assert aa.update_account("ds", {"models": {}}) is None
    assert acct(home, "ds")["models"]["opus"] == "deepseek-reasoner"


def test_update_adds_missing_key_file(home):
    server.add_account("ds2", "custom", KEY_ENV, "https://ds.example")
    assert "key_file" not in acct(home, "ds2")
    assert aa.update_account("ds2", {"key_file": "/x/.env"}) is None
    assert acct(home, "ds2")["key_file"] == "/x/.env"


def test_update_api_key_and_subscription(home):
    add_all(home)
    before = text(home)
    assert aa.update_account("work", {"key_env": "OTHER_KEY_060"}) is None
    assert acct(home, "work")["key_env"] == "OTHER_KEY_060"
    assert without_block(text(home), "work") == without_block(before, "work")
    mid = text(home)
    new_dir = home / "logins" / "moved"
    assert aa.update_account("sub", {"config_dir": str(new_dir)}) is None
    assert acct(home, "sub")["config_dir"] == new_dir.as_posix() and new_dir.is_dir()
    assert without_block(text(home), "sub") == without_block(mid, "sub")


def test_update_keeps_comments_roles_and_other_blocks_identical(home):
    add_all(home)
    assert core.set_role_accounts({"hard": "ds", "reviewer": "work"}) is None
    path = home / "settings.toml"
    t = path.read_text()
    t = t.replace('[[accounts]]\nname = "work"', "# the work account\n[[accounts]]\nname = \"work\"")
    t = t.replace('key_env = "WORK_KEY_060"\n', 'key_env = "WORK_KEY_060"  # the env var\n# trailing note\n')
    path.write_text(t)
    before = text(home)
    assert aa.update_account("work", {"key_env": "CHANGED_060"}) is None
    after = text(home)
    assert "# the work account\n[[accounts]]" in after and "# trailing note\n" in after
    assert without_block(after, "work") == without_block(before, "work")
    assert core.role_account_name("hard") == "ds" and core.role_account_name("reviewer") == "work"
    tomllib.loads(after)


@pytest.mark.parametrize("name,fields", [
    ("ds", {"base_url": "http://example.com"}),
    ("ds", {"key_env": "sk-ant-abc"}),
    ("ds", {"models": {"gpt": "x"}}),
    ("ds", {"key_file": "relative.env"}),
    ("ds", {"config_dir": "/x"}),
    ("ds", {"name": "other"}),
    ("ds", {"kind": "api_key"}),
    ("ds", {"bogus": 1}),
    ("work", {"key_env": "lower"}),
    ("work", {"base_url": "https://x.example"}),
    ("sub", {"key_env": "X_KEY"}),
    ("sub", {"config_dir": "/a\nb"}),
    ("nope", {"key_env": "X_KEY"}),
])
def test_update_rejects_and_leaves_file_unchanged(home, name, fields):
    add_all(home)
    before = text(home)
    err = aa.update_account(name, fields)
    assert isinstance(err, str) and err
    assert text(home) == before


def test_update_refuses_managed(home):
    add_all(home)
    managed(home, {"name": "gwacct", "kind": "api_key", "key_env": "GW_KEY_060"})
    before = text(home)
    err = aa.update_account("gwacct", {"key_env": "OTHER_060"})
    assert err and "managed" in err
    assert text(home) == before


def test_update_same_values_is_a_no_op(home):
    add_all(home)
    before = text(home)
    assert aa.update_account("work", {"key_env": "WORK_KEY_060", "name": "work", "kind": "api_key"}) is None
    assert text(home) == before


# ----------------------------------------------------------------------------- uses, delete

def make_project(home, slug, account):
    d = home / "projects" / slug
    d.mkdir(parents=True)
    (d / "project.toml").write_text(f'name = "{slug}"\naccount = "{account}"\n\n[repo]\npath = "{d}"\n', encoding="utf-8")


def test_account_uses(home):
    add_all(home)
    core.set_role_accounts({"hard": "ds", "router": "ds"})
    make_project(home, "p060", "ds")
    make_project(home, "q060", "work")
    u = aa.account_uses("ds")
    assert set(u["roles"]) == {"hard", "router"} and "p060" in u["projects"] and "q060" not in u["projects"]
    assert aa.account_uses("sub") == {"roles": [], "projects": []}


def test_delete_unused(home):
    add_all(home)
    before = text(home)
    r = aa.delete_account("work")
    assert r == {"ok": True, "cleared_roles": []}
    names = [a["name"] for a in parsed(home)["accounts"]]
    assert "work" not in names and {"ds", "sub", "default"} <= set(names)
    assert "WORK_KEY_060" not in text(home)


def test_delete_refused_for_managed(home):
    add_all(home)
    managed(home, {"name": "gwacct", "kind": "api_key", "key_env": "GW_KEY_060"})
    before = text(home)
    r = aa.delete_account("gwacct", confirm=True)
    assert r["ok"] is False and "managed" in r["error"]
    assert text(home) == before


def test_delete_refused_for_last_account(home):
    assert [a["name"] for a in parsed(home)["accounts"]] == ["default"]
    before = text(home)
    r = aa.delete_account("default", confirm=True)
    assert r["ok"] is False and r["error"]
    assert text(home) == before


def test_delete_unknown(home):
    assert aa.delete_account("nope")["ok"] is False


def test_delete_needs_confirm_for_role_then_clears_it(home):
    add_all(home)
    core.set_role_accounts({"hard": "ds"})
    before = text(home)
    r = aa.delete_account("ds")
    assert r["ok"] is False and r["needs_confirm"] is True and r["error"]
    assert r["used_by"] == {"roles": ["hard"], "projects": []}
    assert text(home) == before
    r = aa.delete_account("ds", confirm=True)
    assert r == {"ok": True, "cleared_roles": ["hard"]}
    assert "ds" not in [a["name"] for a in parsed(home)["accounts"]]
    assert core.role_account_name("hard") == ""
    tomllib.loads(text(home))


def test_delete_needs_confirm_for_project(home):
    add_all(home)
    make_project(home, "p060", "work")
    r = aa.delete_account("work")
    assert r["needs_confirm"] is True and "p060" in r["used_by"]["projects"]
    assert aa.public_view("work") is not None
    r = aa.delete_account("work", confirm=True)
    assert r["ok"] is True and r["cleared_roles"] == []
    assert aa.public_view("work") is None
    assert 'account = "work"' in (home / "projects" / "p060" / "project.toml").read_text()  # only reported


def test_delete_keeps_other_text(home):
    add_all(home)
    path = home / "settings.toml"
    path.write_text(path.read_text().replace("[limits]", "# limits follow\n[limits]"))
    before = text(home)
    assert aa.delete_account("sub")["ok"] is True
    after = text(home)
    assert "# limits follow\n[limits]" in after
    lines = before.splitlines(True)
    i = next(n for n, ln in enumerate(lines) if ln == 'name = "sub"\n') - 1
    # the block (header, name, kind, config_dir) and the blank line that set it apart are gone; nothing else
    assert after == "".join(lines[:i - 1] + lines[i + 4:])


# ----------------------------------------------------------------------------- check_connection

class Resp:
    def __init__(self, status, body=""):
        self.status, self._body = status, body.encode()

    def read(self, n=-1):
        return self._body

    def close(self):
        pass


class Opener:
    def __init__(self, outcome):
        self.outcome, self.calls = outcome, []

    def __call__(self, req, timeout):
        self.calls.append((req, timeout))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def everything(r):
    return repr(r)


def test_check_ok_sends_one_light_post(home, monkeypatch):
    add_all(home)
    monkeypatch.setenv(KEY_ENV, SECRET)
    op = Opener(Resp(200, "{}"))
    r = aa.check_connection("ds", opener=op, timeout=7)
    assert r["ok"] is True and r["status"] == 200 and isinstance(r["ms"], int) and r["message"]
    (req, timeout), = op.calls
    assert timeout == 7 and req.get_method() == "POST"
    assert req.full_url == "https://ds.example/anthropic/v1/messages"
    h = {k.lower(): v for k, v in req.header_items()}
    assert h["x-api-key"] == SECRET and h["authorization"] == f"Bearer {SECRET}" and h["anthropic-version"] == "2023-06-01"
    import json
    assert json.loads(req.data) == {"model": "ds-chat", "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]}
    assert SECRET not in everything(r)


def test_check_trailing_slash_and_key_file(home, monkeypatch, tmp_path):
    keyf = tmp_path / "k.env"
    keyf.write_text(f"{KEY_ENV}={SECRET}\n")
    assert server.add_account("kf", "custom", KEY_ENV, "https://kf.example/", {"sonnet": "s1"}, str(keyf)) is None
    op = Opener(Resp(204))
    r = aa.check_connection("kf", opener=op)
    assert r["ok"] is True
    assert op.calls[0][0].full_url == "https://kf.example/v1/messages"
    import json
    assert json.loads(op.calls[0][0].data)["model"] == "s1"


@pytest.mark.parametrize("code", [401, 403])
def test_check_rejected_key(home, monkeypatch, code):
    add_all(home)
    monkeypatch.setenv(KEY_ENV, SECRET)
    r = aa.check_connection("ds", opener=Opener(Resp(code, f"bad key {SECRET}")))
    assert r["ok"] is False and r["status"] == code and r["message"] == "the key was rejected"


def test_check_http_error_status_redacts_key(home, monkeypatch):
    add_all(home)
    monkeypatch.setenv(KEY_ENV, SECRET)
    r = aa.check_connection("ds", opener=Opener(Resp(500, f"oops {SECRET} " + "x" * 1000)))
    assert r["ok"] is False and r["status"] == 500
    assert r["message"].startswith("HTTP 500: oops ***") and len(r["message"]) <= 300
    assert SECRET not in everything(r)


def test_check_raised_http_error(home, monkeypatch):
    add_all(home)
    monkeypatch.setenv(KEY_ENV, SECRET)
    e = urllib.error.HTTPError("https://ds.example", 429, "slow", {}, io.BytesIO(f"rate {SECRET}".encode()))
    r = aa.check_connection("ds", opener=Opener(e))
    assert r["ok"] is False and r["status"] == 429 and r["message"] == "HTTP 429: rate ***"
    e = urllib.error.HTTPError("https://ds.example", 401, "no", {}, io.BytesIO(b""))
    assert aa.check_connection("ds", opener=Opener(e))["message"] == "the key was rejected"


@pytest.mark.parametrize("exc", [
    urllib.error.URLError(f"name not known {SECRET}"),
    TimeoutError(f"timed out {SECRET}"),
    RuntimeError(f"boom {SECRET} " + "y" * 1000),
])
def test_check_network_errors(home, monkeypatch, exc):
    add_all(home)
    monkeypatch.setenv(KEY_ENV, SECRET)
    r = aa.check_connection("ds", opener=Opener(exc))
    assert r["ok"] is False and r["status"] is None and 0 < len(r["message"]) <= 300
    assert SECRET not in everything(r)


def test_check_missing_key_makes_no_request(home):
    add_all(home)
    op = Opener(Resp(200))
    r = aa.check_connection("ds", opener=op)
    assert r["ok"] is False and r["message"] == f"the key is not set (${KEY_ENV})"
    assert op.calls == []


def test_check_other_kinds_and_unknown(home):
    add_all(home)
    op = Opener(Resp(200))
    for n in ("work", "sub", "nope"):
        r = aa.check_connection(n, opener=op)
        assert r["ok"] is False and r["message"]
    assert op.calls == []
