"""Testes unitários para o parser de saída do arena.py e extração de casas."""

from __future__ import annotations

from accessibility import extract_square_name
from arena import _extract_move_and_reason


def test_extract_square_name_handles_occupied_and_empty_labels() -> None:
    assert extract_square_name("peão branco, e2") == "e2"
    assert extract_square_name("white queen, d1") == "d1"
    assert extract_square_name("e4") == "e4"
    assert extract_square_name("  H8 ") == "h8"
    assert extract_square_name("ações de documento") is None
    assert extract_square_name("z9") is None


def test_extract_move_and_reason_parses_structured_and_freeform_output() -> None:
    legal = ["e2e4", "d2d4", "g1f3"]

    move, reason = _extract_move_and_reason(
        "MOVE: e2e4\nMOTIVO: Controla o centro imediatamente.", legal
    )
    assert move == "e2e4"
    assert reason == "Controla o centro imediatamente."

    # Fallback para menção de lance legal em texto livre
    move2, reason2 = _extract_move_and_reason("Eu escolho jogar g1f3 agora.", legal)
    assert move2 == "g1f3"
    assert reason2 == ""


def test_extract_move_rejects_illegal_uci() -> None:
    legal = ["e2e4", "d2d4"]
    move, _ = _extract_move_and_reason("MOVE: e2e5\nMOTIVO: Lance ilegal.", legal)
    assert move is None
