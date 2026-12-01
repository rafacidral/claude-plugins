#!/usr/bin/env python3
"""Where did the tokens go? Token usage by model, role and period from Claude Code transcripts.

Read-only, stdlib only, no network. Numbers are a RELATIVE weight, not prices:
    input_equiv = input + 1.25 * cache_creation + 0.1 * cache_read + 5 * output

Layout read under --projects-dir (default ~/.claude/projects):
    <project>/<session>.jsonl                          main session transcript
    <project>/<session>/subagents/agent-<id>.jsonl     subagent transcript
    <project>/<session>/subagents/agent-<id>.meta.json agentType, toolUseId, ...
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

RANKED = ("haiku", "sonnet", "opus", "fable")  # ascending rank
SHOW_ORDER = ("opus", "fable", "sonnet", "haiku", "other")
EXPENSIVE = {"opus", "fable"}
AGENT_TOOLS = ("Agent", "Task")
USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
FIELDS = ("input", "cache_creation", "cache_read", "output")
WEIGHTS = "input_equiv = input + 1.25*cache_creation + 0.1*cache_read + 5*output"


def family(model):
    """Highest-ranked family whose name is a substring of the model string, else 'other'."""
    found = [f for f in RANKED if f in str(model or "").lower()]
    return found[-1] if found else "other"


def num(value):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    return value if ok else 0


def weigh(u):
    return u[0] + 1.25 * u[1] + 0.1 * u[2] + 5 * u[3]


def new_bucket():
    return dict.fromkeys(("messages",) + FIELDS + ("input_equiv",), 0)


def add(bucket, usage):
    bucket["messages"] += 1
    for name, value in zip(FIELDS, usage):
        bucket[name] += value
    bucket["input_equiv"] += weigh(usage)


def scan(path):
    """Stream one transcript. Returns (rows, calls).

    rows:  [(date, family, usage tuple)], one per distinct message.id
    calls: {toolUseId: True if the Agent call set input.model}
    """
    rows, calls, seen = [], {}, set()
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return rows, calls
    with fh:
        for line in fh:
            if '"assistant"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            ok = isinstance(rec, dict) and rec.get("type") == "assistant"
            msg = rec.get("message") if ok else None
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            for item in content if isinstance(content, list) else ():
                if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") in AGENT_TOOLS:
                    inp = item.get("input")
                    calls[item.get("id")] = bool(isinstance(inp, dict) and inp.get("model"))
            usage, stamp, mid = msg.get("usage"), rec.get("timestamp"), msg.get("id")
            if msg.get("model") == "<synthetic>" or not isinstance(usage, dict) or not isinstance(stamp, str):
                continue
            if mid:  # a message is written once per content block: count it once
                if mid in seen:
                    continue
                seen.add(mid)
            rows.append((stamp[:10], family(msg.get("model")), tuple(num(usage.get(k)) for k in USAGE_KEYS)))
    return rows, calls


def read_meta(path):
    try:
        with open(path, encoding="utf-8") as fh:
            meta = json.load(fh)
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):
        return {}


def older_than(path, since):
    """True when the file was last written before `since` (cannot hold newer messages)."""
    try:
        return bool(since) and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d") < since
    except OSError:
        return False


def build(args):
    lo, hi, cut = args.since or "", args.until or "9999-12-31", args.split
    periods = ["before", "after"] if cut else ["all"]
    totals = defaultdict(new_bucket)
    by_family = defaultdict(lambda: defaultdict(new_bucket))
    by_kind = defaultdict(lambda: defaultdict(new_bucket))
    roles, expensive_subs = {}, defaultdict(int)

    def period(day):
        return ("before" if day < cut else "after") if cut else "all"

    def take(rows, kind):
        rows = [r for r in rows if lo <= r[0] <= hi]
        for day, fam, usage in rows:
            p = period(day)
            for bucket in (totals[p], by_family[p][fam], by_kind[p][kind]):
                add(bucket, usage)
        return rows

    def role(name):
        blank = {"count": 0, "input_equiv": 0.0, "families": set(), "no_model": 0, "known": 0}
        return roles.setdefault(name, blank)

    root = Path(args.projects_dir).expanduser()
    projects = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    for proj in projects:
        if args.project and args.project.lower() not in proj.name.lower():
            continue
        calls = {}  # session id -> {toolUseId: has model}, or None if the main transcript is missing
        for f in sorted(proj.glob("*.jsonl")):
            if older_than(f, args.since):
                continue
            rows, calls[f.stem] = scan(f)
            rows = take(rows, "session")
            if rows:
                r = role("session")
                r["count"] += 1
                r["input_equiv"] += sum(weigh(u) for _, _, u in rows)
                r["families"].update(fam for _, fam, _ in rows)
        for f in sorted(proj.glob("*/subagents/agent-*.jsonl")):
            if older_than(f, args.since):
                continue
            rows = take(scan(f)[0], "subagent")
            if not rows:
                continue
            meta = read_meta(f.with_suffix(".meta.json"))
            name = meta.get("agentType")
            r = role(name if isinstance(name, str) and name else "unknown")
            r["count"] += 1
            r["input_equiv"] += sum(weigh(u) for _, _, u in rows)
            fams = {fam for _, fam, _ in rows}
            r["families"].update(fams)
            sid = f.parent.parent.name
            if sid not in calls:  # main transcript was skipped by the mtime filter: read it for its calls
                main = proj / (sid + ".jsonl")
                calls[sid] = scan(main)[1] if main.is_file() else None
            known, tid = calls[sid], meta.get("toolUseId")
            if known is not None and tid in known:
                r["known"] += 1
                r["no_model"] += 0 if known[tid] else 1
            if fams & EXPENSIVE:
                expensive_subs[period(min(day for day, _, _ in rows))] += 1

    def cut2(bucket):
        return {k: round(v, 2) for k, v in bucket.items()}

    def pct(value, total):
        return round(100.0 * value / total, 1) if total else 0.0

    grand = sum(totals[p]["input_equiv"] for p in periods)
    role_rows = []
    for name, r in sorted(roles.items(), key=lambda kv: -kv[1]["input_equiv"]):
        role_rows.append({
            "role": name,
            "count": r["count"],
            "input_equiv": round(r["input_equiv"], 2),
            "share_pct": pct(r["input_equiv"], grand),
            "families": [f for f in SHOW_ORDER if f in r["families"]],
            "no_explicit_model": None if name == "session" else r["no_model"],
            "no_explicit_model_known": None if name == "session" else r["known"],
        })

    def grouped(groups, names):
        return {p: {n: dict(cut2(groups[p][n]), share_pct=pct(groups[p][n]["input_equiv"], totals[p]["input_equiv"]))
                    for n in names if n in groups[p]} for p in periods}

    return {
        "filters": {"since": args.since, "until": args.until, "split": cut, "project": args.project,
                    "projects_dir": str(root)},
        "weights": WEIGHTS,
        "periods": periods,
        "empty": not any(totals[p]["messages"] for p in periods),
        "totals": {p: cut2(totals[p]) for p in periods},
        "by_family": grouped(by_family, SHOW_ORDER),
        "by_kind": grouped(by_kind, ("session", "subagent")),
        "by_role": role_rows,
        "opus_in_subagent": {"total": sum(expensive_subs.values()),
                             "by_period": {p: expensive_subs[p] for p in periods}},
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


def render(rep):
    f, periods = rep["filters"], rep["periods"]
    out = ["Token cost report - relative weight, not prices",
           "Weight: " + rep["weights"],
           "Range: %s .. %s | split: %s | project: %s" % (f["since"] or "start", f["until"] or "now",
                                                          f["split"] or "-", f["project"] or "all")]
    if rep["empty"]:
        return "\n".join(out + ["", "No usage data found under %s for these filters." % f["projects_dir"]])
    raw = [[p, human(t["messages"])] + [human(t[k]) for k in FIELDS] + [human(t["input_equiv"])]
           for p, t in rep["totals"].items()]
    out += table("Raw tokens", ["period", "messages", "input", "cache write", "cache read", "output",
                                "input_equiv"], raw)
    zero = {"input_equiv": 0, "share_pct": 0.0}

    def shares(title, label, groups, names):
        names = [n for n in names if any(n in groups[p] for p in periods)]
        head = [label] + [c for p in periods for c in (p, "%")]
        rows = [[n] + [c for p in periods for c in (human(groups[p].get(n, zero)["input_equiv"]),
                                                    "%.1f" % groups[p].get(n, zero)["share_pct"])] for n in names]
        rows.append(["total"] + [c for p in periods for c in (human(rep["totals"][p]["input_equiv"]), "100.0")])
        return table(title, head, rows)

    out += shares("By model family (input_equiv, share of period)", "family", rep["by_family"], SHOW_ORDER)
    out += shares("Session vs subagent (input_equiv, share of period)", "kind", rep["by_kind"],
                  ("session", "subagent"))
    rows = []
    for r in rep["by_role"]:
        known = r["no_explicit_model_known"]
        nom = "-" if not known else "%d/%d" % (r["no_explicit_model"], known)
        rows.append([r["role"], r["count"], human(r["input_equiv"]), "%.1f" % r["share_pct"],
                     ",".join(r["families"]), nom])
    out += table("By role (session = main transcripts, others = subagents by agentType)",
                 ["role", "count", "input_equiv", "%", "families", "no explicit model"], rows, left=(0, 4))
    out.append("no explicit model = n/m: n subagents launched without input.model, of m whose launch call was found")
    flag = rep["opus_in_subagent"]
    detail = " (%s)" % ", ".join("%s: %d" % kv for kv in flag["by_period"].items()) if f["split"] else ""
    out += ["", "Opus in subagent (opus/fable): %d subagent(s)%s" % (flag["total"], detail)]
    return "\n".join(out)


def iso_date(text):
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD, got %r" % text)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Token usage by model family, session vs subagent and role.")
    ap.add_argument("--since", type=iso_date, help="first day to include (YYYY-MM-DD)")
    ap.add_argument("--until", type=iso_date, help="last day to include, inclusive (YYYY-MM-DD)")
    ap.add_argument("--split", type=iso_date, help="before/after columns around this day (e.g. the install date)")
    ap.add_argument("--projects-dir", default="~/.claude/projects", help="default: ~/.claude/projects")
    ap.add_argument("--project", help="only project directories whose name contains this text")
    ap.add_argument("--json", action="store_true", help="print JSON instead of tables")
    args = ap.parse_args(argv)
    if args.since and args.until and args.since > args.until:
        ap.error("--since is after --until")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    report = build(args)
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
