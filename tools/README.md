# Ingestion pipeline (MVP)

Builds the Leverine Docs portal content from the project repositories.
The repositories stay the source of truth; this repo holds the build
artifact. Full design: `../DOCS/ARCHITECTURE.md`; onboarding a project:
`../DOCS/PROJECT-ONBOARDING.md`.

## Usage

```bash
python3 tools/ingest.py --selftest          # plant-a-secret gate test
python3 tools/ingest.py run                 # ingest BunnyBridge
python3 tools/ingest.py run --project <slug>
python3 tools/privacy_scan.py <file>...     # scan files by hand
```

Requires: Python 3 with PyYAML, pandoc, and a local checkout of each
source repository (path in `projects.yaml`).

## How a run works

`sync → discover → filter → scan → convert → scan → validate → emit`

1. **sync** records the source checkout's commit SHA (read-only; the
   pipeline never writes to a source repo).
2. **discover** applies the manifest's include/exclude allowlist.
   Nothing publishes unless it is explicitly included.
3. **filter** drops oversized (>512 KB) and binary files.
4. **scan** runs `privacy_scan.py` over the candidates. Any hit fails
   the project. Nothing is auto-redacted — a hit is a human decision.
5. **convert** turns HTML (the generation-1 site corpus) or Markdown
   into MDX: frontmatter with provenance (`source_repo`, `source_path`,
   `source_commit`, `synced_at`), portal link rewriting (including
   heading-fragment remapping), the Door → Tunnel label rename in prose
   (wire names in code are never rewritten — one exception: the
   connect-block heading inside code samples is app UI copy that the
   app itself renamed, so the depiction is renamed with it), and
   version refresh
   (current-version references move; "since X.Y" history does not).
   `<details>` blocks become Mintlify `<Accordion>`s and note
   blockquotes become `<Note>`s.
6. **scan** again on the output — the gate guards what ships, not just
   what arrived.
7. **validate** checks frontmatter completeness, the internal link
   graph (pages and heading fragments), and leftover source markup.
8. **emit** writes the project's MDX pages, regenerates its navigation
   group in `docs.json`, its `llms.txt`, and `projects.json`.

## The privacy gate

`privacy_scan.py` fails on tailnet names/IPs, private LAN addresses,
private machine hostnames, personal data, email addresses, and
credential shapes (private keys, GitHub/API token shapes, JWTs, Bearer
values, literal credential assignments). Bare hashes and token *names*
are deliberately not flagged — they are publishable facts, and a gate
that cries wolf gets ignored.

`--selftest` proves the gate both ways: planted secrets (assembled in
memory from fragments, written to a temp file outside this repo, then
deleted) must be caught in every category, and the clean fixture in
`fixtures/` must pass untouched. See `fixtures/README.md` for why no
poisoned fixture is committed to this public repo.
