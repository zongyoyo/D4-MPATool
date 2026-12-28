"""Window front end for mpa_tc: fill in a command -> frame hex, paste frames -> explanation, serial monitor.

Usage: python mpa_tc_gui.py. Needs mpa_tc.exe and serial_port.py beside this file. build_exe.py packs them into FS8C_MPA/, which runs without Python.
All encoding, decoding and range checks happen in mpa_tc, all port access in serial_port; this file holds only widgets and labels.
"""
import collections
import csv
import ctypes
import datetime
import os
import pathlib
import re
import subprocess
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from typing import NamedTuple

import serial_port

AUTHOR, VERSION = "Zucknight", "1.2.0"
HERE = pathlib.Path(__file__).resolve().parent
EXE = HERE / "mpa_tc.exe"
REFRESH_MS = 150  # typing pause before the frame is rebuilt
HV_SETS = 20
BAUDS = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
DEFAULT_BAUD = 115200  # MSS_UART_init of both UARTs in the MPA firmware
POLL_MS = 30
# project folder / log. Packed, this file is in FS8C_MPA/runtime/app: go up to the folder that holds FS8C_MPA, because build_exe.py empties FS8C_MPA itself
LOG_DIR = (HERE.parents[2] if HERE.parts[-2:] == ("runtime", "app") else HERE) / "log"
MAX_LINES = 5000  # oldest lines go first; keeps a day of monitoring from eating the memory

# ---- look ----

FACE = "Microsoft JhengHei UI"
BODY, SMALL, BOLD, TITLE = (FACE, 10), (FACE, 9), (FACE, 10, "bold"), (FACE, 15, "bold")
HEX_FONT = ("Consolas", 12)
SIGNATURE = ("Segoe Script", 10)
LOG_SIZES, DEFAULT_LOG_SIZE = range(8, 21), 11  # font size of the monitor log

NAVY, NAVY_HOVER, NAVY_ON, ON_NAVY, ON_NAVY_DIM = "#16232F", "#1F3241", "#2B4759", "#E4ECF2", "#8FA5B5"
PAGE, CARD, INK, MUTED, LINE = "#EEF2F5", "#FFFFFF", "#1B2730", "#5A6B78", "#CBD5DC"
BLOCK = "#E6ECF0"  # buttons and unselected choices
ACCENT, ACCENT_DARK, ACCENT_TINT = "#0F766E", "#0B5750", "#CDEBE5"
SENT_FLASH, FLASH_MS = "#7FDDA0", 900  # background of a line that has just gone out
BAD, BAD_DARK, BAD_TINT, NOTE_INK, NOTE_TINT = "#B3261E", "#8C1D18", "#FCE8E6", "#7A4B00", "#FFF3D6"

# frame parts: name, first byte, end byte (negative = from the end), background
FRAME_PARTS = [
    ("Header", 0, 2, "#DDE4E9"),
    ("Type", 2, 3, "#CFE3F7"),
    ("長度", 3, 5, "#E2DAF5"),
    ("ApID", 5, 6, "#BFE8DF"),
    ("資料", 6, -3, "#FFEBB8"),
    ("Checksum", -3, -2, "#F8D3CD"),
    ("Trailer", -2, None, "#DDE4E9"),
]


def px(widget, size):
    """size in 96-dpi pixels -> pixels on this display"""
    return round(size * widget.winfo_fpixels("1i") / 96)


def apply_style(root):
    p = lambda size: px(root, size)
    style = ttk.Style(root)
    style.theme_use("clam")  # the native theme ignores colors
    style.configure(".", font=BODY, background=CARD, foreground=INK)
    style.configure("TEntry", fieldbackground=CARD, bordercolor=LINE, lightcolor=CARD, darkcolor=CARD, padding=p(4))
    style.map("TEntry", bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)])
    style.configure("Bad.TEntry", fieldbackground=BAD_TINT, bordercolor=BAD, lightcolor=BAD)
    style.map("Bad.TEntry", bordercolor=[("focus", BAD)], lightcolor=[("focus", BAD)])
    style.configure("TCombobox", fieldbackground=CARD, background=BLOCK, bordercolor=LINE, lightcolor=CARD, darkcolor=CARD, arrowcolor=MUTED, arrowsize=p(12), padding=p(4))
    style.map("TCombobox", fieldbackground=[("disabled", PAGE), ("readonly", CARD)], foreground=[("disabled", MUTED)], bordercolor=[("focus", ACCENT)],
              selectbackground=[("readonly", CARD)], selectforeground=[("readonly", INK)])
    root.option_add("*TCombobox*Listbox.font", BODY)
    style.configure("TButton", background=BLOCK, bordercolor=BLOCK, lightcolor=BLOCK, darkcolor=BLOCK, relief="flat", padding=(p(12), p(4)), width=0)
    style.map("TButton", background=[("disabled", PAGE), ("active", LINE)], foreground=[("disabled", ON_NAVY_DIM)], bordercolor=[("focus", ACCENT)])
    style.configure("TScrollbar", background=LINE, troughcolor=CARD, bordercolor=CARD, lightcolor=LINE, darkcolor=LINE, arrowcolor=MUTED, gripcount=0)
    style.map("TScrollbar", background=[("disabled", CARD), ("active", MUTED)], lightcolor=[("disabled", CARD)], darkcolor=[("disabled", CARD)],
              arrowcolor=[("disabled", CARD)])
    style.configure("Stop.TButton", background=BAD, foreground="white", bordercolor=BAD, lightcolor=BAD, darkcolor=BAD, font=BOLD)
    style.map("Stop.TButton", background=[("disabled", NAVY_HOVER), ("active", BAD_DARK)], foreground=[("disabled", ON_NAVY_DIM)],
              bordercolor=[("disabled", NAVY_HOVER), ("focus", "white")], lightcolor=[("disabled", NAVY_HOVER)], darkcolor=[("disabled", NAVY_HOVER)])
    style.configure("Main.TButton", background=ACCENT, foreground="white", bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT, font=BOLD)
    style.map("Main.TButton", background=[("disabled", LINE), ("active", ACCENT_DARK)], foreground=[("disabled", MUTED)],
              bordercolor=[("disabled", LINE), ("focus", INK)], lightcolor=[("disabled", LINE)], darkcolor=[("disabled", LINE)])


def label(parent, text, font=BODY, color=INK, **options):
    """Text starts exactly at the widget's left edge, so it lines up with the boxes below it."""
    options = {"padx": 0, "pady": 0, "bd": 0, "highlightthickness": 0, **options}
    return tk.Label(parent, text=text, font=font, fg=color, bg=parent.cget("bg"), justify="left", **options)


def card(parent):
    return tk.Frame(parent, bg=CARD, highlightbackground=LINE, highlightthickness=1, padx=px(parent, 18), pady=px(parent, 16))


NAVY_COLORS = (NAVY, NAVY_HOVER, NAVY_ON, ON_NAVY)  # normal, hover, selected, text
LIGHT_COLORS = (BLOCK, LINE, ACCENT_TINT, INK)


