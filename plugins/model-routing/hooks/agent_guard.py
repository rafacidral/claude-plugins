#!/usr/bin/env python3
"""PreToolUse hook (Agent|Task): keeps subagents off expensive models.

Fail-open: any error means exit 0 with no output (the call proceeds).
"""
import io
import json
import os
import re
import sys
from pathlib import Path

RANK = ("haiku", "sonnet", "opus", "fable")  # low -> high
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
LIGHT_AGENTS = {"Explore", "web-fetch", "claude-code-guide", "statusline-setup"}
OPUS_REASON = re.compile(r"(?im)^[ \t]*opus-reason:[ \t]*\S")  # reason on the same line
SAFE_NAME = re.compile(r"^[\w.\-]+$")


def family(model):
    """Highest-ranked model family named in the string, or None."""
    s = str(model).lower()
    found = [f for f in RANK if f in s]
    return found[-1] if found else None


def home():
    return Path(os.environ.get("MODEL_ROUTING_HOME") or Path.home())


def frontmatter_model(path):
    """`model:` value from the file's YAML frontmatter, or None."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"\s*model\s*:\s*(.*)$", line)
        if m:
            return m.group(1).strip().strip("\"'").strip() or None
    return None


def candidates(st, cwd):
    """Possible agent definition files for a subagent_type, in priority order."""
    if ":" in st:
        plugin, name = st.split(":", 1)
        if not (SAFE_NAME.match(plugin) and SAFE_NAME.match(name)):
            return
        if plugin == "model-routing":
            yield PLUGIN_ROOT / "agents" / (name + ".md")
        try:
            data = json.loads((home() / ".claude/plugins/installed_plugins.json")
                              .read_text(encoding="utf-8-sig"))
            for key, entries in (data.get("plugins") or {}).items():
                if key.split("@")[0] == plugin:
                    for e in entries:
                        yield Path(e["installPath"]) / "agents" / (name + ".md")
        except Exception:
            pass
        try:
            for p in (home() / ".claude/plugins").glob("**/agents/" + name + ".md"):
                if plugin in p.parts:
                    yield p
        except Exception:
            pass
    elif SAFE_NAME.match(st):
        if cwd:
            yield Path(cwd) / ".claude/agents" / (st + ".md")
        yield home() / ".claude/agents" / (st + ".md")


def resolve_pinned(st, cwd):
    """Model pinned by the first agent definition found, else None."""
    for path in candidates(st, cwd):
        try:
            if path.is_file():
                return frontmatter_model(path)
        except Exception:
            continue
    return None


def deny(reason):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


def decide(data):
    """Return the hook output dict, or None to let the call proceed."""
    if data.get("tool_name") not in ("Agent", "Task"):
        return None
    if os.environ.get("MODEL_ROUTING_GUARD", "").strip() == "0":
        return None
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None

    st = tool_input.get("subagent_type") or "general-purpose"
    m = tool_input.get("model")
    mode = os.environ.get("MODEL_ROUTING_MODE", "").strip().lower()
    if mode not in ("lite", "full"):
        mode = "padrao"
    raw = os.environ.get("MODEL_ROUTING_ALLOWED_MODELS") or "haiku,sonnet"
    allowed = {x.strip().lower() for x in raw.split(",") if x.strip()}
    allow_opus = os.environ.get("MODEL_ROUTING_ALLOW_OPUS", "").strip() == "1"

    def over(x):
        if allow_opus:
            return None
        if (mode != "padrao" and family(x) == "opus"
                and OPUS_REASON.search(str(tool_input.get("prompt") or ""))):
            return None
        reason = ("model-routing: subagents do not run on %s. "
                  "Use model haiku or sonnet, or do this part yourself." % x)
        if mode != "padrao":
            reason += (" For a hard task with a small context, "
                       "add a line 'Opus-reason: <why>' to the prompt.")
        return deny(reason + " Set MODEL_ROUTING_ALLOW_OPUS=1 to lift this.")

    if st == "fork":
        return deny("model-routing: forks run on the session model (Opus). "
                    "Start a named agent with model haiku or sonnet instead.")

    if m:
        return None if family(m) in allowed else over(m)

    pinned = resolve_pinned(st, data.get("cwd"))
    if pinned and pinned.lower() != "inherit":
        return None if family(pinned) in allowed else over(pinned)

    if mode == "padrao":
        return deny('model-routing: name the model. Add model: "haiku" (read, search, '
                    'collect, run commands) or model: "sonnet" (implement, analyze) to '
                    "this Agent call, or use model-routing:collector / "
                    "model-routing:executor.")
    alias = "haiku" if st in LIGHT_AGENTS else "sonnet"
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "updatedInput": dict(tool_input, model=alias),
    }}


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
