"""
호스트 전역 키보드/마우스 입력 캡처 (Windows 전용, 표준 라이브러리만 사용)

VMware 창에 포커스가 있으면 VMware가 자체 저수준 훅으로 입력을 가로채서
일반 키보드 시각화 프로그램(NohBoard 등)이 키를 못 보는 경우가 많다.
이를 우회하기 위해 두 경로로 동시에 입력을 받는다.

  1) Raw Input (RIDEV_INPUTSINK)  - 백그라운드에서도 HID 레벨 입력을 받음
  2) WH_KEYBOARD_LL / WH_MOUSE_LL - 1초마다 재설치해서 항상 훅 체인 맨 앞에 위치
                                   (LL 훅은 '가장 나중에 설치된 것'이 먼저 호출됨)

두 경로에서 같은 입력이 중복으로 들어오므로 눌림 상태로 중복을 제거한 뒤 콜백을 호출한다.
  on_key(vk:int, down:bool, source:str)
  on_mouse(button:str, down:bool, source:str)
      button: L R M X1 X2  (눌림/뗌)
              WU WD WL WR  (휠 위/아래/왼쪽/오른쪽, down=True 만 옴)
"""
import ctypes
import threading
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_MOUSEMOVE = 0x200
MOUSE_MSGS = {
    0x201: ("L", True), 0x202: ("L", False), 0x204: ("R", True), 0x205: ("R", False),
    0x207: ("M", True), 0x208: ("M", False),
}
WM_MOUSEWHEEL, WM_XBUTTONDOWN, WM_XBUTTONUP, WM_MOUSEHWHEEL = 0x20A, 0x20B, 0x20C, 0x20E
WM_INPUT, WM_TIMER, WM_CLOSE, WM_DESTROY = 0x00FF, 0x0113, 0x0010, 0x0002
RID_INPUT = 0x10000003
RIM_TYPEMOUSE, RIM_TYPEKEYBOARD = 0, 1
RIDEV_INPUTSINK = 0x00000100
RI_KEY_BREAK, RI_KEY_E0 = 0x01, 0x02
RAW_BTN = [(0x0001, "L", True), (0x0002, "L", False), (0x0004, "R", True), (0x0008, "R", False),
           (0x0010, "M", True), (0x0020, "M", False), (0x0040, "X1", True), (0x0080, "X1", False),
           (0x0100, "X2", True), (0x0200, "X2", False)]
RI_MOUSE_WHEEL, RI_MOUSE_HWHEEL = 0x0400, 0x0800

REHOOK_TIMER_ID = 1
REHOOK_INTERVAL_MS = 100   # VMware가 자기 훅을 다시 걸어도 금방 우리 훅이 다시 맨 앞으로
WHEEL_DEDUP_SEC = 0.03


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wt.USHORT), ("usUsage", wt.USHORT),
                ("dwFlags", wt.DWORD), ("hwndTarget", wt.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wt.DWORD), ("dwSize", wt.DWORD),
                ("hDevice", wt.HANDLE), ("wParam", wt.WPARAM)]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", wt.USHORT), ("Flags", wt.USHORT), ("Reserved", wt.USHORT),
                ("VKey", wt.USHORT), ("Message", wt.UINT), ("ExtraInformation", wt.ULONG)]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [("usFlags", wt.USHORT), ("_pad", wt.USHORT),
                ("usButtonFlags", wt.USHORT), ("usButtonData", ctypes.c_short),
                ("ulRawButtons", wt.ULONG), ("lLastX", wt.LONG), ("lLastY", wt.LONG),
                ("ulExtraInformation", wt.ULONG)]


class _RAWDATA(ctypes.Union):
    _fields_ = [("mouse", RAWMOUSE), ("keyboard", RAWKEYBOARD)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("data", _RAWDATA)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND,
                                   wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT]
user32.GetRawInputData.argtypes = [wt.HANDLE, wt.UINT, wt.LPVOID, ctypes.POINTER(wt.UINT), wt.UINT]
user32.GetRawInputData.restype = wt.UINT
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
user32.SetTimer.restype = ctypes.c_size_t
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.DestroyWindow.argtypes = [wt.HWND]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE

# Raw Input은 Shift/Ctrl/Alt 를 좌우 구분 없이 주므로 좌우 VK로 정규화
VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU = 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5


