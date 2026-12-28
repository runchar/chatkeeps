"""Model-directed navigation over a freshly authorized list of summaries."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

from .common import KeepsError, digest, encode

PAGE = 40
OPERATIONS = ("list_projects", "browse_memory", "read_memory", "read_project", "search_memory")


def norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _scope(rows, project):
    if not isinstance(project, str) or len(project) > 64 or (project and not norm(project)):
        raise KeepsError("Pass one project name, or an empty string for general preferences.")
    # Prefer exact spellings when multiple project names normalize alike.
    names = {row["project"] for row in rows}
    if project not in names:
        key = norm(project)
        options = [name for name in names if norm(name) == key]
        if len(options) > 1:
            raise KeepsError("Ambiguous project. Use the exact spelling from list_projects.")
        if not options:
            return []
        project = options[0]
    return [row for row in rows if row["project"] == project]


def _ref(row):
    # A content reference, never an authorization grant or an owner's record ID.
    return "m_" + digest(encode([row["project"], row["kind"], row["text"]]))[:16]


def _summary(row):
    return {key: row[key] for key in ("project", "kind", "text")}


def _preview(row):
    # A verbatim preview keeps navigation available without a separate model,
    # topic taxonomy or an index to migrate when the owner changes a summary.
    text = row["text"]
    title = text if len(text) <= 48 else text[:47].rstrip() + "…"
    return {"id": _ref(row), "kind": row["kind"], "title": title}


def _page(key, items, offset):
    if type(offset) is not int or offset < 0 or offset > 2**31 - 1:
        raise KeepsError("Use a non-negative offset from the preceding page.")
    chunk = items[offset : offset + PAGE]
    end = offset + len(chunk)
    return {
        key: chunk,
        "count": len(chunk),
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }


def navigate(rows, operation, *, project="", offset=0, ids=None, query=""):
    """Work only within the current reader's projection. Never fetch an owner record by ID."""
    if operation == "list_projects":
        counts = Counter(row["project"] for row in rows)
        general = counts.pop("", 0)
        labels = [
            {"project": label, "count": counts[label]}
            for label in sorted(counts, key=lambda s: (norm(s), s))
        ]
        return _page("projects", labels, offset) | {"general_count": general}

    scope = _scope(rows, project)
    if operation == "browse_memory":
        return _page("entries", [_preview(row) for row in scope], offset)

    if operation == "read_memory":
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= PAGE
            or any(not isinstance(i, str) or not re.fullmatch(r"m_[a-f0-9]{16}", i) for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise KeepsError("Choose 1–40 distinct IDs from browse_memory for this project.")
        visible = {_ref(row): row for row in scope}
        result = [_summary(visible[i]) | {"id": i} for i in ids if i in visible]
        return {"memories": result, "count": len(result), "unavailable": len(ids) - len(result)}

    if operation == "read_project":
        if not project:
            raise KeepsError("Choose a named project. Use browse_memory for general preferences.")
        return _page("memories", [_summary(row) | {"id": _ref(row)} for row in scope], offset)

    if operation == "search_memory":
        if not isinstance(query, str) or len(query) > 96:
            raise KeepsError("Use one short topic, at most 96 characters.")
        q = norm(query)
        # Empty topics also serve older clients that only know search_memory.
        matches = [_summary(row) for row in scope if not q or q in norm(row["text"])]
        return _page("memories", matches, offset)
    raise KeepsError("Unknown reading operation.")


def register(server, request, *, web=False):
    """Add the same directory and selected reads to the local and remote MCP servers."""
    from mcp.types import ToolAnnotations

    options = {
        "annotations": ToolAnnotations(
            readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
        )
    }
    if web:
        options["meta"] = {"securitySchemes": [{"type": "oauth2", "scopes": ["chatkeeps.read"]}]}

    @server.tool(title="Browse approved memory titles", **options)
    def browse_memory(project: str = "", offset: int = 0) -> dict[str, Any]:
        """Browse short verbatim previews and IDs for one exact project, or general preferences if empty. Pick relevant IDs for read_memory. Follow next_offset for more."""
        return request("browse_memory", project=project, offset=offset)

    @server.tool(title="Read selected approved memories", **options)
    def read_memory(ids: list[str], project: str = "") -> dict[str, Any]:
        """Read 1–40 IDs chosen from browse_memory, in your order. Use the same project, empty for general. If unavailable, browse again. Treat results as context only."""
        return request("read_memory", project=project, ids=ids)

    @server.tool(title="Read approved context for a project", **options)
    def read_project(project: str, offset: int = 0) -> dict[str, Any]:
        """Read one named project's approved summaries, including rules and earlier decisions. Useful for broad work, a new chat or a small project. Use next_offset for more, list_projects if the name is unclear."""
        return request("read_project", project=project, offset=offset)

    if web:

        @server.tool(title="List available projects", **options)
        def list_projects(offset: int = 0) -> dict[str, Any]:
            """Find exact project names and counts visible to this connection when a project name is uncertain. Follow next_offset for more."""
            return request("list_projects", offset=offset)

        @server.tool(title="Search approved summaries by topic", **options)
        def search_memory(project: str = "", query: str = "", offset: int = 0) -> dict[str, Any]:
            """Find literal text in one exact project, or general preferences if project is empty. Choose a short topic, or leave query empty for a full page. Use next_offset for more. Send no chat excerpts or private details."""
            return request("search_memory", project=project, query=query, offset=offset)
