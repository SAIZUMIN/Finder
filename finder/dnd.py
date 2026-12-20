import base64
import ctypes
from ctypes import POINTER, Structure, WINFUNCTYPE, byref, c_int, c_long, c_uint, c_ulong, c_void_p
from ctypes import wintypes
import io
import os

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
