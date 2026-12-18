#!/usr/bin/env python3
"""Servidor MCP local para controlar o /System/Applications/Chess.app no macOS.

Transporte: stdio (FastMCP).
"""

from __future__ import annotations

import time
from typing import Any

import chess
from mcp.server.fastmcp import FastMCP

from accessibility import (
    BoardSnapshot,
    ChessAccessibilityError,
    execute_move,
    read_board_snapshot,
)
from board_state import (
    BoardParseError,
    IllegalMoveError,
    board_diff,
    build_board_from_labels,
    detect_turn_from_window_title,
    format_ascii_board,
    get_legal_moves_uci,
    normalize_turn,
    validate_move_uci,
)

mcp = FastMCP("xadrez-ia-mcp")


def _resolve_turn(snapshot: BoardSnapshot, turn: str) -> str:
    if turn.strip().lower() == "auto":
        return detect_turn_from_window_title(snapshot.window_title) or "w"
    return normalize_turn(turn)


def _serialize_board_state(snapshot: BoardSnapshot, turn: str) -> dict[str, Any]:
    normalized_turn = _resolve_turn(snapshot, turn)
    board = build_board_from_labels(snapshot.raw_labels, turn=normalized_turn)
    detected_turn = detect_turn_from_window_title(snapshot.window_title)

    occupied = {
        sq: label for sq, label in snapshot.raw_labels.items() if "," in label
    }

    return {
        "ok": True,
        "window_title": snapshot.window_title,
        "turn": normalized_turn,
        "detected_turn_from_title": detected_turn,
        "fen": board.fen(),
        "ascii_board": format_ascii_board(board),
        "legal_moves": get_legal_moves_uci(board),
        "is_check": board.is_check(),
        "is_checkmate": board.is_checkmate(),
        "is_stalemate": board.is_stalemate(),
        "has_active_sheet": snapshot.has_active_sheet,
        "occupied_squares": occupied,
    }


