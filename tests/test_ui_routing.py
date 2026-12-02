import re
from pathlib import Path

from agentdesk import server

HTML = (Path(server.WEB) / "index.html").read_text(encoding="utf-8")


def test_ids_and_helpers_present():
    for name in ("arPolicy", "arDecisions", "arReset", "arSavePolicy", "arDecisionsRender"):
        assert name in HTML


def test_reset_and_policy_post():
    assert re.search(r'api\("/api/roles", \{reset: name\}\)', HTML)
    assert re.search(r'api\("/api/roles", \{policy: ', HTML)


def test_strings_escaped():
    for frag in ("esc(av)", "esc(h.last_error)", "esc(d.reason", "esc(d.account", "esc(d.model", "esc(d.role", "esc(d.project"):
        assert frag in HTML
    assert "auto" in HTML and "exhausted until" in HTML
