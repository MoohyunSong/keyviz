"""
강의용 키보드/마우스 시각화 (NohBoard 류) - VMware 게스트에 입력하는 키도 호스트에서 표시

실행:  python keyviz.py
      python keyviz.py --bg "#00ff00"   (OBS 크로마키 배경)
      python keyviz.py --debug          (입력 경로(hook/raw) 콘솔 출력)

조작:  왼쪽 드래그          = 창 이동
      오른쪽 아래 모서리 드래그 / Ctrl+휠 = 크기 조절
      오른쪽 클릭          = 메뉴
설정(위치, 크기, 메뉴 옵션)은 keyviz.json 에 자동 저장된다.
"""
import argparse
import ctypes
import json
import os
import queue
import time
import tkinter as tk
import tkinter.font as tkfont
from ctypes import wintypes as wt

from hangul import compose, key_to_jamo
from keycapture import KeyCapture

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keyviz.json")
DEFAULTS = {
    "scale": 1.25, "x": 100, "y": 100, "topmost": True, "show_kb": True, "show_mouse": True,
    "click_history": False, "vm_mode": "auto", "bg": "#111111", "accent": "#ffcc33",
    "hold": 3.0, "fade": 2.0, "lines": 5, "shift_style": "mark",
}

# ---------------- 키 배열 ----------------
# (라벨, [vk...], 폭(u))   라벨이 None 이면 빈칸
LETTERS = {chr(c): c for c in range(ord("A"), ord("Z") + 1)}
F = {f"F{i}": 0x6F + i for i in range(1, 13)}

MAIN = [
    [("Esc", [0x1B], 1), (None, [], 1)] + [(f"F{i}", [F[f"F{i}"]], 1) for i in range(1, 5)]
    + [(None, [], .5)] + [(f"F{i}", [F[f"F{i}"]], 1) for i in range(5, 9)]
    + [(None, [], .5)] + [(f"F{i}", [F[f"F{i}"]], 1) for i in range(9, 13)],

    [("`", [0xC0], 1)] + [(str(d), [0x30 + d], 1) for d in [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]]
    + [("-", [0xBD], 1), ("=", [0xBB], 1), ("Back", [0x08], 2)],

    [("Tab", [0x09], 1.5)] + [(c, [LETTERS[c]], 1) for c in "QWERTYUIOP"]
    + [("[", [0xDB], 1), ("]", [0xDD], 1), ("\\", [0xDC], 1.5)],

    [("Caps", [0x14], 1.75)] + [(c, [LETTERS[c]], 1) for c in "ASDFGHJKL"]
    + [(";", [0xBA], 1), ("'", [0xDE], 1), ("Enter", [0x0D], 2.25)],

    [("Shift", [0xA0, 0x10], 2.25)] + [(c, [LETTERS[c]], 1) for c in "ZXCVBNM"]
    + [(",", [0xBC], 1), (".", [0xBE], 1), ("/", [0xBF], 1), ("Shift", [0xA1], 2.75)],

    # 오른쪽 Alt(한/영 키를 보내는 자판이면 그것도 여기 표시), 한자 자리 = 오른쪽 Win,
    # 그 오른쪽 = Fn (Fn은 키보드 내부 처리라 OS에 안 들어옴)
    [("Ctrl", [0xA2, 0x11], 1.5), ("Win", [0x5B], 1.25), ("Alt", [0xA4, 0x12], 1.25),
     ("Space", [0x20], 6.25), ("Alt", [0xA5, 0x15], 1.25), ("Win", [0x5C, 0x19], 1),
     ("Fn", [], 1), ("Ctrl", [0xA3], 1.5)],
]

NAV = [
    [("PrtSc", [0x2C], 1), ("ScrLk", [0x91], 1), ("Pause", [0x13], 1)],
    [("Ins", [0x2D], 1), ("Home", [0x24], 1), ("PgUp", [0x21], 1)],
    [("Del", [0x2E], 1), ("End", [0x23], 1), ("PgDn", [0x22], 1)],
    [],
    [(None, [], 1), ("↑", [0x26], 1)],
    [("←", [0x25], 1), ("↓", [0x28], 1), ("→", [0x27], 1)],
]

