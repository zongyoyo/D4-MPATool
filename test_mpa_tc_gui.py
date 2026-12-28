"""Drives the real mpa_tc_gui widgets (window kept off screen). Usage: python test_mpa_tc_gui.py"""
import csv
import pathlib
import queue
import sys
import tempfile
import time

import mpa_tc_gui as gui
import serial_port

# frames from FS8C_TC v2.5.1
HV = "55AA11005619FFFFFF" + "00C8" * 40 + "BDFBF2"
SAD = "55AA1100281A07EB014F0C1E1E000068F330000F42400007A1203F6C835E00000000000000003EC3EF140051FBF2"
SAMPLES = {
    "clk": ({}, "55AA110004101035FBF2"),
    "standby": ({}, "55AA110004114D73FBF2"),
    "working": ({}, "55AA11000412D4FBFBF2"),
    "adc_set": ({"times": 30}, "55AA11000A131E0000000000004CFBF2"),
    "clear_faults": ({}, "55AA11000414CFF8FBF2"),
    "hk": ({"period": 50}, "55AA11000415325CFBF2"),
    "sw": ({"mode": "real"}, "55AA11000416012CFBF2"),
    "atten_in": ({}, "55AA110004176692FBF2"),
    "atten_out": ({}, "55AA110004185582FBF2"),
    "hv_set": ({"duration": 255, "times": 65535}, HV),
    "sad": ({"year": 2027, "day": 335, "hour": 12, "minute": 30, "second": 30, "x": 6878000, "y": 1000000, "z": 500000,
             "q1": 0.9238795, "q2": 0, "q3": 0, "q4": 0.3826834}, SAD),
    "sel_obc": ({"obc": "A"}, "55AA1100041BCAFAFBF2"),
    "deb": ({"code": "0xAA"}, "55AA1100041CAADBFBF2"),
    "ssd_hv_set": ({"duration": 255, "voltage": 80}, "55AA1100061DFF500083FBF2"),
}
checks = failures = 0


def check(ok, what):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print("FAIL", what)


app = gui.App()
app.withdraw()
errors = []
app.report_callback_exception = lambda *error: errors.append(error)  # Tk otherwise only prints these
tab, reader = app.encode_page, app.decode_page
check(set(tab.forms) == set(tab.menu_items) == set(SAMPLES), "every command has a form and a menu item")


def message():
    return str(tab.message.cget("text"))


for command, (values, frame) in SAMPLES.items():
    tab.select(command)
    form = tab.current
    for key, value in values.items():
        form.values[key].set(str(value))
    if command == "hv_set":
        form.set_all_voltages("200", "200")
    tab.refresh()
    check(tab.frame_hex == frame, f"{command}: {tab.frame_hex} {message()}")
    check(tab.menu_items[command].code.cget("text") == frame[10:12], f"{command}: ApID in the menu")
    colored = [tab.output.get(*tab.output.tag_ranges(part[0])).replace(" ", "") for part in gui.FRAME_PARTS]
    check(colored == [frame[:4], frame[4:6], frame[6:10], frame[10:12], frame[12:-6], frame[-6:-4], frame[-4:]], f"{command}: parts {colored}")

# every choice offered must be accepted
for name, form in tab.forms.items():
    for field in form.command.fields:
        if field.kind == gui.CHOICE:
            tab.select(name)
            for value, _text in field.value:
                form.values[field.key].set(value)
                tab.refresh()
                check(tab.frame_hex != "", f"{name} {value}")

tab.select("adc_set")
tab.current.channels[0].set(True)
tab.current.channels[39].set(True)
tab.refresh()
check(tab.frame_hex[14:24] == "8000000001", "channels 1 and 40")
tab.current.set_all_channels(True)
tab.refresh()
check(tab.frame_hex[14:24] == "FFFFFFFFFF", "all channels")
check("40 / 40" in tab.current.channel_count.cget("text"), "channel count")

