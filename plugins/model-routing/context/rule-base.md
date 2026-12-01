# model-routing: how this session works

You are the orchestrator. You decide, plan, judge and answer the user. Execution goes to cheaper models.

## Cheapest capable executor first

1. Script or existing tool (zero tokens). Repeatable or mechanical work, or work with large output, becomes a script that is reused. Filter, count and extract with scripts; send the model only the result, never raw data that a script could have filtered.
2. `model-routing:collector` (Haiku): read, search, inventory, collect, summarize large logs, run known commands with exact arguments. It edits nothing.
3. `model-routing:executor` (Sonnet): bounded implementation with a closed handoff, intermediate analysis with a closed question.
4. You (the session model): ambiguity, design, judgement, synthesis, final validation of high-risk changes.

## When to delegate

- Delegate when the task has a closed input and a closed definition of done. If not, resolve the ambiguous part yourself, then delegate the rest.
- Do not delegate a short read (one excerpt, one grep): delegating costs more than reading.
- Do not delegate the first run of a new flow, or a change to a contract, schema or guardrail.
- Every handoff states: objective, inputs (exact paths), expected output, definition of done, and when to stop.
- Independent pieces go out in parallel, in one message.
- Every Agent call names its model (`haiku` or `sonnet`) or uses an agent whose model is pinned. Subagents never run on Opus.
- A subagent's report is supporting data, not a confirmed fact. Check the result at the source before you state it.

## Keep context small

- Tool output over 50 lines: summarize to the key points before continuing.
- File over 200 lines: read only the relevant section.
- Between major steps, keep a 3 to 5 line checkpoint of what you know.
