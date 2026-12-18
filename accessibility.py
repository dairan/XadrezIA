"""Camada de integração com o Chess.app no macOS via API de Acessibilidade (AXUIElement / CGEvent).

Todas as coordenadas são obtidas dinamicamente da árvore AXUIElement — sem
screenshots, OCR ou coordenadas fixas de tela.
"""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Literal

from ApplicationServices import (
    AXIsProcessTrusted,
    AXUIElementCopyActionNames,
    AXUIElementCopyAttributeValue,
    AXUIElementCreateApplication,
    AXUIElementPerformAction,
    AXValueGetType,
    AXValueGetValue,
    kAXErrorSuccess,
    kAXValueCGPointType,
    kAXValueCGSizeType,
)
from Cocoa import (
    NSApplicationActivateIgnoringOtherApps,
    NSDate,
    NSRunLoop,
    NSRunningApplication,
    NSWorkspace,
)
from Quartz import (
    CGEventCreateMouseEvent,
    CGEventPost,
    CGPointMake,
    kCGEventLeftMouseDown,
    kCGEventLeftMouseDragged,
    kCGEventLeftMouseUp,
    kCGEventMouseMoved,
    kCGHIDEventTap,
    kCGMouseButtonLeft,
)

CHESS_APP_PATH = "/System/Applications/Chess.app"
CHESS_BUNDLE_ID = "com.apple.Chess"
MoveMethod = Literal["auto", "ax_press", "cgevent_click", "cgevent_drag"]

_SQUARE_SUFFIX_RE = re.compile(r"(?:^|,\s*)([a-h][1-8])\s*$", re.IGNORECASE)


class ChessAccessibilityError(RuntimeError):
    """Erro base da camada de acessibilidade do Chess.app."""


class AccessibilityPermissionError(ChessAccessibilityError):
    """Permissão de Acessibilidade (TCC) não concedida."""


class ChessAppNotRunningError(ChessAccessibilityError):
    """Chess.app não está em execução."""


class ChessWindowUnavailableError(ChessAccessibilityError):
    """Janela principal do Chess.app não encontrada ou minimizada."""


class SquareNotFoundError(ChessAccessibilityError):
    """Uma ou mais casas do tabuleiro não foram encontradas na árvore AX."""


class MoveExecutionError(ChessAccessibilityError):
    """Falha ao executar o movimento na interface do Chess.app."""


@dataclass(frozen=True)
class SquareElement:
    """Representa uma casa do tabuleiro lida da árvore AXUIElement."""

    square: str
    label: str
    position: tuple[float, float]
    size: tuple[float, float]
    actions: tuple[str, ...]
    ax_element: Any

    @property
    def center(self) -> tuple[float, float]:
        """Centro geométrico da casa em coordenadas globais de tela."""
        x, y = self.position
        w, h = self.size
        return (round(x + w / 2.0, 1), round(y + h / 2.0, 1))

    def to_debug_dict(self) -> dict[str, Any]:
        """Serializa metadados da casa sem expor a referência AXUIElement."""
        return {
            "square": self.square,
            "label": self.label,
            "position": list(self.position),
            "size": list(self.size),
            "center": list(self.center),
            "actions": list(self.actions),
        }


@dataclass(frozen=True)
class BoardSnapshot:
    """Foto instantânea das 64 casas e metadados da janela do Chess.app."""

    window_title: str
    squares: dict[str, SquareElement]
    has_active_sheet: bool = False

    @property
    def raw_labels(self) -> dict[str, str]:
        """Mapa `{casa: rótulo_cru}` ordenado de a1 a h8."""
        return {sq: el.label for sq, el in sorted(self.squares.items())}


def extract_square_name(label: str) -> str | None:
    """Extrai o nome algébrico da casa (ex.: 'e2') a partir do rótulo AX."""
    match = _SQUARE_SUFFIX_RE.search(label.strip())
    if not match:
        return None
    return match.group(1).lower()


def check_accessibility_trusted() -> None:
    """Garante que o processo atual possui permissão de Acessibilidade (TCC)."""
    if not AXIsProcessTrusted():
        raise AccessibilityPermissionError(
            "Permissão de Acessibilidade do macOS negada para este processo. "
            "Abra Ajustes do Sistema -> Privacidade e Segurança -> Acessibilidade, "
            "habilite o aplicativo/terminal que hospeda o servidor MCP e tente novamente."
        )


def find_running_chess_app() -> Any | None:
    """Retorna o NSRunningApplication do Chess.app se estiver rodando."""
    by_bundle = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        CHESS_BUNDLE_ID
    )
    if by_bundle and len(by_bundle) > 0:
        return by_bundle[0]

    workspace = NSWorkspace.sharedWorkspace()
    for app in workspace.runningApplications():
        if app.bundleIdentifier() == CHESS_BUNDLE_ID or app.localizedName() in (
            "Chess",
            "Xadrez",
        ):
            return app
    return None


