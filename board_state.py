"""Parser de rótulos de acessibilidade (PT-BR e EN) e validação com python-chess.

Este módulo não depende de APIs do macOS e pode ser testado de forma isolada.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Literal

import chess

Turn = Literal["w", "b"]

# Dicionário configurável (normalizado: minúsculas, sem acentos, espaços simples).
# Cobre exatamente os rótulos do macOS Chess.app em PT-BR (confirmados via
# inspect_chess.py) e em Inglês, além de sinônimos comuns (ex.: "dama").
PIECE_ALIASES: dict[str, tuple[chess.PieceType, chess.Color]] = {
    # Português (PT-BR) — Brancas
    "peao branco": (chess.PAWN, chess.WHITE),
    "torre branca": (chess.ROOK, chess.WHITE),
    "torre branco": (chess.ROOK, chess.WHITE),
    "cavalo branco": (chess.KNIGHT, chess.WHITE),
    "bispo branco": (chess.BISHOP, chess.WHITE),
    "rainha branca": (chess.QUEEN, chess.WHITE),
    "rainha branco": (chess.QUEEN, chess.WHITE),
    "dama branca": (chess.QUEEN, chess.WHITE),
    "dama branco": (chess.QUEEN, chess.WHITE),
    "rei branco": (chess.KING, chess.WHITE),
    # Português (PT-BR) — Pretas
    "peao preto": (chess.PAWN, chess.BLACK),
    "peao negro": (chess.PAWN, chess.BLACK),
    "torre preta": (chess.ROOK, chess.BLACK),
    "torre preto": (chess.ROOK, chess.BLACK),
    "torre negra": (chess.ROOK, chess.BLACK),
    "cavalo preto": (chess.KNIGHT, chess.BLACK),
    "cavalo negro": (chess.KNIGHT, chess.BLACK),
    "bispo preto": (chess.BISHOP, chess.BLACK),
    "bispo negro": (chess.BISHOP, chess.BLACK),
    "rainha preta": (chess.QUEEN, chess.BLACK),
    "rainha preto": (chess.QUEEN, chess.BLACK),
    "rainha negra": (chess.QUEEN, chess.BLACK),
    "dama preta": (chess.QUEEN, chess.BLACK),
    "dama negra": (chess.QUEEN, chess.BLACK),
    "rei preto": (chess.KING, chess.BLACK),
    "rei negro": (chess.KING, chess.BLACK),
    # Inglês (EN) — White
    "white pawn": (chess.PAWN, chess.WHITE),
    "white rook": (chess.ROOK, chess.WHITE),
    "white knight": (chess.KNIGHT, chess.WHITE),
    "white bishop": (chess.BISHOP, chess.WHITE),
    "white queen": (chess.QUEEN, chess.WHITE),
    "white king": (chess.KING, chess.WHITE),
    # Inglês (EN) — Black
    "black pawn": (chess.PAWN, chess.BLACK),
    "black rook": (chess.ROOK, chess.BLACK),
    "black knight": (chess.KNIGHT, chess.BLACK),
    "black bishop": (chess.BISHOP, chess.BLACK),
    "black queen": (chess.QUEEN, chess.BLACK),
    "black king": (chess.KING, chess.BLACK),
}

EMPTY_ALIASES: frozenset[str] = frozenset(
    {
        "",
        "empty",
        "empty square",
        "vazia",
        "vazio",
        "casa vazia",
    }
)

_SQUARE_RE = re.compile(r"^[a-h][1-8]$")


class BoardParseError(ValueError):
    """Erro ao converter os rótulos da árvore de acessibilidade em tabuleiro."""


class IllegalMoveError(ValueError):
    """Erro disparado quando um lance UCI é inválido ou ilegal na posição atual."""

    def __init__(self, message: str, legal_moves: list[str]) -> None:
        super().__init__(message)
        self.legal_moves = legal_moves


def normalize_text(text: str) -> str:
    """Remove acentos, normaliza espaços e converte para minúsculas."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(without_accents.split())


def parse_square_label(
    label: str,
    piece_aliases: Mapping[str, tuple[chess.PieceType, chess.Color]] = PIECE_ALIASES,
) -> tuple[str, chess.Piece | None]:
    """Converte um rótulo AX em `(nome_da_casa, chess.Piece | None)`.

    Exemplos aceitos:
      - `"peão branco, e2"` -> `("e2", Piece(PAWN, WHITE))`
      - `"white queen, d1"` -> `("d1", Piece(QUEEN, WHITE))`
      - `"e4"`              -> `("e4", None)`
      - `"empty, e4"`       -> `("e4", None)`
    """
    raw = label.strip()
    if not raw:
        raise BoardParseError("Rótulo de casa vazio.")

    if "," in raw:
        piece_part, square_part = raw.rsplit(",", 1)
        square = square_part.strip().lower()
        piece_key = normalize_text(piece_part)
    else:
        square = raw.lower()
        piece_key = ""

    if not _SQUARE_RE.match(square):
        raise BoardParseError(
            f"Coordenada algébrica inválida no rótulo {label!r} (extraído: {square!r})."
        )

    if piece_key in EMPTY_ALIASES:
        return (square, None)

    mapped = piece_aliases.get(piece_key)
    if mapped is None:
        raise BoardParseError(
            f"Peça não reconhecida no rótulo {label!r} (chave normalizada: {piece_key!r}). "
            "Ajuste PIECE_ALIASES em board_state.py caso seu macOS use outro idioma."
        )

    piece_type, color = mapped
    return (square, chess.Piece(piece_type, color))


