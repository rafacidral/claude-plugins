---
name: script-first
description: Use when work should become a script instead of model tokens - a task done twice already, mechanical work, large output that needs filtering or counting, or exact parsing. Covers where to keep the script, how to make it reusable, and reusing existing scripts or tools before writing new ones.
---

# Script first

A script costs no tokens when it runs, and its result is exact. Send the model the result, not the raw data.

## When to write a script

Write one when any of these is true:

- You have done the same thing twice, or you will clearly do it again.
- The work is mechanical: filter, count, group, extract fields, convert, compare.
- The output is large (logs, JSON, XML, CSV, listings) and you only need part of it.
- It needs exact parsing or counting, where reading by eye or by model is error-prone.

Do not write one for a one-off short read, or when the ambiguity is the hard part (that needs judgement, not a script).

## Reuse before writing

1. Look for an existing script or tool first: the project `scripts/` folder, a tools folder the user named, `Makefile` or package scripts, installed CLIs (`jq`, `rg`, `git`, `find`).
2. If one almost fits, add a flag to it instead of writing a second one.
3. Only then write a new one.

## Where to keep it

- Default: the project `scripts/` folder.
- If the user has a tools folder, use it when they name it.
- If it is unclear where it belongs, ask once before creating the file. Do not scatter scripts in temp folders if they will be reused.

## Make it reusable

- Command-line arguments instead of edited constants. Add `--help` that states purpose, arguments and an example.
- Deterministic, compact output: stable ordering, fixed format, totals at the end. Offer `--json` when another tool will consume it.
- Meaningful exit codes: 0 success, non-zero on failure, with the reason on stderr.
- Read-only by default. Anything that writes or deletes needs an explicit flag.
- Standard library or tools already on the machine. No network unless the task is about the network.
- Stream large files line by line. Do not load them whole.

## Use it

1. Run the script and read its output. Do not paste raw data into the conversation to process it by hand.
2. If the output is still large, tighten the script (filters, `--top N`, summaries) rather than reading more.
3. Tell the user the script exists, where it is, and how to run it, so they can run it themselves at zero token cost.
4. When the script is a mechanical step inside a delegated task, put its exact command in the handoff, and hand the run to `model-routing:collector`.
