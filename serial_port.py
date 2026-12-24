"""Serial port for the monitor page: list ports, send/receive on a worker thread, cut the received bytes into frames.

Win32 calls through ctypes, no extra package needed. Always 8N1 without flow control, as the MPA firmware sets both of its UARTs.
"""
import ctypes
import datetime
import queue
import threading
import winreg
from ctypes import wintypes

HEADER, TRAILER = b"\x55\xAA", b"\xFB\xF2"
FRAME_EXTRA = 6  # frame size = length field + 6: header 2, type 1, checksum 1, trailer 2
IDLE_S = 0.05  # silence that ends a line which is no complete frame; above the 16 ms USB adapters may hold data back
READ_WAIT_MS = 20  # longest wait of one read, so also the longest delay before a queued frame goes out
WRITE_WAIT_MS = 2000
DRIVER_BUFFER = 65536


# ---- ports ----

def list_ports():
    """[(name, kind)], USB first. kind: "USB", "藍牙" or ""."""
    ports = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                device, name, _ = winreg.EnumValue(key, i)
                device = device.upper()
                ports.append((name, "藍牙" if "BTHMODEM" in device else "USB" if "VCP" in device or "USB" in device else ""))
    except FileNotFoundError:  # key exists only while there is a port
        pass
    return sorted(ports, key=lambda port: (["USB", "", "藍牙"].index(port[1]), len(port[0]), port[0]))


class DCB(ctypes.Structure):
    _fields_ = [("DCBlength", wintypes.DWORD), ("BaudRate", wintypes.DWORD), ("flags", wintypes.DWORD), ("wReserved", wintypes.WORD), ("XonLim", wintypes.WORD),
                ("XoffLim", wintypes.WORD), ("ByteSize", ctypes.c_ubyte), ("Parity", ctypes.c_ubyte), ("StopBits", ctypes.c_ubyte), ("XonChar", ctypes.c_char),
                ("XoffChar", ctypes.c_char), ("ErrorChar", ctypes.c_char), ("EofChar", ctypes.c_char), ("EvtChar", ctypes.c_char), ("wReserved1", wintypes.WORD)]


DCB_FLAGS = 1 | 1 << 4 | 1 << 12  # fBinary, DTR on, RTS on; no parity check, no flow control
BAD_BITS = 0x2 | 0x4 | 0x8  # CE_OVERRUN, CE_RXPARITY, CE_FRAME

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
for name, arguments in {
    "SetupComm": [wintypes.DWORD, wintypes.DWORD],
    "GetCommState": [ctypes.POINTER(DCB)],
    "SetCommState": [ctypes.POINTER(DCB)],
    "SetCommTimeouts": [ctypes.POINTER(wintypes.DWORD * 5)],
    "PurgeComm": [wintypes.DWORD],
    "ClearCommError": [wintypes.LPDWORD, wintypes.LPVOID],
    "ReadFile": [wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPVOID],
    "WriteFile": [wintypes.LPCVOID, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPVOID],
    "CloseHandle": [],
}.items():
    getattr(kernel32, name).argtypes = [wintypes.HANDLE, *arguments]


class WindowsPort:
    """One open COM port. Every failure is an OSError with a text for the user."""

    def __init__(self, name, baud):
        self.name = name
        self.handle = kernel32.CreateFileW("\\\\.\\" + name, 0xC0000000, 0, None, 3, 0, None)  # read + write, not shared, must exist
        if self.handle == wintypes.HANDLE(-1).value:
            code = ctypes.get_last_error()
            raise OSError({2: f"找不到 {name}", 5: f"{name} 正被其他程式使用"}.get(code) or f"無法開啟 {name}：{ctypes.FormatError(code)}")
        try:
            dcb = DCB(DCBlength=ctypes.sizeof(DCB))
            self.call("SetupComm", DRIVER_BUFFER, DRIVER_BUFFER)
            self.call("GetCommState", dcb)
            dcb.BaudRate, dcb.flags, dcb.ByteSize, dcb.Parity, dcb.StopBits = baud, DCB_FLAGS, 8, 0, 0
            if not kernel32.SetCommState(self.handle, dcb):
                raise OSError(f"{name} 不支援包率 {baud}")
            # first two at maximum: a read returns as soon as there is any data, after READ_WAIT_MS at the latest
            self.call("SetCommTimeouts", (wintypes.DWORD * 5)(0xFFFFFFFF, 0xFFFFFFFF, READ_WAIT_MS, 0, WRITE_WAIT_MS))
            self.call("PurgeComm", 0x4 | 0x8)  # drop what arrived before
        except OSError:
            self.close()
            raise
        self.buffer = ctypes.create_string_buffer(4096)

    def call(self, function, *args):
        if not getattr(kernel32, function)(self.handle, *args):
            raise OSError(f"{self.name} 連線中斷：{ctypes.FormatError(ctypes.get_last_error())}")

    def read(self):
        count = wintypes.DWORD()
        self.call("ReadFile", self.buffer, len(self.buffer), count, None)
        return self.buffer.raw[:count.value]

    def write(self, data):
        count = wintypes.DWORD()
        self.call("WriteFile", data, len(data), count, None)
        if count.value != len(data):
            raise OSError(f"{self.name} 送出逾時，只送出 {count.value} / {len(data)} bytes")

    def has_bad_bits(self):
        """True when bytes were damaged since the last call. Also how an unplugged adapter shows up."""
        errors = wintypes.DWORD()
        self.call("ClearCommError", errors, None)
        return bool(errors.value & BAD_BITS)

    def close(self):
        kernel32.CloseHandle(self.handle)


