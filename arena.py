#!/usr/bin/env python3
"""Arena IA vs. IA ao vivo no /System/Applications/Chess.app.

Orquestra partidas entre CLIs de IA (claude, gemini, agy) usando diretamente
a camada de Acessibilidade (AXUIElement / AXPress) e validação python-chess.

Uso:
    uv run python arena.py --white claude --black agy --max-plies 40
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass

import chess

from accessibility import execute_move, read_board_snapshot
from board_state import (
    board_diff,
    build_board_from_labels,
    format_ascii_board,
    get_legal_moves_uci,
    validate_move_uci,
)

_UCI_RE = re.compile(r"\b([a-h][1-8][a-h][1-8][qrbn]?)\b", re.IGNORECASE)


@dataclass
class PlayerConfig:
    provider: str  # "claude" | "gemini" | "agy"
    fallback: str | None = "agy"
    timeout: int = 90


def _build_prompt(
    board: chess.Board,
    side_label: str,
    history_uci: list[str],
    legal_moves: list[str],
    retry_feedback: str | None = None,
) -> str:
    history_str = " ".join(history_uci) if history_uci else "(início da partida)"
    extra = f"\nATENÇÃO (tentativa anterior inválida): {retry_feedback}\n" if retry_feedback else ""
    return (
        f"Você está jogando uma partida real de xadrez como {side_label}.\n"
        f"Tabuleiro atual:\n{format_ascii_board(board)}\n\n"
        f"FEN: {board.fen()}\n"
        f"Histórico UCI: {history_str}\n"
        f"Lances legais UCI: {', '.join(legal_moves)}\n"
        f"{extra}\n"
        "Escolha o melhor lance estratégico dentre os lances legais acima.\n"
        "Responda EXATAMENTE em 2 linhas:\n"
        "MOVE: <uci>\n"
        "MOTIVO: <explicação curta em 1 frase em português>"
    )


def _run_cli(provider: str, prompt: str, timeout: int) -> tuple[bool, str]:
    if provider == "claude":
        cmd = ["claude", "-p", prompt, "--max-turns", "1"]
    elif provider == "gemini":
        cmd = ["gemini", "-p", prompt]
    elif provider == "agy":
        cmd = ["agy", "-p", prompt, "--disable-slash-commands"]
    else:
        return False, f"Provider desconhecido: {provider}"

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Timeout ({timeout}s) ao chamar {provider}."
    except FileNotFoundError:
        return False, f"CLI '{provider}' não encontrado no PATH."

    combined = (proc.stdout or "").strip()
    if proc.returncode != 0 or not combined:
        err = (proc.stderr or proc.stdout or "").strip()
        return False, f"{provider} falhou (exit={proc.returncode}): {err[-300:]}"

    return True, combined


def _extract_move_and_reason(text: str, legal_moves: list[str]) -> tuple[str | None, str]:
    legal_set = set(legal_moves)
    reason = ""
    chosen: str | None = None

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("MOVE:"):
            match = _UCI_RE.search(stripped)
            if match and match.group(1).lower() in legal_set:
                chosen = match.group(1).lower()
        elif stripped.upper().startswith("MOTIVO:"):
            reason = stripped.split(":", 1)[1].strip()

    if chosen is None:
        for match in _UCI_RE.finditer(text):
            cand = match.group(1).lower()
            if cand in legal_set:
                chosen = cand
                break

    return chosen, reason


def choose_move(
    player: PlayerConfig,
    board: chess.Board,
    side_label: str,
    history_uci: list[str],
) -> tuple[str, str, str]:
    """Consulta o CLI do jogador (com fallback automático se falhar/sem crédito)."""
    legal_moves = get_legal_moves_uci(board)
    provider = player.provider
    feedback: str | None = None

    for attempt in range(1, 4):
        prompt = _build_prompt(board, side_label, history_uci, legal_moves, feedback)
        ok, output = _run_cli(provider, prompt, timeout=player.timeout)
        if not ok:
            print(f"  [aviso] {output}", flush=True)
            if player.fallback and provider != player.fallback:
                print(
                    f"  [fallback] Trocando {provider} -> {player.fallback}...",
                    flush=True,
                )
                provider = player.fallback
                player.provider = player.fallback
                continue
            raise RuntimeError(output)

        uci, reason = _extract_move_and_reason(output, legal_moves)
        if uci is not None:
            return uci, reason, provider

        feedback = (
            f"Sua resposta anterior não continha um lance legal UCI. "
            f"Escolha estritamente um da lista: {', '.join(legal_moves[:15])}..."
        )
        print(f"  [retry {attempt}/3] Resposta sem lance legal de {provider}.", flush=True)

    raise RuntimeError(f"{provider} não retornou um lance legal após 3 tentativas.")


def run_arena(
    white: PlayerConfig,
    black: PlayerConfig,
    max_plies: int = 30,
    step_delay: float = 0.25,
    post_move_delay: float = 0.8,
) -> int:
    history_uci: list[str] = []

    print(
        f"=== Arena XadrezIA: Brancas ({white.provider}) vs. Pretas ({black.provider}) ===",
        flush=True,
    )

    for ply in range(1, max_plies + 1):
        turn = "w" if ply % 2 == 1 else "b"
        player = white if turn == "w" else black
        side_label = "BRANCAS (w)" if turn == "w" else "PRETAS (b)"

        snap_before = read_board_snapshot()
        board = build_board_from_labels(snap_before.raw_labels, turn=turn)

        if board.is_game_over():
            print(f"\nFIM DE PARTIDA: {board.result()} ({board.outcome()})", flush=True)
            return 0

        move_num = (ply + 1) // 2
        print(
            f"\n--- Lance {move_num}{'.' if turn == 'w' else '...'} | {side_label} [{player.provider}] ---",
            flush=True,
        )

        uci, reason, actual_provider = choose_move(player, board, side_label, history_uci)
        move = validate_move_uci(board, uci)
        san = board.san(move)

        from_sq = chess.square_name(move.from_square)
        to_sq = chess.square_name(move.to_square)

        method = execute_move(
            from_sq,
            to_sq,
            method="auto",
            step_delay=step_delay,
            post_move_delay=post_move_delay,
        )
        snap_after = read_board_snapshot()
        diff = board_diff(snap_before.raw_labels, snap_after.raw_labels)

        if not diff and method == "ax_press":
            method = execute_move(
                from_sq,
                to_sq,
                method="cgevent_click",
                step_delay=step_delay,
                post_move_delay=post_move_delay,
            )
            snap_after = read_board_snapshot()
            diff = board_diff(snap_before.raw_labels, snap_after.raw_labels)

        if not diff:
            print(
                f"ERRO: Lance {uci} ({san}) não alterou o tabuleiro no Chess.app "
                f"(título: {snap_after.window_title!r}). "
                "Confirme que a partida aberta está no modo 'Pessoa x Pessoa'.",
                file=sys.stderr,
                flush=True,
            )
            return 1

        history_uci.append(uci)
        print(
            f"Jogou: {san} ({uci}) via {method} [{actual_provider}]"
            + (f" — {reason}" if reason else ""),
            flush=True,
        )

        # Breve pausa visual entre turnos
        time.sleep(0.5)

    print(f"\nLimite de {max_plies} meios-lances atingido. Partida pausada.", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Arena IA vs. IA no macOS Chess.app")
    parser.add_argument("--white", default="claude", choices=["claude", "gemini", "agy"])
    parser.add_argument("--black", default="gemini", choices=["claude", "gemini", "agy"])
    parser.add_argument("--fallback", default="agy", choices=["agy", "claude", "none"])
    parser.add_argument("--max-plies", type=int, default=20)
    args = parser.parse_args()

    fb = None if args.fallback == "none" else args.fallback
    return run_arena(
        white=PlayerConfig(provider=args.white, fallback=fb),
        black=PlayerConfig(provider=args.black, fallback=fb),
        max_plies=args.max_plies,
    )


if __name__ == "__main__":
    raise SystemExit(main())
