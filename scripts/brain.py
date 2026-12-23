#!/usr/bin/env python3
"""Jarvis brain tools: index the Obsidian vault, build the link graph, write a Claude-friendly map, fix link problems.

  brain.py index            scan the vault, write .jarvis/brain-graph.json, 80-System/INDEX.md and 80-System/brain-health.md
  brain.py fix [--apply]    safe repairs (dry run unless --apply): rename project index.md to its real title so
                            [[Project Name]] links resolve, and create hub notes for names that many notes link to
Only stdlib. Never edits 10-Daily chat exports or 70-Attachments. Re-runnable.
"""
import argparse, collections, datetime as dt, json, os, re, sys
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".obsidian", ".claude", ".jarvis", ".git", "node_modules", "dashboard", "scripts", "extension",
             "__pycache__", "70-Attachments", "_template"}
SKIP_FILES = {"INDEX.md", "brain-health.md"}  # generated
IGNORE_LINKS = {"wikilinks", "wikilink", "link", "note", "page name"}
FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.S)
WIKI_RE = re.compile(r"\[\[([^\]\|#\^\\]+?)\\?(?:[#\^][^\]\|]*)?(?:\\?\|[^\]]*)?\]\]")
CODE_RE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
TAG_RE = re.compile(r"(?<![\w/])#([A-Za-z][\w/-]*)")


def parse_fm(text):
    m = FM_RE.match(text)
    if not m:
        return {}, text
    fm, key = {}, None
    for line in m.group(1).splitlines():
        if re.match(r"^\s+-\s+", line) and key:
            fm.setdefault(key, [])
            if isinstance(fm[key], list):
                fm[key].append(_scalar(re.sub(r"^\s+-\s+", "", line)))
            continue
        kv = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not kv:
            continue
        key, val = kv.group(1), kv.group(2).strip()
        if val.startswith("[") and val.endswith("]"):
            fm[key] = [_scalar(x) for x in _split(val[1:-1]) if x.strip()]
        elif val == "":
            fm[key] = []
        else:
            fm[key] = _scalar(val)
    return fm, text[m.end():]


def _split(s):
    out, cur, q = [], "", None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch; cur += ch
        elif ch == ",":
            out.append(cur); cur = ""
        else:
            cur += ch
    return out + [cur]


def _scalar(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v.strip()


def as_list(v):
    return v if isinstance(v, list) else ([v] if v else [])


def read(p):
    return p.read_text(encoding="utf-8", errors="replace")


def summarize(body):
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ">", "|", "---", "<!--", "```", "!")):
            continue
        s = re.sub(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]", lambda m: m.group(2) or m.group(1), s)
        s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"[*_`]", "", s).lstrip("-+ ").strip()
        if len(s) > 12:
            return s[:140]
    return ""


def classify(rel):
    parts = rel.split("/")
    top = parts[0]
    if top == "20-Projects" and len(parts) > 1:
        stem = parts[-1][:-3] if parts[-1].endswith(".md") else parts[-1]
        if len(parts) > 2 and stem.lower().replace("-", " ") != parts[1].lower().replace("-", " ") and stem.lower() != "index":
            return "area", parts[1]      # side notes and redirect notes inside a project folder are not projects themselves
        return "project", parts[1]
    if top == "projects" and len(parts) > 1:
        return "execution", parts[1]
    if top == "10-Daily":
        return "chat", "unsorted"
    if top == "80-Claude-Chats":
        return ("chat", "unsorted") if len(parts) > 1 and parts[1] == "synced" else ("hub", "chats")
    if len(parts) == 1:
        return "root", "root"
    return {"30-Areas": "area", "40-Resources": "resource", "50-Archive": "archive", "00-Inbox": "inbox",
            "60-Templates": "template", "80-System": "system"}.get(top, "other"), top


