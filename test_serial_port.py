"""Tests serial_port without a device: frame cutting, checks, Win32 structures, error of a missing port. Usage: python test_serial_port.py"""
import ctypes
import datetime
import random
import sys

import serial_port as sp

checks = failures = 0


def check(ok, what):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print("FAIL", what)


def frame(type_, length_field, payload):
    body = bytes([type_, length_field >> 8, length_field & 0xFF]) + payload
    return b"\x55\xAA" + body + bytes([sum(body) % 256]) + b"\xFB\xF2"


START = datetime.datetime(2026, 1, 1)
at = lambda ms: START + datetime.timedelta(milliseconds=ms)


def split(chunks):
    """chunks = [(ms, bytes)] -> lines, everything flushed at the end"""
    splitter, lines = sp.FrameSplitter(), []
    for ms, data in chunks:
        lines += splitter.feed(at(ms), data)
    return lines + splitter.flush(datetime.datetime.max)


clk = bytes.fromhex("55AA110004101035FBF2")  # TC spec sample
analog = frame(0x22, 0x5C, b"\x22" + bytes(range(89)))  # 98 bytes, length field right
digital = frame(0x22, 0x44, b"\x21" + bytes(67))  # 76 bytes, length field 2 short, as in the firmware
check((len(analog), len(digital)) == (98, 76), "sample sizes")

check(split([(0, clk + analog)]) == [(at(0), clk), (at(0), analog)], "two frames in one read")
check(split([(i, bytes([byte])) for i, byte in enumerate(clk + clk)]) == [(at(0), clk), (at(10), clk)], "byte by byte, each with its own time")
check(split([(0, digital + digital + clk)]) == [(at(0), digital), (at(0), digital), (at(0), clk)], "short length field: cut at the next header")
check(split([(0, digital + b"boot ok\r\n")]) == [(at(0), digital), (at(0), b"boot ok\r\n")], "short length field: text behind it stays apart")
check(split([(0, b"boot ok\r\n" + clk)]) == [(at(0), b"boot ok\r\n"), (at(0), clk)], "text before a frame")
check(split([(0, b"abc"), (10, b"def"), (100, b"ghi")]) == [(at(0), b"abcdef"), (at(100), b"ghi")], "silence ends a line")
check(split([(0, clk[:4]), (200, clk)]) == [(at(0), clk[:4]), (at(200), clk)], "broken-off frame does not eat the next one")
inner = frame(0x22, 3 + 8, b"\x20" + b"\x55\xAA\x11\xFB\xF2\x01\x02")
check(split([(0, inner + clk)]) == [(at(0), inner), (at(0), clk)], "header and trailer inside the data")
huge = b"\x55\xAA\x22\xFF\xFF\x20\x01\xFB\xF2"
check(split([(0, huge + clk)]) == [(at(0), huge), (at(0), clk)], "impossible length field")

# any bytes in any pieces: nothing lost, nothing changed
rng = random.Random(1)
for _ in range(300):
    pieces = [rng.choice([clk, analog, digital, huge, b"\x55", b"\xAA", b"\xFB\xF2", rng.randbytes(rng.randrange(1, 30))]) for _ in range(rng.randrange(1, 12))]
    stream, chunks, ms = b"".join(pieces), [], 0
    position = 0
    while position < len(stream):
        size = rng.randrange(1, 60)
        chunks.append((ms, stream[position:position + size]))
        position, ms = position + size, ms + rng.choice([0, 5, 80])
    check(b"".join(data for _, data in split(chunks)) == stream, f"bytes kept: {stream.hex()}")

check(sp.check_frame(clk) == "" and sp.check_frame(analog) == "", "good frames")
check(sp.check_frame(digital) == "長度欄換算是 74 bytes", "length field mismatch")
check(sp.check_frame(clk[:7] + b"\x36" + clk[8:]) == "checksum 錯誤", "bad checksum")
check(sp.check_frame(b"hello") is None and sp.check_frame(clk[:-1]) is None, "no frame")

# the DCB layout, against a DCB that Windows itself fills in
dcb = sp.DCB()
check(ctypes.sizeof(dcb) == 28, "DCB size in winbase.h")
check(ctypes.windll.kernel32.BuildCommDCBW("baud=57600 parity=E data=7 stop=2", ctypes.byref(dcb)) != 0, "BuildCommDCB")
check((dcb.BaudRate, dcb.ByteSize, dcb.Parity, dcb.StopBits) == (57600, 7, 2, 2), f"DCB fields {dcb.BaudRate} {dcb.ByteSize} {dcb.Parity} {dcb.StopBits}")

link = sp.SerialLink("COM250", 115200)  # through the real Win32 calls
link.thread.join(5)
kind, _, reason = link.events.get(timeout=1)
check((kind, reason) == ("closed", "找不到 COM250"), f"missing port: {kind} {reason}")
check(all(name.startswith("COM") for name, _ in sp.list_ports()), "port list")

print(f"{checks} checks, {failures} failures")
sys.exit(failures != 0)
