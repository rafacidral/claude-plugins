# context-budget

Keep large reads out of the context, and see what fills it.

Every token that enters the session is re-sent on every following turn, so one 5,000-line log read early costs far more than its own size. This plugin has two parts:

| Part | When it acts | What it does |
|---|---|---|
| **Read guard** (hook) | before a read | When a `Read` with no `limit`, or a plain `cat`/`type`/`Get-Content` of one file, would load more than 400 lines, it refuses the call once and asks for a filtered read: `Grep` for the lines that matter, `Read` with `offset`/`limit`, `tail` for a log. Repeating the identical call goes through, so it never blocks work. |
| **Context report** (skill + script) | when you ask | Reads the transcripts Claude Code already keeps on disk and ranks what filled the context: biggest tool outputs, files re-read in the same session, and which local docs are read and which are never read. |

The guard fixes waste as it happens. The report shows the waste that keeps coming back, so you fix it once: a script that filters a log, a short index for a file read hundreds of times, an archive for docs nobody reads.

## Install

```
/plugin marketplace add rafacidral/claude-plugins
/plugin install context-budget@rafacidral-plugins
```

Start a new session after installing. The guard needs Python 3 on the PATH; without it the guard stays off and nothing breaks.

## The report

In a session, ask for it (the `context-report` skill), or run it yourself in a terminal at zero token cost:

```
python skills/context-report/scripts/context_report.py --since 2026-11-01 --top 15
```

| Flag | Meaning |
|---|---|
| `--since`, `--until` | date range (YYYY-MM-DD, inclusive) |
| `--project` | only transcript folders whose name contains this text |
| `--top` | rows per table (default 15) |
| `--knowledge-dirs` | folders that hold your docs (default `docs,.ai-context,domains,routines,registry,rules,.claude/rules`) |
| `--root` | project root used to list docs that were never read |
| `--json` | machine-readable output |

Sizes are estimates (characters / 4).

### Activity is not savings

The report measures what entered the context. It never calls that "tokens saved".

- **Proven savings** need both sides measured: the raw size and what actually entered. A 300-line log reduced to 5 lines by a script is proven: both numbers are known.
- **Measured activity** has one side only. Reading a doc *spends* tokens. The saving would be "not having to work it out from scratch", but that other path was never run, so it was never measured.

Adding activity up as savings inflates any report. Here, knowledge reads are labelled as activity.

## Configuration

Set these in the `env` block of `~/.claude/settings.json`, then start a new session.

| Variable | Meaning | Default |
|---|---|---|
| `CONTEXT_BUDGET_GUARD` | `0` turns the read guard off | on |
| `CONTEXT_BUDGET_MAX_LINES` | line count above which a whole-file read is questioned | `400` |

## Limits

- The guard acts only before a read. Once a large output has come back, it is already in the context.
- It looks only at `Read` and at a plain dump of a single file in `Bash`/`PowerShell`. A command that produces a large output by other means (a build, a test run, `git log`) is not judged; the report will show it.
- Tool output sizes in the report are estimates from the transcript text, not provider token counts.
- Transcripts are cleaned by Claude Code after a period (`cleanupPeriodDays`, 30 days by default), so the report reaches that far back at most.

## Uninstall

```
/plugin uninstall context-budget@rafacidral-plugins
```

## License

MIT
