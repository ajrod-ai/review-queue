"""Parse open items from ``## Needs your call`` sections in a notes tree.

An item is closed if a sub-bullet matches a known resolution marker.
It is open if it says "Waiting on Owner" or has no closing marker.
``needs_review`` frontmatter is ignored.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Iterable


def _note_roots() -> tuple[str, ...]:
    raw = os.environ.get("VAULT_NOTE_ROOTS", "notes/work,notes/personal")
    return tuple(part.strip() for part in raw.split(",") if part.strip())


HEADING_RE = re.compile(r"(?m)^## Needs your call\s*$")
ITEM_SPLIT_RE = re.compile(r"(?m)(?=^\d+\.\s+\[)")
ITEM_HEAD_RE = re.compile(r"^(\d+)\.\s+\[([^\]]+)\]\s*(.*)$", re.DOTALL)

# "Owner confirmed" must not match "Not confirmed by Owner".
CLOSED_RE = re.compile(
    r"(?im)(?:"
    r"-\s*Owner\s*\(\d{4}-\d{2}-\d{2}\)\s*:"
    r"|-\s*\d{4}-\d{2}-\d{2}\s*\(\s*Owner\s*\)\s*:"
    r"|Resolved by assistant"
    r"|Resolved\s+\d{4}-\d{2}-\d{2}"
    r"|Resolved from(?: the)? vault"
    r"|Owner confirmed"
    r"|No task needed"
    r"|No task\."
    r"|task added"
    r")"
)
WAITING_RE = re.compile(r"(?i)Waiting on Owner")
NEXT_HEADING_RE = re.compile(r"(?m)^## ")


def item_id(note_path: str, item_index: int, first_line: str) -> str:
    raw = f"{note_path}#{item_index}#{first_line}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _first_line(text: str) -> str:
    return text.strip().splitlines()[0].strip() if text.strip() else ""


def is_closed(item_text: str) -> bool:
    return bool(CLOSED_RE.search(item_text))


def parse_section(section: str, note_path: str) -> list[dict]:
    items = [chunk for chunk in ITEM_SPLIT_RE.split(section.strip()) if ITEM_HEAD_RE.match(chunk.strip())]
    out: list[dict] = []
    for chunk in items:
        chunk = chunk.strip()
        m = ITEM_HEAD_RE.match(chunk)
        if not m:
            continue
        index = int(m.group(1))
        tag = m.group(2).strip()
        rest = m.group(3).strip()
        first = _first_line(f"{index}. [{tag}] {rest}")
        title_line = rest.splitlines()[0].strip() if rest else ""
        closed = is_closed(chunk)
        waiting = bool(WAITING_RE.search(chunk))
        status = "closed" if closed else "open"
        out.append(
            {
                "id": item_id(note_path, index, first),
                "item_type": "vault",
                "item_index": index,
                "tag": tag,
                "title": title_line,
                "first_line": first,
                "note_path": note_path,
                "status": status,
                "waiting_on_owner": waiting and not closed,
                "body": chunk,
            }
        )
    return out


def extract_section(text: str) -> str | None:
    m = HEADING_RE.search(text)
    if not m:
        return None
    rest = text[m.end():]
    if rest.startswith("\n"):
        rest = rest[1:]
    n = NEXT_HEADING_RE.search(rest)
    return rest[: n.start()] if n else rest


def parse_note(path: Path, vault_root: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    section = extract_section(text)
    if section is None:
        return []
    note_path = path.relative_to(vault_root).as_posix()
    return parse_section(section, note_path)


def iter_meeting_notes(vault_root: Path) -> Iterable[Path]:
    for rel in _note_roots():
        root = vault_root / rel
        if not root.is_dir():
            continue
        for p in root.rglob("*.md"):
            if any(part.startswith(".") for part in p.parts):
                continue
            yield p


def scan_vault(vault_root: Path, open_only: bool = True) -> list[dict]:
    items: list[dict] = []
    for path in iter_meeting_notes(vault_root):
        items.extend(parse_note(path, vault_root))
    if open_only:
        items = [i for i in items if i["status"] == "open"]
    items.sort(key=lambda i: (i["note_path"], i["item_index"]))
    return items


def public_item(item: dict) -> dict:
    """Fields safe to send to the browser (no full item body)."""
    return {
        "id": item["id"],
        "item_type": "vault",
        "item_index": item["item_index"],
        "tag": item["tag"],
        "title": item["title"],
        "note_path": item["note_path"],
        "waiting_on_owner": item.get("waiting_on_owner", False),
    }
