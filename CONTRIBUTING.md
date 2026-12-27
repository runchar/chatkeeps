# Contributing to ChatKeeps

A good change makes it easier to recover an archive, understand a draft, or control which assistant can read it.

## Work with synthetic data

Use `chatkeeps demo`, [the generated examples](src/chatkeeps/demo.py) or fixtures you write from scratch. Keep real exports, terminal dumps, account details, vaults, access files, local review URLs and screenshots of personal data out of the repository. For a security issue, follow [private reporting](SECURITY.md).

## Set up a checkout

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,mcp,sftp,portable]'
ruff check src tests examples scripts
ruff format --check src tests examples scripts
python -m pytest
chatkeeps demo --check
python -m build
```

Python 3.11 is the compatibility floor. The suite uses temporary vaults, native stdio and Streamable HTTP MCP sessions, a loopback SFTP server and a simulated ChatGPT client document. The rsync tests substitute a temporary storage directory for the server. CI restores the same fictional backups across all three operating systems. Run `python scripts/portable.py` in a clean checkout to build and exercise a standalone distribution for the current platform. A separate test uses the installed rsync executable, when available, to check its directory layout.

For the browser smoke test install a local copy of Chrome, Node.js and `playwright-core`. The script uses a fresh browser profile, a fictional demo and an isolated private test vault. It covers English and Chinese UI, small screens, importing, approvals, withdrawal and locking. It fails on external page requests. The OAuth check also needs openssl. It uses an ephemeral loopback certificate and intercepts the callback locally before any redirect to ChatGPT.

```sh
npm install --no-save --no-package-lock --ignore-scripts playwright-core
node tests/browser.cjs
python tests/browser_oauth.py
```

To refresh the two README screenshots from fictional inputs, use `node tests/browser.cjs docs/images`. Review the images and every staged path before committing.

## Add an importer

1. Define a small synthetic record that mirrors the source layout. Include alternative branches, tool content, missing fields and explicit privacy markers where applicable.
2. Add detection and normalization in [adapters.py](src/chatkeeps/adapters.py). Preserve stable source IDs and message IDs. Mark uncertain authorship as ineligible for extraction.
3. Keep original bytes recoverable through an owner export. Add coverage for re-import, edits, partial writes, suppression, byte-for-byte recovery and the visibility boundary.
4. Document supported layouts, limits and user-controlled source selection in [the import guide](docs/imports.md). Update the UI labels and both READMEs as needed.

## Changes to storage or sharing

Document format changes and supply a recovery path for older archives before changing a writer. Show the state seen by a previously connected client before and after any new approval or revocation operation. Preserve the default of owner-only drafts and explicit recipient choice.

## Pull requests

Summarize the user-visible change and how you tested it. Include synthetic examples for format changes. Contributions are made under the [MIT license](LICENSE).