# a bad value clears the frame, so an old one cannot be copied
tab.select("hk")
for text, reply in (("256", "period 不能是 256，要填 0 到 255 的整數"), ("", "period 還沒填")):
    tab.current.values["period"].set(text)
    tab.refresh()
    check(tab.frame_hex == "" and message() == reply and str(tab.copy_button.cget("state")) == "disabled", f"bad value {text!r}: {message()}")


def marked():
    return {key for key, widgets in tab.current.entries.items() if str(widgets[0].cget("style")) == "Bad.TEntry"}


check(marked() == {"period"}, f"bad field marked: {marked()}")
tab.current.values["period"].set("5")
tab.refresh()
check(marked() == set(), "mark removed once fixed")
tab.select("hv_set")
tab.current.voltages[2][0].set("2001")
tab.refresh()
check(marked() == {"set3"}, f"bad set marked: {marked()}")
tab.select("ssd_hv_set")
tab.current.values["duration"].set("0")
tab.refresh()
check(tab.frame_hex != "" and "持續開啟高壓" in message(), "SSD duration 0 warns: " + message())

tab.select("sad")
tab.current.fill_time()
tab.refresh()
check(len(tab.frame_hex) == 92, "fill in current time: " + message())

for paste, expected in ((SAMPLES["clk"][1] + "\n" + SAMPLES["hk"][1], ["clk (0x10)", "period=50"]), (HV, ["set20"]), ("55 AA zz", ["not hex"]),
                        ("封包", ["not hex"]), ("55AA22000C20", ["frame not complete"])):
    reader.input.delete("1.0", "end")
    reader.input.insert("1.0", paste)
    app.update()  # delivers <<Modified>>
    shown = reader.output.get("1.0", "end")
    check(all(part in shown for part in expected), f"decode {paste[:20]!r}: {shown!r}")



def blocks(widget):
    found = [widget] if isinstance(widget, gui.Block) else []
    return found + [block for child in widget.winfo_children() for block in blocks(child)]


def one_edge(widgets, what):
    edges = {widget.winfo_rootx() for widget in widgets}
    check(len(edges) == 1, f"left edges differ, {what}: {sorted(edges)}")


# alignment, measured on the laid-out widgets; a withdrawn window has no layout, so show it off screen
app.geometry("-20000-20000")
app.deiconify()
app.update()
one_edge([item.text for item in tab.menu_items.values()], "menu descriptions")
one_edge([item.code for item in tab.menu_items.values()], "menu codes")
for name in ("deb", "adc_set"):
    columns = {}
    for block in blocks(tab.forms[name]):
        columns.setdefault(block.winfo_rootx(), []).append(block.text)
    check(len(columns) == {"deb": 2, "adc_set": 5}[name], f"{name}: {len(columns)} columns")
    for column in columns.values():
        one_edge(column, name + " texts")
for name, form in tab.forms.items():
    one_edge([child for child in form.winfo_children() if child.winfo_manager()], name + " form rows")
one_edge([tab.current.winfo_children()[0], tab.output, tab.message], "form and frame card")
before = tab.menu_items["hk"].text.winfo_rootx(), tab.menu_items["hk"].text.winfo_rooty()
tab.menu_items["hk"].press()
app.update()
check(tab.current is tab.forms["hk"], "menu click opens the form")
check(before == (tab.menu_items["hk"].text.winfo_rootx(), tab.menu_items["hk"].text.winfo_rooty()), "text does not move when selected")
first = blocks(tab.forms["adc_set"])[0]
state = first.variable.get()
first.press()
check(first.variable.get() is not state, "channel click toggles")

# monitor page, on a port that answers from this test

class FakePort:
    def __init__(self, name, baud):
        self.name, self.baud, self.sent, self.incoming, self.broken, self.bad = name, baud, [], queue.SimpleQueue(), False, False
        FakePort.last = self
        if name == "COM_BUSY":
            raise OSError("COM_BUSY 正被其他程式使用")

    def read(self):
        time.sleep(0.005)
        if self.broken:
            raise OSError("連線中斷")
        return b"" if self.incoming.empty() else self.incoming.get()

    def write(self, data):
        self.sent.append(data)

    def has_bad_bits(self):
        bad, self.bad = self.bad, False
        return bad

    def close(self):
        self.closed = True


