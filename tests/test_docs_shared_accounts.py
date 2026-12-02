"""The shared server accounts are documented in README.md and docs/SERVER.md (key phrases and headings exist)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
SERVER_DOC = ROOT / "docs" / "SERVER.md"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    m = re.search(r"^#{1,3} ", text[start + len(heading):], re.M)
    return text[start:start + len(heading) + (m.start() if m else len(text) - start - len(heading))]


def test_readme_has_shared_accounts_paragraph_with_example():
    text = _text(README)
    section = _section(text, "## AgentDesk Server (several users)")
    assert "**Shared server accounts.**" in section
    assert "[[accounts]]" in section
    for key in ("name", "kind", "base_url", "key_env", "key_file", "models", "strength", "users",
                "user_limit_usd", "user_limits"):
        assert f"{key} = " in section, f"server.toml example lacks {key!r}"


def test_readme_shared_accounts_explains_key_handling_and_visibility():
    section = _section(_text(README), "## AgentDesk Server (several users)")
    assert "AGENTDESK_SHARED_KEY_" in section
    assert "0600" in section
    assert "never written to state files or logs" in section
    assert "Users see only" in section
    assert "wins" in section
    assert "accounts.json" in section
    assert "Restart the gateway" in section or "restart the gateway" in section


def test_readme_routing_section_mentions_shared_accounts_and_fixed_fallback():
    section = _section(_text(README), "### Automatic routing and fallback")
    assert "Shared server accounts" in section
    assert "`fixed`" in section
    assert "user_limit_usd" in section
    assert "falls back" in section


def test_server_doc_account_routing_describes_shared_state():
    section = _section(_text(SERVER_DOC), "### Account routing")
    assert "<server-home>/shared-accounts/" in section
    assert "shared_state_dir" in section
    assert "spent_by_user" in section
    assert "lock files" in section
    assert "one health state" in section
    assert "run_as_users" in section
    assert "group-writable" in section
    assert "chown" in section and "chmod" in section
    assert "enforced by the instances" in section
