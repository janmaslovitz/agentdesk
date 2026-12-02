import re
from pathlib import Path

from agentdesk import server

HTML = (Path(server.WEB) / "index.html").read_text(encoding="utf-8")
DLG = HTML[HTML.index('id="dAccounts"'):HTML.index('<dialog id="dLogin"')]


def test_dialog_and_openers():
    assert '<dialog id="dAccounts"' in HTML and 'id="arRoles"' in HTML and 'id="arSave"' in HTML
    assert "openDlg('dAccounts')" in HTML and "arOpen('" in HTML


def test_routes_referenced():
    assert "/api/roles" in HTML
    for act in ("edit", "delete", "test"):
        assert re.search(r'"/api/accounts/" \+ encodeURIComponent\(name\) \+ "/%s"' % act, HTML)


def test_no_key_input():
    arjs = HTML[HTML.index("let arRows"):HTML.index("async function api(")]
    for src in (DLG, arjs):
        assert 'type="password"' not in src
        assert not re.search(r'<input[^>]*id="ar\w*(Key|Secret|Token)\b', src)
        assert "api_key:" not in src and "key_value" not in src


def test_all_roles_present():
    for k in ("router", "mechanical", "standard", "hard", "reviewer", "architect", "memory", "coworker"):
        assert f'"{k}"' in HTML[HTML.index("const AR_ROLES"):]


def test_delete_confirms_first():
    fn = HTML[HTML.index("async function arDelete("):HTML.index("async function arTest")]
    first, rest = fn.split("async function arDeleteConfirmed")
    assert "confirm" not in first.replace("needs_confirm", "")
    assert "needs_confirm" in first and "showModal" in first
    assert "{confirm: true}" in rest
    assert 'onclick="arDeleteConfirmed()"' in HTML


def test_managed_readonly_and_key_labels():
    assert "managed" in DLG or "a.managed" in HTML
    assert "key set" in HTML and "key not set" in HTML
    assert "esc(" in HTML[HTML.index("function arRender"):]