def _normalize_raw(vk, make, flags):
    e0 = bool(flags & RI_KEY_E0)
    if vk == 0xFF:
        return None
    if vk == VK_SHIFT:
        if e0:  # NumLock 관련 가짜 Shift
            return None
        return VK_RSHIFT if make == 0x36 else VK_LSHIFT
    if vk == VK_CONTROL:
        return VK_RCONTROL if e0 else VK_LCONTROL
    if vk == VK_MENU:
        return VK_RMENU if e0 else VK_LMENU
    return vk


class KeyCapture:
    def __init__(self, on_key, on_mouse=None, use_hook=True, use_raw=True, use_mouse=True,
                 use_raw_mouse=False, rehook_ms=REHOOK_INTERVAL_MS):
        self.on_key = on_key
        self.on_mouse = on_mouse
        self.use_hook = use_hook
        self.use_raw = use_raw
        self.use_mouse = use_mouse and on_mouse is not None
        # Raw Input 마우스는 이동할 때마다 WM_INPUT 이 와서 부담이 커서 기본은 끔 (LL 훅만 사용)
        self.use_raw_mouse = use_raw_mouse
        self.rehook_ms = rehook_ms
        self.pressed = set()          # 눌린 키 vk
        self.mouse_pressed = set()    # 눌린 마우스 버튼
        self._wheel_last = {}         # 방향 -> (time, source)
        self.counts = {"hook": 0, "raw": 0}
        self._lock = threading.Lock()
        # 키보드와 마우스는 스레드를 따로 쓴다.
        # 마우스 이동 이벤트가 폭주해도(VMware가 마우스를 잡고 있을 때 등) 키보드 처리가 밀리지 않게.
        self._hooks = {"kb": None, "mouse": None}
        self._hwnds = {}
        self._threads = []
        self._ready = {"kb": threading.Event(), "mouse": threading.Event()}
        self._rawbuf = ctypes.create_string_buffer(ctypes.sizeof(RAWINPUT) + 16)
        # 콜백 객체가 GC되지 않도록 붙잡아 둔다
        self._kproc = HOOKPROC(self._on_khook)
        self._mproc = HOOKPROC(self._on_mhook)
        self._wnd_procs = {k: WNDPROC(lambda h, m, w, l, k=k: self._on_wnd(k, h, m, w, l))
                           for k in ("kb", "mouse")}

    # ---- 공통 처리 (중복 제거) ----
    def _emit_key(self, vk, down, source):
        with self._lock:
            self.counts[source] += 1
            if down:
                if vk in self.pressed:
                    return  # 오토리피트 또는 다른 경로의 중복
                self.pressed.add(vk)
            else:
                if vk not in self.pressed:
                    return
                self.pressed.discard(vk)
        self._call(self.on_key, vk, down, source)

    def _emit_mouse(self, btn, down, source):
        with self._lock:
            self.counts[source] += 1
            if btn[0] == "W":
                now = time.perf_counter()
                last = self._wheel_last.get(btn)
                if last and last[1] != source and now - last[0] < WHEEL_DEDUP_SEC:
                    self._wheel_last.pop(btn)   # 다른 경로의 같은 휠 이벤트 -> 버림
                    return
                self._wheel_last[btn] = (now, source)
            elif down:
                if btn in self.mouse_pressed:
                    return
                self.mouse_pressed.add(btn)
            else:
                if btn not in self.mouse_pressed:
                    return
                self.mouse_pressed.discard(btn)
        self._call(self.on_mouse, btn, down, source)

    @staticmethod
    def _call(fn, *a):
        try:
            fn(*a)
        except Exception as e:  # 콜백 오류로 입력 스레드가 죽지 않게
            print("callback error:", e)

    # ---- LL 훅 ----
    def _on_khook(self, code, wparam, lparam):
        if code == 0:
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            self._emit_key(int(kb.vkCode), wparam in (WM_KEYDOWN, WM_SYSKEYDOWN), "hook")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mhook(self, code, wparam, lparam):
        if code == 0 and wparam != WM_MOUSEMOVE:   # 이동은 최대한 빨리 통과
            if wparam in MOUSE_MSGS:
                btn, down = MOUSE_MSGS[wparam]
                self._emit_mouse(btn, down, "hook")
            else:
                ms = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                hi = ctypes.c_short(ms.mouseData >> 16).value
                if wparam == WM_MOUSEWHEEL and hi:
                    self._emit_mouse("WU" if hi > 0 else "WD", True, "hook")
                elif wparam == WM_MOUSEHWHEEL and hi:
                    self._emit_mouse("WR" if hi > 0 else "WL", True, "hook")
                elif wparam in (WM_XBUTTONDOWN, WM_XBUTTONUP):
                    self._emit_mouse("X1" if hi == 1 else "X2", wparam == WM_XBUTTONDOWN, "hook")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _install_hook(self, kind):
        """훅을 새로 걸고 이전 훅을 푼다 -> 항상 훅 체인 맨 앞에 위치"""
        hmod = kernel32.GetModuleHandleW(None)
        hid, proc = (WH_KEYBOARD_LL, self._kproc) if kind == "kb" else (WH_MOUSE_LL, self._mproc)
        new = user32.SetWindowsHookExW(hid, proc, hmod, 0)
        if new:
            old, self._hooks[kind] = self._hooks[kind], new
            if old:
                user32.UnhookWindowsHookEx(old)

    # ---- Raw Input / 메시지 처리 ----
    def _on_wnd(self, kind, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            self._read_raw(lparam)
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        if msg == WM_TIMER and wparam == REHOOK_TIMER_ID:
            self._install_hook(kind)
            return 0
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _read_raw(self, hraw):
        size = wt.UINT(len(self._rawbuf))
        got = user32.GetRawInputData(hraw, RID_INPUT, self._rawbuf, ctypes.byref(size),
                                     ctypes.sizeof(RAWINPUTHEADER))
        if got == 0xFFFFFFFF or got == 0:
            return
        ri = RAWINPUT.from_buffer(self._rawbuf)
        if ri.header.dwType == RIM_TYPEKEYBOARD:
            k = ri.data.keyboard
            vk = _normalize_raw(k.VKey, k.MakeCode, k.Flags)
            if vk is not None:
                self._emit_key(vk, not (k.Flags & RI_KEY_BREAK), "raw")
        elif ri.header.dwType == RIM_TYPEMOUSE and self.use_mouse:
            m = ri.data.mouse
            f = m.usButtonFlags
            if not f:
                return  # 이동만 있는 이벤트
            for bit, btn, down in RAW_BTN:
                if f & bit:
                    self._emit_mouse(btn, down, "raw")
            if f & RI_MOUSE_WHEEL and m.usButtonData:
                self._emit_mouse("WU" if m.usButtonData > 0 else "WD", True, "raw")
            if f & RI_MOUSE_HWHEEL and m.usButtonData:
                self._emit_mouse("WR" if m.usButtonData > 0 else "WL", True, "raw")

    def _run(self, kind):
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wnd_procs[kind]
        wc.hInstance = hinst
        wc.lpszClassName = "KeyVizCapture_" + kind
        user32.RegisterClassW(ctypes.byref(wc))
        # 보이지 않는 일반 최상위 창 (INPUTSINK는 HWND_MESSAGE 창에서 불안정할 수 있음)
        hwnd = user32.CreateWindowExW(0, wc.lpszClassName, wc.lpszClassName, 0,
                                      0, 0, 0, 0, None, None, hinst, None)
        self._hwnds[kind] = hwnd
        raw = None
        if kind == "kb" and self.use_raw:
            raw = RAWINPUTDEVICE(0x01, 0x06, RIDEV_INPUTSINK, hwnd)       # 키보드
        elif kind == "mouse" and self.use_raw and self.use_raw_mouse:
            raw = RAWINPUTDEVICE(0x01, 0x02, RIDEV_INPUTSINK, hwnd)       # 마우스
        if raw and not user32.RegisterRawInputDevices(ctypes.byref(raw), 1, ctypes.sizeof(RAWINPUTDEVICE)):
            print("RegisterRawInputDevices 실패:", ctypes.get_last_error())
        if self.use_hook:
            self._install_hook(kind)
            user32.SetTimer(hwnd, REHOOK_TIMER_ID, self.rehook_ms, None)
        self._ready[kind].set()

        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hooks[kind]:
            user32.UnhookWindowsHookEx(self._hooks[kind])
            self._hooks[kind] = None

    def start(self):
        kinds = ["kb"] + (["mouse"] if self.use_mouse else [])
        for kind in kinds:
            t = threading.Thread(target=self._run, args=(kind,), name="KeyCapture-" + kind, daemon=True)
            t.start()
            self._threads.append(t)
        for kind in kinds:
            self._ready[kind].wait(5)

    def stop(self):
        for hwnd in self._hwnds.values():
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        for t in self._threads:
            t.join(2)

    def release_all(self):
        with self._lock:
            keys, btns = list(self.pressed), list(self.mouse_pressed)
            self.pressed.clear()
            self.mouse_pressed.clear()
        for vk in keys:
            self._call(self.on_key, vk, False, "reset")
        if self.on_mouse:
            for b in btns:
                self._call(self.on_mouse, b, False, "reset")