def note_files(vault):
    """Every note, skipping code: projects/<slug>/repo and its worktrees hold copies of the same docs, not notes."""
    for d, dirs, files in os.walk(vault):
        rel = Path(d).relative_to(vault).parts
        in_project = len(rel) == 2 and rel[0] == "projects"
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".") and not x.endswith(".worktrees")
                   and not (in_project and x == "repo")]
        yield from (Path(d) / f for f in files if f.endswith(".md"))


def scan(vault=VAULT):
    notes = []
    for p in sorted(note_files(vault)):
        rel = p.relative_to(vault).as_posix()
        if any(part in SKIP_DIRS for part in p.relative_to(vault).parts[:-1]) or p.name in SKIP_FILES:
            continue
        text = read(p)
        fm, body = parse_fm(text)
        kind, cluster = classify(rel)
        topics = as_list(fm.get("topics"))
        if kind == "chat" and topics:
            cluster = topics[0]
        h1 = re.search(r"^#\s+(.+)$", body, re.M)
        title = str(fm.get("title") or (h1.group(1).strip() if h1 else p.stem))
        clean = CODE_RE.sub("", body)
        tags = {t.lstrip("#") for t in as_list(fm.get("tags"))} | set(TAG_RE.findall(clean))
        notes.append({
            "id": rel, "path": p, "stem": p.stem, "title": title, "kind": kind, "cluster": cluster,
            "aliases": [str(a) for a in as_list(fm.get("aliases"))], "type": str(fm.get("type", "")),
            "status": str(fm.get("status", "")), "topics": topics, "tags": sorted(tags)[:12],
            "has_fm": bool(fm), "summary": str(fm.get("summary") or fm.get("description") or "") or summarize(body),
            "links": [m.strip() for m in WIKI_RE.findall(clean)], "size": len(text), "mtime": int(p.stat().st_mtime),
            "date": str(fm.get("date") or fm.get("updated") or ""),
        })
    return notes


def build(vault=VAULT):
    notes = scan(vault)
    keys = {}
    for n in notes:
        for k in {n["stem"], n["title"], n["id"][:-3], *n["aliases"]}:
            keys.setdefault(k.lower(), n["id"])
    # filename match beats alias match (Obsidian resolves filenames only)
    by_stem = collections.defaultdict(list)
    for n in notes:
        by_stem[n["stem"].lower()].append(n["id"])
    edges, soft, broken = set(), set(), collections.Counter()
    broken_from = collections.defaultdict(set)
    inbound = collections.Counter()
    for n in notes:
        for l in n["links"]:
            if l.lower() in IGNORE_LINKS:
                continue
            tid = (by_stem[l.split("/")[-1].lower()] or [keys.get(l.lower())])[0] if (by_stem.get(l.split("/")[-1].lower()) or keys.get(l.lower())) else None
            if tid and tid != n["id"]:
                edges.add((n["id"], tid)); inbound[tid] += 1
            elif not tid:
                broken[l] += 1; broken_from[l].add(n["id"])
        for t in n["topics"]:
            tid = by_stem.get(t.lower())
            if tid and tid[0] != n["id"]:
                soft.add((n["id"], tid[0]))
    # execution files (tasks, spec, log...) rarely link anywhere: tie them to their project's note, or its brief if it has none
    slug = lambda n: re.sub(r"[^a-z0-9]", "", n["cluster"].lower())
    anchor = {slug(n): n["id"] for n in notes if n["kind"] == "execution" and n["stem"] == "brief"}
    anchor.update({slug(n): n["id"] for n in notes if n["kind"] == "project"})
    for n in notes:
        tid = anchor.get(slug(n)) if n["kind"] == "execution" else None
        if tid and tid != n["id"]:
            soft.add((n["id"], tid))
    deg = collections.Counter()
    for s, t in edges | soft:
        deg[s] += 1; deg[t] += 1
    for n in notes:
        n["degree"] = deg[n["id"]]; n["inbound"] = inbound[n["id"]]
    return notes, edges, soft, broken, broken_from


