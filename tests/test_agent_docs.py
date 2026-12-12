"""Guards for the AI agent instruction files (Codex, Claude Code, Antigravity read them differently).

- AGENTS.md is read whole every session: Antigravity truncates a rule file after 24,000 bytes and Codex
  after 32 KiB, so keep it under MAX_AGENTS_BYTES with room to spare.
- CLAUDE.md imports AGENTS.md (Claude Code reads CLAUDE.md, not AGENTS.md, when both exist).
- No tool-only rule files at the root that would drift from AGENTS.md.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_AGENTS_BYTES = 22_000
TOOL_ONLY = ("GEMINI.md", "AGENTS.override.md", ".agents/rules", ".agent/rules")


def test_agents_md_fits_every_tool():
    # Count the committed LF form: a Windows checkout (core.autocrlf) adds a byte per line, which the
    # 22,000 target leaves room for under Antigravity's 24,000-byte cut.
    size = len((ROOT / "AGENTS.md").read_bytes().replace(b"\r\n", b"\n"))
    assert size <= MAX_AGENTS_BYTES, f"AGENTS.md is {size} bytes; move detail to docs/ (limit {MAX_AGENTS_BYTES})"


def test_claude_md_imports_agents_md():
    lines = (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    assert "@AGENTS.md" in [line.strip() for line in lines]


def test_no_tool_only_rule_files():
    found = [name for name in TOOL_ONLY if (ROOT / name).exists()]
    assert not found, f"tool-only rule files drift from AGENTS.md: {found}"


def test_gotchas_doc_exists():
    assert (ROOT / "docs" / "gotchas.md").is_file()
