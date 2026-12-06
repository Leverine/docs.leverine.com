# Leverine Docs — Architecture

**Status: DRAFT (P1, 2026-12-06).** This document describes the platform
as built so far. It will be finalized when registry widening (P4) has
stress-tested the design against more projects. Anything described as
"planned" does not exist yet and is labelled as such.

## 1. System overview

Leverine Docs is a Mintlify-powered portal whose content is *not*
written in the portal. Four layers, separately versioned:

```
┌─────────────────┐  checkout   ┌──────────────────────┐  commit  ┌────────────────────┐  push  ┌───────────┐
│  Source repos    │ ──────────▶ │  Ingestion pipeline   │ ───────▶ │ docs.leverine.com   │ ─────▶ │ Mintlify  │
│  (truth)         │             │  sync→filter→scan     │          │ repo (MDX + assets  │        │ publish   │
│  ~15 repos       │             │  →convert→validate    │          │ + generated files)  │        │           │
└─────────────────┘             └──────────────────────┘          └────────────────────┘        └───────────┘
                             projects.yaml (registry)
                             is the pipeline's only config
```

- **Platform** — Mintlify + `docs.json` + theme. Rendering, navigation,
  search, light/dark themes, and the hosted MCP/llms surface are
  Mintlify's job; we configure them, we do not rebuild them.
- **Registry** — `projects.yaml` at the repo root: project metadata
  plus per-project source rules (include/exclude, page mapping, nav).
- **Content** — the source repositories, untouched by the pipeline.
- **Build** — `tools/ingest.py`, a Python script that runs on a
  workstation (imac2), never on the Pi.

Publishing happens through git only: the pipeline commits MDX +
`docs.json` changes, a human pushes, and Mintlify's GitHub App deploys
from the repo. There is no admin-API step in the build path (decided
2026-12-06: the API is out; MCP is a read layer for agents, never a
build tool).

## 2. Why Mintlify, and the exit path

The engine was chosen by adoption: the repo was created as a Mintlify
project and the account exists to give agents a readable documentation
surface (MCP, llms.txt, assistant). Rebuilding that surface bespoke
would spend the project's effort on the vendor's job instead of on
ingestion, which is the part that is actually ours.

The coupling is deliberate but shallow. All content lives in git as
Markdown/MDX (a thin superset of Markdown), the registry and pipeline
are ours, and provenance stamps tie every page to a source commit. The
exit path — static export of the same MDX corpus to a self-hosted
engine — stays open by construction.

## 3. The registry schema

One entry per project in `projects.yaml`:

| Field | Meaning |
|---|---|
| `slug` | Stable identifier; also the key in `projects.json`. |
| `name` | Display name. |
| `category` | `service` \| `software` \| `game` — drives portal grouping, not templates. |
| `status` | `published` \| `planned` \| `internal` \| `excluded`. Non-published projects stay in the registry with their status as the record of the decision. |
| `repository` | `owner/name` of the source repo. |
| `defaultVersion` | The version the published docs describe. |
| `path` | URL path under docs.leverine.com (e.g. `bunnybridge`, `mobile/file-handler`). |
| `description` | One line; feeds the portal, `llms.txt`, and `projects.json`. |
| `docs.source` | Directory inside the source repo holding the docs corpus. |
| `docs.local_checkout` | Workstation path of the source checkout (sync is read-only against it). |
| `docs.include` / `docs.exclude` | The allowlist. **Nothing publishes unless an include matches and no exclude does.** |
| `docs.page_map` | Source file → portal page slug. Renames (e.g. `door1.html` → `tunnel-1`) live here, not in the sources. |
| `docs.nav` | The navigation group name and page order emitted into `docs.json`. |

Unknown keys are ignored by the pipeline and may be added for portal
use without pipeline changes.

## 4. The ingestion pipeline

`tools/ingest.py`, per project, in order:

1. **Sync** — record the source checkout's exact commit SHA
   (`git rev-parse HEAD`). The pipeline never writes to a source repo.
