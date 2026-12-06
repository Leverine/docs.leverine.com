# Onboarding a project to Leverine Docs

**Status: DRAFT (P1, 2026-12-06).** Written from the BunnyBridge
onboarding, the first one. Finalized at P4 after more projects have
been through it.

Adding a project is a configuration task: a registry entry, a triage
pass, one pipeline run, one report review. If it takes more than that,
the pipeline is missing something — fix the pipeline, not the project.

## The 15-minute path

1. **Add the registry entry** in `projects.yaml`: slug, name,
   category, repository, `defaultVersion`, `path`, description, and
   the docs block (`source`, `local_checkout`, `include`, `exclude`,
   `page_map`, `nav`). Set `status: planned` while you work; flip to
   `published` only when the ingestion report is clean.
2. **Clone the source repo** next to the other checkouts and point
   `local_checkout` at it. The pipeline reads it; it never writes to
   it.
3. **Triage the corpus** (worksheet below). Fill `include` with only
   what passes. Everything not included stays home — that is the
   default, not an oversight.
4. **Run the gate test, then the pipeline:**
   `python3 tools/ingest.py --selftest && python3 tools/ingest.py run --project <slug>`
5. **Read the ingestion report.** Scan hits, validation errors, and
   exclusions are decisions for a human. Fix causes in the *source*
   repo through that project's normal workflow — never by editing the
   generated MDX (the next sync would overwrite it, and the portal
   would be lying about its provenance).
6. **Commit per project and push.** Mintlify deploys from the repo;
   verify the rendered pages, not just the build.

## The triage worksheet

Score every candidate file (or file class) on five criteria:

| Criterion | Question |
|---|---|
| Audience | Who is this for — public users, developers, AI agents, or only us? No external audience → not published. |
| Currency | Does it describe what the software does *now*? Stale reference is worse than none. |
| Uniqueness | Does it already exist elsewhere (marketing site, store listing)? Link, don't copy. |
| Sensitivity | Secrets, security internals, client data, personal data, internal infrastructure. Any hit → internal, no exceptions. |
| Maintenance cost | Will this rot? Journals rot by design; specs rot slowly. The portal prefers slow-rotting content. |

Verdicts: **Publish** · **Publish after edit** (fix in the source repo
first) · **Internal only** (record why in the registry status) ·
**Archive** (kept in the source repo, excluded) · **Gap** (doesn't
exist and should — record it; the platform never fabricates a page to
fill a gap).

## Writing docs that ingest well

- One `#`/`h1` per page; the converter takes the page title from it.
- Give the page a real meta description / first paragraph — the
  converter derives the portal description from it and never invents
  one.
- Link between docs with relative file links; the converter rewrites
  them to portal paths and remaps heading fragments. A link to an
  unpublished target fails validation on purpose.
- Use placeholders for anything instance-shaped: `<phone-tailnet-ip>`,
  `<public-address>`, `YOUR_TOKEN`. Never a real address, name, or
  value — see the privacy rules.
- Plain Markdown travels best. The converter handles the common HTML
  shapes of the generation-1 sites (cards, details, note blockquotes,
  tables) and maps them to Mintlify components; exotic markup degrades
  to a validation warning, not a silent mess.

## The privacy rules

- The docs repo is **public**. Anything committed is published. The
  scan gate runs before commit for exactly this reason.
- Never put in an included source file: real hostnames or IPs (LAN or
  tailnet), tailnet DNS names, tokens or keys (values — names are
  fine), email addresses, personal data, client identifiers, or
  security runbooks. If a document needs one of those to make sense,
  the document is internal.
- When the scan fires: stop, read the masked excerpt, and decide. The
  fix is in the source (replace with a placeholder, or move the file
  out of the include set). Never edit the scanner to make a hit go
  away, and never auto-redact.

## The gap list

Undocumented areas are recorded honestly — in the project's registry
entry status, in its ingestion report, and (for `planned` projects
like Leverine Sessions, whose repo is empty) as a registry entry with
no pages. The portal renders a planned project as planned; it does not
invent content for it.

## Worked examples

- **BunnyBridge (rich corpus).** Source: the generation-1 site pages in
  `docs/site/BunnyBridge/` of the app repo — already public, already
  scanned once. Manifest includes the 9 pages, maps `door1.html` →
  `tunnel-1` and `door2.html` → `tunnel-2` (the app's rename), excludes
  nothing else in that directory. Internal material (SPEC internals
  beyond the reference slice, the journal) stays out because the
  include list never names it. First run: 9 pages in, 9 out, zero scan
  hits, zero validation errors.
- **Leverine Sessions (empty repo).** The other pole: the repository
  exists and is empty. Registry entry with `status: planned`, no
  include list, no pages — the honest representation of a project that
  has no documentation yet.