def get_chess_app(*, auto_launch: bool = False, launch_timeout: float = 10.0) -> Any:
    """Localiza o processo do Chess.app (opcionalmente abrindo-o se fechado)."""
    app = find_running_chess_app()
    if app is not None:
        return app

    if not auto_launch:
        raise ChessAppNotRunningError(
            f"O aplicativo {CHESS_APP_PATH} não está aberto. "
            "Abra o Chess.app e inicie uma partida antes de chamar esta ferramenta."
        )

    subprocess.Popen(["open", CHESS_APP_PATH])
    deadline = time.monotonic() + launch_timeout
    while time.monotonic() < deadline:
        NSRunLoop.currentRunLoop().runUntilDate_(
            NSDate.dateWithTimeIntervalSinceNow_(0.3)
        )
        app = find_running_chess_app()
        if app is not None:
            time.sleep(0.8)
            return app

    raise ChessAppNotRunningError(
        f"Não foi possível iniciar {CHESS_APP_PATH} dentro de {launch_timeout:.0f}s."
    )


def _get_ax_attr(element: Any, attr: str) -> Any:
    err, value = AXUIElementCopyAttributeValue(element, attr, None)
    if err != kAXErrorSuccess:
        return None
    return value


def _get_ax_actions(element: Any) -> tuple[str, ...]:
    err, actions = AXUIElementCopyActionNames(element, None)
    if err != kAXErrorSuccess or not actions:
        return ()
    return tuple(str(a) for a in actions)


def _decode_point(value: Any) -> tuple[float, float]:
    if value is None:
        return (0.0, 0.0)
    try:
        if AXValueGetType(value) == kAXValueCGPointType:
            ok, pt = AXValueGetValue(value, kAXValueCGPointType, None)
            if ok:
                return (round(float(pt.x), 1), round(float(pt.y), 1))
    except TypeError:
        pass
    return (0.0, 0.0)


def _decode_size(value: Any) -> tuple[float, float]:
    if value is None:
        return (0.0, 0.0)
    try:
        if AXValueGetType(value) == kAXValueCGSizeType:
            ok, sz = AXValueGetValue(value, kAXValueCGSizeType, None)
            if ok:
                return (round(float(sz.width), 1), round(float(sz.height), 1))
    except TypeError:
        pass
    return (0.0, 0.0)


def _get_main_window(pid: int) -> Any:
    app_el = AXUIElementCreateApplication(pid)
    window = _get_ax_attr(app_el, "AXMainWindow")
    if window is None:
        windows = _get_ax_attr(app_el, "AXWindows")
        if windows and len(windows) > 0:
            window = windows[0]

    if window is None:
        raise ChessWindowUnavailableError(
            "Nenhuma janela principal encontrada no Chess.app. "
            "Abra uma partida (Arquivo -> Nova Partida) ou restaure a janela."
        )

    if bool(_get_ax_attr(window, "AXMinimized")):
        raise ChessWindowUnavailableError(
            "A janela do Chess.app está minimizada no Dock. "
            "Restaure a janela para permitir leitura e interação via Acessibilidade."
        )

    return window


def focus_chess_window(*, auto_launch: bool = False) -> Any:
    """Traz a janela principal do Chess.app para foco e retorna seu AXUIElement."""
    check_accessibility_trusted()
    app = get_chess_app(auto_launch=auto_launch)
    app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
    time.sleep(0.15)
    window = _get_main_window(int(app.processIdentifier()))
    AXUIElementPerformAction(window, "AXRaise")
    return window


def _collect_squares(element: Any, out: dict[str, SquareElement], depth: int = 0) -> None:
    if depth > 8:
        return

    role = _get_ax_attr(element, "AXRole")
    if role == "AXButton":
        desc = _get_ax_attr(element, "AXDescription") or _get_ax_attr(
            element, "AXTitle"
        )
        if isinstance(desc, str):
            sq = extract_square_name(desc)
            if sq is not None:
                out[sq] = SquareElement(
                    square=sq,
                    label=desc.strip(),
                    position=_decode_point(_get_ax_attr(element, "AXPosition")),
                    size=_decode_size(_get_ax_attr(element, "AXSize")),
                    actions=_get_ax_actions(element),
                    ax_element=element,
                )
                return

    children = _get_ax_attr(element, "AXChildren")
    if children:
        for child in children:
            _collect_squares(child, out, depth + 1)


def _window_has_sheet(window: Any) -> bool:
    children = _get_ax_attr(window, "AXChildren")
    if not children:
        return False
    for child in children:
        if _get_ax_attr(child, "AXRole") == "AXSheet":
            return True
    return False