def wait(condition, what):
    end = time.time() + 3
    while not condition() and time.time() < end:
        app.update()
        time.sleep(0.005)
    check(condition(), what)


def tm(length_field, apid, size):
    body = bytes([0x22, 0, length_field, apid]) + bytes(size - 9)
    return b"\x55\xAA" + body + bytes([sum(body) % 256]) + b"\xFB\xF2"


ANALOG, DIGITAL = tm(0x5C, 0x22, 98), tm(0x44, 0x21, 76)  # sizes and length fields as the firmware sends them
channel_names = [line.strip().split(" ", 1)[1] for line in gui.run_tool("channels")[1].splitlines()]
monitor = app.monitor_page
temp = tempfile.TemporaryDirectory()  # deleted at exit; the tests must not write into the user's log folder
check(gui.LOG_DIR == pathlib.Path(__file__).resolve().parent / "log", f"log folder in the project {gui.LOG_DIR}")
gui.LOG_DIR = pathlib.Path(temp.name) / "logs"
log = lambda: monitor.log.get("1.0", "end").splitlines()
app.open_page("encode")
app.show_monitor()
app.update()
check(monitor.winfo_toplevel() == monitor and app.shown == "encode", "monitor opens as a window of its own, the main window keeps its page")
real_ports, serial_port.list_ports = serial_port.list_ports, lambda: [("COM3", "藍牙")]
monitor.port_box.set("")
monitor.list_ports()
monitor.toggle()
check(monitor.link is None and "請先選 COM" in monitor.status.cget("text"), "a Bluetooth port is never the default")
serial_port.list_ports = lambda: [("COM17", "USB"), ("COM3", "藍牙")]
monitor.list_ports()
check(monitor.port_box.get() == "COM17（USB）", "USB port is the default")
serial_port.list_ports = real_ports
monitor.link_class = lambda name, baud: serial_port.SerialLink(name, baud, FakePort)
monitor.port_box.set("COM_BUSY")
monitor.toggle()
wait(lambda: monitor.link is None, "failed open ends the link")
check("正被其他程式使用" in monitor.status.cget("text"), "failed open is explained")
monitor.baud_box.set("fast")
monitor.toggle()
check(monitor.link is None and "包率" in monitor.status.cget("text"), "bad baud rate is refused")
check(tab.send_button.cget("text") == "連線後送出…", "send button without a port")
standby = lambda: {str(button.cget("state")) for button in (app.standby_button, monitor.standby_button)}
check(standby() == {"disabled"}, "standby needs a port")
check(not gui.LOG_DIR.exists(), "no log file without data")

monitor.port_box.set("COM9（USB）")
monitor.baud_box.set("115200")
monitor.toggle()
wait(lambda: monitor.is_open, "port opens")
port = FakePort.last
check((port.name, port.baud) == ("COM9", 115200), f"port settings {port.name} {port.baud}")
check(tab.send_button.cget("text") == "送出到 COM9" and "COM9" in app.port_label.cget("text"), "main window shows the port")
tab.select("clk")
tab.send_button.invoke()
wait(lambda: len(monitor.lines) == 1, "sent frame is listed")
flashing = lambda: [str(index) for tag in monitor.log.tag_names() if tag.startswith("flash") for index in monitor.log.tag_ranges(tag)]
check(flashing() == ["1.0", "2.0"], f"the sent line flashes {flashing()}")
wait(lambda: not flashing(), "the flash ends")
check(port.sent == [bytes.fromhex(SAMPLES["clk"][1])], "bytes on the wire = the frame shown")
port.incoming.put(ANALOG[:40])
port.incoming.put(ANALOG[40:] + DIGITAL)
port.incoming.put(b"main start\r\n")
wait(lambda: len(monitor.lines) == 4, f"four lines, got {len(monitor.lines)}")
check([line.data for line in monitor.lines][1:] == [ANALOG, DIGITAL, b"main start\r\n"], "received bytes cut into frames")
rows = [row.split("\t") for row in log()[:4]]
check([row[1:3] for row in rows] == [["→ OUT", "讀取時間"], ["← IN", "Analog_SoH"], ["← IN", "Digital_HK"], ["← IN", "其他資料"]], f"direction and content {rows}")
check(rows[0][3] == "55 AA 11 00 04 10 10 35 FB F2" and len(rows[0][0]) == 12, "time and data columns")
check(rows[2][3].endswith("長度欄換算是 74 bytes"), "wrong length field is pointed out")
check(rows[3][3] == "6D 61 69 6E 20 73 74 61 72 74 0D 0A", "hex by default")
monitor.as_text.set(True)
monitor.redraw()
check(log()[3].endswith("\tmain start") and log()[1].split("\t")[3].startswith("55 AA 22"), "text only for what is no frame")
check(monitor.count.cget("text") == "收到 3　送出 1", monitor.count.cget("text"))

