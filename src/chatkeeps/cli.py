"""Human-operated CLI. Display only explicit command output, never an imported error payload."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

from . import adapters, backup, demo, extract, library, relay, sharing, sync, web_reader
from .common import KeepsError, checked_bytes, output_file, separate
from .platforms import check_private, client_args, default_vault
from .vault import Vault


def emit(result):
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


def secret(args, *, new=False):
    if args.password_file:
        path = args.password_file.expanduser()
        separate(path, args.vault)
        check_private(path)
        value = checked_bytes(path, 1026).rstrip(b"\r\n")
        if b"\n" in value or b"\r" in value or not 12 <= len(value) <= 1024:
            raise KeepsError("Use one passphrase of 12 to 1024 bytes.")
        return value
    if not sys.stdin.isatty():
        raise KeepsError("Use a terminal prompt or provide --password-file before the command.")
    first = getpass.getpass("Vault passphrase: ").encode()
    if new and first != getpass.getpass("Repeat passphrase: ").encode():
        raise KeepsError("Passphrases did not match.")
    return first


def parser():
    p = argparse.ArgumentParser(
        prog="chatkeeps", description="Own your AI conversations. Review memory before sharing."
    )
    p.add_argument("--version", action="version", version=version("chatkeeps"))
    p.add_argument(
        "--vault",
        type=Path,
        default=default_vault(),
        help="Vault folder (or CHATKEEPS_HOME)",
    )
    p.add_argument(
        "--password-file",
        type=Path,
        default=os.environ.get("CHATKEEPS_PASSWORD_FILE"),
        help="Owner-only passphrase file outside the vault, instead of the interactive prompt",
    )
    subs = p.add_subparsers(dest="action", required=True)

    def cmd(label, help_text):
        return subs.add_parser(label, help=help_text, description=help_text)

    def model(sp):
        sp.add_argument("--model", type=Path, help="Optional local GGUF for offline classification")
        sp.add_argument(
            "--llama", default="llama-completion", help="Trusted llama-completion executable"
        )

    def ui(sp):
        sp.add_argument(
            "--no-open",
            action="store_true",
            help="Print a private local URL instead of launching the browser",
        )
        sp.add_argument("--lang", choices=["en", "zh"], help="Override browser language")
        sp.add_argument(
            "--idle-minutes", type=int, default=15, choices=range(1, 121), metavar="1..120"
        )

    d = cmd("demo", "Open a temporary fictional vault, or test offline recovery")
    ui(d)
    d.add_argument(
        "--check", action="store_true", help="Check the full synthetic round trip and exit"
    )
    init = cmd("init", "Create an encrypted vault in a new folder")
    init.add_argument(
        "--generate-key", type=Path, help="Create a new random password file. Store it separately."
    )
    ui(cmd("start", "Create a vault on first use and open the local review app"))
    stdio = cmd("mcp", "Run the local MCP server for an issued client file")
    stdio.add_argument("--client", type=Path, required=True)
    ui(cmd("open", "Open the owner-only review app on loopback"))
    imp = cmd("import", "Import one or more official exports, session files or generic transcripts")
    imp.add_argument("files", type=Path, nargs="+")
    imp.add_argument("--provider", choices=adapters.PROVIDERS, default="auto")
    imp.add_argument("--account", default="default", help="Namespace for independent accounts")
    imp.add_argument("--archive-only", action="store_true", help="Skip draft extraction")
    imp.add_argument("--child", action="store_true", help="Treat this log as a subagent transcript")
    model(imp)
    model(cmd("extract", "Rescan eligible owner statements without duplicating prior decisions"))
    cmd("status", "Show local counts and the daily sync gate")
    cmd("verify", "Decrypt and authenticate every block")
    search = cmd("search", "Search titles and conversations locally")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--provider", choices=adapters.PROVIDERS[1:], default="")
    search.add_argument("--limit", type=int, default=40)
    for action, help_text in [
        ("read", "Read one private conversation"),
        ("evidence", "Inspect private source statements behind a proposed memory"),
        ("approve", "Approve a summary for private use or selected recipients"),
        ("edit", "Edit an approved memory or change its recipients"),
        ("dismiss", "Dismiss one pending candidate"),
        ("withdraw", "Withdraw a shared or private memory"),
        ("reopen", "Return a dismissed or withdrawn memory to review"),
    ]:
        sp = cmd(action, help_text)
        sp.add_argument("id", help="Full ID or a unique prefix (at least six characters)")
        if action in ("approve", "edit"):
            sp.add_argument(
                "--to", help="private (default when approving), all or comma-separated client names"
            )
            sp.add_argument("--text", help="Replacement summary. Use '-' to read standard input.")
            sp.add_argument("--project")
            sp.add_argument("--kind", choices=library.KINDS)
    manual = cmd("remember", "Create a private draft, including preferences copied from a provider")
    manual.add_argument("--text", default="-", help="Default reads from standard input")
    manual.add_argument("--project", default="")
    manual.add_argument("--kind", choices=library.KINDS, default="preference")
    review = cmd(
        "review", "List memories in a particular state, collecting pending client suggestions"
    )
    review.add_argument("status", choices=library.STATES, nargs="?", default="pending")
    link = cmd("link", "Issue a narrowly scoped local MCP client file")
    link.add_argument("client")
    link.add_argument("--out", type=Path, required=True)
    link.add_argument(
        "--proposals",
        action="store_true",
        help="Allow private proposals. The default is read-only.",
    )
    cmd("unlink", "Revoke one named MCP client").add_argument("client")
    cfg = cmd("mcp-config", "Print local client configuration, without reading the vault password")
    cfg.add_argument("file", type=Path)
    card = cmd("handoff", "Write approved memories for a recipient as Markdown or JSON")
    card.add_argument("--to", required=True)
    card.add_argument("--out", type=Path, required=True)
    exp = cmd("export", "Export private conversations and approved items as readable files")
    exp.add_argument("--out", type=Path, required=True)
    exp.add_argument(
        "--plaintext",
        action="store_true",
        required=True,
        help="Acknowledge that this is a decrypted export",
    )
    exp.add_argument("--skip-originals", action="store_true")
    source = cmd("source", "Register, remove or list explicitly chosen sources")
    sub = source.add_subparsers(dest="operation", required=True)
    add = sub.add_parser("add")
    add.add_argument("provider", choices=adapters.PROVIDERS)
    add.add_argument("path", type=Path)
    add.add_argument("--account", default="default")
    sub.add_parser("list")
    sub.add_parser("remove").add_argument("id")
    model(cmd("scan", "Import changes only on this device, keeping the daily schedule intact"))
    run = cmd("sync", "Scan registered sources and optionally back up once per 24 hours")
    run.add_argument("--to", help="Backup folder, sftp://host/path or rsync host:/path")
    run.add_argument(
        "--now", action="store_true", help="Run manually now and restart the daily interval"
    )
    run.add_argument(
        "--daily", action="store_true", help="Stay in the foreground and sleep until each due time"
    )
    model(run)
    snap = cmd("backup", "Copy the encrypted vault to a local directory or SSH host")
    snap.add_argument(
        "--to", required=True, help="Backup folder, sftp://host/path or rsync host:/path"
    )
    snap.add_argument(
        "--check",
        action="store_true",
        help="Verify existing destination objects, including an unchanged backup",
    )
    cmd("snapshots", "List encrypted recovery points").add_argument("source", type=Path)
    pull = cmd("pull", "Download a backup via SFTP or rsync")
    pull.add_argument("remote")
    pull.add_argument("--out", type=Path, required=True)
    restored = cmd("restore", "Restore and verify a local backup in a new vault")
    restored.add_argument("source", type=Path)
    restored.add_argument("--snapshot", help="Exact filename from 'snapshots'")
    remote = cmd("relay", "Connect a remote MCP inbox for review-only suggestions")
    operations = remote.add_subparsers(dest="operation", required=True)
    create = operations.add_parser("create", help="Pair this vault with your HTTPS endpoint")
    create.add_argument("--url", required=True, help="Example: https://example.org/chatkeeps/mcp")
    create.add_argument("--label", default="ChatGPT")
    create.add_argument("--out", type=Path, required=True, help="A new private directory")
    for label, help_text in [
        ("status", "Show delivery status and endpoint"),
        ("collect", "Fetch encrypted proposals now and acknowledge saved items"),
        ("pause", "Pause collection on this device"),
        ("resume", "Resume collection on this device"),
    ]:
        operations.add_parser(label, help=help_text)
    operations.add_parser("rotate", help="Replace both access keys for this inbox").add_argument(
        "--out", required=True, type=Path, help="A new private directory"
    )
    enable = operations.add_parser(
        "enable-read", help="Create an opt-in web recipient with independent keys"
    )
    enable.add_argument("--out", required=True, type=Path, help="New private setup directory")
    operations.add_parser(
        "publish", help="Send the current approved web view, including withdrawals"
    )
    pairing = operations.add_parser(
        "confirm-device",
        help="Confirm the pairing code displayed in your own ChatGPT authorization page",
    )
    pairing.add_argument("--config", type=Path, required=True, help="Your local receiver.json")
    pairing.add_argument(
        "--key-file",
        type=Path,
        required=True,
        help="Use submit.ckkey for submission or read.ckkey for read access",
    )
    pairing.add_argument(
        "--pairing", required=True, help="Public code shown on your own authorization page"
    )
    pairing.add_argument(
        "--scope", required=True, help="Exact space-separated scopes shown on that page"
    )
    bundle = operations.add_parser("plugin", help="Build a private plugin ZIP for your endpoint")
    bundle.add_argument("--out", required=True, type=Path)
    mode = bundle.add_mutually_exclusive_group()
    mode.add_argument(
        "--chatgpt-oauth", action="store_true", help="Use your receiver's ChatGPT OAuth sign-in"
    )
    mode.add_argument(
        "--standard",
        action="store_true",
        help="Use standard MCP transport fields and set credentials in the client",
    )
    serve = operations.add_parser("serve", help="Run the vault-free loopback receiver behind HTTPS")
    serve.add_argument("--config", type=Path, required=True, help="Path to receiver.json")
    serve.add_argument("--state", type=Path, required=True, help="Encrypted spool directory")
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument(
        "--reader",
        type=Path,
        help="Optional private reader.json for explicitly approved ChatGPT summaries",
    )
    serve.add_argument(
        "--socket-activated",
        action="store_true",
        help="Use a systemd loopback socket and exit after 10 idle minutes",
    )
    serve.add_argument(
        "--chatgpt-oauth",
        action="store_true",
        help="Enable ChatGPT authentication with PKCE and CIMD over HTTPS",
    )
    return p


def mcp_config(path: Path):
    path = path.expanduser().absolute()
    sharing.capability(path)
    path = path.resolve()
    return {
        "mcpServers": {
            "chatkeeps": {
                "command": sys.executable,
                "args": client_args(path, frozen=bool(getattr(sys, "frozen", False))),
            }
        }
    }


def input_text(text):
    if text != "-":
        return text
    if sys.stdin.isatty():
        return input("Memory summary: ")
    return sys.stdin.read(4096).strip()


def classifier(args):
    if getattr(args, "model", None):
        return extract.LocalClassifier(args.model.expanduser(), args.llama)
    return None


def run(args):
    action = args.action
    args.vault = args.vault.expanduser().absolute()
    if action == "relay" and args.operation == "confirm-device":
        return relay.confirm_device(args.config, args.key_file, args.pairing, args.scope)
    if action == "relay" and args.operation == "serve":
        from .relay_server import serve as serve_relay

        return serve_relay(
            args.config,
            args.state,
            args.port,
            chatgpt_oauth=args.chatgpt_oauth,
            socket_activated=args.socket_activated,
            reader_config=args.reader,
        )
    if action == "mcp":
        from .mcp_server import server

        app = server(args.client.expanduser())
        if not getattr(sys, "frozen", False):
            return app.run(transport="stdio")
        # The MCP SDK owns its UTF-8 wrappers. Keep the bootloader's streams
        # valid for its final flush even after the SDK releases those wrappers.
        original = sys.stdin, sys.stdout
        with (
            os.fdopen(os.dup(sys.stdin.fileno()), "r", encoding="utf-8") as reader,
            os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as writer,
        ):
            try:
                sys.stdin, sys.stdout = reader, writer
                return app.run(transport="stdio")
            finally:
                sys.stdin, sys.stdout = original
    if action == "start":
        from .webapp import serve

        create = not args.vault.exists()
        if create:
            print(
                "Create a private vault. Save the new passphrase separately for recovery.",
                file=sys.stderr,
            )
        open_vault = Vault.create if create else Vault.unlock
        return serve(open_vault(args.vault, secret(args, new=create)), args)
    if action == "demo":
        if args.check:
            return demo.rehearse()
        from .webapp import serve

        with tempfile.TemporaryDirectory(prefix="chatkeeps-demo-") as path:
            example, _ = demo.seed(Path(path))
            serve(example, args, demo=True)
        return None
    if action == "mcp-config":
        return mcp_config(args.file)
    if action == "snapshots":
        return [p.name for p in backup.snapshots(args.source.expanduser())]
    if action == "pull":
        return backup.pull(args.remote, args.out)
    if action == "init":
        if args.vault.exists():
            raise KeepsError("A vault needs a new directory.")
        if args.generate_key:
            if args.password_file:
                raise KeepsError("Use one password file option at a time.")
            args.password_file = args.generate_key.expanduser().absolute()
            separate(args.password_file, args.vault)
            output_file(args.password_file, secrets.token_urlsafe(32).encode() + b"\n")
        Vault.create(args.vault, secret(args, new=True))
        return {
            "created": str(args.vault),
            "recovery": "Store your passphrase apart from the encrypted backup. It cannot be reset.",
        }
    if action == "restore":
        return backup.restore(args.source, args.vault, secret(args), snapshot=args.snapshot)
    if not (args.vault / "HEAD.ck").is_file():
        raise KeepsError("No vault here. Use chatkeeps init or choose --vault.")
    v = Vault.unlock(args.vault, secret(args))
    if action == "relay":
        op = args.operation
        if op == "publish":
            with v.session():
                if not relay.active(v).get("reader"):
                    raise KeepsError("Enable the web reader first.")
            return web_reader.publish(v, force=True)
        if op == "collect":
            with v.session():
                if relay.active(v).get("paused"):
                    raise KeepsError("Collection paused. Run chatkeeps relay resume first.")
            return relay.collect(v)
        with v.session(write=op in ("create", "rotate", "pause", "resume", "enable-read")):
            if op == "enable-read":
                return web_reader.prepare(v, args.out)
            if op == "create":
                return relay.prepare(v, args.url, args.label, args.out)
            if op == "rotate":
                return relay.prepare(v, "", "", args.out, rotate=True)
            if op in ("pause", "resume"):
                return relay.pause(v, op == "pause")
            if op == "plugin":
                from .plugin import package

                separate(args.out, v.root)
                return package(
                    relay.active(v)["url"],
                    args.out,
                    chatgpt_oauth=args.chatgpt_oauth,
                    standard=args.standard,
                )
            return relay.describe(v)
    if action == "open":
        from .webapp import serve

        return serve(v, args)
    if action == "import":
        engine = classifier(args)
        with v.session(write=True):
            reports = [
                library.import_path(
                    v,
                    path,
                    provider=args.provider,
                    account=args.account,
                    child=args.child or "subagents" in path.parts,
                    extract_memories=not args.archive_only,
                    classifier=engine,
                )
                for path in args.files
            ]
        return {
            "imports": reports,
            "model_calls": engine.calls if engine else 0,
            "fallbacks": engine.failures if engine else 0,
        }
    if action == "scan":
        return {"inbox": sharing.collect(v), "local": sync.scan(v, classifier=classifier(args))}
    if action == "sync":
        force = args.now
        while True:
            try:
                report = sync.sync(v, args.to, force=force, classifier=classifier(args))
            except (KeepsError, OSError):
                if not args.daily:
                    raise
                report = {
                    "outcome": "interrupted",
                    "next_run": max(time.time() + sync.DAY, sync.window(v.root)["next_run"]),
                }
            if not args.daily:
                return report
            emit(report)
            force = False
            time.sleep(max(1, report["next_run"] - time.time()))
    if action == "backup":
        return backup.backup(v, args.to, check=args.check)
    if action == "review":
        queue = sharing.collect(v)
        with v.session():
            return {"inbox": queue, "memories": library.cards(v, args.status)}
    if action == "link":
        dest = args.out.expanduser().absolute()
        with v.session(write=True):
            sharing.connect(v, args.client, dest, proposals=args.proposals)
        return mcp_config(dest)
    if action == "remember":
        item = library.fields(input_text(args.text), args.kind, args.project)
        with v.session(write=True):
            index = library.draft_index(v)
            added = library.enqueue(v, index, item, {"provider": "Owner"})
            return {
                "added": added,
                "id": index[library.identity(item["text"], item["project"])]["id"],
            }
    if action in ("approve", "edit", "withdraw", "dismiss", "reopen"):
        params = {}
        if action in ("approve", "edit"):
            params = dict(
                text=input_text(args.text), project=args.project, kind=args.kind, audiences=args.to
            )
        return web_reader.decide(v, args.id, action, **params)
    with v.session(write=action in ("unlink", "extract", "source")):
        if action == "status":
            return {**library.stats(v), "schedule": sync.window(v.root), "relay": relay.describe(v)}
        if action == "verify":
            return v.verify()
        if action == "read":
            row = library.lookup(v.state["threads"], args.id)
            return {
                "title": row["title"],
                "provider": row["provider"],
                "messages": v.read_json(row["blob"]),
            }
        if action == "evidence":
            return library.evidence(v, library.lookup(v.state["memories"], args.id))
        if action == "search":
            return library.search(v, args.query, args.provider, max(1, min(args.limit, 1000)))
        if action == "extract":
            return {"candidates": library.remine(v, classifier(args))}
        if action == "unlink":
            sharing.revoke(v, args.client)
            return {"revoked": args.client}
        if action == "handoff":
            return library.handoff(v, args.to, args.out.expanduser())
        if action == "export":
            return library.export_owner(v, args.out, originals=not args.skip_originals)
        if action == "source":
            if args.operation == "list":
                return sync.listing(v)
            if args.operation == "add":
                return {"source": sync.add_source(v, args.path, args.provider, args.account)}
            sync.remove_source(v, args.id)
            return {"removed": args.id}
    raise KeepsError("Unknown command.")


def main():
    if os.name == "nt":
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(
        ["start"] if len(sys.argv) == 1 and getattr(sys, "frozen", False) else None
    )
    try:
        result = run(args)
        emit(result)
        if isinstance(result, dict) and (
            result.get("outcome") == "partial" or result.get("local", {}).get("failed")
        ):
            raise SystemExit(3)
    except KeepsError as exc:
        print(f"chatkeeps: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    except FileExistsError:
        print("chatkeeps: Destination already exists. Choose a new file.", file=sys.stderr)
        raise SystemExit(2) from None
    except (OSError, EOFError, ValueError, KeyError, TypeError):
        print(
            "chatkeeps: Operation incomplete. Check paths, permissions, input format and free space.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
