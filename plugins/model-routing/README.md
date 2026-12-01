# model-routing

Opus orchestrates. Sonnet and Haiku execute. Scripts go before AI.

The plugin gives a Claude Code session a rule, three subagent roles, a guard that keeps subagents off Opus, and an on-demand report of where tokens went.

## What it does

The session rule (injected at session start) tells the model to use the cheapest capable executor first:

| Rung | Who | Used for |
|---|---|---|
| 1 | Script or existing tool | Repeatable or mechanical work, large output. Zero tokens. |
| 2 | `model-routing:collector` (Haiku) | Read, search, inventory, collect, summarize large logs, run known commands. Edits nothing. |
| 3 | `model-routing:executor` (Sonnet) | Bounded implementation or intermediate analysis with a closed handoff. |
| 4 | The session model (Opus) | Ambiguity, design, judgement, synthesis, final validation of high-risk changes. |

A third role, `model-routing:reviewer` (Sonnet, read-only), gives an independent check in `full` mode.

Parts:

- **Session rule:** a `SessionStart` hook adds the base rule and the active mode to the context. The text is deterministic, so the prompt cache stays warm.
- **Agent guard:** a `PreToolUse` hook on Agent calls refuses forks and subagents on models above the allowed list, and in `lite` and `full` fills in a missing model.
- **Skills:** `delegate-task` (how to split and hand off), `script-first` (when to write a script), `setup` (guided configuration), `cost-report` (token report).
- **Explore template:** `templates/Explore.md`, a user-level agent that makes the built-in Explore run on Haiku. The setup skill installs it for you.

## Install

```
/plugin marketplace add rafacidral/claude-plugins
/plugin install model-routing@rafacidral-plugins
```

Then run the setup skill (`/model-routing:setup`, or ask "set up model-routing"). It proposes the changes, shows the exact diff, backs up `settings.json`, and writes only after you confirm. Start a new session afterwards.

## Modes

Set the mode with `MODEL_ROUTING_MODE`. Default is `padrao`.

| | `padrao` | `lite` | `full` |
|---|---|---|---|
| Roles in use | collector, executor | collector, executor | collector, executor, reviewer |
| Agent call with no model and no pinned agent | Refused: name `haiku` or `sonnet` | Completed by the hook (Haiku for read-only built-in agents, Sonnet otherwise) | Completed by the hook (same as `lite`) |
| Opus as a subagent | Refused | Refused unless the prompt has a line `Opus-reason: <why>` | Refused unless the prompt has a line `Opus-reason: <why>` |
| Forks | Refused | Refused | Refused |
| Gates (`G<n> <outcome> - CHECK: <command> - EXPECT: <result>`) | Not required | Recommended | Required for every handoff that changes something |
| Independent review | No | No | One `reviewer` pass for changes that matter, at most two rounds |

`Opus-reason:` is for a hard task with a small context, where doing it yourself in a long session would cost more.

## Configuration

Environment variables, set in the `env` block of `settings.json` or in your shell. They are read by the hooks at session start.

| Variable | Values | Default |
|---|---|---|
| `MODEL_ROUTING_MODE` | `padrao`, `lite`, `full` (case-insensitive; anything else means `padrao`) | `padrao` |
| `MODEL_ROUTING_GUARD` | `0` disables the Agent guard | on |
| `MODEL_ROUTING_INJECT` | `0` disables the session rule | on |
| `MODEL_ROUTING_ALLOW_OPUS` | `1` never refuses a model above the allowed list | off |
| `MODEL_ROUTING_ALLOWED_MODELS` | Comma list of model families allowed for subagents | `haiku,sonnet` |

## Cost report

Shows where tokens went: by model family, by session versus subagents, and by role, with a flag for subagents that ran on Opus. Numbers are a relative weight (input plus 1.25 times cache writes plus 0.1 times cache reads plus 5 times output), not prices.

In a session, ask "where did my tokens go" or run the `cost-report` skill. In a terminal, at zero token cost:

```
python skills/cost-report/scripts/cost_report.py --split 2026-01-15
```

Run it from the plugin directory (or from a clone of this repository). Flags:

| Flag | Meaning |
|---|---|
| `--since YYYY-MM-DD`, `--until YYYY-MM-DD` | Date range, inclusive |
| `--split YYYY-MM-DD` | Before and after columns, for example the install date |
| `--projects-dir PATH` | Transcripts folder (default `~/.claude/projects`) |
| `--project TEXT` | Only project folders whose name contains the text |
| `--json` | Machine-readable output |

The report only reads transcripts. It never edits anything.

## What it cannot do

- It cannot change the model of a running session. The `model` setting applies to new sessions, and a model chosen in the app or with `/model` wins over it.
- The decision to delegate is still the model's. The rule and the guard push toward it, they do not force it.
- The guard needs Python 3 on the machine. Without it, the hooks do nothing (they fail open) and the session continues unchanged.
- Plugin agents cannot be hidden per mode. The reviewer is always installed; outside `full` mode it is simply not used.
- The guard checks the model on an Agent call and on the agent's pinned model. It cannot see what a subagent does after it starts.

## Pair it with

A context-health plugin for context-size warnings. Long sessions cost more per turn, and a warning tells you when to compact or start fresh.

## Uninstall

```
/plugin uninstall model-routing@rafacidral-plugins
```

Then undo the setup if you ran it: remove `model` and `env.MODEL_ROUTING_MODE` from `~/.claude/settings.json` (or restore `settings.json.bak`), and delete `~/.claude/agents/Explore.md` to get the built-in Explore back.

## Credits

The gate format and the reviewer isolation (the reviewer sees only the spec and the result) are inspired by the `delegate` plugin from Agulhas Labs (Apache-2.0): https://github.com/Agulhas-Labs/claude-plugins

## License

MIT
