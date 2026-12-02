from pathlib import Path

from agentdesk import server

HTML = (Path(server.WEB) / "index.html").read_text(encoding="utf-8")
CARD = HTML[HTML.index("function arBar("):HTML.index("function arCards(")]


def test_branch_keys_on_can_manage():
    assert "can_manage !== false" in HTML
    lst = HTML[HTML.index("function arList("):HTML.index("async function arLoad(")]
    assert "!arCanManage" in lst and "arCards()" in lst
    assert 'id="arManage"' in HTML and "Work is distributed between accounts automatically." in HTML
    mode = HTML[HTML.index("function arApplyMode("):HTML.index("function arList(")]
    assert "arManage" in mode and "arAuto" in mode


def test_card_is_read_only():
    for w in ("Edit", "Delete", "Reset", "<input", "<select", "<button", "openDlg", "dAccount'"):
        assert w not in CARD


def test_card_content():
    for w in ("status_text", 'role="progressbar"', "aria-valuenow", "aria-valuemin", "aria-valuemax",
              "balance", "plan", "Spent today", "Total", "USD (estimate)", "counts_tokens", "aria-label", "min ago"):
        assert w in CARD


def test_providers_and_theme():
    for k in ("claude", "deepseek", "other"):
        assert k in HTML[HTML.index("const AR_PROV_SVG"):HTML.index("function arTokText(")]
    dark = HTML[HTML.index("prefers-color-scheme: dark", HTML.index(".arcard {")):]
    assert ".arcard" in dark[:400]


def test_existing_names_kept():
    for w in ("function arSharedRow(", "function arRender(", "async function arSaveRoles(", "async function arEditOpen("):
        assert w in HTML
