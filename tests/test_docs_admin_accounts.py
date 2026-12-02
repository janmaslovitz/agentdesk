"""The admin-managed shared accounts, the read-only user view and the balance/usage files are documented
in README.md, docs/SERVER.md and CHANGELOG.md (key phrases only; the code is tested elsewhere)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
SERVER_DOC = ROOT / "docs" / "SERVER.md"
CHANGELOG = ROOT / "CHANGELOG.md"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    m = re.search(r"^#{1,3} ", text[start + len(heading):], re.M)
    return text[start:start + len(heading) + (m.start() if m else len(text) - start - len(heading))]


def test_readme_shared_accounts_admin_tab_and_storage():
    section = _section(_text(README), "## AgentDesk Server (several users)")
    assert "Accounts tab" in section
    assert "shared-accounts.json" in section
    assert "secrets/<name>.key" in section
    assert "0600" in section
    assert 'users = ["*"]' in section
    assert "daily limit" in section


def test_readme_shared_accounts_provider_template_and_restart():
    section = _section(_text(README), "## AgentDesk Server (several users)")
    assert "api.deepseek.com/anthropic" in section
    assert "deepseek-reasoner" in section
    assert "read-only" in section
    assert "restart" in section.lower()


def test_readme_balance_is_gateway_only_and_cached():
    section = _section(_text(README), "## AgentDesk Server (several users)")
    assert "balance_cache_seconds" in section
    assert "balance.json" in section
    assert "only the gateway" in section


def test_readme_accounts_and_roles_read_only_user_view():
    section = _section(_text(README), "### Accounts and roles")
    assert "read-only" in section
    assert "server mode" in section.lower()
    assert "403" in section
    assert "Desktop mode is unchanged" in section


def test_server_doc_account_routing_usage_and_balance_files():
    section = _section(_text(SERVER_DOC), "### Account routing")
    assert "tokens_by_user" in section
    assert "totals_by_user" in section
    assert "spent_by_user" in section
    assert "<state_dir>/<name>.json" in section
    assert "balance_cache_seconds" in section
    assert "<state_dir>/<name>.balance.json" in section
    assert "shared-accounts.json" in section
    assert "secrets/<name>.key" in section


def test_changelog_unreleased_entry_names_the_new_pieces():
    text = _text(CHANGELOG)
    unreleased = text[text.index("## Unreleased"):text.index("## 1.6.3")]
    for phrase in ("shared-accounts.json", "secrets", "balance_cache_seconds", "tokens_by_user", "read-only"):
        assert phrase in unreleased, f"CHANGELOG Unreleased entry lacks {phrase!r}"