NAMES = {
    0x08: "⌫", 0x09: "Tab", 0x0D: "⏎", 0x1B: "Esc", 0x20: "Space", 0x14: "Caps",
    0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓", 0x2D: "Ins", 0x2E: "Del",
    0x24: "Home", 0x23: "End", 0x21: "PgUp", 0x22: "PgDn", 0x2C: "PrtSc",
    0x15: "한/영", 0x19: "한자", 0x5D: "Menu", 0x91: "ScrLk", 0x13: "Pause",
}
NAMES.update({v: k for k, v in F.items()})
SYM = {0xC0: ("`", "~"), 0xBD: ("-", "_"), 0xBB: ("=", "+"), 0xDB: ("[", "{"), 0xDD: ("]", "}"),
       0xDC: ("\\", "|"), 0xBA: (";", ":"), 0xDE: ("'", '"'), 0xBC: (",", "<"), 0xBE: (".", ">"),
       0xBF: ("/", "?")}
SHIFT_DIGITS = dict(zip("1234567890", "!@#$%^&*()"))
MODS = {0xA0: "Shift", 0xA1: "Shift", 0x10: "Shift", 0xA2: "Ctrl", 0xA3: "Ctrl", 0x11: "Ctrl",
        0xA4: "Alt", 0xA5: "Alt", 0x12: "Alt", 0x5B: "Win", 0x5C: "Win"}
CLICK_NAMES = {"L": "좌클릭", "R": "우클릭", "M": "휠클릭", "X1": "뒤로", "X2": "앞으로"}

KEY_BG, KEY_LINE, KEY_FG = "#2b2b2b", "#555555", "#dddddd"
HIST_FG, BADGE_BG = "#ffffff", "#3a3a3a"
FONT = "Segoe UI"   # 맑은 고딕은 \ 를 ₩ 로 그려서 Segoe UI 사용 (한글은 자동 대체 글꼴)

# ---------------- 포그라운드 창 / IME ----------------
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
imm32 = ctypes.windll.imm32
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT,
                                       ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = ctypes.c_size_t
imm32.ImmGetDefaultIMEWnd.argtypes = [wt.HWND]
imm32.ImmGetDefaultIMEWnd.restype = wt.HWND
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
_exe_cache = {}


def foreground():
    """(hwnd, exe 이름(소문자), 창 제목)"""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, "", ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = _exe_cache.get(pid.value)
    if exe is None:
        exe = ""
        h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            n = wt.DWORD(512)
            pbuf = ctypes.create_unicode_buffer(512)
            if kernel32.QueryFullProcessImageNameW(h, 0, pbuf, ctypes.byref(n)):
                exe = os.path.basename(pbuf.value).lower()
            kernel32.CloseHandle(h)
        _exe_cache[pid.value] = exe
    return hwnd, exe, buf.value


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND),
                ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND), ("hwndMoveSize", wt.HWND),
                ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT)]


user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]


def host_ime_korean(hwnd):
    """호스트 창의 IME가 한글 모드인지. 알 수 없으면 None
    최상위 창이 아니라 '키보드 포커스를 가진 창'의 IME를 봐야 정확하다.
    (최상위 창으로 조회하면 크롬/Electron 등에서 항상 영어로 나옴)"""
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    gti = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    if tid and user32.GetGUIThreadInfo(tid, ctypes.byref(gti)) and gti.hwndFocus:
        hwnd = gti.hwndFocus
    ime = imm32.ImmGetDefaultIMEWnd(hwnd)
    if not ime:
        return None
    res = ctypes.c_size_t()
    # WM_IME_CONTROL, IMC_GETCONVERSIONMODE, SMTO_ABORTIFHUNG
    if not user32.SendMessageTimeoutW(ime, 0x283, 0x1, 0, 0x2, 30, ctypes.byref(res)):
        return None
    return bool(res.value & 1)  # IME_CMODE_NATIVE


def mix(c1, c2, a):
    """a=1 -> c1, a=0 -> c2"""
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    return "#%02x%02x%02x" % (round(r2 + (r1 - r2) * a), round(g2 + (g1 - g2) * a), round(b2 + (b1 - b2) * a))


