---
name: cost-report
description: Report where Claude Code tokens went - share by model family (Opus, Sonnet, Haiku), main session vs subagents, per subagent role, and before/after an install date. Use when the user asks where tokens went, how much each model or role used, what changed since installing model-routing, or whether delegation is working.
---

# Cost report

Read-only report built from the local transcripts in `~/.claude/projects`. It never edits anything and sends nothing anywhere.

## Run it

```
python "<this skill's base directory>/scripts/cost_report.py" [flags]
```

Use `python3` or `py` if `python` is not found. Flags (all optional):

| Flag | Meaning |
|---|---|
| `--since YYYY-MM-DD` | first day to include |
| `--until YYYY-MM-DD` | last day to include (inclusive) |
| `--split YYYY-MM-DD` | before/after columns around this day. Suggest the day model-routing was installed |
| `--project <text>` | only project directories whose name contains the text |
| `--projects-dir <path>` | transcripts location (default `~/.claude/projects`) |
| `--json` | the same data as JSON |

Pick the flags from the question. Typical: `--since <2-3 weeks ago> --split <install date>`. Without a date from the user, ask for the install date or run without `--split`.

## Show and read it

Print the tables as they come. Then add at most 3 lines of reading, for example:

- the Opus share of `input_equiv`, and how it moved between before and after
- whether subagents carry a meaningful share, and which roles dominate
- `Opus in subagent` above zero, or many subagents with no explicit model, means delegation is leaking

## What the numbers are

`input_equiv = input + 1.25*cache_creation + 0.1*cache_read + 5*output`. It is a relative weight of token cost, not prices. Compare shares and trends, not dollars. A message is counted once even when it appears on several transcript lines.

`no explicit model` is `n/m`: n subagents launched without a `model` argument, out of m whose launch call was found in the main transcript.

## Zero-token alternative

The script is plain Python (3.9+, standard library). The user can run the same command in a terminal and read the tables with no model involved, which costs no tokens.