@mcp.tool()
def get_board_state(turn: str = "auto") -> dict[str, Any]:
    """Lê o estado atual do tabuleiro diretamente do Chess.app via Acessibilidade.

    Args:
        turn: Lado que tem a vez de jogar — 'auto' (detecta pelo título da janela,
            fallback 'w'), 'w' (brancas) ou 'b' (pretas).

    Returns:
        Dicionário com o tabuleiro em ASCII, notação FEN, lista de lances legais
        em UCI, status de xeque/xeque-mate, título da janela e resumo das casas
        ocupadas.
    """
    try:
        snapshot = read_board_snapshot()
        return _serialize_board_state(snapshot, turn=turn)
    except (ChessAccessibilityError, BoardParseError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def make_move(
    move_uci: str,
    turn: str = "auto",
    step_delay: float = 0.25,
    post_move_delay: float = 0.8,
) -> dict[str, Any]:
    """Valida um lance UCI com python-chess, executa na UI do Chess.app e confirma a mudança.

    Executa validação em malha fechada:
      1. Lê o tabuleiro atual e valida se `move_uci` é legal para `turn`.
      2. Executa o movimento via `AXPress` (com fallback automático para `CGEvent`
         nas coordenadas dinâmicas caso `AXPress` não mova a peça).
      3. Aguarda a animação e relê as 64 casas para confirmar que o tabuleiro mudou.

    Args:
        move_uci: Lance no formato UCI (ex.: 'e2e4', 'g1f3', 'e1g1', 'e7e8q').
        turn: Lado que está jogando — 'auto' (detecta pelo título da janela,
            fallback 'w'), 'w' (brancas) ou 'b' (pretas).
        step_delay: Atraso em segundos entre selecionar origem e destino (padrão: 0.25).
        post_move_delay: Atraso em segundos após o lance para animação do app (padrão: 0.8).

    Returns:
        Novo estado do tabuleiro com `confirmed=True` e `changed_squares`, ou
        erro explicativo (incluindo `legal_moves` quando o lance for ilegal).
    """
    try:
        before_snapshot = read_board_snapshot()
        normalized_turn = _resolve_turn(before_snapshot, turn)
        board = build_board_from_labels(
            before_snapshot.raw_labels, turn=normalized_turn
        )
        move = validate_move_uci(board, move_uci)

        from_sq = chess.square_name(move.from_square)
        to_sq = chess.square_name(move.to_square)

        used_method = execute_move(
            from_sq,
            to_sq,
            method="auto",
            step_delay=step_delay,
            post_move_delay=post_move_delay,
        )

        after_snapshot = read_board_snapshot()
        diff = board_diff(before_snapshot.raw_labels, after_snapshot.raw_labels)

        # Se AXPress retornou sucesso mas o tabuleiro não mudou, tenta fallback CGEvent click
        if not diff and used_method == "ax_press":
            used_method = execute_move(
                from_sq,
                to_sq,
                method="cgevent_click",
                step_delay=step_delay,
                post_move_delay=post_move_delay,
            )
            after_snapshot = read_board_snapshot()
            diff = board_diff(before_snapshot.raw_labels, after_snapshot.raw_labels)

        if not diff:
            hint = (
                "Verifique se é realmente a vez desse lado no Chess.app "
                f"(título atual: {after_snapshot.window_title!r})."
            )
            if after_snapshot.has_active_sheet:
                hint = (
                    "Há um diálogo/sheet aberto na janela do Chess.app "
                    "(ex.: promoção de peão ou fim de partida)."
                )
            return {
                "ok": False,
                "confirmed": False,
                "move_uci": move.uci(),
                "method_used": used_method,
                "error": f"O lance {move.uci()} foi enviado, mas nenhuma casa mudou no tabuleiro. {hint}",
            }

        next_turn = "b" if normalized_turn == "w" else "w"
        result = _serialize_board_state(after_snapshot, turn=next_turn)
        result.update(
            {
                "confirmed": True,
                "move_uci": move.uci(),
                "method_used": used_method,
                "changed_squares": diff,
            }
        )
        if move.promotion is not None and after_snapshot.has_active_sheet:
            result["warning"] = (
                "Um diálogo de promoção pode estar aberto no Chess.app; "
                "verifique a peça promovida na janela."
            )
        return result

    except IllegalMoveError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "legal_moves": exc.legal_moves,
        }
    except (ChessAccessibilityError, BoardParseError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def wait_for_opponent_move(
    timeout_seconds: int = 30,
    poll_interval: float = 0.5,
) -> dict[str, Any]:
    """Aguarda até detectar uma mudança no estado das 64 casas do Chess.app.

    Útil para esperar o lance de um jogador humano ou da engine nativa (sjeng)
    do macOS sem gastar chamadas repetidas de LLM.

    Args:
        timeout_seconds: Tempo máximo de espera em segundos (padrão: 30).
        poll_interval: Intervalo de polling em segundos (padrão: 0.5).

    Returns:
        Novo estado do tabuleiro e `changed_squares` assim que o oponente jogar,
        ou `timed_out=True` se o tempo limite expirar sem mudanças.
    """
    if timeout_seconds <= 0:
        return {"ok": False, "error": "timeout_seconds deve ser maior que 0."}
    if poll_interval <= 0:
        return {"ok": False, "error": "poll_interval deve ser maior que 0."}

    try:
        baseline = read_board_snapshot()
        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:
            time.sleep(poll_interval)
            current = read_board_snapshot()
            diff = board_diff(baseline.raw_labels, current.raw_labels)
            if diff:
                # Pequena espera para a animação da peça terminar completamente
                time.sleep(0.4)
                settled = read_board_snapshot()
                settled_diff = board_diff(baseline.raw_labels, settled.raw_labels)
                detected_turn = detect_turn_from_window_title(settled.window_title) or "w"
                result = _serialize_board_state(settled, turn=detected_turn)
                result.update(
                    {
                        "moved": True,
                        "timed_out": False,
                        "changed_squares": settled_diff,
                    }
                )
                return result

        return {
            "ok": True,
            "moved": False,
            "timed_out": True,
            "window_title": baseline.window_title,
            "message": f"Nenhuma mudança detectada no tabuleiro após {timeout_seconds}s.",
        }
    except (ChessAccessibilityError, BoardParseError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def inspect_raw_squares() -> dict[str, Any]:
    """Ferramenta de debug: devolve os rótulos crus e coordenadas AX das 64 casas."""
    try:
        snapshot = read_board_snapshot()
        return {
            "ok": True,
            "window_title": snapshot.window_title,
            "square_count": len(snapshot.squares),
            "has_active_sheet": snapshot.has_active_sheet,
            "raw_labels": snapshot.raw_labels,
            "squares": {
                sq: el.to_debug_dict() for sq, el in sorted(snapshot.squares.items())
            },
        }
    except ChessAccessibilityError as exc:
        return {"ok": False, "error": str(exc)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
