"""Parse only the selected transcript. Keep unparsed branches and attachments in the original."""

from __future__ import annotations

import io
import json
import re
import stat
import zipfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import BinaryIO

import ijson

try:
    from compression import zstd
except ImportError:
    from backports import zstd

from .common import KeepsError, digest, encode

PROVIDERS = ("auto", "chatgpt", "claude", "codex", "claude-code", "generic", "memories")
LOG_PROVIDERS = ("claude-code", "codex")
ZIP_PATTERN = re.compile(r"(?:[^/]+/)?conversations(?:-\d+)?\.json", re.I)
LIMIT = 4 * 1024**3
LINE = 64 * 1024**2
WRAPPERS = (
    "# agents.md instructions",
    "<environment_context>",
    "<permissions instructions>",
    "<turn_aborted>",
    "<user_instructions>",
    "<system-reminder>",
    "<local-command-caveat>",
    "<command-name>",
    "<local-command-stdout>",
    "<user_shell_command>",
    "<subagent_notification>",
    "<instructions>",
    "<skill>",
    "<app-context>",
    "<collaboration_mode>",
    "<context_summary>",
    "<proposed_plan>",
    "<task-notification>",
    "<system>",
    "<tool_result>",
    "<ide_opened_file>",
    "<ide_selection>",
    "<command-message>",
    "<user_message_question_reply>",
    "<send_user_message_question_reply>",
    "[request interrupted by user",
)


def context(text):
    return text.lstrip().casefold().startswith(WRAPPERS)


def timestamp(value) -> int:
    try:
        if isinstance(value, (int, float)):
            epoch = int(value / 1000 if value > 100000000000 else value)
        else:
            obj = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if obj.tzinfo is None:
                obj = obj.replace(tzinfo=UTC)
            epoch = int(obj.timestamp())
        return epoch if 0 < epoch < 32503680000 else 0
    except (OSError, ValueError, OverflowError, TypeError):
        return 0


