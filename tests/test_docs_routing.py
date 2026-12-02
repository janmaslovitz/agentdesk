"""The README's automatic routing section: its TOML examples parse, and it names every routing policy."""

import re
import tomllib
from pathlib import Path

from agentdesk import routing

README = Path(__file__).resolve().parent.parent / "README.md"
HEADING = "### Automatic routing and fallback"


def _section() -> str:
    text = README.read_text(encoding="utf-8")
    start = text.index(HEADING)
    m = re.search(r"^#{1,3} ", text[start + len(HEADING):], re.M)
    return text[start:start + len(HEADING) + (m.start() if m else len(text))]


def test_routing_section_toml_examples_parse():
    blocks = re.findall(r"```toml\n(.*?)```", _section(), re.S)
    assert blocks, "the routing section should have TOML examples"
    for block in blocks:
        tomllib.loads(block)


def test_routing_section_names_every_policy():
    section = _section()
    for name in routing.POLICIES:
        assert f"`{name}`" in section, f"policy {name!r} is not documented in the routing section"


def test_routing_section_documents_the_deepseek_example():
    blocks = [tomllib.loads(b) for b in re.findall(r"```toml\n(.*?)```", _section(), re.S)]
    acct = next(a for d in blocks for a in d.get("accounts", []) if a.get("name") == "deepseek")
    assert acct["kind"] == "custom" and acct["key_env"] == "DEEPSEEK_API_KEY"
    assert acct["models"] == {"haiku": "deepseek-chat", "sonnet": "deepseek-chat", "opus": "deepseek-reasoner"}
    assert any(d.get("routing", {}).get("policy") == "cheapest-capable" for d in blocks)