class FrameView(tk.Frame):
    """Legend, one line of text, and a frame as hex with every part in its color."""

    def __init__(self, parent, title, height=4):
        super().__init__(parent, bg=CARD)
        p = lambda size: px(self, size)
        self.columnconfigure(0, weight=1)
        legend = self.legend = tk.Frame(self, bg=CARD)
        legend.grid(row=0, column=0, sticky="w")
        label(legend, title, BOLD).pack(side="left", padx=(0, p(10)))
        for name, _, _, color in FRAME_PARTS:
            tk.Label(legend, text=name, font=SMALL, fg=INK, bg=color, padx=p(7)).pack(side="left", padx=(0, p(4)))
        self.message = label(self, "")
        self.message.grid(row=1, column=0, sticky="w", pady=p(8))  # above the frame: stays next to it for short and long frames
        self.output = tk.Text(self, height=height, width=40, font=HEX_FONT, wrap="word", state="disabled", bd=0, padx=0, bg=CARD, fg=INK, spacing1=p(3), spacing3=p(3), highlightthickness=0)
        self.output.grid(row=2, column=0, sticky="ew")
        for name, _, _, color in FRAME_PARTS:
            self.output.tag_configure(name, background=color)

    def show(self, frame_hex, spaced=True, parts=True):
        count, step = len(frame_hex) // 2, 3 if spaced else 2  # step = characters per byte
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", spaced_hex(frame_hex) if spaced else frame_hex)
        if count and parts:
            for name, first, end, _ in FRAME_PARTS:
                first, end, _ = slice(first, end).indices(count)
                self.output.tag_add(name, f"1.0+{first * step}c", f"1.0+{end * step - (step - 2)}c")
        self.output.configure(state="disabled")


def spaced_hex(frame_hex):
    return " ".join(frame_hex[i:i + 2] for i in range(0, len(frame_hex), 2))


class Block(tk.Frame):
    """Clickable block [code | text | tick]. Radio button when value is given, else an on/off switch.

    Own widget: tk's flat buttons move their text by 1 px when selected, and a code typed into the text
    shifts what follows, because digits and letters differ in width. Here each part has its own column.
    """

    def __init__(self, parent, text, variable, value=None, code="", code_side="w", tick=False, font=BODY, pad_y=5, colors=LIGHT_COLORS, command=None):
        super().__init__(parent, padx=px(parent, 10), pady=px(parent, pad_y), highlightthickness=1, highlightbackground=parent.cget("bg"),
                         highlightcolor=ACCENT, cursor="hand2", takefocus=True)
        self.variable, self.value, self.colors, self.command = variable, value, colors, command
        self.hover = False
        self.columnconfigure(1, weight=1)
        self.code, self.text, self.tick = (label(self, part, font, colors[3]) for part in (code, text, "" if tick else None))
        width = tkfont.Font(font=font).measure
        if code:
            gap = px(self, 10)
            self.columnconfigure(0, minsize=width("DD") + gap)  # DD = widest two-character code
            self.code.grid(row=0, column=0, sticky=code_side, padx=(0, gap))
        self.text.grid(row=0, column=1, sticky="w")
        self.has_tick = tick
        if tick:
            self.columnconfigure(2, minsize=width("✓") + px(self, 8))
            self.tick.grid(row=0, column=2, sticky="e")
        for widget in (self, self.code, self.text, self.tick):
            widget.bind("<Button-1>", lambda _: self.press())
            widget.bind("<Enter>", lambda _: self.set_hover(True))
            widget.bind("<Leave>", lambda _: self.set_hover(False))
        self.bind("<space>", lambda _: self.press())
        self.bind("<Return>", lambda _: self.press())
        variable.trace_add("write", lambda *_: self.paint())
        self.paint()

    def is_on(self):
        return self.variable.get() == self.value if self.value is not None else bool(self.variable.get())

    def press(self):
        self.focus_set()
        self.variable.set(self.value if self.value is not None else not self.variable.get())
        if self.command is not None:
            self.command()

    def set_hover(self, hover):
        self.hover = hover
        self.paint()

    def paint(self):
        normal, hover, selected, _ = self.colors
        color = selected if self.is_on() else hover if self.hover else normal
        for widget in (self, self.code, self.text, self.tick):
            widget.configure(bg=color)
        if self.has_tick:
            self.tick.configure(text="✓" if self.is_on() else "")  # not by color alone


# ---- commands ----

ENTRY, CHOICE = "entry", "choice"


class Field(NamedTuple):
    kind: str
    key: str
    label: str
    value: object  # ENTRY: default text; CHOICE: (value, text) options, the first is the default
    hint: str = ""
    section: str = ""


class Command(NamedTuple):
    name: str
    title: str
    description: str
    fields: list
    note: str = ""


# ApID order, first = 0x10
COMMANDS = [
    Command("clk", "MPA_CLK", "讀取時間", []),
    Command("standby", "MPA_Standby", "回到待機模式", []),
    Command("working", "MPA_Working", "進入工作模式", []),
    Command("adc_set", "MPA_ADC_SET", "設定 ADC 遮蔽通道",
            [Field(ENTRY, "times", "遮蔽次數 times", "30", "0 = 一直遮蔽"), Field(ENTRY, "seq", "序號 seq", "0")]),
    Command("clear_faults", "MPA_CLEAR_FAULTS", "清除錯誤計數", []),
    Command("hk", "MPA_HK", "設定 HK 回傳週期", [Field(ENTRY, "period", "週期 period", "50", "單位 0.1 秒，0 = 停止")]),
    Command("sw", "MPA_SW", "科學資料傳送", [Field(CHOICE, "mode", "模式 mode", [("stop", "停止"), ("real", "真實資料"), ("test", "測試資料")])]),
    Command("atten_in", "MPA_Ctrl_Atten_In", "打開衰減器", []),
    Command("atten_out", "MPA_Ctrl_Atten_Out", "關閉衰減器", []),
    Command("hv_set", "MPA_HV_SET", "設定 MPA 高壓",
            [Field(ENTRY, "duration", "每組秒數 duration", "0", "0 = 停止"), Field(ENTRY, "times", "整表重複次數 times", "1", "0 到 65535")],
            "規格寫 duration 255 = 持續輸出，但目前韌體當成 255 秒。"),
    Command("sad", "MPA_CMD_SAD", "傳送時間、位置、姿態",
            [Field(ENTRY, "year", "年 year", "", section="時間（UTC）"), Field(ENTRY, "day", "第幾天 day", "", "1 月 1 日 = 1"),
             Field(ENTRY, "hour", "時 hour", ""), Field(ENTRY, "minute", "分 minute", ""), Field(ENTRY, "second", "秒 second", ""),
             Field(ENTRY, "subsecond", "次秒 subsecond", "0", "1/256 秒"),
             Field(ENTRY, "x", "X", "", section="位置（ECI，公尺）"), Field(ENTRY, "y", "Y", ""), Field(ENTRY, "z", "Z", ""),
             Field(ENTRY, "q1", "q1", "", section="姿態四元數（ECI 到衛星本體）"), Field(ENTRY, "q2", "q2", ""), Field(ENTRY, "q3", "q3", ""),
             Field(ENTRY, "q4", "q4", ""), Field(ENTRY, "seq", "序號 seq", "0", section="其他")]),
    Command("sel_obc", "MPA_SEL_OBC", "選擇 OBC", [Field(CHOICE, "obc", "OBC", [("A", "OBC-A"), ("B", "OBC-B")])]),
    Command("deb", "MPA_DEB", "除錯設定",
            [Field(CHOICE, "code", "功能 code", [
                ("0x00", "停用 Working Mode 功能"), ("0xAA", "進入 Working Mode"), ("0xFF", "不進入 Working Mode"),
                ("0xBB", "開啟能階除錯訊息"), ("0xCC", "關閉能階除錯訊息"), ("0xDD", "一個 UART 送 TM，另一個送除錯訊息"),
                ("0xEE", "兩個 UART 都送 TM"), ("0x11", "開啟 Analog_SoH 傳送"), ("0x22", "關閉 Analog_SoH 傳送"),
                ("0x33", "開啟 Digital_HK 傳送"), ("0x44", "關閉 Digital_HK 傳送"), ("0x55", "開啟科學資料傳送"),
                ("0x66", "關閉科學資料傳送")])],
            "55 和 66 在目前的韌體還沒有實作，會被當成錯誤參數。"),
    Command("ssd_hv_set", "MPA_SSD_HV_SET", "設定 SSD 高壓",
            [Field(ENTRY, "duration", "秒數 duration", "1", "0 到 255"), Field(ENTRY, "voltage", "電壓 voltage", "30", "30 到 80 V"),
             Field(ENTRY, "seq", "序號 seq", "0")],
            "duration 0：規格寫停止，但目前韌體會持續開啟高壓。要關閉請改送 MPA_Standby。"),
]
APID = {command.name: 0x10 + i for i, command in enumerate(COMMANDS)}

