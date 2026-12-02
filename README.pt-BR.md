# claude-plugins

Plugins do Claude Code focados em gastar menos tokens sem perder qualidade.

[English](README.md) | Português (Brasil)

## Plugins

| Plugin | O que faz |
|---|---|
| [model-routing](plugins/model-routing) | O Opus orquestra, o Sonnet e o Haiku executam, scripts antes de IA. Uma regra de sessão, três papéis de subagente (collector, executor, reviewer), um guarda que mantém os subagentes fora do Opus e um relatório sob demanda de tokens por modelo e papel. |
| [context-budget](plugins/context-budget) | Mantém leituras grandes fora do contexto: um guarda pede uma leitura filtrada antes de um arquivo ou log grande ser carregado, e um relatório sob demanda mostra o que mais enche o contexto e quais documentos locais são usados ou nunca lidos. |

## Instalação

Adicione o marketplace e instale um plugin dele:

```
/plugin marketplace add rafacidral/claude-plugins
/plugin install model-routing@rafacidral-plugins
```

Depois rode a skill de setup do plugin (`/model-routing:setup`). Ela mostra a alteração exata nas suas configurações, faz backup e só grava depois da sua confirmação.

Veja o [README do model-routing](plugins/model-routing/README.md) (em inglês) para modos, configuração, o relatório de custo e a desinstalação.

## Licença

MIT. Veja [LICENSE](LICENSE).
