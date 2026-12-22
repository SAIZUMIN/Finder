import base64
import ctypes
from ctypes import POINTER, Structure, WINFUNCTYPE, byref, c_int, c_long, c_uint, c_ulong, c_void_p
from ctypes import wintypes
import io
import os
from typing import Any

from PIL import Image


DROPEFFECT_COPY = 1
DROPEFFECT_LINK = 4
DRAGDROP_S_DROP = 0x00040100
DRAGDROP_S_CANCEL = 0x00040101
DRAGDROP_S_USEDEFAULTCURSORS = 0x00040102
S_OK = 0
E_NOINTERFACE = -2147467262

IID_IUNKNOWN = bytes.fromhex("0000000000000000c000000000000046")
IID_IDATAOBJECT = bytes.fromhex("0e01000000000000c000000000000046")
IID_IDROPSOURCE = bytes.fromhex("2101000000000000c000000000000046")


class _VTableObj(Structure):
    _fields_ = [("lpVtbl", c_void_p)]


def _shell_data_object(path: str) -> c_void_p | None:
    """Create an official Windows Shell IDataObject for a file or folder path."""
    ctypes.windll.ole32.OleInitialize(None)
    s32 = ctypes.windll.shell32
    s32.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
    s32.ILCreateFromPathW.restype = c_void_p
    s32.ILClone.argtypes = [c_void_p]
    s32.ILClone.restype = c_void_p
    s32.ILFindLastID.argtypes = [c_void_p]
    s32.ILFindLastID.restype = c_void_p
    s32.ILRemoveLastID.argtypes = [c_void_p]
    s32.ILRemoveLastID.restype = wintypes.BOOL
    s32.ILFree.argtypes = [c_void_p]
    s32.SHCreateDataObject.argtypes = [c_void_p, c_uint, POINTER(c_void_p), c_void_p, c_void_p, POINTER(c_void_p)]
    s32.SHCreateDataObject.restype = c_long

    pidl = s32.ILCreateFromPathW(os.path.abspath(path))
    if not pidl:
        return None
    folder = s32.ILClone(pidl)
    try:
        s32.ILRemoveLastID(folder)
        child = c_void_p(s32.ILFindLastID(pidl))
        iid = (ctypes.c_ubyte * 16).from_buffer_copy(IID_IDATAOBJECT)
        p_do = c_void_p()
        hr = s32.SHCreateDataObject(folder, 1, byref(child), None, byref(iid), byref(p_do))
        return p_do if hr == 0 and p_do.value else None
    finally:
        s32.ILFree(folder)
        s32.ILFree(pidl)


def start_file_drag(path: str) -> bool:
    """Initiate a native Windows Shell OLE drag-and-drop for a file or folder."""
    if os.name != "nt" or not os.path.exists(path):
        return False

    ole32 = ctypes.windll.ole32
    ole32.OleInitialize(None)
    p_do = _shell_data_object(path)
    if not p_do:
        return False

    QI = WINFUNCTYPE(c_long, c_void_p, c_void_p, POINTER(c_void_p))
    REF = WINFUNCTYPE(c_ulong, c_void_p)
    QUERYFB = WINFUNCTYPE(c_long, c_void_p, wintypes.BOOL, wintypes.DWORD)
    SETCUR = WINFUNCTYPE(c_long, c_void_p, wintypes.DWORD)

    def _qi(this: c_void_p, riid_ptr: c_void_p, out: POINTER(c_void_p)) -> int:
        raw = ctypes.string_at(riid_ptr, 16)
        if raw in (IID_IUNKNOWN, IID_IDROPSOURCE):
            out[0] = this
            return S_OK
        out[0] = 0
        return E_NOINTERFACE

    cb_refs = [
        QI(_qi), REF(lambda _t: 2), REF(lambda _t: 1),
        QUERYFB(lambda _t, esc, key: DRAGDROP_S_CANCEL if esc else (DRAGDROP_S_DROP if not (key & 1) else S_OK)),
        SETCUR(lambda _t, _e: DRAGDROP_S_USEDEFAULTCURSORS),
    ]
    ds_vtbl = (c_void_p * 5)(*[ctypes.cast(cb, c_void_p) for cb in cb_refs])
    drop_src = _VTableObj(ctypes.addressof(ds_vtbl))
    effect = wintypes.DWORD(0)

    ole32.DoDragDrop.argtypes = [c_void_p, c_void_p, wintypes.DWORD, POINTER(wintypes.DWORD)]
    ole32.DoDragDrop.restype = c_long
    try:
        res = ole32.DoDragDrop(p_do, byref(drop_src), DROPEFFECT_COPY | DROPEFFECT_LINK, byref(effect))
        return res == DRAGDROP_S_DROP
    finally:
        vtbl_ptr = ctypes.cast(p_do, POINTER(c_void_p))[0]
        rel_addr = ctypes.cast(vtbl_ptr, POINTER(c_void_p))[2]
        REF(rel_addr)(p_do)