TC_NAMES = {APID[command.name]: command.description for command in COMMANDS}
TM_NAMES = {0x20: "Time_Log", 0x21: "Digital_HK", 0x22: "Analog_SoH", 0x23: "HV_Feedback"}  # TM v2.5.3 command list

HIGH_VOLTAGE = ["hv_set", "ssd_hv_set"]
GROUPS = [
    ("模式與時間", ["standby", "working", "clk", "sad"]),
    ("量測與回傳", ["adc_set", "hk", "sw", "clear_faults"]),
    ("高壓", HIGH_VOLTAGE),
    ("硬體與除錯", ["atten_in", "atten_out", "sel_obc", "deb"]),
]


def run_tool(*args, stdin=""):
    """Returns (exit code, stdout, stderr) of mpa_tc."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    done = subprocess.run([str(EXE), *args], input=stdin, capture_output=True, text=True, timeout=10, creationflags=flags)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def explain_error(message):
    """(field key, Chinese text) for the errors a form can cause; anything else stays as mpa_tc wrote it, key None."""
    match = re.fullmatch(r"error: (\w+)=(.*): need a (?:whole )?number ?(?:(-?\d+)\.\.(-?\d+))?", message)
    if match is None:
        return None, message
    key, value, low, high = match.groups()
    if value == "":
        return key, f"{key} 還沒填"
    return key, f"{key} 不能是 {value}，要填 {low} 到 {high} 的整數" if low else f"{key} 不能是 {value}，要填數字"


# ---- pages ----


class Form(tk.Frame):
    """Inputs of one command. arguments() = the mpa_tc command line."""

    def __init__(self, parent, command, channel_names, on_change):
        super().__init__(parent, bg=CARD)
        self.command, self.on_change = command, on_change
        self.values = {}    # field key -> variable
        self.entries = {}   # field key or setN -> entry widgets, to mark a bad one
        self.channels = []  # adc_set: one BooleanVar per channel
        self.voltages = []  # hv_set: (top, bottom) per set

        head = tk.Frame(self, bg=CARD)
        head.pack(anchor="w")
        descent = lambda font: tkfont.Font(font=font).metrics("descent")
        label(head, command.description, TITLE).pack(side="left")
        label(head, f"{command.title}　0x{APID[command.name]:02X}", BODY, MUTED).pack(  # shares the title's baseline
            side="left", padx=self.p(12), anchor="s", pady=(0, descent(TITLE) - descent(BODY)))
        if command.name in HIGH_VOLTAGE:
            tk.Label(head, text="高壓", font=BOLD, fg="white", bg=BAD, padx=self.p(8)).pack(side="left")

        row = None
        for field in command.fields:
            if row is None or field.section:
                if field.section:
                    title = tk.Frame(self, bg=CARD)
                    title.pack(anchor="w", pady=(self.p(14), 0))
                    label(title, field.section, BOLD).pack(side="left")
                    if field.key == "year":
                        ttk.Button(title, text="填入現在時間", command=self.fill_time).pack(side="left", padx=self.p(10))
                row = tk.Frame(self, bg=CARD)
                row.pack(anchor="w", pady=(self.p(6 if field.section else 14), 0))
            self.build_field(row, field)
        if not command.fields:
            label(self, "這個指令沒有參數，直接複製下方的封包即可。", color=MUTED).pack(anchor="w", pady=(self.p(14), 0))
        if command.name == "adc_set":
            self.build_channels(channel_names)
        elif command.name == "hv_set":
            self.build_voltages()
        if command.note:
            tk.Label(self, text=command.note, font=BODY, fg=NOTE_INK, bg=NOTE_TINT, padx=self.p(12), pady=self.p(7)).pack(anchor="w", pady=(self.p(14), 0))

    def p(self, size):
        return px(self, size)

    def watch(self, variable):
        variable.trace_add("write", lambda *_: self.on_change())
        return variable

    def entry(self, parent, key, value, width):
        variable = self.watch(tk.StringVar(value=value))
        widget = ttk.Entry(parent, textvariable=variable, width=width, font=BODY)
        self.entries.setdefault(key, []).append(widget)
        return variable, widget

    def build_field(self, row, field):
        cell = tk.Frame(row, bg=CARD)
        cell.pack(side="left", anchor="n", padx=(0, self.p(14)))
        label(cell, field.label, SMALL, MUTED).pack(anchor="w")
        if field.kind == ENTRY:
            self.values[field.key], widget = self.entry(cell, field.key, field.value, 11)
            widget.pack(anchor="w", pady=(self.p(2), 0))
        else:
            variable = self.values[field.key] = self.watch(tk.StringVar(value=field.value[0][0]))
            options = tk.Frame(cell, bg=CARD)
            options.pack(anchor="w", pady=(self.p(2), 0))
            rows = 1 if len(field.value) <= 3 else (len(field.value) + 1) // 2  # long lists read down two columns
            for i, (value, text) in enumerate(field.value):
                code = value[2:] if value.startswith("0x") else ""
                options.columnconfigure(i // rows, uniform="options")
                Block(options, text, variable, value, code, tick=True).grid(
                    row=i % rows, column=i // rows, sticky="ew", padx=(0, self.p(6)), pady=(0, self.p(6)))
        if field.hint:
            label(cell, field.hint, SMALL, MUTED).pack(anchor="w")

    def build_channels(self, names):
        bar = tk.Frame(self, bg=CARD)
        bar.pack(anchor="w", pady=(self.p(14), self.p(6)))
        self.channel_count = label(bar, "", BOLD)
        self.channel_count.pack(side="left", padx=(0, self.p(12)))
        ttk.Button(bar, text="全選", command=lambda: self.set_all_channels(True)).pack(side="left")
        ttk.Button(bar, text="全不選", command=lambda: self.set_all_channels(False)).pack(side="left", padx=self.p(6))
        label(bar, "點一下通道就會遮蔽，再點一次取消。", SMALL, MUTED).pack(side="left", padx=self.p(6))
        grid = tk.Frame(self, bg=CARD)
        grid.pack(anchor="w")
        for i, name in enumerate(names):  # one column per mask byte
            variable = self.watch(tk.BooleanVar(value=False))
            variable.trace_add("write", lambda *_: self.count_channels())
            self.channels.append(variable)
            grid.columnconfigure(i // 8, uniform="channels")
            Block(grid, name, variable, code=str(i + 1), code_side="e", tick=True, font=SMALL, pad_y=3).grid(
                row=i % 8, column=i // 8, sticky="ew", padx=(0, self.p(4)), pady=(0, self.p(4)))
        self.count_channels()

    def count_channels(self):
        self.channel_count.configure(text=f"已遮蔽 {sum(v.get() for v in self.channels)} / {len(self.channels)} 個通道")

    def set_all_channels(self, value):
        for variable in self.channels:
            variable.set(value)

    def build_voltages(self):
        bar = tk.Frame(self, bg=CARD)
        bar.pack(anchor="w", pady=(self.p(14), self.p(8)))
        top, bottom = tk.StringVar(value="0"), tk.StringVar(value="0")
        label(bar, "全部填成", BOLD).pack(side="left", padx=(0, self.p(8)))
        for text, variable in (("上電極", top), ("下電極", bottom)):
            label(bar, text, SMALL, MUTED).pack(side="left")
            ttk.Entry(bar, textvariable=variable, width=6, font=BODY).pack(side="left", padx=(self.p(4), self.p(10)))
        ttk.Button(bar, text="套用到 20 組", command=lambda: self.set_all_voltages(top.get(), bottom.get())).pack(side="left")
        label(bar, "單位 V，0 到 2000", SMALL, MUTED).pack(side="left", padx=self.p(10))
        grid = tk.Frame(self, bg=CARD)
        grid.pack(anchor="w")
        per_block = 5
        for block in range(HV_SETS // per_block):
            column = block * 4
            grid.columnconfigure(column + 3, minsize=self.p(16))
            for offset, text in enumerate(("上電極", "下電極"), start=1):
                label(grid, text, SMALL, MUTED).grid(row=0, column=column + offset, sticky="w", padx=self.p(2))
        for i in range(HV_SETS):
            row, column = i % per_block + 1, i // per_block * 4
            label(grid, str(i + 1), BOLD, MUTED).grid(row=row, column=column, sticky="e", padx=(0, self.p(4)))
            pair = []
            for offset in (1, 2):
                variable, widget = self.entry(grid, f"set{i + 1}", "0", 6)
                widget.grid(row=row, column=column + offset, padx=self.p(2), pady=self.p(2))
                pair.append(variable)
            self.voltages.append(tuple(pair))

    def set_all_voltages(self, top, bottom):
        for pair in self.voltages:
            pair[0].set(top)
            pair[1].set(bottom)

    def fill_time(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        fields = {"year": now.year, "day": now.timetuple().tm_yday, "hour": now.hour, "minute": now.minute, "second": now.second,
                  "subsecond": now.microsecond * 256 // 1_000_000}
        for key, value in fields.items():
            self.values[key].set(str(value))

    def mark_bad(self, bad_key):
        for key, widgets in self.entries.items():
            for widget in widgets:
                widget.configure(style="Bad.TEntry" if key == bad_key else "TEntry")

    def arguments(self):
        args = [self.command.name] + [f"{key}={variable.get().strip()}" for key, variable in self.values.items()]
        if self.channels:
            args.append("mask=" + (",".join(str(i) for i, v in enumerate(self.channels, start=1) if v.get()) or "none"))
        args += [f"set{i}={top.get().strip()}/{bottom.get().strip()}" for i, (top, bottom) in enumerate(self.voltages, start=1)]
        return args


class EncodePage(tk.Frame):
    def __init__(self, parent, channel_names, on_send, on_connect):
        """on_send(bytes) sends a frame; on_connect() is what the send button does while no port is open."""
        super().__init__(parent, bg=PAGE)
        p = lambda size: px(self, size)
        self.on_send, self.on_connect = on_send, on_connect
        self.port = ""  # name of the open port
        self.pending = None
        self.frame_hex = ""
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        menu = tk.Frame(self, bg=NAVY, padx=p(8), pady=p(4))
        menu.grid(row=0, column=0, rowspan=2, sticky="ns")
        self.selected = tk.StringVar()
        self.menu_items = {}
        descriptions = {command.name: command.description for command in COMMANDS}
        for title, names in GROUPS:
            label(menu, title, SMALL, ON_NAVY_DIM).pack(anchor="w", padx=p(10) + 1, pady=(p(12), p(2)))
            for name in names:
                item = Block(menu, descriptions[name], self.selected, name, f"{APID[name]:02X}", colors=NAVY_COLORS,
                             command=lambda: self.select(self.selected.get()))
                item.pack(fill="x")
                self.menu_items[name] = item

        area = card(self)
        area.grid(row=0, column=1, sticky="nsew", padx=p(14), pady=p(14))
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        self.forms = {}
        for command in COMMANDS:
            form = Form(area, command, channel_names, self.schedule)
            form.grid(row=0, column=0, sticky="nsew")
            self.forms[command.name] = form
        self.build_result(p)
        self.select("standby")

    def build_result(self, p):
        result = card(self)
        result.grid(row=1, column=1, sticky="ew", padx=p(14), pady=(0, p(14)))
        result.columnconfigure(0, weight=1)
        self.view = FrameView(result, "封包")
        self.view.grid(row=0, column=0, sticky="ew")
        self.output, self.message = self.view.output, self.view.message
        side = tk.Frame(result, bg=CARD)
        side.grid(row=0, column=1, sticky="n", padx=(p(14), 0))
        self.send_button = ttk.Button(side, style="Main.TButton", command=self.send)
        self.send_button.pack(fill="x")
        self.copy_button = ttk.Button(side, text="複製封包", command=self.copy)
        self.copy_button.pack(fill="x", pady=(p(6), 0))
        self.spaced = tk.BooleanVar(value=True)
        Block(side, "每個 byte 加空格", self.spaced, tick=True, font=SMALL, command=self.show).pack(fill="x", pady=(p(6), 0))

    def select(self, name):
        self.selected.set(name)
        self.current = self.forms[name]
        self.current.tkraise()
        self.refresh()

    def schedule(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
        self.pending = self.after(REFRESH_MS, self.refresh)

    def refresh(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        code, out, err = run_tool("encode", *self.current.arguments())
        self.frame_hex = out if code == 0 else ""
        bad_key = None
        if code != 0:
            bad_key, text = explain_error(err)
            self.message.configure(text=text, fg=BAD)
        elif err:  # encoded, but mpa_tc warns: the command's note says why
            self.message.configure(text=f"共 {len(out) // 2} bytes。注意：{self.current.command.note}", fg=BAD)
        else:
            self.message.configure(text=f"共 {len(out) // 2} bytes", fg=MUTED)
        self.current.mark_bad(bad_key)
        self.show()

    def text(self):
        return spaced_hex(self.frame_hex) if self.spaced.get() else self.frame_hex

    def show(self):
        self.view.show(self.frame_hex, self.spaced.get())
        self.copy_button.configure(state="normal" if self.frame_hex else "disabled")
        self.show_send()

    def show_send(self):
        self.send_button.configure(text=f"送出到 {self.port}" if self.port else "連線後送出…", state="normal" if self.frame_hex or not self.port else "disabled")

    def set_port(self, name):
        self.port = name
        self.show_send()

    def copy(self):
        self.refresh()  # typing may be newer than the last refresh
        if self.frame_hex:
            self.clipboard_clear()
            self.clipboard_append(self.text())
            self.copy_button.configure(text="已複製")
            self.after(1200, lambda: self.copy_button.configure(text="複製封包"))

    def send(self):
        if not self.port:
            self.on_connect()
            return
        self.refresh()
        if not self.frame_hex:
            return
        command = self.current.command
        if command.name in HIGH_VOLTAGE and not messagebox.askokcancel(
                "送出高壓指令", f"要把「{command.description}」送到 {self.port} 嗎？\n這個指令會改變高壓輸出。\n\n注意：{command.note}", icon="warning", default="cancel", parent=self):
            return
        self.on_send(bytes.fromhex(self.frame_hex))


class DecodePage(tk.Frame):
    EMPTY = "貼上封包後，這裡會列出指令內容。"

    def __init__(self, parent):
        super().__init__(parent, bg=PAGE)
        p = lambda size: px(self, size)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        source = card(self)
        source.grid(row=0, column=0, sticky="ew", padx=p(14), pady=p(14))
        source.columnconfigure(0, weight=1)
        label(source, "貼上封包", TITLE).grid(row=0, column=0, sticky="w")
        ttk.Button(source, text="清除", command=lambda: self.input.delete("1.0", "end")).grid(row=0, column=1, sticky="e")
        label(source, "TC 和 TM 都可以。十六進位，可以一次貼好幾個；空格、逗號、0x 都可以。", SMALL, MUTED).grid(row=1, column=0, sticky="w", pady=(p(2), p(8)))
        self.input = tk.Text(source, height=6, font=HEX_FONT, wrap="word", undo=True, relief="flat", bg=PAGE, fg=INK, padx=p(8), pady=p(6),
                             highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT)
        self.input.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.input.bind("<<Modified>>", self.changed)

        result = card(self)
        result.grid(row=1, column=0, sticky="nsew", padx=p(14), pady=(0, p(14)))
        result.columnconfigure(0, weight=1)
        result.rowconfigure(1, weight=1)
        label(result, "解讀結果", TITLE).grid(row=0, column=0, sticky="w")
        self.output = tk.Text(result, height=8, font=HEX_FONT, wrap="word", state="disabled", bd=0, padx=0, bg=CARD, fg=INK, highlightthickness=0)
        self.output.grid(row=1, column=0, sticky="nsew", pady=p(8))
        bar = ttk.Scrollbar(result, command=self.output.yview)
        bar.grid(row=1, column=1, sticky="ns")
        self.output.configure(yscrollcommand=bar.set)
        self.output.tag_configure("command", foreground=ACCENT, font=(*HEX_FONT, "bold"), spacing1=p(6))
        self.output.tag_configure("error", foreground=BAD, background=BAD_TINT)
        self.output.tag_configure("empty", foreground=MUTED, font=BODY)
        label(result, "HVPS TMP 顯示的是感測器電壓，規格沒有提供換算成溫度的公式。", SMALL, MUTED).grid(row=2, column=0, sticky="w")
        self.refresh()

    def load(self, text):
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)

    def changed(self, _event):
        if self.input.edit_modified():
            self.input.edit_modified(False)
            self.refresh()

    def fold(self, lines):
        """Long lists (40 channels) side by side, read down the columns."""
        room = max(self.output.winfo_width() // tkfont.Font(font=HEX_FONT).measure("0"), 100)
        folded, block = [], []
        for line in [*lines, ""]:
            if line.startswith(" "):
                block.append(line)
                continue
            width = max(map(len, block), default=0) + 2
            columns = max(min(3, room // width), 1) if len(block) >= 12 else 1
            rows = -(-len(block) // columns)
            folded += ["".join(text.ljust(width) for text in block[row::rows]).rstrip() for row in range(rows)]
            block = []
            folded.append(line)
        return folded[:-1]

    def refresh(self):
        text = self.input.get("1.0", "end").strip()
        lines = []
        if text:
            # stdin, not arguments: a long paste passes the command-line length limit
            _, out, err = run_tool("decode", stdin=text.encode("ascii", "replace").decode())
            lines = self.fold(out.splitlines()) + err.splitlines()
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        for line in lines:
            tag = "error" if line.startswith(("error", "no frame")) else "" if line.startswith(" ") else "command"
            self.output.insert("end", line + "\n", tag)
        if not lines:
            self.output.insert("end", self.EMPTY, "empty")
        self.output.configure(state="disabled")


class SessionLog:
    """CSV of one connection, opens in Excel. The file appears with its first line."""

    def __init__(self, port, folder):
        self.path = folder / f"MPA_{port}_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv"
        self.file = None

    def write(self, lines):
        """Raises OSError when the file cannot be written."""
        if self.file is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.file = open(self.path, "x", encoding="utf-8-sig", newline="")  # utf-8-sig: Excel takes plain UTF-8 for something else
            csv.writer(self.file).writerow(["時間", "方向", "內容", "檢查", "資料"])
        csv.writer(self.file).writerows(
            [line.time.isoformat(" ", "milliseconds"), line.kind.upper(), line_name(line.data), {None: "", "": "正確"}.get(line.problem, line.problem), line.data.hex(" ").upper()]
            for line in lines)
        self.file.flush()  # a crash loses nothing

    def close(self):
        if self.file is not None:
            self.file.close()


class Line(NamedTuple):
    time: datetime.datetime
    kind: str  # "in" / "out"
    data: bytes

    @property
    def problem(self):
        return serial_port.check_frame(self.data)


class MonitorPage(tk.Frame):
    """Everything sent and received on one port, one frame per line: time | direction | content | data."""

    HINT = "點一條資料，這裡會顯示封包的每一段；按住滑鼠拖曳可以選好幾條。"

    def __init__(self, parent, on_port, on_decode, merged, on_merge, on_standby):
        """on_port(open port or "", status text), on_decode(hex text), on_merge() after the switch `merged` changed, on_standby() sends the standby command"""
        super().__init__(parent, bg=PAGE)
        p = lambda size: px(self, size)
        self.on_port, self.on_decode = on_port, on_decode
        self.link_class = serial_port.SerialLink
        self.link, self.is_open, self.session = None, False, None
        self.splitter = serial_port.FrameSplitter()
        self.lines = collections.deque()
        self.counts = {"in": 0, "out": 0}
        self.flashes = 0
        self.picked = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        self.title_bar = tk.Frame(self, bg=NAVY, padx=p(18), pady=p(10))  # only as a window of its own; merged, the main window has one
        self.title_bar.grid(row=0, column=0, sticky="ew")
        label(self.title_bar, "FS8C MPA 監控", TITLE, ON_NAVY).pack(side="left")
        self.standby_button = ttk.Button(self.title_bar, text="回到待機", style="Stop.TButton", state="disabled", command=on_standby)
        self.standby_button.pack(side="right")
        Block(self.title_bar, "合併視窗", merged, tick=True, font=SMALL, colors=NAVY_COLORS, command=on_merge).pack(side="right", padx=p(10))

        bar = card(self)
        bar.grid(row=1, column=0, sticky="ew", padx=p(14), pady=p(14))
        bar.columnconfigure(3, weight=1)
        label(bar, "COM", SMALL, MUTED).grid(row=0, column=0, sticky="w")
        label(bar, "包率", SMALL, MUTED).grid(row=0, column=1, sticky="w", padx=(p(10), 0))
        self.port_box = ttk.Combobox(bar, width=15, font=BODY, state="readonly", postcommand=self.list_ports)
        self.port_box.grid(row=1, column=0)
        self.baud_box = ttk.Combobox(bar, width=9, font=BODY, values=BAUDS)
        self.baud_box.set(DEFAULT_BAUD)
        self.baud_box.grid(row=1, column=1, padx=p(10))
        self.connect_button = ttk.Button(bar, text="連線", style="Main.TButton", command=self.toggle)
        self.connect_button.grid(row=1, column=2)
        ttk.Button(bar, text="紀錄資料夾", command=self.open_log_folder).grid(row=1, column=4, sticky="e", padx=(p(6), 0))
        self.status = label(bar, "未連線", BODY, MUTED)
        self.status.grid(row=2, column=0, columnspan=5, sticky="w", pady=(p(8), 0))

        area = card(self)
        area.grid(row=2, column=0, sticky="nsew", padx=p(14))
        area.columnconfigure(0, weight=1)
        area.rowconfigure(2, weight=1)
        tools = tk.Frame(area, bg=CARD)
        tools.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, p(10)))
        self.count = label(tools, "", BOLD)
        self.count.pack(side="left")
        ttk.Button(tools, text="清除", command=self.clear).pack(side="right")
        self.as_text = tk.BooleanVar(value=False)
        Block(tools, "非封包顯示成文字", self.as_text, tick=True, font=SMALL, command=self.redraw).pack(side="right", padx=p(6))
        self.larger = ttk.Button(tools, text="A＋", command=lambda: self.set_font_size(self.font_size + 1))
        self.larger.pack(side="right")
        self.size_label = label(tools, "", SMALL, MUTED, width=3, anchor="center")
        self.size_label.pack(side="right")
        self.smaller = ttk.Button(tools, text="A－", command=lambda: self.set_font_size(self.font_size - 1))
        self.smaller.pack(side="right")

        # shared font objects: a new size reaches every line at once
        self.data_font, self.time_font = tkfont.Font(family="Consolas"), tkfont.Font(family="Consolas")
        self.kind_font, self.name_font = tkfont.Font(family="Consolas", weight="bold"), tkfont.Font(family=FACE)
        columns = dict(width=1, bd=0, padx=0, bg=CARD, fg=INK, highlightthickness=0, cursor="arrow")  # the window sets the width, not the font
        self.head = tk.Text(area, height=1, font=self.name_font, **columns)
        self.head.insert("1.0", "時間\t方向\t內容\t資料")
        self.head.configure(state="disabled", fg=MUTED, takefocus=False)
        self.head.bindtags((str(self.head),))  # a caption, not a text to click into
        self.head.grid(row=1, column=0, sticky="ew")
        self.log = tk.Text(area, height=1, font=self.data_font, wrap="word", state="disabled", spacing1=p(3), spacing3=p(3),
                           selectbackground=ACCENT_TINT, selectforeground=INK, inactiveselectbackground=ACCENT_TINT, **columns)
        self.log.grid(row=2, column=0, sticky="nsew", pady=(p(4), 0))
        scroll = ttk.Scrollbar(area, command=self.log.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)
        self.log.tag_configure("time", font=self.time_font, foreground=MUTED)
        self.log.tag_configure("in", font=self.kind_font, foreground="#1D5FA8")
        self.log.tag_configure("out", font=self.kind_font, foreground=ACCENT)
        self.log.tag_configure("name", font=self.name_font)
        self.log.tag_configure("bad", font=self.name_font, foreground=BAD)
        self.log.tag_configure("note", font=self.name_font, foreground=NOTE_INK)
        self.log.tag_configure("empty", font=BODY, foreground=MUTED)
        self.log.tag_configure("picked", background=ACCENT_TINT)
        self.log.tag_raise("sel")
        self.log.bind("<ButtonRelease-1>", self.click)
        self.log.bind("<Double-Button-1>", self.pick_and_decode)
        self.log.bind("<Control-MouseWheel>", self.wheel_font_size)
        self.set_font_size(DEFAULT_LOG_SIZE)
        area.rowconfigure(2, minsize=p(200))

        detail = card(self)
        detail.grid(row=3, column=0, sticky="ew", padx=p(14), pady=p(14))
        detail.columnconfigure(0, weight=1)
        self.view = FrameView(detail, "選取", height=5)
        self.view.update_idletasks()  # legend width
        self.view.grid(row=0, column=0, columnspan=2, sticky="ew")  # the button stands beside the legend, the frame uses the full width below
        detail.columnconfigure(0, minsize=self.view.legend.winfo_reqwidth())
        self.decode_button = ttk.Button(detail, text="解讀內容", command=self.decode)
        self.decode_button.grid(row=0, column=1, sticky="ne", padx=(p(14), 0))
        self.list_ports()
        self.redraw()

    # ---- connection ----

    def list_ports(self):
        ports = serial_port.list_ports()
        names = [f"{name}（{kind}）" if kind else name for name, kind in ports]
        self.port_box.configure(values=names)
        if self.port_box.get() not in names:
            self.port_box.set(names[0] if names and ports[0][1] != "藍牙" else "")  # opening a Bluetooth port can hang for seconds: only when chosen

    def toggle(self):
        if self.link is not None:
            self.link.stop()
            return
        name, baud = self.port_box.get().split("（")[0], self.baud_box.get().strip()
        if not name:
            self.set_status("請先選 COM。選單裡沒有的話，接上裝置後再打開一次選單。", BAD)
        elif not (baud.isascii() and baud.isdigit() and 0 < int(baud) < 2 ** 32):
            self.set_status(f"包率要填正整數，不能是「{baud}」。", BAD)
        else:
            self.link = self.link_class(name, int(baud))
            self.set_status(f"正在開啟 {name}…", MUTED)
            self.show_connection()
            self.poll()

    def ask_connection(self):
        """Something can only be sent after connecting: show where."""
        if self.link is None:
            self.set_status("還沒連線。選好 COM 後按「連線」。", BAD)
            self.connect_button.focus_set()

    def show_connection(self):
        self.connect_button.configure(text="中斷" if self.link else "連線")
        self.port_box.configure(state="disabled" if self.link else "readonly")
        self.baud_box.configure(state="disabled" if self.link else "normal")
        self.on_port(self.link.name if self.is_open else "", self.status.cget("text"))

    def set_status(self, text, color):
        self.status.configure(text=text, fg=color)

    def poll(self):
        new = []
        while not self.link.events.empty():
            kind, time, value = self.link.events.get()
            if kind == "in":
                new += [Line(at, "in", data) for at, data in self.splitter.feed(time, value)]
            elif kind == "out":
                new.append(Line(time, "out", value))
            elif kind == "open":
                self.is_open = True
                self.session = SessionLog(self.link.name, LOG_DIR)
                self.set_status(f"已連線 {self.link.name}，{self.link.baud}", ACCENT)
                self.show_connection()
            elif kind == "bad_bits":
                self.set_status(f"已連線 {self.link.name}，{self.link.baud}。收到損壞的資料，包率可能不對。", BAD)
            elif kind == "closed":
                new += [Line(at, "in", data) for at, data in self.splitter.flush(datetime.datetime.max)]
                self.link, self.is_open = None, False
                self.set_status(value or "未連線", BAD if value else MUTED)
                self.show_connection()
                break
        new += [Line(at, "in", data) for at, data in self.splitter.flush(datetime.datetime.now())]
        if new:
            self.add(new)
            self.save(new)
        if self.link is None:
            self.end_session()
        else:
            self.after(POLL_MS, self.poll)

    def send(self, data):
        self.link.send(data)

    def save(self, new):
        if self.session is None:
            return
        try:
            self.session.write(new)
        except OSError as error:  # keep monitoring; the user has to know that nothing is saved any more
            self.end_session()
            self.set_status(f"紀錄檔寫不進去，之後的資料不會存檔：{error.strerror or error}", BAD)

    def end_session(self):
        if self.session is not None:
            try:
                self.session.close()
            except OSError:  # what could not be written has been reported by save()
                pass
            self.session = None

    def open_log_folder(self):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(LOG_DIR)

    def close(self):
        """Program ends: let the worker give the port back, and save what it still delivered."""
        if self.link is not None:
            self.link.stop()
            self.link.thread.join(1)
            self.poll()

    # ---- font size ----

    def set_font_size(self, size):
        if size not in LOG_SIZES:
            return
        follow = self.log.yview()[1] >= 0.999
        self.font_size = size
        self.data_font.configure(size=size)
        for font in (self.time_font, self.kind_font):
            font.configure(size=size - 1)
        self.name_font.configure(size=size - 2)
        width = lambda font, *texts: max(font.measure(text) for text in texts) + px(self, 16)
        stops = [width(self.time_font, "00:00:00.000")]
        stops.append(stops[-1] + width(self.kind_font, "→ OUT"))
        stops.append(stops[-1] + width(self.name_font, "其他資料", *TC_NAMES.values(), *TM_NAMES.values()))
        for text in (self.head, self.log):
            text.configure(tabs=[str(stop) for stop in stops])
        self.log.tag_configure("line", lmargin2=stops[-1])  # long data goes on below itself
        self.size_label.configure(text=size)
        self.smaller.configure(state="normal" if size - 1 in LOG_SIZES else "disabled")
        self.larger.configure(state="normal" if size + 1 in LOG_SIZES else "disabled")
        if follow:
            self.log.see("end")

    def wheel_font_size(self, event):
        self.set_font_size(self.font_size + (1 if event.delta > 0 else -1))
        return "break"  # no scrolling

    # ---- lines ----

    def add(self, new):
        first = not self.lines
        sent = any(line.kind == "out" for line in new)
        follow = sent or self.log.yview()[1] >= 0.999  # reading older lines: jump only for what the user has just sent
        self.log.configure(state="normal")
        if first:
            self.log.delete("1.0", "end")
        for line in new:
            self.lines.append(line)
            self.counts[line.kind] += 1
            self.write(line)
            if line.kind == "out":
                self.flash_last()
        extra = len(self.lines) - MAX_LINES
        if extra > 0:
            self.log.delete("1.0", f"{extra + 1}.0")
            for _ in range(extra):
                self.lines.popleft()
        self.log.configure(state="disabled")
        if follow:
            self.log.see("end")
        self.show_count()

    def flash_last(self):
        """Green for a moment. The line is only written after the port took every byte, so this confirms the sending."""
        self.flashes += 1
        tag = f"flash{self.flashes}"  # one tag per line: line numbers move when old lines go
        self.log.tag_configure(tag, background=SENT_FLASH)
        self.log.tag_add(tag, "end-2l linestart", "end-1c")
        self.after(FLASH_MS, lambda: self.log.tag_delete(tag))

    def write(self, line):
        problem, name = line.problem, line_name(line.data)
        data = line.data.hex(" ").upper()
        if problem is None:
            if self.as_text.get():
                text = line.data.decode("utf-8", "replace").strip("\r\n").replace("\r", "").replace("\n", " ⏎ ")
                data = "".join(char if char.isprintable() and char != "\ufffd" else "·" for char in text)
        time = f"{line.time:%H:%M:%S}.{line.time.microsecond // 1000:03}"
        parts = [time + "\t", ("line", "time"), {"in": "← IN", "out": "→ OUT"}[line.kind] + "\t", ("line", line.kind), name + "\t", ("line", "name"), data, ("line",)]
        if problem:
            parts += [f"  {problem}", ("line", "bad" if problem == serial_port.BAD_CHECKSUM else "note")]  # every Digital HK has a length note: no alarm color
        self.log.insert("end", *parts, "\n", ("line",))

    def redraw(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        for line in self.lines:
            self.write(line)
        if not self.lines:
            self.log.insert("end", "選好 COM 和包率，按「連線」後，收到和送出的資料會列在這裡。", "empty")
        self.log.configure(state="disabled")
        self.log.see("end")
        self.show_count()
        self.show_picked([])

    def show_count(self):
        self.count.configure(text=f"收到 {self.counts['in']}　送出 {self.counts['out']}")

    def clear(self):
        self.lines.clear()
        self.counts = {"in": 0, "out": 0}
        self.redraw()

    # ---- selection ----

    def pick(self):
        """Whole lines: those touched by the marked text, else the clicked one."""
        marked = self.log.tag_ranges("sel")
        first, last = (self.log.index(mark) for mark in marked) if marked else (self.log.index("insert"),) * 2
        first, last_line = int(first.split(".")[0]), int(last.split(".")[0])
        if marked and last.endswith(".0") and last_line > first:
            last_line -= 1  # marked up to the start of a line: that line is not in it
        lines = list(self.lines)[first - 1:last_line]
        self.log.tag_remove("picked", "1.0", "end")
        if lines:
            self.log.tag_add("picked", f"{first}.0", f"{first + len(lines)}.0")
        self.show_picked(lines)

    def click(self, _event=None):
        """One TM frame is explained at once; a TC or several lines wait for the button."""
        self.pick()
        frames = self.picked_frames()
        if len(self.picked) == 1 and frames and frames[0][2] == 0x22:
            self.decode()

    def pick_and_decode(self, _event):
        self.pick()
        self.decode()
        return "break"  # no word marking

    def show_picked(self, lines):
        self.picked = lines
        self.decode_button.configure(state="normal" if self.picked_frames() else "disabled")
        if not lines:
            self.view.message.configure(text=self.HINT, fg=MUTED)
            self.view.show("")
            return
        data = lines[0].data
        problem = serial_port.check_frame(data)
        if problem is None:
            text = f"不是完整封包，{len(data)} bytes"
        else:
            text = f"{'TC' if data[2] == 0x11 else 'TM' if data[2] == 0x22 else f'Type {data[2]:02X}'} 0x{data[5]:02X} {frame_name(data)}，{len(data)} bytes，{problem or 'checksum 正確'}"
        if len(lines) > 1:
            text = f"選了 {len(lines)} 條，顯示第一條：{text}"
        self.view.message.configure(text=text, fg=BAD if problem == serial_port.BAD_CHECKSUM else NOTE_INK if problem else MUTED)
        self.view.show(data.hex().upper(), parts=problem is not None)

    def picked_frames(self):
        return [line.data for line in self.picked if line.problem is not None]

    def decode(self):
        frames = self.picked_frames()
        if frames:
            self.on_decode("\n".join(frame.hex(" ").upper() for frame in frames))


def line_name(data):
    return "其他資料" if serial_port.check_frame(data) is None else frame_name(data)


def frame_name(frame):
    return {0x11: TC_NAMES, 0x22: TM_NAMES}.get(frame[2], {}).get(frame[5], "未知封包")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("FS8C MPA 指令工具")
        self.configure(bg=PAGE)
        apply_style(self)
        p = lambda size: px(self, size)
        channel_names = [line.strip().split(" ", 1)[1] for line in run_tool("channels")[1].splitlines()]

        self.header = header = tk.Frame(self, bg=NAVY, padx=p(18), pady=p(10))
        header.pack(fill="x")
        label(header, "FS8C MPA 指令工具", TITLE, ON_NAVY).pack(side="left", padx=(0, p(24)))
        label(header, "規格 TC v2.5.1、TM v2.5.3", SMALL, ON_NAVY_DIM).pack(side="right")
        self.port_label = label(header, "", SMALL, ON_NAVY)
        self.port_label.pack(side="right", padx=p(18))
        self.standby_frame = bytes.fromhex(run_tool("encode", "standby")[1])
        self.standby_button = ttk.Button(header, text="回到待機", style="Stop.TButton", state="disabled", command=self.send_standby)
        self.standby_button.pack(side="right")
        footer = tk.Frame(self, bg=NAVY, padx=p(18), pady=p(3))
        footer.pack(side="bottom", fill="x")
        label(footer, f"v{VERSION}", SMALL, ON_NAVY_DIM).pack(side="right")
        label(footer, AUTHOR, SIGNATURE, ON_NAVY).pack(side="right", padx=p(10))
        self.panes = tk.PanedWindow(self, bg=LINE, bd=0, sashwidth=p(5), sashrelief="flat", sashcursor="sb_h_double_arrow")
        self.panes.pack(fill="both", expand=True)
        body = self.body = tk.Frame(self.panes, bg=PAGE)
        self.panes.add(body, stretch="always")
        self.panes.bind("<Map>", lambda _: self.panes.paneconfigure(body, sticky="nsew"))  # Tk skips the layout while the window is hidden and does not catch up: ask again
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.merged = tk.BooleanVar(value=False)  # monitor beside the pages in this window
        Block(header, "合併視窗", self.merged, tick=True, font=SMALL, colors=NAVY_COLORS, command=self.merge_changed).pack(side="right", padx=p(10))
        self.monitor_page = MonitorPage(self.panes, self.port_changed, self.decode, self.merged, self.merge_changed, self.send_standby)
        self.encode_page = EncodePage(body, channel_names, self.send, self.ask_connection)
        self.decode_page = DecodePage(body)
        self.pages = {"encode": self.encode_page, "decode": self.decode_page}
        self.encode_page.grid(row=0, column=0, sticky="nsew")
        self.decode_page.grid(row=0, column=0, sticky="nsew")
        self.page = tk.StringVar()
        self.monitor_is_window = False  # True once the page has been turned into a window of its own
        for name, text in (("encode", "產生封包"), ("decode", "解讀封包")):
            Block(header, text, self.page, name, font=BOLD, colors=NAVY_COLORS, command=lambda: self.open_page(self.page.get())).pack(side="left", padx=(0, p(4)))
        self.monitor_item = Block(header, "監控", self.page, "monitor", font=BOLD, colors=NAVY_COLORS, command=self.show_monitor)
        self.monitor_item.pack(side="left")
        self.shown = "encode"  # page in this window
        self.open_page("encode")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())

    def open_page(self, name):
        self.shown = name
        self.page.set(name)
        self.pages[name].tkraise()

    def send(self, data):
        self.monitor_page.send(data)
        self.show_monitor()

    def ask_connection(self):
        self.show_monitor()
        self.monitor_page.ask_connection()

    def send_standby(self):
        """No question asked: this is the way out when something goes wrong."""
        self.send(self.standby_frame)

    def show_monitor(self):
        """Merged it is always in sight; else open its window or bring it to the front."""
        self.page.set(self.shown)  # the menu item opens a window, it is no page of this one
        if self.merged.get():
            return
        page = str(self.monitor_page)
        if not self.monitor_is_window:
            self.monitor_page.title_bar.grid(sticky="nsew")
            self.monitor_page.rowconfigure(0, minsize=self.header.winfo_reqheight())  # both bars level when the windows are side by side
            self.tk.call("wm", "manage", page)  # turns the frame itself into a window: log and connection carry over
            self.monitor_is_window = True
            self.tk.call("wm", "title", page, "FS8C MPA 監控")
            self.tk.call("wm", "protocol", page, "WM_DELETE_WINDOW", self.register(lambda: self.tk.call("wm", "withdraw", page)))
            self.update_idletasks()
            width, height = max(self.monitor_page.winfo_reqwidth(), px(self, 640)), max(self.winfo_height(), self.monitor_page.winfo_reqheight())
            self.tk.call("wm", "minsize", page, self.monitor_page.winfo_reqwidth(), self.monitor_page.winfo_reqheight())
            left, right = self.winfo_x(), self.winfo_x() + self.winfo_width()
            free_right = self.winfo_screenwidth() - right
            x = min(right, self.winfo_screenwidth() - width) if free_right >= left else max(left - width, 0)  # beside this window, on the roomier side
            self.tk.call("wm", "geometry", page, f"{width}x{height}+{max(x, 0)}+{max(self.winfo_y(), 0)}")
        if self.tk.call("wm", "state", page) != "normal":  # closed or minimized; on a visible window this would take the keyboard from the main one
            self.tk.call("wm", "deiconify", page)
        self.monitor_page.tkraise()

    def merge_changed(self):
        """The switch was pressed, in this window or in the monitor's."""
        if self.merged.get():
            self.merge_windows()
        else:
            self.split_windows()

    def merge_windows(self):
        self.update_idletasks()
        screen, own, monitor = self.winfo_screenwidth(), self.winfo_width(), self.monitor_page
        needed = [self.body.winfo_reqwidth(), monitor.winfo_reqwidth()]
        least = sum(needed) + int(self.panes.cget("sashwidth"))
        if least > screen:
            self.merged.set(False)
            messagebox.showinfo("螢幕寬度不夠", f"合併後的視窗至少要 {least} 點寬，這個螢幕只有 {screen} 點。\n\n請繼續使用兩個視窗，或在 Windows 設定調低顯示比例。", parent=self)
            return
        width = max(monitor.winfo_width(), needed[1]) if self.monitor_is_window else needed[1]
        if self.monitor_is_window:
            self.tk.call("wm", "forget", str(monitor))
            self.monitor_is_window = False
        monitor.title_bar.grid_remove()
        monitor.rowconfigure(0, minsize=0)
        self.monitor_item.pack_forget()
        self.panes.paneconfigure(self.body, minsize=needed[0], stretch="never")  # extra width goes to the log: its lines are the longest
        self.panes.add(monitor, minsize=needed[1], stretch="always")
        self.split_width = own  # to go back to
        self.update_idletasks()
        self.minsize(least, self.winfo_reqheight())
        if self.state() == "normal":
            width = max(least, min(own + width, screen))
            border = self.winfo_rootx() - self.winfo_x()
            x = max(min(self.winfo_x(), screen - width - border), -border)
            self.geometry(f"{width}x{max(self.winfo_height(), self.winfo_reqheight())}+{x}+{max(self.winfo_y(), 0)}")
        if self.state() == "iconic":  # switched from the monitor's window
            self.deiconify()
        self.update_idletasks()
        self.panes.sash_place(0, max(needed[0], min(own, self.winfo_width() - needed[1])), 0)
        self.lift()

    def split_windows(self):
        self.panes.forget(self.monitor_page)
        self.panes.paneconfigure(self.body, stretch="always")
        self.monitor_item.pack(side="left")
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        if self.state() == "normal":
            self.geometry(f"{max(self.split_width, self.winfo_reqwidth())}x{self.winfo_height()}")
        self.update_idletasks()
        self.show_monitor()

    def port_changed(self, name, text):
        """name = open port, "" = none"""
        self.encode_page.set_port(name)
        self.port_label.configure(text=text if name else "")
        for button in (self.standby_button, self.monitor_page.standby_button):
            button.configure(state="normal" if name else "disabled")

    def decode(self, text):
        self.decode_page.load(text)
        self.open_page("decode")
        if self.state() == "iconic":
            self.deiconify()
        self.lift()

    def close(self):
        self.monitor_page.close()
        self.destroy()


def main():
    if sys.platform == "win32":
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
    if not EXE.exists():
        tk.Tk().withdraw()
        messagebox.showerror("找不到 mpa_tc.exe", f"這個檔案應該在：\n{EXE}\n\n請重新複製整個 FS8C_MPA 資料夾，或執行 build_exe.py 重新產生。")
        return
    App().mainloop()


if __name__ == "__main__":
    main()
