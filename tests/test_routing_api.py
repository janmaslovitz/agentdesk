"""Routing/health fields on /api/roles and the account rows."""
import tomllib

import pytest

from agentdesk import acctmgr, core, server
from tests.test_accounts_roles_api import ENV, SECRET, add, api  # noqa: F401


def acct(d, name):
    return next(a for a in d["accounts"] if a["name"] == name)


def test_get_defaults(api):
    _, d = api("/api/roles")
    assert d["policy"] == "fixed" and "cheapest-capable" in d["policies"]
    a = acct(d, "default")
    assert a["health"]["available"] is True and "strength" in a and "models" in a
    assert isinstance(d["decisions"], list)


def test_policy_post(api, tmp_path):
    before = tomllib.loads((tmp_path / "settings.toml").read_text())["accounts"]
    _, d = api("/api/roles", {"policy": "cheapest-capable"})
    assert d["ok"] and d["policy"] == "cheapest-capable"
    t = tomllib.loads((tmp_path / "settings.toml").read_text())
    assert t["accounts"] == before
    assert api("/api/roles")[1]["policy"] == "cheapest-capable"
    _, d = api("/api/roles", {"policy": "bogus"})
    assert d["ok"] is False and d["field"] == "policy"


def test_exhausted_and_reset(api):
    acctmgr.mark_exhausted("default")
    h = acct(api("/api/roles")[1], "default")["health"]
    assert h["available"] is False and h["until"]
    _, d = api("/api/roles", {"reset": "default"})
    assert d["ok"] and acct(d, "default")["health"]["available"] is True
    _, d = api("/api/roles", {"reset": "nope"})
    assert d["ok"] is False


def test_rows_health_and_gone(api):
    add()
    rows = server.account_rows()
    assert all("health" in r for r in rows)
    assert server.health_view("deleted-one")["status"] == "gone"


def test_no_key_value_in_responses(api):
    import json
    add()  # a custom account whose key_env holds SECRET
    acctmgr.mark_exhausted("ds")
    seen = [api("/api/roles")[1], api("/api/roles", {"policy": "prefer-cheap"})[1],
            api("/api/roles", {"reset": "ds"})[1], server.account_rows(), api("/api/overview")[1]]
    assert acct(seen[0], "ds")["health"]["status"] == "exhausted"
    for r in seen:
        assert SECRET not in json.dumps(r, default=str)


def test_deleted_account_does_not_crash(api):
    # acctmgr.health on a name that is not in settings must not raise; the overview still renders
    assert acctmgr.health("deleted-one")["name"] == "deleted-one"
    assert server.health_view("deleted-one") == {"available": False, "status": "gone", "until": None,
                                                 "reason": "account no longer exists", "last_error": None}
    assert all(r["name"] != "deleted-one" for r in server.account_rows())
