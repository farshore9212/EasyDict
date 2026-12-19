"""Guards for AI agent context docs (Codex, Claude Code, Antigravity).

- AGENTS.md is read whole every session: keep it under MAX_AGENTS_LINES (200) and MAX_AGENTS_BYTES (22,000,
  leaving room under Antigravity's 24,000-byte cut and Codex's 32 KiB cut even with CRLF checkouts).
- HANDOFF.md holds short-lived status only: keep it under MAX_HANDOFF_LINES so it never becomes a log.
- CLAUDE.md imports AGENTS.md (Claude Code reads CLAUDE.md, not AGENTS.md, when both exist).
- No tool-only rule files or nested AGENTS.md files that would drift from root AGENTS.md.
- Every docs/*.md file is indexed in AGENTS.md with a non-empty rich summary (no thin links), and no
  relative markdown link inside agent docs is broken.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_AGENTS_LINES = 200
MAX_AGENTS_BYTES = 22_000
MAX_HANDOFF_LINES = 120
MIN_SUMMARY_CHARS = 80
TOOL_ONLY = ("GEMINI.md", "AGENTS.override.md", ".agents/rules", ".agent/rules")
_INDEX_ITEM_RE = re.compile(r"^- \*\*(.+?)\*\* -> \[([^\]]+)\]\((docs/[^)#\s]+\.md)\):\s*(.+)$")
_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)\)")


def _strip_fenced_code(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def test_agents_md_fits_every_tool():
    # Count LF bytes so Windows CRLF checkouts still have room under Antigravity's 24,000-byte cut.
    raw = (ROOT / "AGENTS.md").read_bytes().replace(b"\r\n", b"\n")
    size = len(raw)
    lines = len(raw.decode("utf-8").splitlines())
    assert size <= MAX_AGENTS_BYTES, (
        f"AGENTS.md is {size} bytes (limit {MAX_AGENTS_BYTES}): move area detail to docs/*.md instead of "
        "squeezing wording or dropping rules"
    )
    assert lines <= MAX_AGENTS_LINES, (
        f"AGENTS.md is {lines} lines (limit {MAX_AGENTS_LINES}): keep root AGENTS.md concise and move "
        "domain detail into docs/*.md"
    )


def test_handoff_md_stays_concise():
    handoff = ROOT / "HANDOFF.md"
    assert handoff.is_file()
    lines = len(handoff.read_text(encoding="utf-8").splitlines())
    assert lines <= MAX_HANDOFF_LINES, (
        f"HANDOFF.md is {lines} lines (limit {MAX_HANDOFF_LINES}): overwrite stale status instead of appending"
    )


def test_claude_md_imports_agents_md():
    lines = (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    assert "@AGENTS.md" in [line.strip() for line in lines]


def test_no_tool_only_rule_files():
    found = [name for name in TOOL_ONLY if (ROOT / name).exists()]
    nested_agents = [
        str(p.relative_to(ROOT))
        for p in ROOT.rglob("AGENTS.md")
        if p != ROOT / "AGENTS.md" and ".venv" not in p.parts and "build" not in p.parts and "dist" not in p.parts
    ]
    assert not found, f"tool-only rule files drift from AGENTS.md: {found}"
    assert not nested_agents, f"nested AGENTS.md files drift from root SSOT: {nested_agents}"


def test_every_domain_doc_has_rich_summary_in_agents_md():
    docs = sorted(f"docs/{p.name}" for p in (ROOT / "docs").glob("*.md"))
    assert docs, "expected domain docs under docs/*.md"

    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    start = agents.index("## Domain Knowledge Index")
    end = agents.find("\n## ", start + 1)
    section = agents[start:end if end != -1 else None]

    entries: list[tuple[str, str]] = []
    cur_doc: str | None = None
    cur_summary: list[str] = []
    for line in section.splitlines():
        m = _INDEX_ITEM_RE.match(line)
        if m:
            if cur_doc is not None:
                entries.append((cur_doc, " ".join(cur_summary).strip()))
            cur_doc = m.group(3)
            cur_summary = [m.group(4).strip()]
        elif cur_doc is not None and line.startswith("  ") and line.strip():
            cur_summary.append(line.strip())
    if cur_doc is not None:
        entries.append((cur_doc, " ".join(cur_summary).strip()))

    indexed = [doc for doc, _ in entries]
    assert len(indexed) == len(set(indexed)), f"duplicate domain doc entries in AGENTS.md: {indexed}"
    assert sorted(indexed) == docs, f"AGENTS.md domain index {sorted(indexed)} != docs/*.md {docs}"

    too_short = {doc: len(summary) for doc, summary in entries if len(summary) < MIN_SUMMARY_CHARS}
    assert not too_short, (
        f"AGENTS.md domain entries must have rich summaries (>= {MIN_SUMMARY_CHARS} chars), not thin links: "
        f"{too_short}"
    )


def test_no_broken_relative_markdown_links_in_agent_docs():
    doc_files = [ROOT / "AGENTS.md", ROOT / "CLAUDE.md", ROOT / "HANDOFF.md", *sorted((ROOT / "docs").glob("*.md"))]
    broken: list[str] = []
    for doc in doc_files:
        body = _strip_fenced_code(doc.read_text(encoding="utf-8"))
        for target in _MD_LINK_RE.findall(body):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            rel_path = target.split("#", 1)[0]
            if not rel_path:
                continue
            resolved = (doc.parent / rel_path).resolve()
            if not resolved.exists():
                broken.append(f"{doc.relative_to(ROOT)} -> {target}")
    assert not broken, f"broken relative markdown links: {broken}"
