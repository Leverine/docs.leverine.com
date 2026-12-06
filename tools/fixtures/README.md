# Fixtures

- `clean-page.example.md` — control fixture. The self-test requires the
  privacy scan to produce **zero** hits on it.
- There is deliberately **no committed poisoned fixture**. This repo is
  public: a file containing credential-shaped strings or internal
  hostnames would itself be the leak the gate exists to prevent (and
  would trip GitHub's own push protection). Instead, `ingest.py
  --selftest` assembles the planted secrets in memory from fragments,
  writes them to a temporary file outside the repo, proves the scan
  catches every category, and deletes the file.