class SerialLink:
    """Owns one port on a worker thread: opening a Bluetooth port can block for seconds, and arrival times must not depend on the window.

    events: (kind, time, value) = ("open", t, None), ("in" / "out", t, bytes), ("bad_bits", t, None), ("closed", t, reason; "" = asked for). "closed" is always last.
    """

    def __init__(self, name, baud, open_port=WindowsPort):
        self.name, self.baud, self.open_port = name, baud, open_port
        self.events, self.outgoing = queue.SimpleQueue(), queue.SimpleQueue()
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def send(self, data):
        self.outgoing.put(data)

    def stop(self):
        self.stopping.set()

    def report(self, kind, value=None):
        self.events.put((kind, datetime.datetime.now(), value))

    def run(self):
        try:
            port = self.open_port(self.name, self.baud)
        except OSError as error:
            self.report("closed", str(error))
            return
        self.report("open")
        reason = ""
        try:
            while not self.stopping.is_set():
                while not self.outgoing.empty():
                    data = self.outgoing.get()
                    port.write(data)
                    self.report("out", data)
                data = port.read()
                if data:
                    self.report("in", data)
                if port.has_bad_bits():
                    self.report("bad_bits")
        except OSError as error:
            reason = str(error)
        port.close()
        self.report("closed", reason)


# ---- frames ----

class FrameSplitter:
    """Cuts received bytes into lines: one frame per line, anything else until IDLE_S of silence. Never drops a byte.

    The length field alone is not enough: it counts its own 2 bytes in every frame but the firmware's Digital HK (0x44 in 76 bytes). So a frame ends where
    either count puts the trailer, else at the first trailer that is followed by a new header, else at the silence.
    """

    def __init__(self):
        self.data, self.started, self.last = bytearray(), None, None

    def feed(self, time, data):
        """-> [(time of first byte, bytes)]"""
        lines = self.flush(time)
        if not self.data:
            self.started = time
        self.data += data
        self.last = time
        while (size := self.line_size()) > 0:
            lines.append((self.started, bytes(self.data[:size])))
            del self.data[:size]
            self.started = time
        return lines

    def flush(self, now):
        if not self.data or (now - self.last).total_seconds() < IDLE_S:
            return []
        lines = [(self.started, bytes(self.data))]
        self.data.clear()
        return lines

    def line_size(self):
        """Bytes of the first line in the buffer, 0 = not complete yet."""
        start = self.data.find(HEADER)
        if start != 0:
            return max(start, 0)  # something else before a header
        if len(self.data) >= 5:
            size = int.from_bytes(self.data[3:5], "big") + FRAME_EXTRA
            for end in (size, size + 2):
                if self.data[end - 2:end] == TRAILER:
                    return end
        end = self.data.find(TRAILER + HEADER)
        return end + 2 if end > 0 else 0


BAD_CHECKSUM = "checksum 錯誤"


def check_frame(data):
    """What is wrong with the frame: "" = nothing, None = this is no frame."""
    if len(data) < 9 or not (data.startswith(HEADER) and data.endswith(TRAILER)):
        return None
    if sum(data[2:-3]) & 0xFF != data[-3]:
        return BAD_CHECKSUM
    expected = int.from_bytes(data[3:5], "big") + FRAME_EXTRA
    return "" if expected == len(data) else f"長度欄換算是 {expected} bytes"
