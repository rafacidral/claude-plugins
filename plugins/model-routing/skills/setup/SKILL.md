---
name: setup
description: Guided one-time setup for model-routing. Proposes user settings (default model Opus, routing mode) and installs a Haiku-based Explore agent. Shows the exact change and asks for confirmation before writing anything, backs up first, and never removes existing keys. Use when the user installs the plugin, asks to set up or configure model routing, or wants the session to run on Opus.
---

# model-routing setup

Configure the user's settings so the session runs on Opus as orchestrator. Nothing is written until the user confirms the exact change.

## Hard rules

- Never write before showing the diff and getting an explicit yes.
- Back up first: copy `~/.claude/settings.json` to `~/.claude/settings.json.bak` before the first write. If `settings.json.bak` already exists, use `settings.json.bak2`, then `.bak3`, and so on, so no earlier backup is lost. Tell the user the backup name.
- Never remove or reorder existing keys. Merge: keep everything else exactly as it is, including `permissions`, `hooks`, `enabledPlugins` and unknown keys.
- If `settings.json` is not valid JSON, stop and tell the user. Do not repair it.
- Change only the keys listed below.

## Steps

### 1. Read the current state

- Read `~/.claude/settings.json`. If it does not exist, the starting content is `{}` and the file will be created.
- Check whether `~/.claude/agents/Explore.md` exists.
- Note the current values of `model` and `env.MODEL_ROUTING_MODE`, if any.

### 2. Ask which mode

Ask the user which mode they want. Default is `padrao`.

| Mode | In one line |
|---|---|
| `padrao` | Collector and executor. A subagent call must name its model, or it is refused. Opus subagents and forks are refused. |
| `lite` | Same roles. A call with no model is completed by a hook. Opus subagent only with an `Opus-reason:` line. Gates recommended. |
| `full` | Adds the reviewer role. Gates required for changes, and one independent review pass for changes that matter. |

### 3. Build the proposal

Setting changes:

- `"model": "opus"` so the session starts on Opus. Say that a model picked in the app or with `/model` overrides this setting.
- `"env": {"MODEL_ROUTING_MODE": "<chosen mode>"}`, merged into the existing `env` object key by key.

File change:

- Copy `templates/Explore.md` from this plugin to `~/.claude/agents/Explore.md`, so the built-in Explore search agent runs on Haiku. The plugin root is two levels above this SKILL.md (this skill's base directory, then `../..`). If `~/.claude/agents/Explore.md` already exists, show it, and only replace it if the user says so, after copying it to `Explore.md.bak`.

If a key already has a different value, show it as a change from old to new, and let the user keep the old value.

### 4. Show the diff and ask

Show the exact diff of `settings.json` (old lines with `-`, new lines with `+`), and, if applicable, the new `Explore.md` path. State what will be backed up. Then ask for confirmation. Accept a partial yes (for example settings only, or Explore only). If the answer is not a clear yes, write nothing.

### 5. Write

Only after a clear yes:

1. Create `~/.claude/` and `~/.claude/agents/` if missing.
2. Back up `settings.json` (if it exists) as described in the hard rules.
3. Write the merged `settings.json`, formatted as before (2-space indent), keeping every other key.
4. Copy `Explore.md` if approved.
5. Re-read what you wrote and confirm it parses and contains the new keys.

### 6. Tell the user

- Start a new session for the settings to take effect. Hooks and env are read at session start.
- A model chosen in the app UI or with `/model` overrides the `model` setting. This plugin cannot change the model of a running session.
- How to undo, below.

## Undo

- Settings: restore the backup (`~/.claude/settings.json.bak`, or the backup name given at setup), or delete only the keys that were added (`model`, `env.MODEL_ROUTING_MODE`). Restoring the backup also discards any settings changed after setup, so prefer deleting the two keys.
- Explore agent: delete `~/.claude/agents/Explore.md` (or restore `Explore.md.bak`). The built-in Explore returns.
- Mode: change `MODEL_ROUTING_MODE` to `padrao`, `lite` or `full` at any time, then start a new session.
- Disable only the guard or the session rule: set `MODEL_ROUTING_GUARD=0` or `MODEL_ROUTING_INJECT=0` in `env`.
- Remove everything: `/plugin uninstall model-routing@rafacidral-plugins`.
