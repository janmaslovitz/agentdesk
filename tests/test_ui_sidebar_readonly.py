"""The sidebar Accounts list hides every control for a non-admin (can_manage false in /api/overview)."""
from pathlib import Path

HTML = (Path(__file__).resolve().parent.parent / "agentdesk" / "web" / "index.html").read_text(encoding="utf-8")


def _body():
    i = HTML.index("async function refreshAllOnce")
    return HTML[i:HTML.index("function readingText", i)]


def test_sidebar_keys_on_can_manage():
    b = _body()
    assert "ov.can_manage !== false" in b
    assert 'id="acctTools"' in HTML


def test_sidebar_controls_are_gated():
    b = _body()
    for needle in ("Edit / roles", "Current usage:", "Log in"):
        before = b[: b.index(needle)]
        assert "cm" in before[-200:], needle


def test_overview_answer_carries_can_manage():
    s = (Path(__file__).resolve().parent.parent / "agentdesk" / "server.py").read_text(encoding="utf-8")
    assert '"can_manage": self.can_manage_accounts()' in s