def write_outputs(vault=VAULT):
    notes, edges, soft, broken, broken_from = build(vault)
    by_id = {n["id"]: n for n in notes}
    orphans = [n for n in notes if n["degree"] == 0 and n["kind"] not in ("template", "system")]
    no_fm = [n for n in notes if not n["has_fm"] and n["kind"] in ("project", "area", "resource", "chat", "hub", "execution")]
    stems = collections.Counter(n["stem"].lower() for n in notes)
    dups = sorted(k for k, v in stems.items() if v > 1)
    graph = {
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "nodes": [{"id": n["id"], "title": n["title"], "kind": n["kind"], "cluster": n["cluster"], "tags": n["tags"],
                   "summary": n["summary"], "degree": n["degree"], "size": n["size"], "date": n["date"], "status": n["status"]}
                  for n in notes],
        "links": [{"s": s, "t": t, "w": 1} for s, t in sorted(edges)] + [{"s": s, "t": t, "w": 0} for s, t in sorted(soft - edges)],
        "broken": [{"target": k, "count": v} for k, v in broken.most_common(30)],
        "stats": {"notes": len(notes), "links": len(edges), "orphans": len(orphans), "broken_targets": len(broken),
                  "broken_links": sum(broken.values()), "missing_frontmatter": len(no_fm), "duplicate_names": len(dups)},
    }
    state = vault / ".jarvis"; state.mkdir(exist_ok=True)
    (state / "brain-graph.json").write_text(json.dumps(graph), encoding="utf-8")
    sysd = vault / "80-System"; sysd.mkdir(exist_ok=True)
    (sysd / "INDEX.md").write_text(render_index(notes, graph["stats"], by_id), encoding="utf-8")
    (sysd / "brain-health.md").write_text(render_health(graph, orphans, no_fm, dups, notes, broken_from), encoding="utf-8")
    return graph


def link(n):
    return f"[[{n['stem']}]]" if n["title"].lower() == n["stem"].lower() else f"[[{n['stem']}|{n['title']}]]"


def render_index(notes, st, by_id):
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    out = ["---", "title: Brain Index", "type: system-index", "tags: [type/system]", "---", "",
           "# Brain Index", f"> Auto-generated by `scripts/brain.py index` ({now}). Do not edit by hand. "
           "Claude: read this first, then open only the notes you need.", "",
           f"**{st['notes']} notes · {st['links']} links · {st['orphans']} orphans · {st['broken_targets']} unresolved link targets**", ""]

    def section(title, items, cap=None):
        if not items:
            return
        out.append(f"## {title}")
        for n in items[:cap]:
            bits = [b for b in (n["status"], n["type"]) if b]
            out.append(f"- {link(n)}" + (f" · {', '.join(bits)}" if bits else "") + (f": {n['summary']}" if n["summary"] else ""))
        if cap and len(items) > cap:
            out.append(f"- …and {len(items) - cap} more")
        out.append("")

    key = lambda n: (-n["degree"], n["title"].lower())
    section("Projects (knowledge: context, specs, decisions)", sorted([n for n in notes if n["kind"] == "project"], key=key))
    section("Execution (projects/: task queues, logs, outputs)", sorted([n for n in notes if n["kind"] == "execution" and n["stem"] in ("brief", "spec")], key=key), 40)
    section("Areas", sorted([n for n in notes if n["kind"] == "area"], key=key))
    section("Resources", sorted([n for n in notes if n["kind"] == "resource"], key=key))
    section("Chat topic hubs", sorted([n for n in notes if n["kind"] == "hub"], key=key))
    chats = [n for n in notes if n["kind"] == "chat"]
    groups = collections.defaultdict(list)
    for n in chats:
        groups[n["cluster"]].append(n)
    out.append(f"## Chats ({len(chats)}), grouped by topic; newest 8 each")
    NOISE = ("personal-misc", "school-academic")
    skipped = sum(len(v) for g, v in groups.items() if g in NOISE)
    for g, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if g in NOISE:
            continue
        items.sort(key=lambda n: n["date"], reverse=True)
        out.append(f"### {g} ({len(items)})")
        for n in items[:8]:
            out.append(f"- {link(n)} ({n['date'][:10]})" + (f": {n['summary'][:90]}" if n["summary"] else ""))
        out.append("")
    if skipped:
        out.append(f"_{skipped} personal/school chats are left out of this index on purpose. Search the files only if I ask._\n")
    section("Inbox, system and other", sorted([n for n in notes if n["kind"] in ("inbox", "root", "system", "other", "archive")], key=key), 30)
    return "\n".join(out) + "\n"