# selection
monitor.log.tag_add("sel", "2.3", "3.5")
monitor.pick()
check([line.data for line in monitor.picked] == [ANALOG, DIGITAL] and str(monitor.decode_button.cget("state")) == "normal", "marked text picks whole lines")
monitor.decode_button.invoke()
app.update()
shown = app.decode_page.output.get("1.0", "end")
check(shown.startswith("analog_soh (0x22)") and "digital_hk (0x21)" in shown and "error" not in shown.split("digital_hk")[0], "TM opens in the decode page")
row = next(row for row in shown.splitlines() if " 1 DAP 5V" in row)
check("15 PSU 6V" in row and "29 PSU I 3V3 Out2" in row, f"40 channels in three columns {row!r}")
check(all(f"{i:2} {name} " in shown for i, name in enumerate(channel_names, 1)), "no channel lost in the columns")
check("Analog_SoH" in monitor.view.message.cget("text"), "picked frame is explained")

# one click on a TM line opens its explanation; TC, text and several lines do not
click = lambda place: (monitor.log.mark_set("insert", place), monitor.log.event_generate("<ButtonRelease-1>"), app.update())
app.open_page("encode")
click("2.3")
check(app.shown == "encode", "several marked lines wait for the button")
monitor.log.tag_remove("sel", "1.0", "end")
for place in ("1.4", "4.4"):
    click(place)
    check(app.shown == "encode" and len(monitor.picked) == 1, f"no page change for line {place}")
for place, name in (("2.4", "analog_soh"), ("3.4", "digital_hk")):
    app.open_page("encode")
    click(place)
    check(app.shown == "decode" and app.decode_page.output.get("1.0", "end").startswith(name), f"click on TM opens {name}")
click("1.4")
monitor.decode_button.invoke()
app.update()
check(app.shown == "decode" and app.decode_page.output.get("1.0", "end").startswith("clk (0x10)"), "picked TC frame opens in the decode page")

# sending brings the monitor up: closed, minimized or behind the main window
above = lambda: app.tk.call("wm", "stackorder", app.monitor_page, "isabove", app) == 1
state = lambda: str(app.tk.call("wm", "state", app.monitor_page))
app.open_page("encode")
tab.select("clk")
count = len(port.sent)
for hide in ("withdraw", "iconify", None):
    if hide:
        app.tk.call("wm", hide, app.monitor_page)
    else:
        app.lift()
    app.update()
    check(state() != "normal" if hide else not above(), f"monitor out of sight: {hide}")
    monitor.log.see("1.0")
    count, listed = count + 1, monitor.counts["out"] + 1
    tab.send_button.invoke()
    wait(lambda: monitor.counts["out"] == listed, f"listed after {hide}")
    last = len(monitor.lines)
    check(len(port.sent) == count and f"{last}.0" in flashing(), f"sent and flashing after {hide}")
    app.update()  # the log scrolls when it is drawn
    check(state() == "normal" and above() and app.shown == "encode", f"monitor on top after {hide}")
    check(monitor.log.yview()[1] >= 0.999, "scrolled to the sent line")
