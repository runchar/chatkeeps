"""Convert paired, ordered threads.jsonl and messages.jsonl to a new private JSONL file.

Usage: python examples/convert_pairs.py /path/to/input --out /secure/new.jsonl
This tool only uses the Python standard library. Every file contains plaintext.
"""

import argparse
import json
import os
import tempfile
from pathlib import Path


def objects(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Choose regular input files.")
    with path.open(encoding="utf-8") as rows:
        for line in rows:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("Expected a JSON object per line.")
            yield row


def join_rows(folder, allow_drafts=False):
    """Only join by explicit ID and ordinal. Old sharing labels stay in the original."""
    messages = iter(objects(folder / "messages.jsonl"))
    seen = set()
    for thread in objects(folder / "threads.jsonl"):
        key = thread["thread_id"]
        size = thread["message_count"]
        if not isinstance(key, str) or not key or key in seen or type(size) is not int or size < 0:
            raise ValueError("Invalid or duplicate thread.")
        seen.add(key)
        rows = []
        blocked = bool(
            thread.get("is_subagent") or thread.get("blocked") or thread.get("extract") is False
        )
        for index in range(1, size + 1):
            message = next(messages, None)
            if not message or message["thread_id"] != key or message["ordinal"] != index:
                raise ValueError("Missing or out-of-order message.")
            if message["role"] not in ("user", "assistant"):
                blocked = True
            if not isinstance(message["text"], str):
                raise ValueError("Expected a text message.")
            rows.append(
                {
                    "id": message.get("source_message_id") or str(index),
                    "role": message["role"],
                    "text": message["text"],
                    "timestamp": message.get("time"),
                    "eligible": message.get("eligible", True) and message.get("extract", True),
                }
            )
        yield {
            "id": key,
            "title": thread.get("title", ""),
            "updated_at": thread.get("updated_at"),
            "is_subagent": bool(thread.get("is_subagent")),
            "extract": bool(allow_drafts and not blocked),
            "messages": rows,
        }
    if not seen or next(messages, None) is not None:
        raise ValueError("Missing threads or unmatched messages.")


def convert(folder, output, allow_drafts=False):
    if output.suffix != ".jsonl" or output.exists() or output.is_symlink():
        raise ValueError("Choose a new .jsonl file.")
    count = 0
    fd, tmp = tempfile.mkstemp(dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            for row in join_rows(folder, allow_drafts):
                out.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                count += 1
            out.flush()
            os.fsync(out.fileno())
        os.link(tmp, output)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return count


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--allow-drafts",
        action="store_true",
        help="Allow suggestions from eligible, individual user messages",
    )
    args = p.parse_args()
    try:
        count = convert(args.folder, args.out, args.allow_drafts)
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        p.error("Check the two ordered input files and choose an unused .jsonl output path.")
    print(f"Wrote {count} conversations in plaintext. Store the file privately.")


if __name__ == "__main__":
    main()