def context(slug, vault=VAULT, limit=8):
    """Short brain briefing for a project slug: its knowledge note plus the most-connected related notes."""
    key = re.sub(r"[^a-z0-9]", "", slug.lower())
    gp = Path(vault) / ".jarvis" / "brain-graph.json"
    if not gp.exists():
        write_outputs(vault)
    try:
        g = json.loads(gp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    nodes = {n["id"]: n for n in g["nodes"]}
    proj = [n for n in g["nodes"] if n["kind"] == "project" and (key in re.sub(r"[^a-z0-9]", "", n["title"].lower()) or key in re.sub(r"[^a-z0-9]", "", n["id"].lower()))]
    if not proj:
        return ""
    pn = proj[0]
    rel = {}
    for l in g["links"]:
        for a, b in ((l["s"], l["t"]), (l["t"], l["s"])):
            if a == pn["id"] and b in nodes and nodes[b]["kind"] not in ("hub",):
                rel[b] = rel.get(b, 0) + l.get("w", 1)
    top = sorted(rel, key=lambda i: -rel[i])[:limit]
    lines = [f"Brain note for this project: {pn['id']}. Read it first.", "Related notes: " + "; ".join(top) if top else "", "Full map: 80-System/INDEX.md."]
    return "\n".join(x for x in lines if x)


def render_health(graph, orphans, no_fm, dups, notes, broken_from):
    st = graph["stats"]
    out = ["---", "title: Brain Health", "type: system-report", "tags: [type/system]", "---", "", "# Brain Health",
           f"> Generated {graph['generated']} by `scripts/brain.py index`.", "",
           "| Metric | Value |", "|---|---|"] + [f"| {k.replace('_', ' ')} | {v} |" for k, v in st.items()] + [""]
    if graph["broken"]:
        out += ["## Unresolved link targets", "Names that notes link to but no file has that name. Fix: `brain.py fix --apply`.", ""]
        for b in graph["broken"][:20]:
            out.append(f"- `{b['target']}`: {b['count']} links from {len(broken_from[b['target']])} notes")
        out.append("")
    school = [n for n in notes if n["kind"] == "chat" and any("school" in t for t in n["topics"])]
    if school:
        out += [f"## School chats still in the brain ({len(school)})", "These match the school filter you want kept out. Archive them from the dashboard's Brain page or leave them.", ""]
        out += [f"- {link(n)}" for n in school[:15]] + ([f"- …and {len(school) - 15} more"] if len(school) > 15 else []) + [""]
    if orphans:
        out += [f"## Orphans ({len(orphans)}): no links in or out", ""] + [f"- {link(n)}" for n in orphans[:25]] + [""]
    if no_fm:
        out += [f"## Missing frontmatter ({len(no_fm)})", ""] + [f"- {link(n)}" for n in no_fm[:25]] + [""]
    if dups:
        out += ["## Duplicate file names (links to these are ambiguous)", ""] + [f"- {d}" for d in dups] + [""]
    return "\n".join(out) + "\n"


def relink(renames, vault):
    """[[20-Projects/X/index]] -> [[20-Projects/X/<Title>]] after a rename. Skips 10-Daily exports and attachments."""
    pairs = []
    for old, new in renames:
        o = old.relative_to(vault).as_posix()[:-3]
        pairs.append((o, new.relative_to(vault).as_posix()[:-3]))
    count = 0
    for p in vault.rglob("*.md"):
        rel = p.relative_to(vault).parts
        if rel[0] in ("10-Daily", "70-Attachments", ".obsidian", ".claude", ".jarvis"):
            continue
        t = read(p); u = t
        for o, n in pairs:
            u = u.replace("[[" + o + "]]", "[[" + n + "]]").replace("[[" + o + "|", "[[" + n + "|").replace("[[" + o + "\\|", "[[" + n + "\\|")
        if u != t:
            p.write_text(u, encoding="utf-8"); count += 1
    return count


def fix(apply=False, vault=VAULT):
    notes = scan(vault)
    plan = []
    for n in notes:
        parts = n["id"].split("/")
        if parts[0] == "20-Projects" and n["stem"].lower() == "index" and len(parts) == 3:
            name = re.sub(r'[\\/:*?"<>|]', "", n["title"]).strip()
            dest = n["path"].with_name(name + ".md")
            if name and not dest.exists():
                plan.append(("rename", n["path"], dest))
    stems = collections.Counter(n["stem"].lower() for n in notes)
    renamed_stems = {d.stem.lower() for _, _, d in plan}
    for n in notes:
        if n["size"] == 0 and (stems[n["stem"].lower()] > 1 or n["stem"].lower() in renamed_stems):
            plan.append(("remove-empty", n["path"], n["path"]))
    # hub stubs for names that 3+ notes link to and nothing answers to
    _, _, _, broken, broken_from = build(vault)
    renamed_titles = {d.stem.lower() for k, _, d in plan if k == "rename"}
    for target, cnt in broken.items():
        if cnt >= 3 and target.lower() not in renamed_titles and re.match(r"^[A-Z][\w .&:'-]{2,60}$", target) and target.lower() not in IGNORE_LINKS:
            folder = vault / "20-Projects" / re.sub(r"[^\w-]+", "-", target).strip("-")
            plan.append(("hub", folder / f"{target}.md", target))
    # a rename can resolve targets that the plan would also stub, so drop stubs the renames cover
    for step in plan:
        print("  ", step[0], "→", step[1].relative_to(vault) if hasattr(step[1], "relative_to") else step[1], "→",
              step[2].relative_to(vault) if isinstance(step[2], Path) else step[2])
    if not apply:
        print(f"\n{len(plan)} change(s) planned. Re-run with --apply to do them.")
        return plan
    done = []
    for kind, a, b in plan:
        if kind == "remove-empty":
            a.unlink(); done.append((kind, a, b))
    for kind, a, b in plan:
        if kind == "rename":
            a.rename(b); done.append((kind, a, b))
    relinked = relink([(a, b) for k, a, b in done if k == "rename"], vault)
    if relinked:
        print(f"updated {relinked} path-style links to the renamed project notes")
    # re-check after renames so we only stub names that are still unresolved
    _, _, _, broken, broken_from = build(vault)
    for kind, path, target in plan:
        if kind != "hub" or broken.get(target, 0) < 1:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        src = sorted(broken_from[target])[:12]
        body = (f"---\ntitle: {target}\ntype: hub\ntags: [type/hub]\nstatus: stub\nsummary: Stub hub note; {broken[target]} notes link here\n---\n\n# {target}\n\n"
                f"Hub note created automatically because {broken[target]} notes link to [[{target}]]. "
                "Open the backlinks pane to see them. Replace this text with a real description when you have one.\n")
        path.write_text(body, encoding="utf-8")
        done.append((kind, path, target))
    print(f"applied {len(done)} change(s)")
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["index", "fix"])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--vault", default=str(VAULT))
    a = ap.parse_args()
    v = Path(a.vault)
    if a.cmd == "fix":
        fix(a.apply, v)
    g = write_outputs(v)
    print("index:", json.dumps(g["stats"]))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
