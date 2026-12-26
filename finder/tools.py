import ast
import ctypes
from ctypes import Structure, byref, c_void_p, wintypes
import math
import operator
import os
import re
import subprocess
import threading
import time
from typing import Any


_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}
_FUNCS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log10,
    "ln": math.log,
}
_CONSTS = {"pi": math.pi, "e": math.e}


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id.lower() in _CONSTS:
        return _CONSTS[node.id.lower()]
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return float(_OPS[type(node.op)](_eval_ast(node.left), _eval_ast(node.right)))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return float(_OPS[type(node.op)](_eval_ast(node.operand)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.lower() in _FUNCS:
        args = [_eval_ast(a) for a in node.args]
        return float(_FUNCS[node.func.id.lower()](*args))
    raise ValueError("Unsupported expression")


def eval_calc(query: str) -> str | None:
    """Safely evaluate math expressions like '= 245 * 18' or 'sqrt(144) + 5'."""
    s = query.strip()
    if s.startswith("="):
        expr = s[1:].strip()
    elif re.fullmatch(r"[\d\s.+\-*/()%^×÷xX]+", s) and any(op in s for op in "+-*/%×÷xX"):
        expr = s
    else:
        return None
    if not expr:
        return None
    expr = expr.replace("^", "**").replace("×", "*").replace("÷", "/")
    expr = re.sub(r"(?<=[\d\s\)])[xX](?=[\d\s\(])", "*", expr)
    try:
        val = _eval_ast(ast.parse(expr, mode="eval"))
        if math.isfinite(val):
            return str(int(val)) if val.is_integer() else f"{val:.10g}"
    except Exception:
        return None
    return None


_UNIT_GROUPS: list[dict[str, float]] = [
    {"mm": 0.001, "cm": 0.01, "m": 1.0, "meter": 1.0, "meters": 1.0, "km": 1000.0, "in": 0.0254, "inch": 0.0254, "inches": 0.0254, "ft": 0.3048, "foot": 0.3048, "feet": 0.3048, "yd": 0.9144, "mi": 1609.344, "mile": 1609.344, "miles": 1609.344},
    {"mg": 0.001, "g": 1.0, "kg": 1000.0, "oz": 28.349523125, "lb": 453.59237, "lbs": 453.59237},
    {"b": 1.0, "kb": 1024.0, "mb": 1024.0 ** 2, "gb": 1024.0 ** 3, "tb": 1024.0 ** 4},
    {"s": 1.0, "sec": 1.0, "min": 60.0, "h": 3600.0, "hr": 3600.0, "hrs": 3600.0, "d": 86400.0, "day": 86400.0, "days": 86400.0},
]


def eval_convert(query: str) -> str | None:
    """Convert units like '5 km to miles' or '100 c to f'."""
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s+(?:to|in)\s+([a-zA-Z]+)\s*", query)
    if not m:
        return None
    val = float(m.group(1))
    u1, u2 = m.group(2).lower(), m.group(3).lower()

    temps = {"c": "c", "celsius": "c", "f": "f", "fahrenheit": "f", "k": "k", "kelvin": "k"}
    if u1 in temps and u2 in temps:
        t1, t2 = temps[u1], temps[u2]
        c_val = val if t1 == "c" else ((val - 32.0) * 5.0 / 9.0 if t1 == "f" else val - 273.15)
        out = c_val if t2 == "c" else (c_val * 9.0 / 5.0 + 32.0 if t2 == "f" else c_val + 273.15)
        return f"{out:.4g} {u2.upper()}"

    for grp in _UNIT_GROUPS:
        if u1 in grp and u2 in grp:
            out = val * grp[u1] / grp[u2]
            return f"{out:.6g} {u2}"
    return None


class _SHFILEOPSTRUCTW(Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def recycle_file(path: str) -> bool:
    """Send a file or folder to the Windows Recycle Bin safely."""
    if os.name != "nt" or not path or not os.path.exists(path):
        return False
    op = _SHFILEOPSTRUCTW(
        hwnd=0,
        wFunc=3,  # FO_DELETE
        pFrom=os.path.abspath(path) + "\0\0",
        pTo=None,
        fFlags=0x0040 | 0x0010 | 0x0004,  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
        fAnyOperationsAborted=False,
        hNameMappings=None,
        lpszProgressTitle=None,
    )
    res = ctypes.windll.shell32.SHFileOperationW(byref(op))
    return res == 0 and not op.fAnyOperationsAborted


def open_with_dialog(path: str) -> bool:
    """Open Windows 'Open with' dialog for a file."""
    if os.name != "nt" or not path or not os.path.exists(path):
        return False
    subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", os.path.abspath(path)])
    return True


class ClipboardHistory:
    """Lightweight in-memory clipboard text history tracker."""

    def __init__(self, max_items: int = 25) -> None:
        self.max_items = max_items
        self.items: list[dict[str, Any]] = []
        self._last_seq = -1
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _read_text(self) -> str:
        if os.name != "nt":
            return ""
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        k32.GlobalLock.argtypes = [c_void_p]
        k32.GlobalLock.restype = c_void_p
        k32.GlobalUnlock.argtypes = [c_void_p]
        u32.GetClipboardData.restype = c_void_p
        if not u32.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
            return ""
        if not u32.OpenClipboard(0):
            return ""
        try:
            handle = u32.GetClipboardData(13)
            if not handle:
                return ""
            ptr = k32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                k32.GlobalUnlock(handle)
        finally:
            u32.CloseClipboard()

    def poll_once(self) -> None:
        if os.name != "nt":
            return
        seq = ctypes.windll.user32.GetClipboardSequenceNumber()
        if seq == self._last_seq:
            return
        self._last_seq = seq
        txt = self._read_text().strip()
        if txt:
            self.add(txt)

    def add(self, text: str) -> None:
        self.items = [it for it in self.items if it["text"] != text]
        self.items.insert(0, {"text": text, "time": time.time()})
        self.items = self.items[: self.max_items]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:
                pass
            self._stop.wait(1.5)