2. **Discover** — apply include/exclude globs to the source directory.
3. **Filter** — drop binaries and files over 512 KB.
4. **Privacy scan (hard gate)** — `tools/privacy_scan.py` scans every
   candidate for tailnet names/IPs, private LAN addresses, private
   machine hostnames, personal data, email addresses, and credential
   shapes (private keys, token shapes, JWTs, Bearer values, literal
   credential assignments). Any hit fails the project. Nothing is
   auto-redacted: a hit is a human decision, reported with a masked
   excerpt. Bare hashes and token *names* are deliberately not flagged
   — they are publishable facts, and a gate that cries wolf gets
   ignored.
5. **Convert** — HTML (the generation-1 site corpus) or Markdown →
   MDX: provenance frontmatter; portal link rewriting, including
   remapping heading fragments from the source's hand-set ids to
   Mintlify's heading slugs; the Door → Tunnel label rename in prose
   (wire literals in code are never rewritten, with one documented
   exception — the connect-block heading, which is app UI copy);
   version refresh (current-version references move to
   `defaultVersion`; "since X.Y" history does not); `<details>` →
   `<Accordion>`, note blockquotes → `<Note>`.
6. **Privacy scan again** — on the converted output. The gate guards
   what ships, not just what arrived.
7. **Validate** — frontmatter completeness (title, description,
   provenance keys), the internal link graph (pages *and* heading
   fragments must resolve), and leftover source markup. A validation
   failure blocks the emit for that project only.
8. **Emit** — write the project's MDX pages, regenerate its navigation
   group in `docs.json`, its `llms.txt`, and the registry-wide
   `projects.json`. Commits are per project, so one bad project never
   blocks others.

**Self-test.** `python3 tools/ingest.py --selftest` is the
plant-a-secret test: planted secrets (assembled in memory from
fragments, written to a temp file outside the repo, deleted after)
must be caught in every pattern category, and the committed clean
fixture must pass untouched. No poisoned fixture is committed — this
repo is public, and a file of credential-shaped strings would itself
be the leak (and would trip GitHub's push protection).

## 5. Navigation generation

Mintlify navigation is data: the emit step rewrites the project's one
group in `docs.json` (`navigation.pages`) from `docs.nav`, preserving
every other group and the starter's global anchors. Within a project,
page order is the manifest's order; the structure bends per project
because the manifest is per project — services can lead with API
references, games with mechanics, and neither is forced into the
other's outline.

## 6. The AI-readable layer

Generated by the pipeline from the published set, never hand-edited:

- **`/projects.json`** — machine-readable registry of published
  projects: slug, name, category, description, repository,
  `defaultVersion`, URL, source commit, last sync.
- **`/{path}/llms.txt`** — per-project page index (title, URL,
  one-line description) with source provenance.
- Mintlify's own site-level `llms.txt` and MCP server complement
  these once the site is deployed.

Planned (P5, not yet built): per-project `llms-full.txt` and
`sitemap.xml`, and an agent-read acceptance test (an agent answers
questions from the published docs via MCP and via llms-full).

## 7. Versioning model

Foundation only. The manifest carries `defaultVersion`; the path
scheme reserves `/{path}/vX/…` for a future second version, with the
default version always served at `/{path}/…` so stable links never
move. Provenance stamps make every page traceable to a commit
regardless. Activation is P7 — it happens when a project actually
ships a version worth splitting, not before.

## 8. Deployment & cutover mechanics

- Today: generation 1 (hand-built static site) serves
  docs.leverine.com from the Pi. It stays live and untouched until
  cutover.
- Cutover (P3, Kev-gated): DNS moves to Mintlify against an
  already-live deployment; `docs.json` redirects carry the legacy
  URLs (e.g. `/BunnyBridge/door1.html`) to their portal paths; the Pi
  vhost is frozen as a restorable backup (move, never delete).
- No step in this pipeline touches DNS.

## 9. Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-12-06 | Mintlify is the engine | Repo + account already existed for agent doc-reading; effort belongs in ingestion |
| 2026-12-06 | Admin API out; git is the build path; MCP is read-only | The stored admin key failed verification (403); the git path needs no key at all |
| 2026-12-06 | Allowlist-first registry | Publication must be structural, not careful — private repos are the sources |
| 2026-12-06 | Privacy scan is a pre-commit hard gate, run on input and output | The docs repo is public: anything committed is published |
| 2026-12-06 | No committed poisoned fixture | A public file of credential shapes is itself a leak; plants are assembled in memory by the self-test |
| 2026-12-06 | BunnyBridge first | Its corpus was already public and privacy-scanned once — the safest proof |