def read_board_snapshot(*, auto_launch: bool = False) -> BoardSnapshot:
    """Lê as 64 casas do Chess.app diretamente via AXUIElement."""
    check_accessibility_trusted()
    app = get_chess_app(auto_launch=auto_launch)
    window = _get_main_window(int(app.processIdentifier()))
    window_title = str(_get_ax_attr(window, "AXTitle") or "")

    squares: dict[str, SquareElement] = {}
    _collect_squares(window, squares)

    if len(squares) != 64:
        raise SquareNotFoundError(
            f"Esperadas 64 casas no tabuleiro do Chess.app, mas foram encontradas {len(squares)}. "
            "Verifique se há uma janela de partida ativa e sem diálogos bloqueando o tabuleiro."
        )

    return BoardSnapshot(
        window_title=window_title,
        squares=squares,
        has_active_sheet=_window_has_sheet(window),
    )


def _post_click(x: float, y: float) -> None:
    point = CGPointMake(x, y)
    for event_type in (
        kCGEventMouseMoved,
        kCGEventLeftMouseDown,
        kCGEventLeftMouseUp,
    ):
        ev = CGEventCreateMouseEvent(None, event_type, point, kCGMouseButtonLeft)
        CGEventPost(kCGHIDEventTap, ev)
        time.sleep(0.03)


def _post_drag(
    start: tuple[float, float], end: tuple[float, float], steps: int = 8
) -> None:
    sx, sy = start
    ex, ey = end
    start_pt = CGPointMake(sx, sy)
    end_pt = CGPointMake(ex, ey)

    CGEventPost(
        kCGHIDEventTap,
        CGEventCreateMouseEvent(None, kCGEventMouseMoved, start_pt, kCGMouseButtonLeft),
    )
    time.sleep(0.03)
    CGEventPost(
        kCGHIDEventTap,
        CGEventCreateMouseEvent(
            None, kCGEventLeftMouseDown, start_pt, kCGMouseButtonLeft
        ),
    )
    time.sleep(0.05)

    for i in range(1, steps + 1):
        t = i / steps
        pt = CGPointMake(sx + (ex - sx) * t, sy + (ey - sy) * t)
        CGEventPost(
            kCGHIDEventTap,
            CGEventCreateMouseEvent(
                None, kCGEventLeftMouseDragged, pt, kCGMouseButtonLeft
            ),
        )
        time.sleep(0.02)

    CGEventPost(
        kCGHIDEventTap,
        CGEventCreateMouseEvent(None, kCGEventLeftMouseUp, end_pt, kCGMouseButtonLeft),
    )


def execute_move(
    from_square: str,
    to_square: str,
    *,
    method: MoveMethod = "auto",
    step_delay: float = 0.25,
    post_move_delay: float = 0.8,
) -> str:
    """Executa um lance (origem -> destino) na interface do Chess.app.

    Prioriza `AXPress` nativo; caso falhe ou seja solicitado explicitamente,
    utiliza `CGEvent` com as coordenadas dinâmicas obtidas via `AXPosition`/`AXSize`.

    Retorna o método efetivamente utilizado.
    """
    from_sq = from_square.lower()
    to_sq = to_square.lower()

    focus_chess_window()
    snapshot = read_board_snapshot()

    if from_sq not in snapshot.squares or to_sq not in snapshot.squares:
        raise SquareNotFoundError(
            f"Casas inválidas ou ausentes na árvore AX: origem={from_sq!r}, destino={to_sq!r}."
        )

    origin = snapshot.squares[from_sq]
    target = snapshot.squares[to_sq]

    used_method = method
    if method in ("auto", "ax_press"):
        err_from = AXUIElementPerformAction(origin.ax_element, "AXPress")
        time.sleep(step_delay)
        err_to = AXUIElementPerformAction(target.ax_element, "AXPress")
        if err_from == kAXErrorSuccess and err_to == kAXErrorSuccess:
            used_method = "ax_press"
        elif method == "ax_press":
            raise MoveExecutionError(
                f"AXPress falhou (err_from={err_from}, err_to={err_to}) ao mover {from_sq} -> {to_sq}."
            )
        else:
            # Fallback automático para CGEvent usando centros dinâmicos
            _post_click(*origin.center)
            time.sleep(step_delay)
            _post_click(*target.center)
            used_method = "cgevent_click"
    elif method == "cgevent_click":
        _post_click(*origin.center)
        time.sleep(step_delay)
        _post_click(*target.center)
    elif method == "cgevent_drag":
        _post_drag(origin.center, target.center)
    else:
        raise ValueError(f"Método de movimento desconhecido: {method!r}")

    if post_move_delay > 0:
        time.sleep(post_move_delay)

    return used_method