def text_of(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    rows = []
    for piece in content:
        if isinstance(piece, str):
            rows.append(piece)
        elif isinstance(piece, dict):
            kind = piece.get("type") or piece.get("content_type")
            if kind in ("text", "input_text", "output_text") and isinstance(piece.get("text"), str):
                rows.append(piece["text"])
    return "\n".join(v.strip() for v in rows if v.strip() and not context(v)).strip()


@dataclass
class Message:
    role: str
    text: str
    at: int
    id: str
    eligible: bool


@dataclass
class Thread:
    provider: str
    source_id: str
    title: str
    updated: int
    blocked: bool = False
    child: bool = False
    messages: list[Message] = field(default_factory=list)

    def add(self, role, content, when, mid, *, eligible=True):
        if role not in ("user", "assistant"):
            return
        body = text_of(content)
        if not body or (role == "user" and context(body)):
            return
        at = timestamp(when)
        self.messages.append(
            Message(
                role,
                body,
                at,
                str(mid or len(self.messages) + 1)[:300],
                bool(eligible and role == "user"),
            )
        )
        self.updated = max(at, self.updated)

    def normalized(self):
        if not self.title:
            self.title = next((m.text for m in self.messages if m.role == "user"), self.provider)
        self.title = " ".join(self.title.split())[:160]
        if self.child or self.blocked:
            for message in self.messages:
                message.eligible = False
        return asdict(self)


def suppress(obj: dict) -> bool:
    return (
        any(
            obj.get(k)
            for k in (
                "is_do_not_remember",
                "is_temporary",
                "is_temporary_chat",
                "do_not_remember",
                "is_group_chat",
                "is_incognito",
                "is_ephemeral",
                "is_sidechain",
                "isSidechain",
            )
        )
        or obj.get("extract") is False
        or obj.get("eligible") is False
        or obj.get("blocked") is True
    )


def branch(item: dict) -> Thread:
    mapping = item["mapping"]
    ref = item.get("current_node")
    order = []
    visited = set()
    invalid = False
    while ref:
        if ref in visited or ref not in mapping:
            invalid = True
            break
        visited.add(ref)
        order.append(ref)
        ref = (mapping[ref] or {}).get("parent")
    if invalid or not order:
        # An ambiguous branch is readable, but cannot supply personal preferences.
        order = sorted(
            mapping,
            key=lambda k: timestamp(((mapping[k] or {}).get("message") or {}).get("create_time")),
        )
        invalid = True
    else:
        order.reverse()
    thread = Thread(
        "chatgpt",
        str(item.get("conversation_id") or item.get("id") or digest(encode(item))),
        str(item.get("title") or ""),
        timestamp(item.get("update_time") or item.get("create_time")),
        blocked=invalid or suppress(item),
    )
    for ref in order:
        msg = (mapping[ref] or {}).get("message") or {}
        role = (msg.get("author") or {}).get("role")
        meta = msg.get("metadata") or {}
        if meta.get("is_visually_hidden_from_conversation"):
            continue
        content = msg.get("content") or {}
        if not isinstance(content, dict) or content.get("content_type") not in (
            "text",
            "multimodal_text",
            "code",
        ):
            continue
        thread.add(
            role,
            content.get("parts") or content.get("text"),
            msg.get("create_time"),
            msg.get("id") or ref,
            eligible=not (suppress(meta) or suppress(msg))
            and content.get("content_type") != "code",
        )
    return thread


def json_thread(doc: dict, provider: str) -> Thread:
    if not isinstance(doc, dict):
        raise KeepsError("Expected a conversation object.")
    if isinstance(doc.get("mapping"), dict):
        detected = "chatgpt"
    elif isinstance(doc.get("chat_messages"), list):
        detected = "claude"
    elif isinstance(doc.get("messages"), list):
        detected = "generic"
    else:
        raise KeepsError(
            "Unrecognized conversation schema. Try a supported export or the generic format."
        )
    if provider not in ("auto", detected):
        raise KeepsError("The selected provider does not match this export.")
    if detected == "chatgpt":
        return branch(doc)
    thread = Thread(
        detected,
        str(doc.get("uuid") or doc.get("id") or digest(encode(doc))),
        str(doc.get("name") or doc.get("title") or ""),
        timestamp(doc.get("updated_at") or doc.get("created_at") or doc.get("updated")),
        blocked=suppress(doc),
        child=bool(doc.get("is_subagent") or doc.get("child")),
    )
    for msg in doc.get("chat_messages", doc.get("messages", [])):
        if not isinstance(msg, dict):
            raise KeepsError("Unexpected message schema.")
        role = msg.get("sender") or msg.get("role")
        role = "user" if role == "human" else role
        thread.add(
            role,
            msg.get("text") or msg.get("content"),
            msg.get("created_at") or msg.get("timestamp") or msg.get("at"),
            msg.get("uuid") or msg.get("id"),
            eligible=not suppress(msg),
        )
    return thread


def json_rows(reader: BinaryIO, provider: str) -> Iterator[Thread]:
    fp = io.BufferedReader(reader)
    prefix = fp.peek(512).lstrip()
    if prefix.startswith(b"\xef\xbb\xbf"):
        fp.read(3)
        prefix = fp.peek(512).lstrip()
    array = prefix.startswith(b"[")
    for row in ijson.items(fp, "item" if array else "", use_float=True, multiple_values=not array):
        yield json_thread(row, provider)


def in_zip(stream: BinaryIO, provider: str) -> Iterator[Thread]:
    with zipfile.ZipFile(stream) as archive:
        entries = archive.infolist()
        if len(entries) > 100000:
            raise KeepsError("Too many ZIP members.")
        selected = []
        total = 0
        names = set()
        for part in entries:
            path = PurePosixPath(part.filename)
            if (
                path.is_absolute()
                or part.orig_filename != part.filename
                or re.match(r"^[A-Za-z]:", part.filename)
                or ".." in path.parts
                or "\\" in part.filename
                or stat.S_ISLNK(part.external_attr >> 16)
                or (part.flag_bits & 1)
            ):
                raise KeepsError(
                    "Use an original export ZIP without links, traversal or nested encryption."
                )
            if not ZIP_PATTERN.fullmatch(part.filename):
                continue
            if part.filename in names:
                raise KeepsError("Duplicate conversation file in ZIP.")
            names.add(part.filename)
            selected.append(part)
            total += part.file_size
        if not selected or total > LIMIT or len(selected) > 10000:
            raise KeepsError(
                "Expected conversations.json or conversations-N.json within the ZIP size limits."
            )
        for part in sorted(selected, key=lambda p: p.filename):
            with archive.open(part) as reader:
                yield from json_rows(reader, provider)


def log_rows(reader: BinaryIO):
    volume = 0
    while True:
        line = reader.readline(LINE + 1)
        if not line:
            break
        volume += len(line)
        if len(line) > LINE or volume > LIMIT:
            raise KeepsError(
                "Session exceeds import limits. Split the JSONL at a message boundary."
            )
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError
        except (ValueError, UnicodeError) as exc:
            raise KeepsError(
                "Malformed session line. For a live log, retry after the write completes."
            ) from exc
        yield event


def session(stream: BinaryIO, filename: str, provider: str, child: bool) -> Thread:
    stem = filename.removesuffix(".zst").removesuffix(".jsonl")
    tid = ""
    thread = Thread(provider, "", "", 0, child=child)
    recognized = False
    fallback = []
    for i, entry in enumerate(log_rows(stream)):
        kind = entry.get("type")
        when = entry.get("timestamp")
        if provider == "auto":
            if kind in ("session_meta", "response_item", "event_msg", "turn_context"):
                provider = "codex"
            elif kind in (
                "user",
                "assistant",
                "summary",
                "file-history-snapshot",
                "custom-title",
                "queue-operation",
                "system",
                "progress",
            ):
                provider = "claude-code"
            else:
                continue
            thread.provider = provider
        if provider == "codex":
            body = entry.get("payload") or {}
            if not isinstance(body, dict):
                continue
            if kind == "session_meta":
                recognized = True
                new_id = str(body.get("id") or body.get("session_id") or tid)
                if tid and tid != new_id:
                    raise KeepsError("Split this log into one file per session.")
                tid = new_id
                origin = body.get("source")
                thread.child |= isinstance(origin, dict) and "subagent" in origin
                thread.blocked |= suppress(body)
                continue
            if kind == "event_msg" and body.get("type") in ("user_message", "agent_message"):
                recognized = True
                fallback.append(
                    (
                        "user" if body["type"] == "user_message" else "assistant",
                        body.get("message"),
                        when,
                        i,
                        not (suppress(body) or suppress(entry)),
                    )
                )
                continue
            if kind != "response_item" or body.get("type") != "message":
                continue
            recognized = True
            thread.add(
                body.get("role"),
                body.get("content"),
                when,
                body.get("id") or i,
                eligible=not (suppress(body) or suppress(entry)),
            )
        else:
            if kind == "custom-title":
                thread.title = str(entry.get("customTitle") or thread.title)
            if kind not in ("user", "assistant"):
                continue
            recognized = True
            new_id = str(entry.get("sessionId") or tid)
            if tid and tid != new_id:
                raise KeepsError("Split this log into one file per session.")
            tid = new_id
            thread.child |= bool(entry.get("isSidechain") or entry.get("parentToolUseID"))
            if entry.get("isMeta") or entry.get("isCompactSummary"):
                continue
            msg = entry.get("message") or {}
            if not isinstance(msg, dict):
                continue
            if msg.get("role", kind) != kind:
                continue
            thread.add(
                kind,
                msg.get("content"),
                when,
                entry.get("uuid") or i,
                eligible=not (suppress(entry) or suppress(msg) or entry.get("toolUseResult")),
            )
    if not recognized:
        raise KeepsError("No recognized Codex or Claude Code messages. Select a session log.")
    # Some Codex logs contain both streams. Prefer the structured stream per role.
    roles = {msg.role for msg in thread.messages}
    for args in fallback:
        if args[0] not in roles:
            thread.add(*args[:4], eligible=args[4])
    if fallback and any(x[0] not in roles for x in fallback):
        thread.messages.sort(key=lambda m: m.at)
    if thread.child and tid:
        tid += ":" + stem
    thread.source_id = tid or stem
    return thread


def parse(
    stream: BinaryIO, filename: str, provider: str = "auto", *, child: bool = False
) -> Iterator[Thread]:
    if provider not in PROVIDERS:
        raise KeepsError("Unknown provider.")
    try:
        if filename.lower().endswith(".zip"):
            yield from in_zip(stream, provider)
        elif provider == "generic" and filename.lower().endswith(".jsonl"):
            yield from json_rows(stream, provider)
        elif filename.lower().endswith((".jsonl", ".jsonl.zst")):
            if provider not in ("auto", *LOG_PROVIDERS):
                raise KeepsError("Select a compatible log provider.")
            if filename.lower().endswith(".zst"):
                options = {zstd.DecompressionParameter.window_log_max: 27}
                with zstd.open(stream, "rb", options=options) as reader:
                    yield session(reader, filename, provider, child)
            else:
                yield session(stream, filename, provider, child)
        elif filename.lower().endswith(".json"):
            yield from json_rows(stream, provider)
        else:
            raise KeepsError("Expected .zip, .json, .jsonl, or .jsonl.zst.")
    except KeepsError:
        raise
    except (
        RecursionError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        UnicodeError,
        AttributeError,
        zipfile.BadZipFile,
        zstd.ZstdError,
        RuntimeError,
        ijson.JSONError,
        OSError,
        EOFError,
        OverflowError,
    ) as exc:
        raise KeepsError(
            "This export could not be parsed. Check the format and try a complete file."
        ) from exc