def infer_castling_rights(board: chess.Board) -> str:
    """Infere direitos de roque plausíveis a partir das casas iniciais de rei/torres.

    Como a leitura da árvore AX é instantânea (sem histórico de lances), assumimos
    direito de roque quando rei e torre ainda ocupam suas casas originais.
    """
    rights: list[str] = []
    if board.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE):
        if board.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights.append("K")
        if board.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights.append("Q")
    if board.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK):
        if board.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights.append("k")
        if board.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights.append("q")
    return "".join(rights) or "-"


def normalize_turn(turn: str) -> Turn:
    """Valida e normaliza o parâmetro de turno (`'w'` ou `'b'`)."""
    t = turn.strip().lower()
    if t in ("w", "white", "brancas", "branco"):
        return "w"
    if t in ("b", "black", "pretas", "preto"):
        return "b"
    raise ValueError(f"Turno inválido: {turn!r}. Use 'w' (brancas) ou 'b' (pretas).")


def detect_turn_from_window_title(window_title: str) -> Turn | None:
    """Tenta detectar de quem é a vez pelo título da janela do Chess.app."""
    norm = normalize_text(window_title)
    if any(
        hint in norm
        for hint in ("vez das pecas brancas", "white's move", "whites move")
    ):
        return "w"
    if any(
        hint in norm
        for hint in ("vez das pecas pretas", "black's move", "blacks move")
    ):
        return "b"
    return None


def build_board_from_labels(
    labels: Iterable[str] | Mapping[str, str],
    turn: str = "w",
    piece_aliases: Mapping[str, tuple[chess.PieceType, chess.Color]] = PIECE_ALIASES,
) -> chess.Board:
    """Constrói um `chess.Board` completo a partir dos 64 rótulos lidos da UI."""
    normalized_turn = normalize_turn(turn)
    raw_items = labels.values() if isinstance(labels, Mapping) else labels

    parsed_squares: dict[str, chess.Piece | None] = {}
    for label in raw_items:
        sq, piece = parse_square_label(label, piece_aliases=piece_aliases)
        if sq in parsed_squares:
            raise BoardParseError(f"Casa duplicada nos rótulos recebidos: {sq!r}.")
        parsed_squares[sq] = piece

    if len(parsed_squares) != 64:
        missing = sorted(
            {chess.square_name(sq) for sq in chess.SQUARES} - set(parsed_squares)
        )
        raise BoardParseError(
            f"Esperadas 64 casas, recebidas {len(parsed_squares)}. "
            f"Casas ausentes (amostra): {missing[:8]}."
        )

    board = chess.Board.empty()
    for sq_name, piece in parsed_squares.items():
        if piece is not None:
            board.set_piece_at(chess.parse_square(sq_name), piece)

    board.turn = chess.WHITE if normalized_turn == "w" else chess.BLACK
    board.set_castling_fen(infer_castling_rights(board))
    board.ep_square = None
    board.halfmove_clock = 0
    board.fullmove_number = 1
    return board


def format_ascii_board(board: chess.Board) -> str:
    """Formata o tabuleiro em ASCII com coordenadas de linhas (8..1) e colunas (a..h)."""
    rows = str(board).splitlines()
    lines = [f"{8 - idx} | {row}" for idx, row in enumerate(rows)]
    lines.append("  +----------------")
    lines.append("    a b c d e f g h")
    return "\n".join(lines)


def get_legal_moves_uci(board: chess.Board) -> list[str]:
    """Retorna todos os lances legais no formato UCI ordenados alfabeticamente."""
    return sorted(move.uci() for move in board.legal_moves)


def validate_move_uci(board: chess.Board, move_uci: str) -> chess.Move:
    """Valida um lance UCI contra o tabuleiro atual; lança IllegalMoveError se ilegal."""
    legal = get_legal_moves_uci(board)
    cleaned = move_uci.strip().lower()

    try:
        move = chess.Move.from_uci(cleaned)
    except ValueError as exc:
        raise IllegalMoveError(
            f"Formato UCI inválido: {move_uci!r}. Exemplos válidos: 'e2e4', 'g1f3', 'e7e8q'.",
            legal_moves=legal,
        ) from exc

    if move not in board.legal_moves:
        side = "brancas (w)" if board.turn == chess.WHITE else "pretas (b)"
        raise IllegalMoveError(
            f"Lance ilegal para as {side}: {cleaned!r}. "
            f"Lances legais disponíveis ({len(legal)}): {', '.join(legal)}",
            legal_moves=legal,
        )

    return move


def board_diff(
    before: Mapping[str, str], after: Mapping[str, str]
) -> dict[str, dict[str, str]]:
    """Retorna as casas cujos rótulos mudaram entre duas leituras."""
    changed: dict[str, dict[str, str]] = {}
    for sq in sorted(set(before) | set(after)):
        old_val = before.get(sq, "")
        new_val = after.get(sq, "")
        if old_val != new_val:
            changed[sq] = {"before": old_val, "after": new_val}
    return changed