class KeyViz:
    def __init__(self, args):
        self.cfg = dict(DEFAULTS)
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                self.cfg.update(json.load(f))
        except (OSError, ValueError):
            pass
        for k in ("scale", "bg", "accent", "x", "y"):
            v = getattr(args, k)
            if v is not None:
                self.cfg[k] = v
        self.debug = args.debug

        self.q = queue.Queue()
        self.held = set()                 # 눌린 키 vk
        self.mouse_held = set()
        self.tokens = []                  # 기록: {"kind": "text", "units": [...]} / {"kind": "key", ...}
        self.caps = bool(user32.GetKeyState(0x14) & 1)
        self.host_korean = {}             # 호스트 exe -> 한글 모드
        self.ime_last = {}                # 호스트 exe -> 마지막 IME 조회값 (None = 실패)
        self.ime_ok = {}                  # 호스트 exe -> IME 조회 신뢰 여부 (None = 아직 모름)
        self._fg_hwnd = None
        self.vm_korean = {}               # VM 창 제목 -> 한글 모드
        self.ctx = ("host", "")           # 현재 입력 대상 ("host", exe) | ("vm", 창 제목)
        self.flash_gen = {}
        self.items = {}                   # vk / "mouse:X" -> [(shape, text)]
        self._resize = None
        self._redraw_pending = False
        self._hist_was_empty = True

        self.root = tk.Tk()
        self.root.title("KeyViz")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", self.cfg["topmost"])
        self.canvas = tk.Canvas(self.root, highlightthickness=0)
        self.canvas.pack()
        self.build_menu()

        c = self.canvas
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_motion)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<Motion>", self.on_hover)
        c.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        c.bind("<Control-MouseWheel>", lambda e: self.set_scale(self.cfg["scale"] * (1.08 if e.delta > 0 else 1 / 1.08)))
        c.tag_bind("badge", "<Double-Button-1>", lambda e: self.toggle_korean())

        self.root.geometry(f"+{self.cfg['x']}+{self.cfg['y']}")
        self.redraw()

        self.cap = KeyCapture(lambda vk, d, s: self.q.put(("k", vk, d, s)),
                              lambda b, d, s: self.q.put(("m", b, d, s)),
                              use_hook=not args.no_hook, use_raw=not args.no_raw)
        self.cap.start()
        self.root.after(10, self.poll)
        self.root.after(50, self.tick_history)
        self.root.after(250, self.tick_context)

    # ================= 메뉴 / 설정 =================
    def build_menu(self):
        m = self.menu = tk.Menu(self.root, tearoff=0)
        self.v_top = tk.BooleanVar(value=self.cfg["topmost"])
        self.v_kb = tk.BooleanVar(value=self.cfg["show_kb"])
        self.v_mouse = tk.BooleanVar(value=self.cfg["show_mouse"])
        self.v_click = tk.BooleanVar(value=self.cfg["click_history"])
        self.v_vm = tk.StringVar(value=self.cfg["vm_mode"])
        m.add_checkbutton(label="항상 위", variable=self.v_top, command=self.apply_menu)
        m.add_checkbutton(label="키보드 표시", variable=self.v_kb, command=self.apply_menu)
        m.add_checkbutton(label="마우스 표시", variable=self.v_mouse, command=self.apply_menu)
        m.add_checkbutton(label="클릭도 기록에 표시", variable=self.v_click, command=self.apply_menu)
        sm = tk.Menu(m, tearoff=0)
        sm.add_command(label="크게  (Ctrl+휠 위)", command=lambda: self.set_scale(self.cfg["scale"] * 1.1))
        sm.add_command(label="작게  (Ctrl+휠 아래)", command=lambda: self.set_scale(self.cfg["scale"] / 1.1))
        sm.add_command(label="기본 크기", command=lambda: self.set_scale(DEFAULTS["scale"]))
        m.add_cascade(label="크기", menu=sm)
        self.v_lines = tk.IntVar(value=self.cfg["lines"])
        lm = tk.Menu(m, tearoff=0)
        for n in (1, 2, 3, 4, 5, 6, 7, 8):
            lm.add_radiobutton(label=f"{n}줄", variable=self.v_lines, value=n, command=self.apply_menu)
        m.add_cascade(label="기록 줄 수", menu=lm)
        self.v_shift = tk.StringVar(value=self.cfg["shift_style"])
        shm = tk.Menu(m, tearoff=0)
        for val, label in (("mark", "⇧S  (Shift 표시 붙이기)"), ("badge", "[Shift+S]  (조합키처럼)"),
                           ("upper", "S  (대문자만)")):
            shm.add_radiobutton(label=label, variable=self.v_shift, value=val, command=self.apply_menu)
        m.add_cascade(label="Shift+글자 표시", menu=shm)
        vm = tk.Menu(m, tearoff=0)
        vm.add_radiobutton(label="자동 (VM 이름에 'win'이 있으면 한/영 키 따라감, 아니면 영어)",
                           variable=self.v_vm, value="auto", command=self.apply_menu)
        vm.add_radiobutton(label="항상 영어 (Linux 게스트)", variable=self.v_vm, value="english",
                           command=self.apply_menu)
        vm.add_radiobutton(label="한/영 키 따라감", variable=self.v_vm, value="toggle", command=self.apply_menu)
        vm.add_separator()
        vm.add_command(label="지금 VM 한/영 상태 뒤집기 (배지 더블클릭)", command=self.toggle_korean)
        m.add_cascade(label="VM 한글 입력", menu=vm)
        m.add_separator()
        m.add_command(label="기록 지우기", command=self.clear_history)
        m.add_command(label="눌린 키 초기화", command=lambda: self.cap.release_all())
        m.add_separator()
        m.add_command(label="종료", command=self.quit)

    def apply_menu(self):
        self.cfg.update(topmost=self.v_top.get(), show_kb=self.v_kb.get(), show_mouse=self.v_mouse.get(),
                        click_history=self.v_click.get(), vm_mode=self.v_vm.get(),
                        lines=self.v_lines.get(), shift_style=self.v_shift.get())
        self.root.attributes("-topmost", self.cfg["topmost"])
        self.redraw()
        self.save()

    def save(self):
        self.cfg["x"], self.cfg["y"] = self.root.winfo_x(), self.root.winfo_y()
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
        except OSError as e:
            print("설정 저장 실패:", e)

    def set_scale(self, s, save=True):
        s = max(0.5, min(3.0, s))
        if abs(s - self.cfg["scale"]) < 1e-3:
            return
        self.cfg["scale"] = s
        self.redraw()
        if save:
            self.save()

    # ================= 그리기 =================
    def redraw(self):
        c = self.canvas
        c.delete("all")
        self.items = {}
        s = self.cfg["scale"]
        u = self.u = round(40 * s)
        g = self.g = max(2, round(4 * s))
        pad = self.pad = round(u * 0.3)
        self.font_key = tkfont.Font(family=FONT, size=-round(u * 0.28), weight="bold")
        self.font_key_s = tkfont.Font(family=FONT, size=-round(u * 0.22), weight="bold")
        self.font_hist = tkfont.Font(family=FONT, size=-round(u * 0.46), weight="bold")
        self.font_badge = tkfont.Font(family=FONT, size=-round(u * 0.32), weight="bold")
        self.line_h = round(u * 0.72)
        self._mcache = {}
        bg = self.cfg["bg"]
        c.configure(bg=bg)

        x = pad
        top_h = 0
        row_y = [pad + r * (u + g) + (round(u * 0.25) if r > 0 else 0) for r in range(6)]
        if self.cfg["show_kb"]:
            for r, row in enumerate(MAIN):
                kx = x
                for label, vks, w in row:
                    self._key(kx, row_y[r], w, label, vks)
                    kx += w * (u + g)
            x += 15 * (u + g) + round(u * 0.25)
            for r, row in enumerate(NAV):
                kx = x
                for label, vks, w in row:
                    self._key(kx, row_y[r], w, label, vks)
                    kx += w * (u + g)
            x += 3 * (u + g)
            top_h = row_y[5] + u
        if self.cfg["show_mouse"]:
            if x > pad:
                x += round(u * 0.25)
            self._mouse(x, row_y)
            x += round(u * 2.6) + g
            top_h = row_y[5] + u

        width = max(x - g + pad, round(u * 15))
        hy = (top_h + round(u * 0.3)) if top_h else pad
        self.hist_box = (pad, hy, width - pad, hy + self.line_h * self.cfg["lines"])
        bx = pad
        self.badge_w = round(u * 0.85)
        c.create_rectangle(bx, hy + 2, bx + self.badge_w, hy + self.line_h - 2, fill=BADGE_BG,
                           outline="#666666", tags=("badge", "badge_box"))
        c.create_text(bx + self.badge_w / 2, hy + self.line_h / 2, text="A", fill="#ffffff",
                      font=self.font_badge, tags=("badge", "badge_text"))
        height = self.hist_box[3] + pad
        # 크기 조절 손잡이
        gs = round(u * 0.35)
        for i in range(3):
            o = round(gs * (i + 1) / 3)
            c.create_line(width - 3, height - 3 - o, width - 3 - o, height - 3, fill="#666666", width=2)
        self.grip = gs
        self.dbg_id = c.create_text(width - gs - 4, height - 4, anchor="se", text="", fill="#777777",
                                    font=("Segoe UI", max(7, round(7 * s))))
        c.configure(width=width, height=height)
        self.W, self.H = width, height

        for vk in self.held:
            self.paint(vk, True)
        for b in self.mouse_held:
            self.paint("mouse:" + b, True)
        self.update_badge()
        self.draw_history()

    def _rrect(self, x1, y1, x2, y2, r, **kw):
        x1, y1, x2, y2, r = round(x1), round(y1), round(x2), round(y2), round(r)
        pts =[x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def _key(self, x, y, w, label, vks):
        if label is None:
            return
        u, g = self.u, self.g
        x2 = x + w * (u + g) - g
        shape = self._rrect(x, y, x2, y + u, round(u * 0.15), fill=KEY_BG, outline=KEY_LINE)
        font = self.font_key if len(label) <= 2 else self.font_key_s
        text = self.canvas.create_text((x + x2) / 2, y + u / 2, text=label, fill=KEY_FG, font=font)
        for vk in vks:
            self.items.setdefault(vk, []).append((shape, text))

    def _mouse(self, x, row_y):
        u, g = self.u, self.g
        c = self.canvas
        w = round(u * 2.6)
        x2 = x + w
        xm = x + w / 2
        # 휠 방향 표시 (맨 윗줄)
        y0 = row_y[0]
        aw = round(u * 0.75)
        for btn, label, cx in (("WL", "◀", x + aw / 2), ("WU", "▲", xm), ("WR", "▶", x2 - aw / 2)):
            sh = self._rrect(cx - aw / 2, y0, cx + aw / 2, y0 + u, round(u * 0.15), fill=KEY_BG, outline=KEY_LINE)
            t = c.create_text(cx, y0 + u / 2, text=label, fill=KEY_FG, font=self.font_key)
            self.items.setdefault("mouse:" + btn, []).append((sh, t))
        # 몸통
        top = row_y[1]
        bottom = row_y[5] - g
        btn_h = round((bottom - top) * 0.45)
        self._rrect(x, top, x2, bottom, round(u * 0.9), fill="#1e1e1e", outline=KEY_LINE)
        r = round(u * 0.6)
        ww = round(u * 0.42)   # 휠 폭
        for btn, bx1, bx2, label in (("L", x, xm - ww / 2 - g / 2, "L"), ("R", xm + ww / 2 + g / 2, x2, "R")):
            sh = self._rrect(bx1 + g, top + g, bx2 - g, top + btn_h, r if btn else 0, fill=KEY_BG, outline=KEY_LINE)
            t = c.create_text((bx1 + bx2) / 2, top + btn_h / 2 + g, text=label, fill=KEY_FG, font=self.font_key)
            self.items.setdefault("mouse:" + btn, []).append((sh, t))
        sh = self._rrect(xm - ww / 2, top + round(btn_h * 0.2), xm + ww / 2, top + round(btn_h * 0.8),
                         round(ww / 2), fill=KEY_BG, outline=KEY_LINE)
        t = c.create_text(xm, top + btn_h / 2, text="", fill=KEY_FG)
        self.items.setdefault("mouse:M", []).append((sh, t))
        # 옆 버튼
        sbw, sbh = round(u * 0.32), round(u * 0.55)
        sy = top + btn_h + round(u * 0.35)
        for btn, yy in (("X2", sy), ("X1", sy + sbh + g)):
            sh = self._rrect(x + g, yy, x + g + sbw, yy + sbh, round(sbw / 3), fill=KEY_BG, outline=KEY_LINE)
            t = c.create_text(x + g + sbw / 2, yy + sbh / 2, text="", fill=KEY_FG)
            self.items.setdefault("mouse:" + btn, []).append((sh, t))
        # 아래 방향
        y5 = row_y[5]
        sh = self._rrect(xm - aw / 2, y5, xm + aw / 2, y5 + u, round(u * 0.15), fill=KEY_BG, outline=KEY_LINE)
        t = c.create_text(xm, y5 + u / 2, text="▼", fill=KEY_FG, font=self.font_key)
        self.items.setdefault("mouse:WD", []).append((sh, t))

    def paint(self, key, on):
        for shape, text in self.items.get(key, []):
            self.canvas.itemconfigure(shape, fill=self.cfg["accent"] if on else KEY_BG,
                                      outline="#ffffff" if on else KEY_LINE)
            self.canvas.itemconfigure(text, fill="#000000" if on else KEY_FG)

    def flash(self, key):
        n = self.flash_gen.get(key, 0) + 1
        self.flash_gen[key] = n
        self.paint(key, True)
        self.root.after(160, lambda: self.flash_gen.get(key) == n and self.paint(key, False))

    # ================= 한/영 상태 =================
    @staticmethod
    def vm_is_windows(title):
        # "Win11 - VMware Workstation" 처럼 VM 이름에 win 이 들어가면 Windows 게스트로 봄
        t = title.lower().replace("vmware workstation", "").replace("vmware player", "")
        return "win" in t

    def korean_active(self):
        kind, name = self.ctx
        if kind == "host":
            return self.host_korean.get(name, False)
        mode = self.cfg["vm_mode"]
        if mode == "english" or (mode == "auto" and not self.vm_is_windows(name)):
            return False
        return self.vm_korean.get(name, False)

    def refresh_context(self):
        """포그라운드 창을 확인하고, 호스트 창이면 IME 상태를 읽어 맞춘다."""
        hwnd, exe, title = foreground()
        if exe.startswith("vmware") or exe.startswith("vmplayer"):
            self.ctx = ("vm", title)
        elif hwnd and exe not in ("python.exe", "pythonw.exe"):
            self.ctx = ("host", exe)
            self._fg_hwnd = hwnd
            q = host_ime_korean(hwnd)
            prev = self.ime_last.get(exe)
            if q is not None and prev is not None and q != prev:
                self.ime_ok[exe] = True       # 조회값이 바뀌는 게 보이면 믿을 수 있는 앱
            self.ime_last[exe] = q
            # 조회가 믿을 만하면(또는 아직 모르면) 그 값을 쓰고, 안 맞는 앱이면 직접 추적한 값을 유지
            if q is not None and self.ime_ok.get(exe) is not False:
                self.host_korean[exe] = q

    def toggle_korean(self):
        kind, name = self.ctx
        if kind == "vm":
            self.vm_korean[name] = not self.vm_korean.get(name, False)
        else:
            self.host_korean[name] = not self.host_korean.get(name, False)
        self.update_badge()

    def on_hangul_key(self):
        kind, name = self.ctx
        if kind == "vm":
            self.toggle_korean()
            return
        # 호스트: 일단 바로 뒤집어서 보여 주고, 잠시 뒤 IME 조회 결과로 확인
        before = self.ime_last.get(name)
        self.toggle_korean()

        def verify():
            if self.ctx != ("host", name):
                return
            after = host_ime_korean(self._fg_hwnd)
            if before is None or after is None:
                return
            if after != before:
                self.ime_ok[name] = True      # IME 조회가 제대로 동작하는 앱
                self.host_korean[name] = after
            else:
                self.ime_ok[name] = False     # 조회값이 안 바뀜 -> 이 앱은 직접 추적
            self.ime_last[name] = after
            self.update_badge()
        self.root.after(400, verify)

    def update_badge(self):
        k = self.korean_active()
        self.canvas.itemconfigure("badge_text", text="한" if k else "A")
        self.canvas.itemconfigure("badge_box", fill="#2f6fd6" if k else BADGE_BG)

    def tick_context(self):
        self.refresh_context()
        self.update_badge()
        self.root.after(250, self.tick_context)

    # ================= 입력 처리 =================
    def poll(self):
        try:
            while True:
                kind, code, down, src = self.q.get_nowait()
                if self.debug:
                    print(f"{src:5} {'DOWN' if down else 'up  '} {kind} {code if kind == 'm' else hex(code)}")
                if kind == "k":
                    self.on_key(code, down)
                else:
                    self.on_mouse(code, down)
        except queue.Empty:
            pass
        if self.debug:
            cn = self.cap.counts
            self.canvas.itemconfigure(self.dbg_id, text=f"hook {cn['hook']}  raw {cn['raw']}  {self.ctx[0]}:{self.ctx[1][:20]}"
                                        f"  ime={self.ime_last.get(self.ctx[1])} ok={self.ime_ok.get(self.ctx[1])}")
        self.root.after(10, self.poll)

    def on_key(self, vk, down):
        self.paint(vk, down)
        if not down:
            self.held.discard(vk)
            return
        self.held.add(vk)
        if vk == 0x14:
            self.caps = not self.caps
        if vk == 0x15:   # 한/영 (Korean 101 Type A 설정이면 오른쪽 Alt가 이 키를 보냄)
            self.refresh_context()
            self.on_hangul_key()
            self.add_key_token("한/영")
            return
        if vk not in MODS:
            self.refresh_context()
            self.add_history(vk)

    def on_mouse(self, btn, down):
        key = "mouse:" + btn
        if btn[0] == "W":
            self.flash(key)
            return
        self.paint(key, down)
        if down:
            self.mouse_held.add(btn)
            mods = self.mods_held()
            if mods or self.cfg["click_history"]:
                self.add_key_token("+".join(mods + [CLICK_NAMES[btn]]))
        else:
            self.mouse_held.discard(btn)

    def mods_held(self):
        names = {MODS[v] for v in self.held if v in MODS}
        return [m for m in ("Ctrl", "Win", "Alt", "Shift") if m in names]

    # ================= 기록 =================
    def add_history(self, vk):
        now = time.time()
        mods = self.mods_held()
        combo = [m for m in mods if m != "Shift"]
        shift = "Shift" in mods

        if vk == 0x08 and not combo:   # 백스페이스: 쓰던 글자를 지움
            if self.tokens and self.tokens[-1]["kind"] == "text" and self.tokens[-1]["units"]:
                units = self.tokens[-1]["units"]
                units.pop()
                if not units:
                    self.tokens.pop()
                elif units[-1][0] == "j":
                    units[-1] = (units[-1][0], units[-1][1], now)   # 조합 중인 글자 다시 밝게
                return
            self.add_key_token("⌫")
            return

        unit = None
        if not combo:
            if 0x41 <= vk <= 0x5A:
                letter = chr(vk).lower()
                if self.korean_active() and not self.caps:
                    unit = ("j", key_to_jamo(letter, shift), now)
                elif shift:
                    style = self.cfg["shift_style"]
                    if style == "badge":           # [Shift+S]
                        self.add_key_token("Shift+" + letter.upper())
                        return
                    up = letter if self.caps else letter.upper()
                    unit = ("c", "⇧" + up if style == "mark" else up, now)   # ⇧S / S
                else:
                    unit = ("c", letter.upper() if self.caps else letter, now)
            elif 0x30 <= vk <= 0x39:
                unit = ("c", SHIFT_DIGITS[chr(vk)] if shift else chr(vk), now)
            elif vk in SYM:
                unit = ("c", SYM[vk][1 if shift else 0], now)
            elif vk == 0x20:
                unit = ("c", " ", now)
        if unit is not None:
            if self.tokens and self.tokens[-1]["kind"] == "text":
                self.tokens[-1]["units"].append(unit)
            else:
                self.tokens.append({"kind": "text", "units": [unit]})
        else:
            name = NAMES.get(vk) or (chr(vk) if 0x30 <= vk <= 0x5A else f"0x{vk:02X}")
            self.add_key_token("+".join(mods + [name]) if mods else name)
        self.tokens = self.tokens[-200:]

    def add_key_token(self, label):
        self.tokens.append({"kind": "key", "label": label, "t": time.time()})

    def clear_history(self):
        self.tokens = []
        self.draw_history()

    @staticmethod
    def text_chars(units):
        """units -> [(글자, 시각, 사용 unit 수)]"""
        out, i = [], 0
        while i < len(units):
            if units[i][0] == "j":
                j = i
                while j < len(units) and units[j][0] == "j":
                    j += 1
                k = i
                for ch, n in compose([x[1] for x in units[i:j]]):
                    out.append((ch, max(x[2] for x in units[k:k + n]), n))
                    k += n
                i = j
            else:
                out.append((units[i][1], units[i][2], 1))
                i += 1
        # 단어(공백으로 구분) 단위로 같이 사라지도록 단어 안 글자들의 시각을 맞춤
        i = 0
        while i < len(out):
            if out[i][0] == " ":
                i += 1
                continue
            j = i
            while j < len(out) and out[j][0] != " ":
                j += 1
            t = max(x[1] for x in out[i:j])
            for k in range(i, j):
                out[k] = (out[k][0], t, out[k][2])
            i = j
        return out

    def expire(self, now):
        life = self.cfg["hold"] + self.cfg["fade"]
        keep = []
        for tok in self.tokens:
            if tok["kind"] == "key":
                if now - tok["t"] < life:
                    keep.append(tok)
                continue
            drop = 0
            for ch, t, n in self.text_chars(tok["units"]):
                if now - t >= life:
                    drop += n
                else:
                    break
            if drop:
                del tok["units"][:drop]
            if tok["units"]:
                keep.append(tok)
        self.tokens = keep

    def measure(self, font, s):
        k = (id(font), s)
        w = self._mcache.get(k)
        if w is None:
            w = self._mcache[k] = font.measure(s)
        return w

    def tick_history(self):
        if self.tokens or not self._hist_was_empty:
            self.expire(time.time())
            self.draw_history()
        self.root.after(33, self.tick_history)   # ~30fps 로 부드럽게

    def draw_history(self):
        c = self.canvas
        c.delete("hist")
        self._hist_was_empty = not self.tokens
        if not self.tokens:
            return
        now = time.time()
        hold, fade = self.cfg["hold"], self.cfg["fade"]
        bg = self.cfg["bg"]
        x0, y0, x1, _ = self.hist_box
        x0 += self.badge_w + round(self.u * 0.25)
        maxw = x1 - x0
        lh = self.line_h
        bm = round(self.u * 0.12)     # 키 배지 좌우 여백
        bp = round(self.u * 0.18)     # 키 배지 안쪽 여백

        # 1) 요소 나열
        elems = []
        for tok in self.tokens:
            if tok["kind"] == "text":
                for ch, t, _ in self.text_chars(tok["units"]):
                    elems.append(("c", ch, t))
            else:
                elems.append(("k", tok["label"], tok["t"]))
                if tok["label"] == "⏎":
                    elems.append(("nl", None, None))
        # 2) 줄바꿈 배치
        lines, line, x = [], [], 0
        for kind, val, t in elems:
            if kind == "nl":
                lines.append(line)
                line, x = [], 0
                continue
            if kind == "c":
                w = self.measure(self.font_hist, val)
                if x + w > maxw and line:
                    lines.append(line)
                    line, x = [], 0
                    if val == " ":
                        continue
                line.append((kind, val, t, x, w))
                x += w
            else:
                w = self.measure(self.font_badge, val) + bp * 2
                if x + bm + w > maxw and line:
                    lines.append(line)
                    line, x = [], 0
                xx = x + (bm if x else 0)
                line.append((kind, val, t, xx, w))
                x = xx + w + bm
        if line:
            lines.append(line)
        # 3) 마지막 N줄만 그림 (오래된 글자일수록 서서히 사라짐)
        for li, line in enumerate(lines[-self.cfg["lines"]:]):
            y = y0 + li * lh
            for kind, val, t, xx, w in line:
                p = min(1.0, max(0.0, (now - t - hold) / fade))
                a = 1 - p * p * (3 - 2 * p)    # smoothstep: 천천히 시작해서 천천히 끝남
                if a <= 0:
                    continue
                if kind == "c":
                    if val != " ":
                        c.create_text(x0 + xx, y + lh / 2, text=val, anchor="w", font=self.font_hist,
                                      fill=mix(HIST_FG, bg, a), tags="hist")
                else:
                    self._rrect(x0 + xx, y + lh * 0.12, x0 + xx + w, y + lh * 0.88, round(lh * 0.2),
                                fill=mix(BADGE_BG, bg, a), outline=mix("#777777", bg, a), tags="hist")
                    c.create_text(x0 + xx + w / 2, y + lh / 2, text=val, font=self.font_badge,
                                  fill=mix(HIST_FG, bg, a), tags="hist")

    # ================= 창 이동 / 크기 =================
    def in_grip(self, e):
        return e.x > self.W - self.grip - 4 and e.y > self.H - self.grip - 4

    def on_hover(self, e):
        self.canvas.configure(cursor="size_nw_se" if self.in_grip(e) else "fleur")

    def on_press(self, e):
        if self.in_grip(e):
            self._resize = (e.x_root, self.W, self.cfg["scale"])
        else:
            self._resize = None
            self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def on_motion(self, e):
        if self._resize:
            sx, sw, ss = self._resize
            self._pending_scale = ss * max(100, sw + e.x_root - sx) / sw
            if not self._redraw_pending:
                self._redraw_pending = True
                self.root.after(30, self._apply_pending_scale)
        else:
            self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _apply_pending_scale(self):
        self._redraw_pending = False
        self.set_scale(self._pending_scale, save=False)

    def on_release(self, e):
        self._resize = None
        self.save()

    def quit(self):
        self.save()
        self.cap.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    p = argparse.ArgumentParser(description="강의용 키보드/마우스 시각화 (VMware 입력 포함)")
    p.add_argument("--scale", type=float, help="크기 배율 (기본 1.25, 저장된 값 사용)")
    p.add_argument("--bg", help="배경색 (OBS 크로마키면 #00ff00)")
    p.add_argument("--accent", help="눌린 키 색")
    p.add_argument("--x", type=int)
    p.add_argument("--y", type=int)
    p.add_argument("--debug", action="store_true")
    p.add_argument("--no-hook", action="store_true", help="LL 훅 끄기 (Raw Input만)")
    p.add_argument("--no-raw", action="store_true", help="Raw Input 끄기 (훅만)")
    KeyViz(p.parse_args()).run()


if __name__ == "__main__":
    main()