CF_UNICODETEXT = 13
CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040
TYMED_HGLOBAL = 1
DVASPECT_CONTENT = 1
DV_E_FORMATETC = -2147221404
OLE_E_ADVISENOTSUPPORTED = -2147221501


class _DROPFILES(Structure):
    _fields_ = [
        ("pFiles", wintypes.DWORD),
        ("pt_x", c_long),
        ("pt_y", c_long),
        ("fNC", wintypes.BOOL),
        ("fWide", wintypes.BOOL),
    ]


class _FORMATETC(Structure):
    _fields_ = [
        ("cfFormat", wintypes.WORD),
        ("ptd", c_void_p),
        ("dwAspect", wintypes.DWORD),
        ("lindex", c_long),
        ("tymed", wintypes.DWORD),
    ]


class _STGMEDIUM(Structure):
    _fields_ = [
        ("tymed", wintypes.DWORD),
        ("hGlobal", c_void_p),
        ("pUnkForRelease", c_void_p),
    ]


def _build_hdrop_hglobal(paths: list[str]) -> int | None:
    """Allocate a moveable HGLOBAL containing a CF_HDROP DROPFILES payload."""
    valid = [os.path.abspath(p) for p in paths if p and os.path.exists(p)]
    if not valid:
        return None
    payload = ("\0".join(valid) + "\0\0").encode("utf-16-le")
    header_size = ctypes.sizeof(_DROPFILES)
    k32 = ctypes.windll.kernel32
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = c_void_p
    k32.GlobalLock.argtypes = [c_void_p]
    k32.GlobalLock.restype = c_void_p
    k32.GlobalUnlock.argtypes = [c_void_p]
    h_mem = k32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, header_size + len(payload))
    if not h_mem:
        return None
    ptr = k32.GlobalLock(h_mem)
    if not ptr:
        return None
    try:
        df = _DROPFILES(header_size, 0, 0, False, True)
        ctypes.memmove(ptr, byref(df), header_size)
        ctypes.memmove(ptr + header_size, payload, len(payload))
    finally:
        k32.GlobalUnlock(h_mem)
    return int(h_mem)


