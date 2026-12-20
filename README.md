# XadrezIA — macOS Chess.app MCP Server & AI Arena

> Read this in [Português (PT-BR)](README.pt-BR.md).

A local **Model Context Protocol (MCP)** server and **AI-vs-AI Arena** in Python that controls Apple's native `/System/Applications/Chess.app` directly through the **macOS Accessibility API (`AXUIElement` / `CGEvent`)** — **no screenshots, no OCR, and no fixed screen coordinates**.

![Claude vs. Antigravity CLI playing live on macOS Chess.app](assets/demo.gif)

*Live Open Sicilian (`1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6`) played by Claude (White) vs. Antigravity CLI (Black) directly on `/System/Applications/Chess.app` using native `AXPress` (5x timelapse).*

## Why?

Most desktop AI agents rely on taking screenshots, running vision models, and clicking brittle pixel coordinates. Apple's built-in `Chess.app` exposes all 64 squares natively in its Accessibility tree (`AXButton` elements with localized labels like `"white pawn, e2"` / `"peão branco, e2"` and native `AXPress` actions).

By reading the accessibility tree directly and validating moves with `python-chess`, any LLM can:
- Read the exact board state as **FEN** and **ASCII** in milliseconds (zero vision tokens).
- Validate UCI moves against `python-chess` before touching the UI.
- Execute moves via native `AXPress` (with automatic fallback to dynamic `CGEvent` clicks) and **confirm the board actually changed** in a closed loop.
- Play **AI vs. Human**, **AI vs. macOS native engine (`sjeng`)**, or **AI vs. AI** (e.g., Claude vs. Gemini / Antigravity CLI) live on the 3D macOS board.

## Architecture

| File | Role |
| --- | --- |
| [`inspect_chess.py`](inspect_chess.py) | Diagnostic CLI: checks macOS Accessibility permissions (TCC) and dumps the live `AXUIElement` tree of `Chess.app`. |
| [`accessibility.py`](accessibility.py) | macOS bridge: dynamically reads all 64 squares (`AXPosition`, `AXSize`, `AXDescription`), focuses the window, detects active sheets, and executes moves (`AXPress` → `CGEvent` fallback). |
| [`board_state.py`](board_state.py) | Pure-Python parser (EN & PT-BR) → `chess.Board` / FEN, turn detection from window title, castling inference, and UCI legality validation. |
| [`server.py`](server.py) | Official `FastMCP` (`stdio`) server exposing 4 closed-loop tools. |
| [`arena.py`](arena.py) | Live **AI vs. AI** orchestrator for running CLI matches (e.g., `claude` vs. `gemini` / `agy`) directly on `Chess.app`. |
| [`tests/`](tests/) | Unit tests (`pytest`) for label parsing, legality validation, and move extraction — no `Chess.app` required. |

## Setup

**Requirements:** macOS with `/System/Applications/Chess.app`, Python 3.11+, and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/dairan/XadrezIA.git
cd XadrezIA
uv sync
```

### 1. Grant macOS Accessibility Permission (TCC)

1. Open **System Settings → Privacy & Security → Accessibility**.
2. Enable the host app running the MCP server or CLI (e.g., Terminal, Ghostty, iTerm2, Claude Desktop, Cursor, or Antigravity).
3. Verify with the diagnostic script:

```bash
uv run python inspect_chess.py
```

### 2. Connect to an MCP Client

Add to your MCP client configuration (Claude Desktop, Cursor, Antigravity, etc.):

```json
{
  "mcpServers": {
    "xadrez-ia": {
      "command": "uv",
      "args": [
        "--directory",
        "/ABSOLUTE/PATH/TO/XadrezIA",
        "run",
        "python",
        "server.py"
      ]
    }
  }
}
```

Or register via Claude Code CLI:

```bash
claude mcp add xadrez-ia -- uv --directory /ABSOLUTE/PATH/TO/XadrezIA run python server.py
```

## MCP Tools

| Tool | Description |
| --- | --- |
| `get_board_state(turn="auto")` | Reads the 64 squares from `Chess.app` and returns ASCII board, FEN, auto-detected turn from window title, legal UCI moves, and check/checkmate status. |
| `make_move(move_uci, turn="auto")` | Validates the UCI move with `python-chess`, executes via `AXPress` (falling back to `CGEvent` if needed), waits for animation, and re-reads all 64 squares to confirm the change. |
| `wait_for_opponent_move(timeout_seconds=30)` | Polls every `0.5s` until any of the 64 squares changes, then returns the diff and updated board state. |
| `inspect_raw_squares()` | Debug tool returning raw labels, bounding boxes, calculated centers, and supported AX actions for all 64 squares. |

## Playing Modes

### AI vs. macOS Engine (`sjeng`)
1. Open `Chess.app` and start a **Human vs. Computer** game.
2. Prompt your MCP-connected AI:
   > *"Take my seat playing White in Chess.app. Call `get_board_state()`, pick the best move, execute it with `make_move()`, then call `wait_for_opponent_move()` and keep playing."*

### AI vs. Human
1. Start a **Human vs. Human** game in `Chess.app`.
2. Play your moves directly in the window while the AI waits via `wait_for_opponent_move()` and responds via `make_move()`.

### AI vs. AI Arena (`arena.py`)
1. Start a **Human vs. Human** game in `Chess.app`.
2. Run a live match between two AI CLIs (automatic fallback to `agy` if a provider lacks auth/credits):

```bash
uv run python arena.py --white claude --black gemini --fallback agy --max-plies 40
```

## Pawn Promotion & Troubleshooting

- **Pawn promotion:** `Chess.app` auto-promotes to Queen by default (or displays an `AXSheet` depending on preferences). If an `AXSheet` is detected after a move, `make_move` sets `has_active_sheet: true` and returns an explicit warning.
- **`Chess.app` closed or minimized:** tools return actionable error messages instead of silently failing.
- **Accessibility denied:** `AXIsProcessTrusted()` fails fast with exact instructions for System Settings.

## Security & Privacy

- **Local-only (`stdio`):** the MCP server opens no network ports and makes no outbound requests.
- **Scoped to `Chess.app`:** Accessibility queries (`AXUIElement`) and clicks (`AXPress` / `CGEvent`) only target the `com.apple.Chess` bundle.
- **Zero screenshots:** no screen capture or OCR is ever taken or transmitted to any model — only structured text (FEN / square labels).

## Tests

```bash
uv run pytest -v
```

## License

[MIT](LICENSE)
