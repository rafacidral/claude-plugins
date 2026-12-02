#!/usr/bin/env python3
"""PreToolUse hook (Read|Bash|PowerShell): asks once for a filtered read of a big file.

A whole-file Read, or a plain `cat`/`type`/`Get-Content` of one file, over the line
threshold is denied once with a hint. Repeating the identical call goes through, so
the guard never blocks real work.

Env: CONTEXT_BUDGET_GUARD=0 disables; CONTEXT_BUDGET_MAX_LINES sets the threshold
(default 400); CONTEXT_BUDGET_STATE_DIR replaces the temp dir that holds the state.

Fail-open: any error means exit 0 with no output (the call proceeds).
"""
import hashlib
import io
import json
import os
import re
import sys
import tempfile

DEFAULT_MAX_LINES = 400
MAX_BYTES = 200 * 1024 * 1024  # larger files are skipped, not counted
STATE_CAP = 200
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".pdf", ".ipynb", ".svg"}

# A plain whole-file dump of ONE path: no pipes, redirects, `;`, `&&`, `||`, no flags
# (except -Raw for Get-Content). Unquoted paths may not hold shell metacharacters.
UNQUOTED = r"""[^\s|&;<>()$`*?{}"']+"""
DUMP = re.compile(
    r"""\s*(?P<cmd>cat|type|get-content|gc)[ \t]+(?:(?P<pre>-raw)[ \t]+)?"""
    r"""(?P<path>"[^"]+"|'[^']+'|""" + UNQUOTED + r""")(?:[ \t]+(?P<post>-raw))?\s*\Z""",
    re.IGNORECASE)


def max_lines():
    try:
        return int(os.environ.get("CONTEXT_BUDGET_MAX_LINES", "").strip())
    except ValueError:
        return DEFAULT_MAX_LINES


def target_path(data):
    """Path of the one file this call would dump whole, or None."""
    name, tool_input = data.get("tool_name"), data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    if name == "Read":
        if tool_input.get("limit") is not None:
            return None
        path = tool_input.get("file_path")
    elif name in ("Bash", "PowerShell"):
        m = DUMP.match(str(tool_input.get("command") or ""))
        if not m or ((m.group("pre") or m.group("post"))
                     and m.group("cmd").lower() not in ("get-content", "gc")):
            return None
        path = m.group("path").strip("\"'")
    else:
        return None
    if not isinstance(path, str) or not path:
        return None
    cwd = data.get("cwd")
    return os.path.join(cwd, path) if isinstance(cwd, str) and cwd else path


def count_lines(path):
    """Line count of a text file, or None to skip (not a file, image/pdf, binary, huge)."""
    if os.path.splitext(path)[1].lower() in SKIP_EXT:
        return None
    if not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
        return None
    lines, last = 0, b""
    with open(path, "rb") as f:
        chunk = f.read(8192)
        if b"\0" in chunk:
            return None
        while chunk:
            lines += chunk.count(b"\n")
            last = chunk[-1:]
            chunk = f.read(1 << 20)
    return lines + (1 if last not in (b"", b"\n") else 0)


def state_file(session_id):
    base = os.environ.get("CONTEXT_BUDGET_STATE_DIR") or tempfile.gettempdir()
    name = re.sub(r"[^\w.-]", "_", str(session_id or ""))[:100] or "nosession"
    return os.path.join(base, "context-budget", name + ".json")


def first_time(data):
    """True the first time this exact call is seen (and remember it); False on the repeat."""
    raw = "%s%s%s" % (data.get("session_id") or "", data.get("tool_name"),
                      json.dumps(data.get("tool_input"), sort_keys=True))
    key = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    path = state_file(data.get("session_id"))
    try:
        with open(path, encoding="utf-8") as f:
            keys = json.load(f)
        keys = [k for k in keys if isinstance(k, str)] if isinstance(keys, list) else []
    except Exception:
        keys = []
    seen = key in keys
    keys = [k for k in keys if k != key] if seen else keys + [key]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:  # a write failure means fail-open
        json.dump(keys[-STATE_CAP:], f)
    return not seen


def deny(reason):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


def decide(data):
    """Return the hook output dict, or None to let the call proceed."""
    if not isinstance(data, dict):
        return None
    if os.environ.get("CONTEXT_BUDGET_GUARD", "").strip() == "0":
        return None
    path = target_path(data)
    lines = count_lines(path) if path else None
    if lines is None or lines <= max_lines() or not first_time(data):
        return None
    if data.get("tool_name") == "Read":
        how = ("Grep for the lines that matter, or Read with offset/limit "
               "(for a log, the tail)")
    else:
        how = ("use grep (Select-String in PowerShell) for the lines that matter, "
               "head/tail for a slice, or a script that filters")
    return deny("context-budget: %s has %d lines. Read only what you need: %s. "
                "If you really need the whole file, repeat the same call and it will go "
                "through." % (path, lines, how))


def main():
    try:
        data = json.load(io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8"))
        out = decide(data)
        if out:
            sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