def _hdrop_data_object(paths: list[str]) -> tuple[c_void_p, list[object]] | None:
    """Create a minimal IDataObject serving CF_HDROP for multiple files."""
    valid = [os.path.abspath(p) for p in paths if p and os.path.exists(p)]
    if not valid:
        return None

    QI = WINFUNCTYPE(c_long, c_void_p, c_void_p, POINTER(c_void_p))
    REF = WINFUNCTYPE(c_ulong, c_void_p)
    GETDATA = WINFUNCTYPE(c_long, c_void_p, POINTER(_FORMATETC), POINTER(_STGMEDIUM))
    GETDATAHERE = WINFUNCTYPE(c_long, c_void_p, POINTER(_FORMATETC), POINTER(_STGMEDIUM))
    QUERYGET = WINFUNCTYPE(c_long, c_void_p, POINTER(_FORMATETC))
    GETCANON = WINFUNCTYPE(c_long, c_void_p, POINTER(_FORMATETC), POINTER(_FORMATETC))
    SETDATA = WINFUNCTYPE(c_long, c_void_p, POINTER(_FORMATETC), POINTER(_STGMEDIUM), wintypes.BOOL)
    ENUMFMT = WINFUNCTYPE(c_long, c_void_p, wintypes.DWORD, POINTER(c_void_p))
    DADV = WINFUNCTYPE(c_long, c_void_p, c_void_p, wintypes.DWORD, c_void_p, POINTER(wintypes.DWORD))
    DUNADV = WINFUNCTYPE(c_long, c_void_p, wintypes.DWORD)
    ENUMADV = WINFUNCTYPE(c_long, c_void_p, POINTER(c_void_p))

    def _qi(this: c_void_p, riid_ptr: c_void_p, out: POINTER(c_void_p)) -> int:
        raw = ctypes.string_at(riid_ptr, 16)
        if raw in (IID_IUNKNOWN, IID_IDATAOBJECT):
            out[0] = this
            return S_OK
        out[0] = 0
        return E_NOINTERFACE

    def _ok_fmt(fmt_ptr: Any) -> bool:
        fmt = fmt_ptr.contents
        return fmt.cfFormat == CF_HDROP and (fmt.tymed & TYMED_HGLOBAL) != 0

    def _get_data(_this: c_void_p, fmt_ptr: Any, med_ptr: Any) -> int:
        if not _ok_fmt(fmt_ptr):
            return DV_E_FORMATETC
        h_mem = _build_hdrop_hglobal(valid)
        if not h_mem:
            return DV_E_FORMATETC
        med_ptr.contents.tymed = TYMED_HGLOBAL
        med_ptr.contents.hGlobal = h_mem
        med_ptr.contents.pUnkForRelease = 0
        return S_OK

    cbs: list[object] = [
        QI(_qi),
        REF(lambda _t: 2),
        REF(lambda _t: 1),
        GETDATA(_get_data),
        GETDATAHERE(lambda _t, _f, _m: DV_E_FORMATETC),
        QUERYGET(lambda _t, fmt: S_OK if _ok_fmt(fmt) else DV_E_FORMATETC),
        GETCANON(lambda _t, _f, _o: 0x00040000),  # DATA_S_SAMEFORMATETC
        SETDATA(lambda _t, _f, _m, _r: E_NOINTERFACE),
        ENUMFMT(lambda _t, _d, _o: E_NOINTERFACE),
        DADV(lambda _t, _f, _a, _s, _c: OLE_E_ADVISENOTSUPPORTED),
        DUNADV(lambda _t, _c: OLE_E_ADVISENOTSUPPORTED),
        ENUMADV(lambda _t, _o: OLE_E_ADVISENOTSUPPORTED),
    ]
    vtbl = (c_void_p * len(cbs))(*[ctypes.cast(cb, c_void_p) for cb in cbs])
    obj = _VTableObj(ctypes.addressof(vtbl))
    return c_void_p(ctypes.addressof(obj)), [cbs, vtbl, obj]


def start_files_drag(paths: list[str]) -> bool:
    """Initiate a native Windows OLE drag-and-drop for one or more files."""
    if os.name != "nt":
        return False
    valid = [os.path.abspath(p) for p in paths if p and os.path.exists(p)]
    if not valid:
        return False
    if len(valid) == 1:
        return start_file_drag(valid[0])

    ole32 = ctypes.windll.ole32
    ole32.OleInitialize(None)
    built = _hdrop_data_object(valid)
    if not built:
        return False
    p_do, _keepalive = built

    QI = WINFUNCTYPE(c_long, c_void_p, c_void_p, POINTER(c_void_p))
    REF = WINFUNCTYPE(c_ulong, c_void_p)
    QUERYFB = WINFUNCTYPE(c_long, c_void_p, wintypes.BOOL, wintypes.DWORD)
    SETCUR = WINFUNCTYPE(c_long, c_void_p, wintypes.DWORD)

    def _qi(this: c_void_p, riid_ptr: c_void_p, out: POINTER(c_void_p)) -> int:
        raw = ctypes.string_at(riid_ptr, 16)
        if raw in (IID_IUNKNOWN, IID_IDROPSOURCE):
            out[0] = this
            return S_OK
        out[0] = 0
        return E_NOINTERFACE

    cb_refs = [
        QI(_qi), REF(lambda _t: 2), REF(lambda _t: 1),
        QUERYFB(lambda _t, esc, key: DRAGDROP_S_CANCEL if esc else (DRAGDROP_S_DROP if not (key & 1) else S_OK)),
        SETCUR(lambda _t, _e: DRAGDROP_S_USEDEFAULTCURSORS),
    ]
    ds_vtbl = (c_void_p * 5)(*[ctypes.cast(cb, c_void_p) for cb in cb_refs])
    drop_src = _VTableObj(ctypes.addressof(ds_vtbl))
    effect = wintypes.DWORD(0)

    ole32.DoDragDrop.argtypes = [c_void_p, c_void_p, wintypes.DWORD, POINTER(wintypes.DWORD)]
    ole32.DoDragDrop.restype = c_long
    res = ole32.DoDragDrop(p_do, byref(drop_src), DROPEFFECT_COPY | DROPEFFECT_LINK, byref(effect))
    return res == DRAGDROP_S_DROP


