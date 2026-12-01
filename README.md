# claude-plugins

Claude Code plugins focused on spending fewer tokens without losing quality.

English | [Português (Brasil)](README.pt-BR.md)

## Plugins

| Plugin | What it does |
|---|---|
| [model-routing](plugins/model-routing) | Opus orchestrates, Sonnet and Haiku execute, scripts before AI. A session rule, three subagent roles (collector, executor, reviewer), a guard that keeps subagents off Opus, and an on-demand report of tokens by model and role. |

## Install

Add the marketplace, then install a plugin from it:

```
/plugin marketplace add rafacidral/claude-plugins
/plugin install model-routing@rafacidral-plugins
```

Then run the plugin's setup skill (`/model-routing:setup`). It shows the exact change to your settings, backs them up, and writes only after you confirm.

See the [model-routing README](plugins/model-routing/README.md) for modes, configuration, the cost report and uninstall.

## License

MIT. See [LICENSE](LICENSE).
