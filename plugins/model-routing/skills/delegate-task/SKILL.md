---
name: delegate-task
description: Use when a task can be split and handed to cheaper subagents. Covers deciding per piece (script, collector, executor, or do it yourself), writing a closed handoff with gates, running independent pieces in parallel, verifying gates yourself, and the reviewer pass in full mode. Use before spawning any subagent for real work.
---

# Delegate a task

Goal: the cheapest capable executor does each piece, and you verify the result at the source.

## 1. Split

Break the task into pieces that each have a closed input and a closed definition of done. If a piece is ambiguous, design-heavy or high-risk, resolve it yourself first, then delegate what is left.

## 2. Decide per piece

Walk the ladder from the top and stop at the first rung that fits:

| Rung | Use when | Cost |
|---|---|---|
| Script or existing tool | The work is mechanical, repeated, or has large output that needs filtering or counting. See `model-routing:script-first`. | zero tokens |
| `model-routing:collector` (Haiku) | Read, search, inventory, collect, summarize a big log, run a known command with exact arguments. Edits nothing. | lowest |
| `model-routing:executor` (Sonnet) | Bounded implementation or intermediate analysis with a closed handoff. | medium |
| You | Ambiguity, design, judgement, synthesis, first run of a new flow, changes to a contract, schema or guardrail, final validation of high-risk changes. | highest |

Do not delegate a short read (one excerpt, one grep). Delegating costs more than doing it.

## 3. Write the handoff

The subagent has none of your context. Write everything it needs and nothing else.

```
Objective: <one sentence, the outcome>

Inputs:
- <exact path or command, one per line>

Steps or constraints:
- <what to do, or what not to touch>

Output format: <what the final report must contain, and how compact>

Definition of done: <observable conditions>

Gates:
- G1 <outcome> - CHECK: <command> - EXPECT: <result>
- G2 <outcome> - CHECK: <command> - EXPECT: <result>

Stop rule: <when to stop and report instead of guessing>
```

Rules for a good handoff:

- Inputs are exact paths, not "the config file".
- One gate per outcome. A gate is a command with an expected result, not an opinion.
- The stop rule always includes: stop if an input is missing or the handoff is ambiguous.
- State what must not happen: no commit, no push, no edits outside listed files.
- Name the model on the Agent call (`haiku` or `sonnet`), or use `model-routing:collector` / `model-routing:executor`, whose model is pinned.

## 4. Run

- Independent pieces go out together, in one message, as parallel Agent calls.
- Dependent pieces run in order. Pass forward only the facts the next piece needs.

## 5. Verify

- A subagent report is supporting data, not a confirmed fact. Run the gates yourself, in the same message as your next step, and compare with EXPECT.
- If a gate fails, decide: fix it yourself if small, or send a new, narrower handoff. Do not re-send the same handoff unchanged.
- In `full` mode, changes that matter (code, configuration, anything to be published) get one `model-routing:reviewer` pass. Give it only the spec and the result, never your reasoning. At most two review rounds, each with a fresh reviewer.

## Example

Task: rename the config key `timeout_ms` to `request_timeout_ms` in a small service.

Decision: mechanical rename with a closed scope, so one executor. A collector first finds the usages (cheap, read-only).

Collector call (model `haiku`):

```
Objective: list every use of the config key timeout_ms.
Inputs:
- Search src/ and tests/ and docs/.
Steps or constraints:
- Read-only. Run: grep -rnw "timeout_ms" src tests docs
Output format: one line per hit as path:line - the line text. End with the total count.
Definition of done: all hits listed.
Stop rule: stop and report if src/ does not exist.
```

Executor call (model `sonnet`), after you read the hits:

```
Objective: rename the config key timeout_ms to request_timeout_ms, keeping behavior identical.

Inputs:
- src/config/loader.py
- src/client/http.py
- tests/test_config.py

Steps or constraints:
- Rename only the key and its direct references in the three files above.
- Do not touch any other file. Do not change defaults or the order of keys.
- No commit, no push.

Output format: short report: changed paths, each gate with its real output, decisions, anything not done.

Definition of done: no remaining use of the old key in the three files, tests pass.

Gates:
- G1 old key gone - CHECK: grep -rnw "timeout_ms" src tests - EXPECT: no output
- G2 tests pass - CHECK: python -m pytest tests/test_config.py -q - EXPECT: exit code 0, no failures
- G3 scope respected - CHECK: git status --short - EXPECT: exactly the three listed files modified

Stop rule: if the key appears in a file that is not listed, stop and report the path instead of editing it.
```

You then run G1 to G3 yourself before telling the user it is done.
