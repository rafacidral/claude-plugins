#!/usr/bin/env python3
"""What fills the context? Biggest tool results, re-reads and local-doc usage from Claude Code transcripts.

Read-only, stdlib only, no network; writes nothing but stdout.
tokens_est = chars / 4 of the tool_result text: an ESTIMATE, good for ranking, not for billing.
A re-read is the same file and offset/limit Read again in one transcript with no Write/Edit to it in between.
A tool_use id is counted once across transcripts (resumed and forked sessions copy earlier history).

Layout read under --projects-dir (default ~/.claude/projects):
    <project>/<session>.jsonl                          main session transcript
    <project>/<session>/subagents/agent-<id>.jsonl     subagent transcript
"""
import argparse
import json
import ntpath
import os
import posixpath
import re
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

DEFAULT_DIRS = "docs,.ai-context,domains,routines,registry,rules,.claude/rules"
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
SHELL_TOOLS = ("Bash", "PowerShell")
SKIP_DIRS = {".git", "node_modules"}
NT_PATH = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")
LAST_DAY = "9999-12-31"


def norm_path(p):
    """Comparison key. Windows-style paths fold case and slashes (D:\\x == d:/X); others stay as they are."""
    return ntpath.normcase(ntpath.normpath(p)) if NT_PATH.match(p) else posixpath.normpath(p)


def segments(p):
    return [s for s in re.split(r"[\\/]+", norm_path(p).lower()) if s]


def tokens(chars):
    return int(chars / 4.0 + 0.5)


def describe(name, inp):
    """(group key, shown text, normalized path or None) for one tool call."""
    inp = inp if isinstance(inp, dict) else {}
    path = inp.get("file_path") or inp.get("notebook_path")
    if (name == "Read" or name in WRITE_TOOLS) and isinstance(path, str) and path:
        key = norm_path(path)
        return key, path, key
    if name in SHELL_TOOLS and isinstance(inp.get("command"), str):
        text = " ".join(inp["command"].split())[:80]
        return text, text, None
    if name == "Grep" and isinstance(inp.get("pattern"), str):
        text = " ".join(("%s @ %s" % (inp["pattern"], inp.get("path") or ".")).split())[:80]
        return text, text, None
    return name, name, None


