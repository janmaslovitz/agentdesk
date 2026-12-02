from pathlib import Path

from agentdesk import server

HTML = (Path(server.WEB) / "index.html").read_text(encoding="utf-8")
SRC = HTML[HTML.index("function arSharedRow("):HTML.index("function arList(")]


def test_shared_branch():
    assert "arSharedRow(" in HTML[HTML.index("function arList("):]
    assert "server account" in SRC


def test_shared_rows_read_only():
    for w in ("Edit", "Delete", "Reset", "<input"):
        assert w not in SRC


def test_user_limit_text():
    assert "your spend today" in SRC and "user_limit_usd" in SRC and "user_spent_usd_today" in SRC


def test_role_selects_include_shared():
    fn = HTML[HTML.index("function arRender("):HTML.index("async function arSaveRoles")]
    assert '" (server)"' in fn


def test_edit_pane_message():
    fn = HTML[HTML.index("async function arEditOpen("):]
    assert "a.shared" in fn and "managed by the server administrator" in fn
