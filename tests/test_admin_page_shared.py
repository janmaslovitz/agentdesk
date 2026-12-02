"""The Accounts tab of the admin page: shared-account cards and the create/edit/delete form (string checks)."""
from agentdesk.gateway.admin_page import ADMIN_PAGE
from test_admin import login
from test_gateway import Client, cheap_scrypt, fake_command, gw  # noqa: F401  (fixtures)


def test_cards_renderer_and_labels():
    for s in ("function renderCard", "/admin/api/shared-accounts", "Ready", "No key", "Resting", "everyone", "server.toml: read-only",
              "managed here", "spent_by_user", "tokens_by_user", "totals_by_user", "balance", "role: \"progressbar\"",
              "aria-valuenow", "aria-valuemin", "aria-valuemax", '"aria-label": "Shared account "', "Legacy per-user accounts (copied into settings.toml)"):
        assert s in ADMIN_PAGE, s
    assert 'id="at"' in ADMIN_PAGE and 'id="asave"' in ADMIN_PAGE


def test_provider_select_and_deepseek_template():
    assert 'id="sp"' in ADMIN_PAGE and "Другой" in ADMIN_PAGE
    for s in ("https://api.deepseek.com/anthropic", "deepseek-chat", "deepseek-reasoner", "Add or change a shared account"):
        assert s in ADMIN_PAGE, s


def test_key_field_is_password_without_prefill():
    assert 'id="sk" type="password" autocomplete="off"' in ADMIN_PAGE
    assert "saved on the server" in ADMIN_PAGE and "leave empty to keep" in ADMIN_PAGE
    assert '$("sk").value = "";' in ADMIN_PAGE
    import re
    assert not re.search(r'\$\("sk"\)\.value\s*=\s*a\.', ADMIN_PAGE) and "a.key" not in ADMIN_PAGE.replace("a.key_env", "")


def test_posts_and_restart():
    assert 'api("POST", "/admin/api/shared-accounts", {' in ADMIN_PAGE
    assert '"/admin/api/shared-accounts/" + encodeURIComponent(a.name) + "/delete"' in ADMIN_PAGE
    assert "restart_needed" in ADMIN_PAGE and '"/restart"' in ADMIN_PAGE


def test_dark_theme_css():
    assert "prefers-color-scheme:dark" in ADMIN_PAGE and ".card{" in ADMIN_PAGE and ".dot.ok" in ADMIN_PAGE


def test_admin_page_served(gw):  # noqa: F811
    st, _r, out = login(gw, "bob").req("GET", "/admin")
    assert st == 200 and b"scards" in out and b"Add or change a shared account" in out