def result_chars(content):
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):  # text blocks only; images and references have no text size
        return sum(len(b["text"]) for b in content
                   if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return 0


def scan(path, lo, hi, seen):
    """Stream one transcript. Returns its tool calls in call order, each carrying its result size.

    A call is {id, tool, key, shown, path, span, cwd, chars, error}; chars stays None when no result was found.
    Call ids already in `seen` are skipped: resumed or forked sessions copy the earlier history.
    """
    calls, by_id = [], {}
    open_ended = not lo and hi == LAST_DAY
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return calls
    with fh:
        for line in fh:
            if '"tool_use"' not in line and '"tool_result"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") if isinstance(rec, dict) else None
            content = msg.get("content") if isinstance(msg, dict) else None
            if not isinstance(content, list):
                continue
            stamp, cwd = rec.get("timestamp"), rec.get("cwd")
            day = stamp[:10] if isinstance(stamp, str) else ""
            inside = (lo <= day <= hi) if day else open_ended
            for item in content:
                kind = item.get("type") if isinstance(item, dict) else None
                if rec.get("type") == "assistant" and kind == "tool_use" and inside:
                    cid, name = item.get("id"), item.get("name")
                    if not isinstance(cid, str) or not isinstance(name, str) or cid in seen:
                        continue
                    seen.add(cid)
                    inp = item.get("input")
                    key, shown, norm = describe(name, inp)
                    span = str((inp.get("offset"), inp.get("limit"))) if isinstance(inp, dict) else ""
                    by_id[cid] = {"id": cid, "tool": name, "key": key, "shown": shown, "path": norm, "span": span,
                                  "cwd": cwd if isinstance(cwd, str) else "", "chars": None, "error": False}
                    calls.append(by_id[cid])
                elif rec.get("type") == "user" and kind == "tool_result":
                    call = by_id.get(item.get("tool_use_id"))
                    if call is not None and call["chars"] is None:
                        call["chars"], call["error"] = result_chars(item.get("content")), bool(item.get("is_error"))
    return calls


def older_than(path, since):
    """True when the file was last written before `since` (cannot hold newer messages)."""
    try:
        return bool(since) and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d") < since
    except OSError:
        return False


def transcripts(args):
    """Yield (project dir, session id, path): main transcripts first, then subagents, per project."""
    root = Path(args.projects_dir).expanduser()
    projects = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    for proj in projects:
        if args.project and args.project.lower() not in proj.name.lower():
            continue
        for f in sorted(proj.glob("*.jsonl")):
            yield proj, f.stem, f
        for f in sorted(proj.glob("*/subagents/agent-*.jsonl")):
            yield proj, f.parent.parent.name, f


def in_knowledge(call, dir_segs):
    """True when the file sits under a knowledge dir, judged relative to the call's own cwd."""
    parts, base = segments(call["shown"]), segments(call["cwd"]) if call["cwd"] else []
    if base and parts[:len(base)] == base:
        parts = parts[len(base):]
    folders = parts[:-1]
    return any(folders[i:i + len(d)] == d for d in dir_segs if d for i in range(len(folders) - len(d) + 1))


def list_docs(root, dirs):
    found = {}
    for d in dirs:
        for where, subdirs, names in os.walk(os.path.join(root, *re.split(r"[\\/]+", d))):
            subdirs[:] = [s for s in subdirs if s not in SKIP_DIRS]
            for name in names:
                if name.lower().endswith(".md"):
                    full = os.path.join(where, name)
                    found.setdefault(norm_path(full), full)
    return found


def build(args):
    lo, hi = args.since or "", args.until or LAST_DAY
    dirs = [d.strip() for d in args.knowledge_dirs.split(",") if d.strip()]
    dir_segs = [segments(d) for d in dirs]
    seen, cwds, cwd_shown, read_files = set(), Counter(), {}, set()
    groups, rereads, docs = {}, {}, {}
    for proj, sid, f in transcripts(args):
        if older_than(f, args.since):
            continue
        sess, streaks, current = (proj.name, sid), [], {}
        for c in scan(f, lo, hi, seen):
            if c["cwd"]:
                cwds[norm_path(c["cwd"])] += 1
                cwd_shown.setdefault(norm_path(c["cwd"]), c["cwd"])
            if c["tool"] in WRITE_TOOLS and c["path"]:  # the file changed: the next read is not redundant
                streaks.extend(current.pop(k) for k in [k for k in current if k[0] == c["path"]])
            if c["chars"] is None:
                continue
            row = groups.setdefault((c["tool"], c["key"]), {
                "tool": c["tool"], "target": c["shown"], "calls": 0, "chars": 0, "max": 0, "sessions": set()})
            row["calls"] += 1
            row["chars"] += c["chars"]
            row["max"] = max(row["max"], c["chars"])
            row["sessions"].add(sess)
            if c["tool"] == "Read" and c["path"] and not c["error"]:
                current.setdefault((c["path"], c["span"]), []).append(c)
                read_files.add(c["path"])
                if in_knowledge(c, dir_segs):
                    d = docs.setdefault(c["path"], {"file": c["shown"], "reads": 0, "chars": 0})
                    d["reads"] += 1
                    d["chars"] += c["chars"]
        streaks.extend(current.values())
        for streak in streaks:
            for c in streak[1:]:
                r = rereads.setdefault(c["path"], {"file": c["shown"], "redundant": 0, "chars": 0, "sessions": set()})
                r["redundant"] += 1
                r["chars"] += c["chars"]
                r["sessions"].add(sess)

    top = args.top
    ordered = sorted(groups.values(), key=lambda r: (-r["chars"], r["tool"], r["target"]))
    total = sum(r["chars"] for r in ordered)
    root = args.root or (cwd_shown[cwds.most_common(1)[0][0]] if cwds else "")
    found = list_docs(root, dirs) if root and os.path.isdir(root) else {}
    never = [full for key, full in sorted(found.items()) if key not in read_files]

    def by_chars(r):
        return -r["chars"], r["file"]

    return {
        "filters": {"since": args.since, "until": args.until, "project": args.project,
                    "projects_dir": str(Path(args.projects_dir).expanduser()), "knowledge_dirs": dirs},
        "estimate": "tokens_est = chars / 4 of the tool result text",
        "empty": not ordered,
        "consumers": [{"tool": r["tool"], "target": r["target"], "calls": r["calls"],
                       "tokens_est": tokens(r["chars"]), "max_tokens_est": tokens(r["max"]),
                       "sessions": len(r["sessions"])} for r in ordered[:top]],
        "rereads": [{"file": r["file"], "redundant_reads": r["redundant"], "tokens_est": tokens(r["chars"]),
                     "sessions": len(r["sessions"])}
                    for r in sorted(rereads.values(), key=by_chars)[:top]],
        "knowledge": {
            "label": "activity, not savings",
            "reads": [{"file": r["file"], "reads": r["reads"], "tokens_est": tokens(r["chars"])}
                      for r in sorted(docs.values(), key=by_chars)[:top]],
            "never_read": {"root": root, "root_found": bool(root and os.path.isdir(root)),
                           "total_docs": len(found), "count": len(never), "paths": never[:top]},
        },
        "summary": {"results": sum(r["calls"] for r in ordered), "targets": len(ordered),
                    "tokens_est": tokens(total), "top10_tokens_est": tokens(sum(r["chars"] for r in ordered[:10])),
                    "top10_share_pct": round(100.0 * sum(r["chars"] for r in ordered[:10]) / total, 1) if total else 0.0},
    }


def human(n):
    for unit in ("", "k", "M", "G"):
        if abs(n) < (999.5 if not unit else 999.95) or unit == "G":
            return "%.0f" % n if not unit else "%.1f%s" % (n, unit)
        n /= 1000.0


def table(title, header, rows, left=(0,)):
    widths = [max(len(str(c)) for c in col) for col in zip(header, *rows)]

    def fmt(row):
        cells = [str(c).ljust(w) if i in left else str(c).rjust(w) for i, (c, w) in enumerate(zip(row, widths))]
        return "  ".join(cells).rstrip()

    return ["", title, fmt(header), "  ".join("-" * w for w in widths)] + [fmt(r) for r in rows]


def clip(text, tail, width=70):
    """Shorten for the text tables: keep the end of a path, the start of a command."""
    if len(text) <= width:
        return text
    return "..." + text[-(width - 3):] if tail else text[:width - 3] + "..."


def render(rep):
    f = rep["filters"]
    out = ["Context report - what tool results put into the context",
           "tokens_est = chars / 4 of each tool result: an estimate for ranking, not a bill",
           "Range: %s .. %s | project: %s | projects dir: %s" % (f["since"] or "start", f["until"] or "now",
                                                                 f["project"] or "all", f["projects_dir"])]
    if rep["empty"]:
        return "\n".join(out + ["", "No tool results found under %s for these filters." % f["projects_dir"]])
    rows = [[r["tool"], clip(r["target"], r["tool"] == "Read" or r["tool"] in WRITE_TOOLS), r["calls"],
             human(r["tokens_est"]), human(r["max_tokens_est"]), r["sessions"]] for r in rep["consumers"]]
    out += table("1. Biggest context consumers (by tool and target)",
                 ["tool", "target", "calls", "tokens_est", "max result", "sessions"], rows, left=(0, 1))
    rows = [[clip(r["file"], True), r["redundant_reads"], human(r["tokens_est"]), r["sessions"]]
            for r in rep["rereads"]]
    out += table("2. Re-reads (same file and offset/limit Read again in a session, no Write/Edit in between)",
                 ["file", "redundant reads", "tokens_est", "sessions"], rows) if rows else [
        "", "2. Re-reads", "(none)"]
    k = rep["knowledge"]
    rows = [[clip(r["file"], True), r["reads"], human(r["tokens_est"])] for r in k["reads"]]
    out += table("3. Local knowledge usage (%s: reading a doc is not proof it saved anything)" % k["label"],
                 ["file", "reads", "tokens_est"], rows) if rows else [
        "", "3. Local knowledge usage (%s)" % k["label"], "(no reads under: %s)" % ", ".join(f["knowledge_dirs"])]
    nr = k["never_read"]
    if not nr["root"] or not nr["root_found"]:
        out += ["", "Never read: no existing project root (%s); pass --root" % (nr["root"] or "none seen")]
    else:
        out += ["", "Never read in this range: %d of %d *.md under %s (dirs: %s)"
                % (nr["count"], nr["total_docs"], nr["root"], ", ".join(f["knowledge_dirs"]))]
        out += ["  " + clip(p, True, 100) for p in nr["paths"]]
        if nr["count"] > len(nr["paths"]):
            out.append("  ... and %d more (raise --top)" % (nr["count"] - len(nr["paths"])))
    s = rep["summary"]
    out += ["", "4. Summary: %d tool results in %d targets, ~%s tokens_est in total; the top 10 targets hold ~%s (%.1f%%)"
            % (s["results"], s["targets"], human(s["tokens_est"]), human(s["top10_tokens_est"]), s["top10_share_pct"])]
    return "\n".join(out)


def iso_date(text):
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD, got %r" % text)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Biggest tool results, re-reads and local-doc usage from transcripts.")
    ap.add_argument("--since", type=iso_date, help="first day to include (YYYY-MM-DD, UTC)")
    ap.add_argument("--until", type=iso_date, help="last day to include, inclusive (YYYY-MM-DD, UTC)")
    ap.add_argument("--projects-dir", default="~/.claude/projects", help="default: ~/.claude/projects")
    ap.add_argument("--project", help="only project directories whose name contains this text")
    ap.add_argument("--top", type=int, default=15, help="rows per section (default 15)")
    ap.add_argument("--knowledge-dirs", default=DEFAULT_DIRS, help="comma list, default: " + DEFAULT_DIRS)
    ap.add_argument("--root", help="project root to scan for never-read docs (default: most frequent cwd)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of tables")
    args = ap.parse_args(argv)
    if args.since and args.until and args.since > args.until:
        ap.error("--since is after --until")
    if args.top < 1:
        ap.error("--top must be at least 1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    report = build(args)
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
