# XadrezIA — Servidor MCP e Arena IA para o Chess.app do macOS

> Read this in [English](README.md).

Servidor **MCP (Model Context Protocol)** local e **Arena IA vs. IA** em Python que controla o `/System/Applications/Chess.app` nativo do macOS usando exclusivamente a **API de Acessibilidade (`AXUIElement` / `CGEvent`)** — **sem screenshots, sem OCR e sem coordenadas fixas de tela**.

![Claude vs. Antigravity CLI jogando ao vivo no Chess.app](assets/demo.gif)

*Defesa Siciliana Aberta (`1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6`) jogada ao vivo por Claude (Brancas) vs. Antigravity CLI (Pretas) direto no `/System/Applications/Chess.app` via `AXPress` nativo (timelapse 5x).*

## Por quê?

A maioria dos agentes desktop tira screenshots, passa por modelos de visão e clica em coordenadas frágeis de tela. O `Chess.app` nativo da Apple expõe todas as 64 casas diretamente na árvore de Acessibilidade (`AXButton` com rótulos localizados como `"peão branco, e2"` / `"white pawn, e2"` e ação nativa `AXPress`).

Lendo a árvore de acessibilidade diretamente e validando os lances com `python-chess`, qualquer LLM consegue:
- Ler o estado exato do tabuleiro em **FEN** e **ASCII** em milissegundos (zero tokens de visão).
- Validar lances UCI no `python-chess` antes de tocar na interface.
- Executar movimentos via `AXPress` nativo (com fallback automático para clique `CGEvent` no centro dinâmico) e **confirmar em malha fechada** que a peça realmente se moveu.
- Jogar **IA vs. Humano**, **IA vs. Engine nativa do macOS (`sjeng`)** ou **IA vs. IA** (ex.: Claude vs. Gemini / Antigravity CLI) ao vivo no tabuleiro 3D da Apple.

## Arquitetura

| Arquivo | Papel |
| --- | --- |
| [`inspect_chess.py`](inspect_chess.py) | Diagnóstico: valida permissão TCC de Acessibilidade e imprime a árvore `AXUIElement` do `Chess.app`. |
| [`accessibility.py`](accessibility.py) | Camada macOS: lê as 64 casas dinamicamente (`AXPosition`, `AXSize`, `AXDescription`), foca a janela, detecta sheets ativos e executa lances (`AXPress` → fallback `CGEvent`). |
| [`board_state.py`](board_state.py) | Parser puro em Python (PT-BR e EN) → `chess.Board` / FEN, detecção de turno pelo título da janela, inferência de roque e validação UCI. |
| [`server.py`](server.py) | Servidor `FastMCP` (`stdio`) com 4 tools em malha fechada. |
| [`arena.py`](arena.py) | Orquestrador **IA vs. IA** ao vivo entre CLIs (`claude`, `gemini`, `agy`) direto no `Chess.app`. |
| [`tests/`](tests/) | Testes unitários (`pytest`) sem necessidade do `Chess.app` aberto. |

## Instalação

**Requisitos:** macOS com `/System/Applications/Chess.app`, Python 3.11+ e [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/dairan/XadrezIA.git
cd XadrezIA
uv sync
```

### 1. Permissão de Acessibilidade (TCC)

1. Abra **Ajustes do Sistema → Privacidade e Segurança → Acessibilidade**.
2. Habilite o app que executa o servidor MCP ou CLI (ex.: Terminal, Ghostty, iTerm2, Claude Desktop, Cursor ou Antigravity).
3. Valide com o diagnóstico:

```bash
uv run python inspect_chess.py
```

### 2. Conectar em um Cliente MCP

Adicione ao JSON de `mcpServers` do seu cliente (Claude Desktop, Cursor, Antigravity etc.):

```json
{
  "mcpServers": {
    "xadrez-ia": {
      "command": "uv",
      "args": [
        "--directory",
        "/CAMINHO/ABSOLUTO/PARA/XadrezIA",
        "run",
        "python",
        "server.py"
      ]
    }
  }
}
```

Ou via CLI no Claude Code:

```bash
claude mcp add xadrez-ia -- uv --directory /CAMINHO/ABSOLUTO/PARA/XadrezIA run python server.py
```

## Ferramentas MCP

| Tool | Descrição |
| --- | --- |
| `get_board_state(turn="auto")` | Lê as 64 casas do `Chess.app` e retorna ASCII, FEN, turno detectado automaticamente pelo título da janela, lances legais UCI e status de xeque/mate. |
| `make_move(move_uci, turn="auto")` | Valida o lance no `python-chess`, executa via `AXPress` (com fallback `CGEvent`), aguarda a animação e relê as 64 casas para confirmar a mudança. |
| `wait_for_opponent_move(timeout_seconds=30)` | Faz polling a cada `0.5s` até detectar mudança em alguma das 64 casas e retorna o diff e o novo estado. |
| `inspect_raw_squares()` | Ferramenta de debug com rótulos crus, bounding boxes, centros calculados e ações AX das 64 casas. |

## Modos de Jogo

### IA vs. Engine Nativa do macOS (`sjeng`)
1. No `Chess.app`, crie uma partida **Pessoa x Computador**.
2. Peça ao agente conectado via MCP:
   > *"Assuma meu lugar jogando de Brancas no Chess.app. Chame `get_board_state()`, escolha o melhor lance, execute com `make_move()`, aguarde com `wait_for_opponent_move()` e siga jogando."*

### IA vs. Humano
1. Crie uma partida **Pessoa x Pessoa** no `Chess.app`.
2. Jogue normalmente na janela enquanto a IA aguarda via `wait_for_opponent_move()` e responde com `make_move()`.

### Arena IA vs. IA (`arena.py`)
1. Crie uma partida **Pessoa x Pessoa** no `Chess.app`.
2. Rode uma partida ao vivo entre duas CLIs (com fallback automático para `agy` se faltar auth/crédito em um provider):

```bash
uv run python arena.py --white claude --black gemini --fallback agy --max-plies 40
```

## Promoção de Peão e Troubleshooting

- **Promoção de peão:** por padrão o `Chess.app` promove para Rainha automaticamente (ou abre um `AXSheet` conforme a configuração). Se um `AXSheet` for detectado após o lance, `make_move` devolve `has_active_sheet: true` e um aviso explícito.
- **`Chess.app` fechado ou minimizado:** as tools retornam erros acionáveis.
- **Permissão TCC negada:** `AXIsProcessTrusted()` falha imediatamente com o passo a passo nos Ajustes do Sistema.

## Segurança e Privacidade

- **100% local (`stdio`):** o servidor MCP não abre portas de rede nem faz chamadas externas.
- **Restrito ao `Chess.app`:** consultas de Acessibilidade (`AXUIElement`) e cliques (`AXPress` / `CGEvent`) atuam exclusivamente no bundle `com.apple.Chess`.
- **Zero screenshots:** nenhuma captura de tela ou imagem é gerada ou enviada a modelos — apenas texto estruturado (FEN e rótulos das casas).

## Testes

```bash
uv run pytest -v
```

## Licença

[MIT](LICENSE)
