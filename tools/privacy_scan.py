#!/usr/bin/env python3
"""Privacy scanner for the Leverine Docs ingestion pipeline.

Hard gate: any hit fails the run that invoked the scan. The patterns
target credential shapes, personal data, and private infrastructure
identifiers that must never reach this public repository.

Deliberately NOT flagged: bare hashes (a SHA-256 fingerprint of a
public download is a publishable fact in Leverine docs) and token
*names* (names are identifiers the docs discuss openly; values are
secrets). Flagging publishable facts would train operators to ignore
the gate, which is how gates die.

Amendment (Kev, 2026-12-06): the gate is amended NARROWLY. The
standalone first name "Kev" no longer trips personal-data (it is the
owner's public attribution style across Leverine documents). A short
explicit allowlist of public contact addresses and the exact legal
entity line are masked out before scanning (see PUBLIC_EMAILS /
PUBLIC_STRINGS below). Everything else is unchanged in strength:
personal mailboxes (any gmail or personal address) still fail, the
bare town name outside the exact entity line still fails, and the
full legal name still fails.
"""
import re
import sys
from pathlib import Path

PATTERNS = [
    ("tailnet-name",
     re.compile(r"[A-Za-z0-9-]+\.tail[0-9a-f]+\.ts\.net|\.ts\.net\b"),
     "Tailscale tailnet DNS name"),
    ("tailnet-ip",
     re.compile(r"\b100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"),
     "tailnet (CGNAT 100.64.0.0/10) IP address"),
    ("private-ip",
     re.compile(r"\b(192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
                r"|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"),
     "private LAN IP address"),
    ("machine-hostname",
     re.compile(r"\b(bunnybox|dtrh-imac1|dtrh-imac2|imac1|imac2)\b", re.I),
     "private machine hostname"),
    ("personal-data",
     re.compile(r"\b(Kemptville|Patrick Street|Kevin Swain)\b"),
     "personal data"),
    ("email-address",
     re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
     "email address"),
    ("private-key",
     re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |)PRIVATE KEY-----"),
     "private key material"),
    ("github-token",
     re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
     "GitHub token"),
    ("api-key-shape",
     re.compile(r"\bsk-[A-Za-z0-9]{20,}|\bAKIA[0-9A-Z]{16}|\bxox[baprs]-[A-Za-z0-9-]{10,}"),
     "API key shape"),
    ("jwt",
     re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
     "JSON Web Token"),
    ("bearer-value",
     re.compile(r"Bearer\s+[A-Za-z0-9_\-.]{16,}"),
     "Bearer credential value"),
    ("credential-assignment",
     re.compile(r"(?i)\b(token|secret|passwd|password|api[_-]?key)\b"
                r"\s*[:=]\s*[\"']?[A-Za-z0-9_\-/+]{12,}"),
     "credential assigned a literal value"),
]


# --- Kev's narrow amendment (2026-12-06) ---------------------------------
# Public contact addresses for Leverine, published on live Leverine
# pages. ONLY these exact addresses are allowed; any other email
# (personal mailboxes included) still trips email-address.
PUBLIC_EMAILS = (
    "support@leverine.com",
    "developer@leverine.com",
    "development@leverine.com",
)

# Exact public strings that must not trip the gate. The legal entity
# line as published on the Leverine privacy policy. The bare town name
# anywhere else still trips personal-data.
PUBLIC_STRINGS = (
    "Leverine, Kemptville, Ontario, Canada",
)


def _mask_public(text):
    """Replace allowlisted public literals with inert placeholders.

    Replacements are single-line, so hit line numbers stay true. The
    placeholders contain no '@' and no flagged word.
    """
    for literal in PUBLIC_STRINGS:
        text = text.replace(literal, "PUBLIC-ENTITY-LINE")
    for address in PUBLIC_EMAILS:
        text = text.replace(address, "PUBLIC-EMAIL")
    return text


def scan_text(text, source="<text>"):
    """Return a list of hit dicts. Excerpts are masked: a report about a
    leak must not become a second copy of the leak."""
    hits = []
    lines = _mask_public(text).split("\n")
    for pid, rx, why in PATTERNS:
        for i, line in enumerate(lines, 1):
            for m in rx.finditer(line):
                frag = m.group(0)
                masked = (frag[:4] + "…") if len(frag) > 4 else "…"
                hits.append({"pattern": pid, "why": why, "source": source,
                             "line": i, "excerpt": masked})
    return hits


def main(argv):
    files = argv[1:]
    if not files:
        print("usage: privacy_scan.py <file> [file...]", file=sys.stderr)
        return 2
    all_hits = []
    for f in files:
        text = Path(f).read_text(encoding="utf-8", errors="replace")
        all_hits += scan_text(text, f)
    for h in all_hits:
        print(f"HIT {h['pattern']} ({h['why']}) {h['source']}:{h['line']} [{h['excerpt']}]")
    print(f"{len(all_hits)} hit(s) in {len(files)} file(s)")
    return 1 if all_hits else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