monitor.clear()
wait(lambda: not flashing(), "clearing during a flash")
port.sent.clear()
tab.send_button.invoke()
wait(lambda: len(monitor.lines) == 1, "listed after clearing")
wait(lambda: not flashing(), "flash over")
for data in (ANALOG, ANALOG, ANALOG):
    port.incoming.put(data)
wait(lambda: len(monitor.lines) == 4, "received lines")
check(not flashing(), "received lines do not flash")

# standby: one press, no question, from either window
gui.messagebox.askokcancel = lambda *args, **options: check(False, "standby must not ask")
check(standby() == {"normal"}, "standby ready")
for button in (app.standby_button, monitor.standby_button):
    button.invoke()
wait(lambda: len(port.sent) == 3, "standby sent twice")
check(port.sent[1:] == [bytes.fromhex(SAMPLES["standby"][1])] * 2, "standby frame")
del port.sent[1:]
wait(lambda: monitor.counts["out"] == 3, "standby listed")

# high voltage asks first
asked = []
answer = False
gui.messagebox.askokcancel = lambda *args, **options: asked.append(args) or answer
tab.select("ssd_hv_set")
tab.send_button.invoke()
wait(lambda: port is FakePort.last, "")
time.sleep(0.05)
check(len(asked) == 1 and len(port.sent) == 1, "high voltage not sent without a yes")
answer = True
tab.send_button.invoke()
wait(lambda: len(port.sent) == 2, "high voltage sent after a yes")
wait(lambda: len(monitor.lines) == 7, "listed too")

# merge and split: page, log and connection stay
def switch():
    app.merged.set(not app.merged.get())
    app.merge_changed()
    app.update()


app.open_page("encode")
before = app.winfo_width()
app.winfo_screenwidth = lambda: 1000
told = []
gui.messagebox.showinfo = lambda *args, **options: told.append(args)
switch()
check(len(told) == 1 and not app.merged.get() and monitor.winfo_toplevel() == monitor, "a small screen keeps two windows and says why")
app.winfo_screenwidth = lambda: 4000
switch()
check(monitor.winfo_toplevel() == app and app.shown == "encode" and monitor.is_open and len(log()) >= 5, "merged into the main window")
check(tab.winfo_ismapped() and monitor.winfo_ismapped() and tab.winfo_rootx() + tab.winfo_width() <= monitor.winfo_rootx(), "side by side")
check(tab.winfo_width() >= tab.winfo_reqwidth() and monitor.winfo_width() >= monitor.winfo_reqwidth(), "nothing cut off")
monitor.view.show(ANALOG.hex())
app.update()
check(monitor.view.output.bbox("end-2c") is not None, "the longest frame fits below the log")
check(monitor.view.legend.winfo_rootx() + monitor.view.legend.winfo_width() < monitor.decode_button.winfo_rootx(), "legend and button do not overlap")
check(not monitor.title_bar.winfo_ismapped() and not app.monitor_item.winfo_ismapped(), "no second bar and no menu item when merged")
count = len(monitor.lines)
tab.select("clk")
tab.send_button.invoke()
wait(lambda: len(monitor.lines) == count + 1, "sent while merged")
check(app.shown == "encode" and app.page.get() == "encode", "page stays after sending")
click(f"{next(n for n, line in enumerate(monitor.lines, 1) if line.data == ANALOG)}.4")
check(app.shown == "decode" and monitor.winfo_ismapped(), "TM explained beside the monitor")
app.open_page("encode")
switch()
check(monitor.winfo_toplevel() == monitor and state() == "normal" and app.shown == "encode" and monitor.is_open, "back to its own window")
app.iconify()  # merging from the monitor while the main window is minimized
app.update()
switch()
check(app.state() == "normal" and tab.winfo_ismapped() and tab.winfo_width() >= tab.winfo_reqwidth() and monitor.winfo_width() >= monitor.winfo_reqwidth(), "merging brings a minimized window back")
switch()
check(app.winfo_width() == before and app.monitor_item.winfo_ismapped() and monitor.title_bar.winfo_ismapped(), f"main window as before {before} {app.winfo_width()}")
switch()
switch()
check(monitor.winfo_toplevel() == monitor and app.winfo_width() == before, "again")
del app.winfo_screenwidth
port.sent.pop()

