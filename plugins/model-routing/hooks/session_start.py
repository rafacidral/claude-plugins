#!/usr/bin/env python3
"""SessionStart hook: injects the model-routing rule plus the chosen mode.

Fail-open: any error means exit 0 with no output.
"""
import io
import json
import os
import sys
from pathlib import Path

MODES = ("padrao", "lite", "full")
RANK = ("haiku", "sonnet", "opus", "fable")  # low -> high

NOTE = (
    "\n\nNote: this session runs on {model}, not Opus. The orchestrator role "
    "works best on Opus: switch with /model opus, or run the model-routing "
    "setup skill."
)


def family(model):
    """Highest-ranked model family named in the string, or None."""
    s = str(model).lower()
    found = [f for f in RANK if f in s]
    return found[-1] if found else None


def get_mode():
    mode = os.environ.get("MODEL_ROUTING_MODE", "").strip().lower()
    return mode if mode in MODES else "padrao"


def build_text(data):
    ctx = Path(__file__).resolve().parent.parent / "context"

    def read(name):
        return (ctx / name).read_text(encoding="utf-8-sig").rstrip()

    text = read("rule-base.md") + "\n\n" + read("mode-%s.md" % get_mode())
    model = data.get("model")
    if isinstance(model, str) and model.strip():
        model = model.strip()
        if family(model) not in ("opus", "fable"):
            text += NOTE.format(model=model)
    return text


def main():
    try:
        data = json.load(io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
        if os.environ.get("MODEL_ROUTING_INJECT", "").strip() != "0":
            out = {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": build_text(data),
                }
            }
            sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
