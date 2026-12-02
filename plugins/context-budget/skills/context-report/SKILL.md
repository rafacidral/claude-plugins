---
name: context-report
description: Token usage of the context window, measured from Claude Code transcripts - which tool results (files read, shell commands, searches, web fetches) put the most tokens into the context, which files get re-read, and which local docs are read or never read. Use whenever the user asks what filled, is filling, eats or consumes their context or tokens, why sessions get long or expensive, what to trim, or which docs are used or unused, for any date range or project - e.g. "what filled my context since Monday", "o que encheu meu contexto", "o que esta consumindo meus tokens". This is about context and token size, not about recent project work or changes - do not answer it by reading status or log files.
---

# Context report

Read-only report built from the local transcripts in `~/.claude/projects`. It never edits anything and sends nothing anywhere.

## Run it

```
python "<this skill's base directory>/scripts/context_report.py" [flags]
```

Use `python3` or `py` if `python` is not found. Flags (all optional):

| Flag | Meaning |
|---|---|
| `--since YYYY-MM-DD` | first day to include (UTC date of the message) |
| `--until YYYY-MM-DD` | last day to include (inclusive) |
| `--project <text>` | only project directories whose name contains the text. Pass the current project, or the report mixes every project |
| `--top N` | rows per section (default 15) |
| `--knowledge-dirs a,b,c` | folders that count as local knowledge (default `docs,.ai-context,domains,routines,registry,rules,.claude/rules`) |
| `--root <path>` | project root scanned for never-read `*.md` (default: the most frequent working directory in the selection) |
| `--projects-dir <path>` | transcripts location (default `~/.claude/projects`) |
| `--json` | the same data as JSON |

Pick the flags from the question. Typical: `--since <2-3 weeks ago> --project <this project>`. Add `--knowledge-dirs` when the project keeps its docs somewhere else.

## Show and read it

Print the tables as they come. Then give at most 5 concrete suggestions, each tied to a row of the report:

- a heavy shell command or search: a script that filters the output down to what is needed
- a file read again and again: a short summary or index of it, or reading only the part needed
- a very big file: splitting it by topic
- a full read where a few lines matter: a Grep instead of a full Read
- docs listed as never read: archiving them is worth considering (suggest only)

Suggest only. Never edit, move or delete anything.

## What the numbers are

- `tokens_est` is the characters of each tool result divided by 4: an estimate for ranking, not a bill. Images count as zero.
- Re-reads are the same file and the same offset/limit read again in one session (a subagent counts as its own session) with no Write or Edit to that file in between. Reading different parts of a big file is not a re-read.
- Local knowledge usage is activity, not savings: it shows which docs get read and what they cost, not whether they saved any work.
- "Never read" lists `*.md` files under the knowledge folders of the project root that were not read in the selected range and project. A short range gives a long list.
- A call counts once even when a resumed or forked session copied it into another transcript.

## Zero-token alternative

The script is plain Python (3.9+, standard library). The user can run the same command in a terminal and read the tables with no model involved, which costs no tokens.