# font size
columns = lambda: [monitor.log.bbox(f"1.{log()[0].index(part)}")[0] for part in ("→", "讀取時間", "55 AA")]
heads = lambda: [monitor.head.bbox(f"1.{at}")[0] for at in (3, 6, 9)]
monitor.log.see("1.0")
app.update()
small = columns()
check(small == heads(), f"captions above their columns {small} {heads()}")
for _ in range(20):
    monitor.larger.invoke()
monitor.log.see("1.0")
app.update()
check(monitor.font_size == 20 and str(monitor.larger.cget("state")) == "disabled", "largest font size")
check(columns() == heads() and columns() > small, f"columns follow the font {columns()} {heads()}")
for _ in range(20):
    monitor.smaller.invoke()
check(monitor.font_size == 8 and str(monitor.smaller.cget("state")) == "disabled", "smallest font size")
monitor.set_font_size(11)
check(monitor.title_bar.winfo_ismapped() and monitor.title_bar.winfo_height() == app.header.winfo_height(), "bar on the monitor window, as high as the main one")
port.bad = True
wait(lambda: "包率可能不對" in monitor.status.cget("text"), "damaged bytes point to the baud rate")

# many lines: oldest go, reading position stays
gui.MAX_LINES = 50
for i in range(60):
    port.incoming.put(ANALOG)
wait(lambda: monitor.counts["in"] == 63, "all frames counted")
check(len(monitor.lines) == 50 and len([row for row in log() if row]) == 50, "log is capped")
port.broken = True
wait(lambda: monitor.link is None, "unplugged port ends the link")
check(standby() == {"disabled"}, "no standby without a port")
files = list(gui.LOG_DIR.iterdir())
rows = list(csv.reader(files[0].open(encoding="utf-8-sig", newline="")))
check(len(files) == 1 and files[0].name.startswith("MPA_COM9_") and rows[0] == ["時間", "方向", "內容", "檢查", "資料"], f"one log file per connection {files}")
check(sum(row[1] == "IN" for row in rows) > gui.MAX_LINES and rows[1][1:] == ["OUT", "讀取時間", "正確", "55 AA 11 00 04 10 10 35 FB F2"], "the file keeps what the window drops and clears")
check([row[2:4] for row in rows[2:5]] == [["Analog_SoH", "正確"], ["Digital_HK", "長度欄換算是 74 bytes"], ["其他資料", ""]], f"names and checks {rows[2:5]}")
check(monitor.status.cget("text") == "連線中斷" and port.closed and tab.send_button.cget("text") == "連線後送出…", "unplugged port is reported everywhere")

# a folder that cannot be made: say so, keep monitoring
gui.LOG_DIR = files[0] / "impossible"
monitor.toggle()
wait(lambda: monitor.is_open, "opens again")
FakePort.last.incoming.put(ANALOG)
wait(lambda: "紀錄檔寫不進去" in monitor.status.cget("text"), "failed log is reported")
count = monitor.counts["in"]
FakePort.last.incoming.put(ANALOG)
wait(lambda: monitor.counts["in"] == count + 1 and monitor.is_open, "monitoring goes on")
gui.LOG_DIR = pathlib.Path(temp.name) / "last"
monitor.toggle()
wait(lambda: monitor.link is None, "closed")
time.sleep(0.01)
monitor.toggle()
wait(lambda: monitor.is_open, "third connection")
FakePort.last.incoming.put(ANALOG[:50])  # cut off by closing the program
time.sleep(0.05)
monitor.close()
check(monitor.link is None and len(next(gui.LOG_DIR.iterdir()).read_text("utf-8-sig").splitlines()) == 2, "closing the program saves what has arrived")
monitor.clear()
check(monitor.count.cget("text") == "收到 0　送出 0" and not monitor.lines, "clear")

check(not errors, f"callback errors: {errors}")
app.destroy()
print(f"{checks} checks, {failures} failures")
sys.exit(failures != 0)
