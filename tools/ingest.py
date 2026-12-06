#!/usr/bin/env python3
"""Leverine Docs ingestion pipeline (MVP).

Reads projects.yaml (the registry), pulls each published project's
documentation from its own repository checkout, and emits Mintlify MDX
into this repo. Steps per project, in order:

  sync     record the source checkout's exact commit (read-only)
  discover apply the manifest include/exclude allowlist
  filter   drop oversized or binary files
  scan     privacy scan of the source candidates (HARD GATE)
  convert  HTML or Markdown -> MDX with provenance frontmatter,
           portal link rewriting, and currency refresh
  scan     privacy scan of the converted output (HARD GATE, again)
  validate frontmatter, internal link graph, leftover-markup checks
  emit     write pages + navigation + AI-readable artifacts

Any gate failure stops that project; nothing is auto-redacted. The
pipeline never writes to a source repository.

Usage:
  python3 tools/ingest.py --selftest
  python3 tools/ingest.py run [--project <slug>]
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from privacy_scan import PATTERNS, scan_text  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
STAGING = REPO / "tools" / ".staging"
MAX_FILE_BYTES = 512 * 1024
DOCS_VERSION = "0.4.10"  # BunnyBridge version this build documents


# ---------------------------------------------------------------- registry

def load_registry():
    with open(REPO / "projects.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)["projects"]


def get_project(slug):
    for proj in load_registry():
        if proj["slug"] == slug:
            return proj
    raise SystemExit(f"no project {slug!r} in projects.yaml")


# ---------------------------------------------------------------- self-test

def cmd_selftest():
    """Plant-a-secret test. The planted strings are assembled from
    fragments so no credential-shaped literal ever lands in this repo;
    they are written to a temp file outside the repo, scanned, and the
    file is deleted. The clean fixture must produce zero hits."""
    plants = {
        "tailnet-name": "https://myphone." + "tail" + "9f8e7d" + ".ts.net/door2/mcp",
        "tailnet-ip": "the phone is at " + "100." + "101.71.22" + " today",
        "private-ip": "on the LAN it is " + "192." + "168.86.22",
        "machine-hostname": "the always-on box is " + "bunny" + "box",
        "personal-data": "set up by " + "K" + "ev near " + "Kempt" + "ville",
        "email-address": "mail " + "owner" + "@" + "example.com",
        "private-key": "-----BEGIN OPENSSH " + "PRIVATE KEY-----",
        "github-token": "ghp_" + "A" * 36,
        "api-key-shape": "sk-" + "B" * 24,
        "jwt": "eyJ" + "a" * 12 + "." + "b" * 12 + "." + "c" * 12,
        "bearer-value": "Authorization: Bearer " + "a1" * 12,
        "credential-assignment": 'token: "' + "x" * 20 + '"',
    }
    expected = {pid for pid, _, _ in PATTERNS}
    missing_from_plants = expected - set(plants)
    if missing_from_plants:
        print(f"SELFTEST ERROR: no plant for patterns {sorted(missing_from_plants)}")
        return 1
    body = "# poisoned fixture (generated, never committed)\n\n" + "\n".join(
        f"- {plants[pid]}" for pid in sorted(plants))
    ok = True
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as tf:
        tf.write(body)
        tmp = Path(tf.name)
    try:
        hits = scan_text(tmp.read_text(encoding="utf-8"), "selftest-poison")
    finally:
        tmp.unlink()
    caught = {h["pattern"] for h in hits}
    for pid in sorted(expected):
        status = "caught" if pid in caught else "MISSED"
        if pid not in caught:
            ok = False
        print(f"  plant {pid:<24} {status}")
    clean = Path(__file__).parent / "fixtures" / "clean-page.example.md"
    clean_hits = scan_text(clean.read_text(encoding="utf-8"), clean.name)
    print(f"  clean fixture: {len(clean_hits)} hit(s) (must be 0)")
    if clean_hits:
        ok = False
        for h in clean_hits:
            print(f"    FALSE POSITIVE {h['pattern']} line {h['line']}")
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


# ---------------------------------------------------------------- sync/discover/filter

def sync_source(project):
    checkout = Path(project["docs"]["local_checkout"]).expanduser()
    if not checkout.is_dir():
        raise SystemExit(f"source checkout missing: {checkout}")
    sha = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return checkout, sha


def discover(project, checkout):
    docs = project["docs"]
    src_dir = checkout / docs["source"]
    included, excluded = [], []
    all_files = sorted(p for p in src_dir.rglob("*") if p.is_file())
    include_names = set(docs.get("include", []))
    exclude_pats = [re.compile(p.replace("**/", "(.*/)?").replace("*", "[^/]*"))
                    for p in docs.get("exclude", [])]
    for path in all_files:
        rel = path.relative_to(src_dir).as_posix()
        if any(rx.fullmatch(rel) for rx in exclude_pats):
            excluded.append((rel, "manifest exclude"))
        elif rel in include_names:
            included.append(path)
        else:
            excluded.append((rel, "not in include allowlist"))
    return src_dir, included, excluded


def filter_files(paths):
    kept, dropped = [], []
    for p in paths:
        data = p.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            dropped.append((p.name, f"oversized ({len(data)} bytes)"))
        elif b"\x00" in data[:4096]:
            dropped.append((p.name, "binary"))
        else:
            kept.append(p)
    return kept, dropped


# ---------------------------------------------------------------- text helpers

def strip_tags(html_text):
    text = re.sub(r"<[^>]+>", " ", html_text)
    return re.sub(r"\s+", " ", text).strip()


def mintlify_slug(text):
    s = text.lower()
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    return re.sub(r"\s+", "-", s.strip())


# Prose replacements: the Door -> Tunnel rename. Labels (Door 1 /
# Door 2) and the generic concept word both follow the rename made in
# the app. Never rewritten: wire names (/door2/ paths, door2 JSON keys —
# those live in code spans, which this function never touches), the
# pinned wire error string "door 2 is off", and "front door", which is
# the name of the self-hosted mode, not of a tunnel.
PROSE_REPLACEMENTS = [
    (r"\bDoor 1\b", "Tunnel 1"),
    (r"\bDoor 2\b", "Tunnel 2"),
]
GENERIC_REPLACEMENTS = [
    (r"\bDoors\b", "Tunnels"),
    (r"\bDoor\b", "Tunnel"),
    (r"\bdoors\b", "tunnels"),
    (r"\bdoor\b", "tunnel"),
]
PROTECT_PATTERNS = [r"front[- ]doors?\b(?!\s*[12]\b)", r"door 2 is off"]

# Inside code samples, exactly one literal is renamed: the connect-block
# heading is app UI copy (the app itself renamed it in 0.4.11), so the
# depiction is renamed with it. Wire literals stay untouched.
CODE_LITERAL_REPLACEMENTS = [
    ("BunnyBridge \u2014 Door 1 (private)", "BunnyBridge \u2014 Tunnel 1 (private)"),
]


def rename_text(segment):
    """Apply the Door -> Tunnel rename to one prose segment."""
    saved = []

    def stash(m):
        saved.append(m.group(0))
        return f"@@PROT{len(saved) - 1}@@"

    for pat in PROTECT_PATTERNS:
        segment = re.sub(pat, stash, segment, flags=re.I)
    for pat, rep in PROSE_REPLACEMENTS + GENERIC_REPLACEMENTS:
        segment = re.sub(pat, rep, segment)
    for i, saved_text in enumerate(saved):
        segment = segment.replace(f"@@PROT{i}@@", saved_text)
    return segment


def apply_prose_replacements(md):
    out, in_fence = [], False
    for line in md.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            for old_lit, new_lit in CODE_LITERAL_REPLACEMENTS:
                line = line.replace(old_lit, new_lit)
            out.append(line)
            continue
        parts = re.split(r"(`[^`]*`)", line)

        def code_part(part):
            for old_lit, new_lit in CODE_LITERAL_REPLACEMENTS:
                part = part.replace(old_lit, new_lit)
            return part

        out.append("".join(code_part(p) if i % 2 else rename_text(p)
                           for i, p in enumerate(parts)))
    return "\n".join(out)


def refresh_versions(md):
    """0.4.9 -> current docs version, except genuine history: a version
    introduced by 'since' names the release that shipped a feature and
    stays. Historical 0.4.7/0.4.8 mentions are never touched."""
    return re.sub(r"(?<!since )(?<!Since )0\.4\.9", DOCS_VERSION, md)


# ---------------------------------------------------------------- convert

def pandoc_convert(fragment, fmt="html"):
    proc = subprocess.run(["pandoc", "-f", fmt, "-t", "gfm", "--wrap=none"],
                          input=fragment, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"pandoc failed: {proc.stderr[:400]}")
    return proc.stdout


def extract_page(html_text):
    desc_m = re.search(r'<meta name="description" content="(.*?)"', html_text, re.S)
    main_m = re.search(r'<main class="content"[^>]*>(.*?)</main>', html_text, re.S)
    if not main_m:
        raise SystemExit('no <main class="content"> in source page')
    main = main_m.group(1)
    h1_m = re.search(r'<h1 class="page-title">(.*?)</h1>', main, re.S)
    h1 = strip_tags(h1_m.group(1)) if h1_m else ""
    heads = {}
    for hm in re.finditer(r'<h([23])[^>]*\bid="([^"]+)"[^>]*>(.*?)</h\1>', main, re.S):
        heads[hm.group(2)] = strip_tags(hm.group(3))
    desc = desc_m.group(1).strip() if desc_m else ""
    return desc, h1, heads, main


def notes_to_components(md):
    """A blockquote whose first line is the @@NOTE@@ marker becomes a
    Mintlify <Note>; other blockquotes stay blockquotes."""
    lines, out, i = md.split("\n"), [], 0
    while i < len(lines):
        if lines[i].startswith(">"):
            group = []
            while i < len(lines) and lines[i].startswith(">"):
                group.append(lines[i])
                i += 1
            content = [re.sub(r"^> ?", "", g) for g in group]
            if content and content[0].strip() == "@@NOTE@@":
                body = "\n".join(content[1:]).strip()
                out.append("<Note>\n\n" + body + "\n\n</Note>")
            else:
                out.extend(group)
            out.append("")
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


def rewrite_links(md, project, current_file, heads_by_file):
    page_map = project["docs"]["page_map"]
    base = "/" + project["path"].strip("/")

    def page_url(html_name, fragment):
        slug = page_map.get(html_name)
        if slug is None:
            return None
        url = f"{base}/{slug}"
        if fragment:
            frag = fragment.lstrip("#")
            heads = heads_by_file.get(html_name, {})
            if frag in heads:
                url += "#" + mintlify_slug(rename_text(heads[frag]))
            else:
                url += "#" + frag
        return url

    def repl(m):
        text, target = m.group(1), m.group(2).strip()
        path, _, frag = target.partition("#")
        fragment = ("#" + frag) if frag else ""
        if path == "" and fragment:
            heads = heads_by_file.get(current_file, {})
            if frag in heads:
                t = rename_text(heads[frag])
                return f"[{text}](#{mintlify_slug(t)})"
            return m.group(0)
        legacy = re.fullmatch(
            r"(?:https://docs\.leverine\.com/BunnyBridge/|\.\./BunnyBridge/)?"
            r"([a-z0-9-]+\.html)", path)
        if legacy:
            url = page_url(legacy.group(1), fragment)
            return f"[{text}]({url})" if url else m.group(0)
        if path in ("../index.html", "../"):
            return f"[{text}](/)"
        return m.group(0)

    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl, md)


def tidy(md):
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = "\n".join(line.rstrip() for line in md.split("\n"))
    return md.strip() + "\n"


def convert_page(project, src_path, heads_by_file):
    raw = src_path.read_text(encoding="utf-8")
    if src_path.suffix in (".md", ".mdx"):
        md = pandoc_convert(raw, fmt="markdown")
        title_m = re.search(r"^#\s+(.*)", raw, re.M)
        title = title_m.group(1).strip() if title_m else project["name"]
        desc = project["description"]
    else:
        desc, h1, _heads, main = extract_page(raw)
        main = re.sub(r'<details class="toc-mobile">.*?</details>', "", main, flags=re.S)
        main = re.sub(r'<h1 class="page-title">.*?</h1>', "", main, flags=re.S)
        main = re.sub(r'<span class="pill[^"]*">([^<]+)</span>', r" (\1)", main)
        main = re.sub(r"</?(div|section|article)[^>]*>", "", main)
        blocks = []

        def stash(m):
            inner = m.group(1)
            sm = re.search(r"<summary>(.*?)</summary>", inner, re.S)
            btitle = strip_tags(sm.group(1)).strip() if sm else "Details"
            body = inner[sm.end():] if sm else inner
            blocks.append((btitle, body))
            return f"\n\n@@BLOCK{len(blocks) - 1}@@\n\n"

        main = re.sub(r"<details[^>]*>(.*?)</details>", stash, main, flags=re.S)
        main = main.replace('<blockquote class="note">',
                            '<blockquote class="note"><p>@@NOTE@@</p>')
        md = pandoc_convert(main)
        for i, (btitle, body_html) in enumerate(blocks):
            body_md = notes_to_components(pandoc_convert(body_html)).strip()
            acc = f'<Accordion title="{btitle}">\n\n{body_md}\n\n</Accordion>'
            md = md.replace(f"@@BLOCK{i}@@", acc)
        title = h1
    md = notes_to_components(md)
    md = rewrite_links(md, project, src_path.name, heads_by_file)
    md = apply_prose_replacements(md)
    md = refresh_versions(md)
    title = rename_text(title)
    desc = rename_text(desc)
    return title, desc, tidy(md)


def build_frontmatter(project, title, desc, src_rel, sha):
    fm = {
        "title": title,
        "description": desc,
        "source_repo": project["repository"],
        "source_path": src_rel,
        "source_commit": sha,
        "synced_at": datetime.date.today().isoformat(),
    }
    return "---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).strip() + "\n---\n"


# ---------------------------------------------------------------- validate

def validate_project(project, pages):
    errors = []
    routes = {"/"}
    for p in pages:
        routes.add(f"/{project['path']}/{p['slug']}")
    heading_slugs = {}
    for p in pages:
        text = p["mdx"]
        route = f"/{project['path']}/{p['slug']}"
        if not text.startswith("---\n"):
            errors.append(f"{p['slug']}: missing frontmatter")
            continue
        fm = yaml.safe_load(text.split("---", 2)[1])
        for key in ("title", "description", "source_repo", "source_path",
                    "source_commit", "synced_at"):
            if key not in fm:
                errors.append(f"{p['slug']}: frontmatter missing {key}")
        slugs = set()
        for line in text.split("\n"):
            hm = re.match(r"#{1,6}\s+(.*)", line)
            if hm:
                slugs.add(mintlify_slug(re.sub(r"[*_`]", "", hm.group(1))))
        heading_slugs[route] = slugs
        for marker in ("@@BLOCK", "@@NOTE@@"):
            if marker in text:
                errors.append(f"{p['slug']}: leftover marker {marker}")
        for bad in ("<section", "<details", "<div", 'class="card"', "toc-mobile"):
            if bad in text:
                errors.append(f"{p['slug']}: leftover raw markup {bad!r}")
    for p in pages:
        own = f"/{project['path']}/{p['slug']}"
        for m in re.finditer(r"\]\(([^)\s]+)\)", p["mdx"]):
            target = m.group(1)
            if target.startswith(("http://", "https://")):
                if "docs.leverine.com/BunnyBridge" in target:
                    errors.append(f"{p['slug']}: unrewritten legacy link {target}")
                continue
            if target.startswith("#"):
                frag = target[1:]
                if frag and frag not in heading_slugs.get(own, set()):
                    errors.append(f"{p['slug']}: unresolved fragment {target}")
                continue
            if target.startswith("/"):
                route, _, frag = target.partition("#")
                if route not in routes:
                    errors.append(f"{p['slug']}: unresolved internal link {target}")
                elif frag and frag not in heading_slugs.get(route, set()):
                    errors.append(f"{p['slug']}: unresolved fragment {target}")
                continue
            errors.append(f"{p['slug']}: unrewritten relative link {target}")
    return errors


# ---------------------------------------------------------------- emit

def emit_project(project, pages, sha):
    out_dir = REPO / project["path"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in pages:
        (out_dir / f"{p['slug']}.mdx").write_text(p["mdx"], encoding="utf-8")
    lines = [f"# {project['name']}", "", f"> {project['description']}", "",
             f"Documentation: https://docs.leverine.com/{project['path']}",
             f"Source: {project['repository']}@{sha[:7]}", "", "## Pages", ""]
    for p in pages:
        lines.append(f"- [{p['title']}](/{project['path']}/{p['slug']}): {p['desc']}")
    (out_dir / "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    docs_json_path = REPO / "docs.json"
    config = json.loads(docs_json_path.read_text(encoding="utf-8"))
    nav = config.setdefault("navigation", {}).setdefault("pages", [])
    group_name = project["docs"]["nav"]["group"]
    page_list = [f"{project['path']}/{s}" for s in project["docs"]["nav"]["order"]]
    nav[:] = [g for g in nav if g.get("group") != group_name]
    nav.append({"group": group_name, "pages": page_list})
    docs_json_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    existing = {}
    pj_path = REPO / "projects.json"
    if pj_path.exists():
        for e in json.loads(pj_path.read_text(encoding="utf-8")).get("projects", []):
            existing[e["slug"]] = e
    registry = []
    for proj in load_registry():
        if proj.get("status") != "published":
            continue
        entry = {k: proj[k] for k in ("slug", "name", "category", "description",
                                      "repository", "defaultVersion")}
        entry["url"] = "/" + proj["path"].strip("/")
        for carried in ("source_commit", "last_synced"):
            if carried in existing.get(proj["slug"], {}):
                entry[carried] = existing[proj["slug"]][carried]
        if proj["slug"] == project["slug"]:
            entry["source_commit"] = sha
            entry["last_synced"] = datetime.date.today().isoformat()
        registry.append(entry)
    pj_path.write_text(json.dumps({"generated_by": "tools/ingest.py",
                                   "projects": registry}, indent=2) + "\n",
                       encoding="utf-8")


# ---------------------------------------------------------------- run

def cmd_run(slug):
    project = get_project(slug)
    report = {"project": slug}
    checkout, sha = sync_source(project)
    report["source_commit"] = sha
    _src_dir, included, excluded = discover(project, checkout)
    kept, dropped = filter_files(included)
    report["excluded"] = excluded + dropped
    hits = []
    for p in kept:
        hits += scan_text(p.read_text(encoding="utf-8", errors="replace"), str(p))
    report["source_scan_hits"] = len(hits)
    if hits:
        for h in hits:
            print(f"SOURCE HIT {h['pattern']} {h['source']}:{h['line']}")
        print("GATE FAIL: source privacy scan — nothing emitted")
        return 1
    heads_by_file = {}
    for p in kept:
        if p.suffix == ".html":
            heads_by_file[p.name] = extract_page(p.read_text(encoding="utf-8"))[2]
    page_map = project["docs"]["page_map"]
    pages = []
    for p in kept:
        title, desc, md = convert_page(project, p, heads_by_file)
        src_rel = f"{project['docs']['source']}/{p.name}"
        fm = build_frontmatter(project, title, desc, src_rel, sha)
        prov = (f"\n\n---\n\n*Source: {project['repository']}@{sha[:7]}"
                f" — `{src_rel}`.*\n")
        pages.append({"slug": page_map[p.name], "title": title, "desc": desc,
                      "mdx": fm + "\n" + md.strip() + prov})
    order = project["docs"]["nav"]["order"]
    pages.sort(key=lambda p: order.index(p["slug"]))
    hits = []
    for p in pages:
        hits += scan_text(p["mdx"], p["slug"])
    report["output_scan_hits"] = len(hits)
    if hits:
        for h in hits:
            print(f"OUTPUT HIT {h['pattern']} {h['source']}:{h['line']}")
        print("GATE FAIL: output privacy scan — nothing emitted")
        return 1
    errors = validate_project(project, pages)
    report["validation_errors"] = errors
    if errors:
        for e in errors:
            print("VALIDATION:", e)
        print("VALIDATION FAIL — nothing emitted")
        return 1
    emit_project(project, pages, sha)
    report["pages_out"] = [p["slug"] for p in pages]
    print(json.dumps(report, indent=2))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    runp = sub.add_parser("run")
    runp.add_argument("--project", default="bunnybridge")
    args = ap.parse_args()
    if args.selftest:
        return cmd_selftest()
    if args.cmd == "run":
        return cmd_run(args.project)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
