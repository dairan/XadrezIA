"""Testes unitários para o parser de rótulos (PT-BR / EN) e validação de lances."""

from __future__ import annotations

import chess
import pytest

from board_state import (
    BoardParseError,
    IllegalMoveError,
    board_diff,
    build_board_from_labels,
    detect_turn_from_window_title,
    format_ascii_board,
    get_legal_moves_uci,
    parse_square_label,
    validate_move_uci,
)

STARTING_FEN_W = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
STARTING_FEN_B = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1"


def _make_starting_labels_pt_br() -> list[str]:
    """Gera os 64 rótulos exatamente no formato retornado pelo Chess.app em PT-BR."""
    rank1 = [
        "torre branca, a1",
        "cavalo branco, b1",
        "bispo branco, c1",
        "rainha branca, d1",
        "rei branco, e1",
        "bispo branco, f1",
        "cavalo branco, g1",
        "torre branca, h1",
    ]
    rank2 = [f"peão branco, {f}2" for f in "abcdefgh"]
    empty = [f"{f}{r}" for r in range(3, 7) for f in "abcdefgh"]
    rank7 = [f"peão preto, {f}7" for f in "abcdefgh"]
    rank8 = [
        "torre preta, a8",
        "cavalo preto, b8",
        "bispo preto, c8",
        "rainha preta, d8",
        "rei preto, e8",
        "bispo preto, f8",
        "cavalo preto, g8",
        "torre preta, h8",
    ]
    return rank1 + rank2 + empty + rank7 + rank8


def _make_starting_labels_en(*, explicit_empty: bool = False) -> list[str]:
    """Gera os 64 rótulos no formato do Chess.app em Inglês."""
    rank1 = [
        "white rook, a1",
        "white knight, b1",
        "white bishop, c1",
        "white queen, d1",
        "white king, e1",
        "white bishop, f1",
        "white knight, g1",
        "white rook, h1",
    ]
    rank2 = [f"white pawn, {f}2" for f in "abcdefgh"]
    empty = [
        f"empty, {f}{r}" if explicit_empty else f"{f}{r}"
        for r in range(3, 7)
        for f in "abcdefgh"
    ]
    rank7 = [f"black pawn, {f}7" for f in "abcdefgh"]
    rank8 = [
        "black rook, a8",
        "black knight, b8",
        "black bishop, c8",
        "black queen, d8",
        "black king, e8",
        "black bishop, f8",
        "black knight, g8",
        "black rook, h8",
    ]
    return rank1 + rank2 + empty + rank7 + rank8


def test_parse_starting_board_pt_br_to_fen() -> None:
    board = build_board_from_labels(_make_starting_labels_pt_br(), turn="w")
    assert board.fen() == STARTING_FEN_W
    assert len(get_legal_moves_uci(board)) == 20
    assert "e2e4" in get_legal_moves_uci(board)


def test_parse_starting_board_en_to_fen() -> None:
    board = build_board_from_labels(_make_starting_labels_en(), turn="b")
    assert board.fen() == STARTING_FEN_B


def test_parse_starting_board_en_with_explicit_empty_prefix() -> None:
    board = build_board_from_labels(
        _make_starting_labels_en(explicit_empty=True), turn="w"
    )
    assert board.fen() == STARTING_FEN_W


def test_parse_dama_synonym_and_accents() -> None:
    sq, piece = parse_square_label("Dama Branca, d1")
    assert sq == "d1"
    assert piece == chess.Piece(chess.QUEEN, chess.WHITE)

    sq2, piece2 = parse_square_label("peao preto, e7")
    assert sq2 == "e7"
    assert piece2 == chess.Piece(chess.PAWN, chess.BLACK)


def test_castling_rights_inferred_and_revoked_when_king_moves() -> None:
    labels = {
        label.rsplit(",", 1)[-1].strip(): label
        for label in _make_starting_labels_pt_br()
    }
    # Move o rei branco de e1 para e2 (substituindo o peão)
    labels["e1"] = "e1"
    labels["e2"] = "rei branco, e2"

    board = build_board_from_labels(labels, turn="w")
    assert board.castling_xfen() == "kq"


def test_validate_move_accepts_legal_and_rejects_illegal() -> None:
    board = build_board_from_labels(_make_starting_labels_pt_br(), turn="w")

    move = validate_move_uci(board, "e2e4")
    assert move == chess.Move.from_uci("e2e4")

    with pytest.raises(IllegalMoveError) as exc_info:
        validate_move_uci(board, "e2e5")
    assert "e2e4" in exc_info.value.legal_moves
    assert len(exc_info.value.legal_moves) == 20

    with pytest.raises(IllegalMoveError):
        validate_move_uci(board, "invalid-uci")


def test_missing_or_duplicate_squares_raise_parse_error() -> None:
    labels = _make_starting_labels_pt_br()

    with pytest.raises(BoardParseError, match="Esperadas 64 casas"):
        build_board_from_labels(labels[:-1], turn="w")

    duplicated = labels[:-1] + [labels[0]]
    with pytest.raises(BoardParseError, match="Casa duplicada"):
        build_board_from_labels(duplicated, turn="w")


def test_unknown_piece_or_invalid_square_raises_parse_error() -> None:
    with pytest.raises(BoardParseError, match="Peça não reconhecida"):
        parse_square_label("elefante azul, e4")

    with pytest.raises(BoardParseError, match="Coordenada algébrica inválida"):
        parse_square_label("peão branco, z9")


def test_detect_turn_from_window_title() -> None:
    assert (
        detect_turn_from_window_title(
            "Partida 1 | Humano - Computador   (Vez das Peças Brancas)"
        )
        == "w"
    )
    assert (
        detect_turn_from_window_title(
            "Partida 1 | Humano - Computador   (Vez das Peças Pretas)"
        )
        == "b"
    )
    assert detect_turn_from_window_title("Game 1 | Human - Computer (White's Move)") == "w"
    assert detect_turn_from_window_title("Game 1 | Human - Computer (Black's Move)") == "b"
    assert detect_turn_from_window_title("Partida 1") is None


def test_board_diff_and_ascii_formatting() -> None:
    before = {"e2": "peão branco, e2", "e4": "e4"}
    after = {"e2": "e2", "e4": "peão branco, e4"}

    diff = board_diff(before, after)
    assert diff == {
        "e2": {"before": "peão branco, e2", "after": "e2"},
        "e4": {"before": "e4", "after": "peão branco, e4"},
    }
    assert board_diff(before, before) == {}

    board = build_board_from_labels(_make_starting_labels_pt_br(), turn="w")
    ascii_out = format_ascii_board(board)
    assert "8 | r n b q k b n r" in ascii_out
    assert "a b c d e f g h" in ascii_out
