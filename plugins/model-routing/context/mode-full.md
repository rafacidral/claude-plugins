## Mode: full

- Roles in use: `collector`, `executor` and `reviewer`.
- An Agent call with no model is completed by a hook (Haiku for read-only built-in agents, Sonnet otherwise). Still name the model yourself.
- Opus as a subagent is refused unless the prompt has a line `Opus-reason: <why>`. Use it only for a hard task with a small context, where doing it yourself in a long session would cost more.
- Required: every handoff that changes something ends with gates, one per outcome: `G<n> <outcome> - CHECK: <command> - EXPECT: <result>`. Run the gates yourself, together with your next step, before you trust the report.
- Changes that matter (code, configuration, anything to be published) get one `model-routing:reviewer` pass. It sees only the spec and the result, never your reasoning. At most two review rounds, each with a fresh reviewer.