def copy_files_to_clipboard(paths: list[str]) -> bool:
    """Copy one or more existing file paths to the Windows clipboard as CF_HDROP."""
    if os.name != "nt":
        return False
    h_mem = _build_hdrop_hglobal(paths)
    if not h_mem:
        return False
    u32 = ctypes.windll.user32
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.SetClipboardData.argtypes = [wintypes.UINT, c_void_p]
    u32.SetClipboardData.restype = c_void_p
    if not u32.OpenClipboard(0):
        k32 = ctypes.windll.kernel32
        k32.GlobalFree.argtypes = [c_void_p]
        k32.GlobalFree(h_mem)
        return False
    try:
        u32.EmptyClipboard()
        return bool(u32.SetClipboardData(CF_HDROP, h_mem))
    finally:
        u32.CloseClipboard()


def copy_text_to_clipboard(text: str) -> bool:
    """Copy Unicode text to the Windows clipboard."""
    if os.name != "nt" or not text:
        return False
    data = (text + "\0").encode("utf-16-le")
    k32 = ctypes.windll.kernel32
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = c_void_p
    k32.GlobalLock.argtypes = [c_void_p]
    k32.GlobalLock.restype = c_void_p
    k32.GlobalUnlock.argtypes = [c_void_p]
    h_mem = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h_mem:
        return False
    ptr = k32.GlobalLock(h_mem)
    if not ptr:
        return False
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        k32.GlobalUnlock(h_mem)

    u32 = ctypes.windll.user32
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.SetClipboardData.argtypes = [wintypes.UINT, c_void_p]
    u32.SetClipboardData.restype = c_void_p
    if not u32.OpenClipboard(0):
        k32.GlobalFree.argtypes = [c_void_p]
        k32.GlobalFree(h_mem)
        return False
    try:
        u32.EmptyClipboard()
        return bool(u32.SetClipboardData(CF_UNICODETEXT, h_mem))
    finally:
        u32.CloseClipboard()


class _SHFILEINFO(Structure):
    _fields_ = [("hIcon", c_void_p), ("iIcon", c_int), ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]


class _ICONINFO(Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", c_void_p), ("hbmColor", c_void_p)]


class _BMIH(Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", c_long), ("biHeight", c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", c_long), ("biYPelsPerMeter", c_long),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def extract_icon_data(path: str) -> str:
    """Extract the Windows Shell icon of an app/shortcut as a base64 PNG data URL."""
    if os.name != "nt" or not path or not os.path.exists(path):
        return ""
    s32, u32, g32 = ctypes.windll.shell32, ctypes.windll.user32, ctypes.windll.gdi32
    u32.GetIconInfo.argtypes = [c_void_p, POINTER(_ICONINFO)]
    u32.DestroyIcon.argtypes = [c_void_p]
    u32.GetDC.argtypes = [c_void_p]
    u32.GetDC.restype = c_void_p
    u32.ReleaseDC.argtypes = [c_void_p, c_void_p]
    g32.GetDIBits.argtypes = [c_void_p, c_void_p, c_uint, c_uint, c_void_p, c_void_p, c_uint]
    g32.DeleteObject.argtypes = [c_void_p]

    sfi = _SHFILEINFO()
    if not s32.SHGetFileInfoW(os.path.abspath(path), 0, byref(sfi), ctypes.sizeof(sfi), 0x100) or not sfi.hIcon:
        return ""
    ii = _ICONINFO()
    try:
        if not u32.GetIconInfo(sfi.hIcon, byref(ii)) or not ii.hbmColor:
            return ""
        bmi = _BMIH(biSize=ctypes.sizeof(_BMIH), biWidth=32, biHeight=-32, biPlanes=1, biBitCount=32)
        buf = (ctypes.c_ubyte * (32 * 32 * 4))()
        hdc = u32.GetDC(None)
        g32.GetDIBits(hdc, ii.hbmColor, 0, 32, buf, byref(bmi), 0)
        u32.ReleaseDC(None, hdc)
        img = Image.frombuffer("RGBA", (32, 32), bytes(buf), "raw", "BGRA", 0, 1)
        out = io.BytesIO()
        img.save(out, format="PNG")
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")
    except Exception:
        return ""
    finally:
        if ii.hbmColor:
            g32.DeleteObject(ii.hbmColor)
        if ii.hbmMask:
            g32.DeleteObject(ii.hbmMask)
        u32.DestroyIcon(sfi.hIcon)
