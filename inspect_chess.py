#!/usr/bin/env python3
"""Script de diagnóstico (Fase 1) para inspecionar a árvore AXUIElement do Chess.app.

Uso:
    uv run python inspect_chess.py
"""

from __future__ import annotations

import subprocess
import sys
import time
from typing import Any

from ApplicationServices import (
    AXIsProcessTrusted,
    AXUIElementCopyActionNames,
    AXUIElementCopyAttributeValue,
    AXUIElementCreateApplication,
    AXValueGetType,
    AXValueGetValue,
    kAXErrorSuccess,
    kAXValueCGPointType,
    kAXValueCGSizeType,
)
from Cocoa import NSDate, NSRunLoop, NSRunningApplication, NSWorkspace

CHESS_APP_PATH = "/System/Applications/Chess.app"
CHESS_BUNDLE_ID = "com.apple.Chess"


def check_accessibility_permission() -> bool:
    """Verifica se o processo atual tem permissão de Acessibilidade (TCC)."""
    if AXIsProcessTrusted():
        return True

    print(
        "ERRO: Permissão de Acessibilidade do macOS não concedida para este terminal/processo.\n"
        "\n"
        "Como habilitar:\n"
        "  1. Abra Ajustes do Sistema -> Privacidade e Segurança -> Acessibilidade.\n"
        "  2. Clique no botão '+' ou ative o toggle para o aplicativo que executa este script\n"
        "     (ex.: Terminal, iTerm2, Ghostty, VS Code, Cursor ou o próprio Python/uv).\n"
        "  3. Se o app já estiver listado e ativo, remova-o ('-') e adicione novamente\n"
        "     caso o binário tenha sido atualizado.\n"
        "  4. Execute novamente: uv run python inspect_chess.py\n",
        file=sys.stderr,
    )
    return False


def find_chess_pid() -> int | None:
    """Localiza o PID do Chess.app via NSRunningApplication / NSWorkspace."""
    by_bundle = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        CHESS_BUNDLE_ID
    )
    if by_bundle and len(by_bundle) > 0:
        return int(by_bundle[0].processIdentifier())

    workspace = NSWorkspace.sharedWorkspace()
    for app in workspace.runningApplications():
        bundle_id = app.bundleIdentifier()
        name = app.localizedName()
        if bundle_id == CHESS_BUNDLE_ID or name in ("Chess", "Xadrez"):
            return int(app.processIdentifier())
    return None


def ensure_chess_running(timeout: float = 10.0) -> int:
    """Garante que o Chess.app esteja rodando e retorna seu PID."""
    pid = find_chess_pid()
    if pid is not None:
        return pid

    print(f"Chess.app não encontrado em execução. Abrindo {CHESS_APP_PATH}...")
    subprocess.Popen(["open", CHESS_APP_PATH])

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        NSRunLoop.currentRunLoop().runUntilDate_(
            NSDate.dateWithTimeIntervalSinceNow_(0.3)
        )
        pid = find_chess_pid()
        if pid is not None:
            # Pequena pausa para a janela principal terminar de inicializar
            time.sleep(1.0)
            return pid

    raise RuntimeError(
        f"Não foi possível localizar o processo do Chess.app após {timeout:.0f}s."
    )


def get_ax_attr(element: Any, attr: str) -> Any:
    """Lê um atributo AXUIElement com tratamento seguro de erro."""
    err, value = AXUIElementCopyAttributeValue(element, attr, None)
    if err != kAXErrorSuccess:
        return None
    return value


def get_ax_actions(element: Any) -> list[str]:
    """Lê as ações suportadas por um elemento AX (ex.: AXPress)."""
    err, actions = AXUIElementCopyActionNames(element, None)
    if err != kAXErrorSuccess or not actions:
        return []
    return [str(a) for a in actions]


def decode_ax_value(value: Any) -> Any:
    """Decodifica AXValueRef (CGPoint / CGSize) para tuplas Python legíveis."""
    if value is None:
        return None
    try:
        val_type = AXValueGetType(value)
        if val_type == kAXValueCGPointType:
            ok, pt = AXValueGetValue(value, kAXValueCGPointType, None)
            if ok:
                return (round(float(pt.x), 1), round(float(pt.y), 1))
        elif val_type == kAXValueCGSizeType:
            ok, sz = AXValueGetValue(value, kAXValueCGSizeType, None)
            if ok:
                return (round(float(sz.width), 1), round(float(sz.height), 1))
    except TypeError:
        pass
    return value


def format_element_line(element: Any, depth: int) -> str:
    """Formata os atributos principais de um AXUIElement para inspeção."""
    indent = "  " * depth
    role = get_ax_attr(element, "AXRole")
    subrole = get_ax_attr(element, "AXSubrole")
    title = get_ax_attr(element, "AXTitle")
    desc = get_ax_attr(element, "AXDescription")
    val = decode_ax_value(get_ax_attr(element, "AXValue"))
    pos = decode_ax_value(get_ax_attr(element, "AXPosition"))
    size = decode_ax_value(get_ax_attr(element, "AXSize"))
    actions = get_ax_actions(element)

    parts = [f"AXRole={role!r}"]
    if subrole is not None:
        parts.append(f"AXSubrole={subrole!r}")
    if title not in (None, ""):
        parts.append(f"AXTitle={title!r}")
    if desc not in (None, ""):
        parts.append(f"AXDescription={desc!r}")
    if val not in (None, ""):
        parts.append(f"AXValue={val!r}")
    if pos is not None:
        parts.append(f"AXPosition={pos}")
    if size is not None:
        parts.append(f"AXSize={size}")
    if actions:
        parts.append(f"AXActions={actions}")

    return f"{indent}- " + " | ".join(parts)


def dump_tree(element: Any, depth: int = 0, max_depth: int = 10) -> int:
    """Percorre recursivamente a árvore AXUIElement e imprime os elementos."""
    if depth > max_depth:
        return 0

    print(format_element_line(element, depth))
    count = 1

    children = get_ax_attr(element, "AXChildren")
    if children:
        for child in children:
            count += dump_tree(child, depth + 1, max_depth=max_depth)
    return count


def main() -> int:
    if not check_accessibility_permission():
        return 1

    pid = ensure_chess_running()
    print(f"Chess.app localizado (PID={pid}).")

    app_el = AXUIElementCreateApplication(pid)
    main_window = get_ax_attr(app_el, "AXMainWindow")
    if main_window is None:
        windows = get_ax_attr(app_el, "AXWindows")
        if windows and len(windows) > 0:
            main_window = windows[0]

    if main_window is None:
        print(
            "ERRO: Nenhuma janela principal encontrada no Chess.app.\n"
            "Verifique se o aplicativo não está minimizado ou sem janelas abertas.",
            file=sys.stderr,
        )
        return 1

    print("\n=== Árvore AXUIElement da Janela Principal do Chess.app ===\n")
    total = dump_tree(main_window)
    print(f"\nTotal de elementos inspecionados: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
