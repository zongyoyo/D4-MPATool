"""Tests for the mpa_tc command-line tool. Usage: python test_mpa_tc.py (after building mpa_tc)."""
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
EXE = next((p for p in (HERE / "mpa_tc.exe", HERE / "mpa_tc") if p.exists()), None)
if EXE is None:
    sys.exit("build mpa_tc first")

HV = "55AA11005619FFFFFF" + "00C8" * 40 + "BDFBF2"
SAD = "55AA1100281A07EB014F0C1E1E000068F330000F42400007A1203F6C835E00000000000000003EC3EF140051FBF2"
SAD_ARGS = "sad year=2027 day=335 hour=12 minute=30 second=30 x=6878000 y=1000000 z=500000 q1=0.9238795 q2=0 q3=0 q4=0.3826834"

# Analog_SoH example of FS8C_TM v2.5.3, sheet TM_Trans: raw bytes and the value the sheet calculates for each channel (its checksum cell is empty, added here)
ANALOG = "55AA22005C2207EA01100E000D62F690A520FA4077A023300770000008601BD01BD01B601B60FC00A4A0C5F03100016020B0F87003C0DDE0EFF04D30409097E09A70F940F97001500000019000001E101E101CD01BE00250EF60006D089E0020FBF2"
ANALOG_VALUES = [
    ("DAP 5V", 4.93125), ("DAP 3V3", 3.3025), ("DAP 2V5", 2.5025), ("DAP 1V2", 1.19625),
    ("DAP I 5V", 175.938), ("DAP I 3V3", 37.1875), ("DAP I 2V5", 0), ("DAP I 1V2", 41.875),
    ("DAP TMP1", 27.8125), ("DAP TMP2", 27.8125), ("DAP TMP3", 27.375), ("DAP TMP4", 27.375),
    ("PSU 15V", 15.12), ("PSU 3V3", 3.2925), ("PSU 6V", 5.93812), ("PSU I 15V", 188.253),
    ("PSU I 3V3", 5.72917), ("PSU I 6V", 125.582), ("PSU 5V", 4.96875), ("PSU I 5V", 158.495),
    ("PSU N15V", -14.7917), ("PSU N6V", -5.99844), ("PSU I N15V", 154.375), ("PSU I N6V", 129.125),
    ("PSU 12V", 12.15), ("PSU N12V", -12.355), ("PSU I 12V", -40.5405), ("PSU I N12V", -30.4054),
    ("PSU I 3V3 Out2", 5.46875), ("PSU 3V3 Out2", 0), ("PSU I 3V3 Out1", 6.51042), ("PSU 3V3 Out1", 0),
    ("PSU TMP1", 30.0625), ("PSU TMP2", 30.0625), ("PSU TMP3", 28.8125), ("PSU TMP4", 27.875),
    ("HVPS TMP2", 0.023125), ("HVPS TMP1", 2.39375), ("AFEC TMP1", 27.25), ("AFEC TMP2", 24.3371),
]

# frames from FS8C_TC v2.5.1; text = a piece the decoder must print
SAMPLES = [
    ("clk", "55AA110004101035FBF2", "clk (0x10)"),
    ("standby", "55AA110004114D73FBF2", "standby (0x11)"),
    ("working", "55AA11000412D4FBFBF2", "working (0x12)"),
    ("adc_set times=30 mask=none", "55AA11000A131E0000000000004CFBF2", "no channel masked"),
    ("clear_faults", "55AA11000414CFF8FBF2", "clear_faults (0x14)"),
    ("hk period=50", "55AA11000415325CFBF2", "period=50 (5.0 s)"),
    ("sw mode=real", "55AA11000416012CFBF2", "mode=real"),
    ("atten_in", "55AA110004176692FBF2", "atten_in (0x17)"),
    ("atten_out", "55AA110004185582FBF2", "atten_out (0x18)"),
    ("hv_set duration=255 times=65535 all=200/200", HV, "set20 top  200 V  bottom  200 V"),
    (SAD_ARGS, SAD, "UTC 2027 day 335 12:30:30"),
    ("sel_obc obc=A", "55AA1100041BCAFAFBF2", "obc=A"),
    ("deb code=0xAA", "55AA1100041CAADBFBF2", "code=0xAA"),
    ("ssd_hv_set duration=255 voltage=30", "55AA1100061DFF1E0051FBF2", "voltage=30"),
    ("ssd_hv_set duration=255 voltage=80", "55AA1100061DFF500083FBF2", "voltage=80"),
]

BAD_ENCODE = [
    "", "nope", "hk", "hk period=256", "hk period=-1", "hk period=5x", "hk period=", "hk period=1 period=2", "hk period=1 extra=2",
    "clk arg=1", "sw mode=2", "sel_obc obc=C", "deb code=0x01", "adc_set times=1 mask=0", "adc_set times=1 mask=41", "adc_set times=1 mask=,",
    "hv_set duration=1 times=1 all=2001/0", "hv_set duration=1 times=1 all=200", "hv_set duration=1 times=1 set21=1/1",
    "ssd_hv_set duration=1 voltage=29", "ssd_hv_set duration=1 voltage=81", SAD_ARGS.replace("day=335", "day=367"), SAD_ARGS.replace("q2=0", "q2=nan"), SAD_ARGS.replace("q2=0", "q2=1e300"),
]

failures = 0
checks = 0


def check(ok, what):
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL", what)


def run(*args, stdin=""):
    done = subprocess.run([str(EXE), *args], input=stdin, capture_output=True, text=True, timeout=10)
    return done.returncode, done.stdout, done.stderr


for command, frame, text in SAMPLES:
    check(run("encode", *command.split())[:2] == (0, frame + "\n"), "encode " + command)
    code, out, _ = run("decode", frame)
    check(code == 0 and text in out, "decode " + command)

for command in BAD_ENCODE:
    code, out, err = run("encode", *command.split())
    check(code == 2 and out == "" and err.startswith("error:"), "must refuse: encode " + command)

# channel 1 -> last mask byte bit 0, channel 40 -> first mask byte bit 7
frame = run("encode", "adc_set", "times=0", "mask=1,40")[1].strip()
check(frame[14:24] == "8000000001", "mask bytes " + frame)
out = run("decode", frame)[1]
check("masked  1 DAP 5V" in out and "masked 40 AFEC TMP2" in out and out.count("masked") == 2, "mask names")

# setN overrides all=, others keep it; 010 is ten, not octal
frame = run("encode", "hv_set", "duration=010", "times=1", "all=100/50", "set2=2000/0")[1].strip()
check(frame[12:14] == "0A" and frame[18:42] == "0064003207D0000000640032", "hv sets " + frame)

check("keeps it ON" in run("encode", "ssd_hv_set", "duration=0", "voltage=30")[2], "ssd duration=0 warning")

# input forms, several frames, stdin
clk, hk = SAMPLES[0][1], SAMPLES[5][1]
spaced = " ".join(clk[i:i + 2] for i in range(0, len(clk), 2))
prefixed = ", ".join("0x" + clk[i:i + 2].lower() for i in range(0, len(clk), 2))
for args, stdin in (((spaced,), ""), (tuple(spaced.split()), ""), ((prefixed,), ""), ((), spaced + "\r\n")):
    check(run("decode", *args, stdin=stdin)[:2] == (0, "clk (0x10)\n"), f"input form {args} {stdin!r}")
check(run("decode", stdin=clk + "\n" + hk + "\n")[1].count("(0x1") == 2, "two frames")

code, out, _ = run("decode", clk[:14] + "36FBF2" + hk)
check(code == 1 and "bad checksum" in out and "period=50" in out, "bad frame, then a good one")
check(run("decode", clk[:10])[:2] == (1, "error after byte 5: frame not complete\n"), "cut frame")
check(run("decode", "0011")[:2] == (1, "no frame found\n"), "noise only")


def tm(length_field, body):
    """TM frame around ApID + data"""
    content = bytes([0x22, 0, length_field]) + body
    return (b"\x55\xAA" + content + bytes([sum(content) % 256]) + b"\xFB\xF2").hex()


# telemetry
code, out, err = run("decode", ANALOG)
lines = out.splitlines()
check(code == 0 and lines[0].startswith("analog_soh (0x22) seq=0 ") and len(lines) == 41, f"analog frame {lines[:1]} {err}")
for i, ((name, value), line) in enumerate(zip(ANALOG_VALUES, lines[1:])):
    number, shown, reading = line[:4], line[5:19].strip(), line[19:].split()
    check(int(number) == i + 1 and shown == name and abs(float(reading[0]) - value) <= 0.00051, f"channel {i + 1} {name}: {line!r}, sheet {value}")
cold = bytearray.fromhex(ANALOG)
cold[30:32], cold[90:92] = b"\xFF\x00", b"\x8F\xFC"  # DAP TMP1 = -16 LSB; AFEC TMP1 = -4 LSB, with the AD7298 channel number in the top bits
cold[95] = sum(cold[2:95]) % 256
out = run("decode", cold.hex())[1]
check("DAP TMP1          -1.000 C" in out and "AFEC TMP1         -1.000 C" in out, "below zero")

TIME = bytes.fromhex("07EB014F0C1E1E80")
code, out, _ = run("decode", tm(0x0C, b"\x20\x07" + TIME))
check(out == "time_log (0x20) seq=7 UTC 2027 day 335 12:30:30.500\n", out)
code, out, _ = run("decode", tm(0x12, b"\x23" + TIME + bytes.fromhex("64001900FFF0") + b"\x09"))
check(out.splitlines()[1:] == ["  HV1 Ref    99.000 V", "  HV2 Ref   250.000 V", "  HV3 Ref  2559.375 V"] and "seq=9" in out, out)
digital = (b"\x21" + bytes(8) + bytes([1, 1, 1, 0, 1, 1, 1, 0, 0xA1, 1, 50, 3]) + bytes([0x80, 0, 0, 0, 0x11]) + b"".join(n.to_bytes(2, "big") for n in (300, 1, 2, 3, 4, 5, 6, 700))
           + bytes(8) + TIME + TIME + bytes([1, 0xA2]))
for length_field in (0x46, 0x44):  # spec, firmware
    code, out, _ = run("decode", tm(length_field, digital))
    check(code == 0 and out.startswith("digital_hk (0x21) not set\n"), f"digital frame, length field {length_field:#x}: {out[:80]}")
for text in ("mode               working", "HVPS temp          out of range", "AFEC temp          OK", "attenuator         open", "time received      yes", "power off flags    0xA1 0xA2",
             "HK period          5.0 s", "error              3", "ADC faults         300", "bad header         1", "bad trailer        6", "commands received  700", "OBC                B",
             "last SSD IP call   not set", "last TC received   UTC 2027 day 335 12:30:30.500", "masked  1 DAP 5V", "masked  5 DAP I 5V", "masked 40 AFEC TMP2"):
    check("  " + text + "\n" in out, f"digital: {text}")
check(out.count("masked") == 3, "mask bits")

code, out, _ = run("decode", ANALOG + clk + tm(0x44, digital) + hk)
check(code == 0 and [line.split()[0] for line in out.splitlines() if line[0] != " "] == ["analog_soh", "clk", "digital_hk", "hk"], "TC and TM mixed")
inner = tm(0x12, b"\x23" + bytes.fromhex("55AA11000410103555AA2200000000"))
check(run("decode", inner)[1].count("(0x") == 1, "headers inside TM data")
sad = run("encode", *SAD_ARGS.replace("x=6878000", f"x={0x0055AA22}").split())[1].strip()
check("55AA22" in sad and run("decode", sad)[1].startswith("sad (0x1A)"), "TM header inside TC data")
for frame, text in ((ANALOG[:-6] + "00FBF2", "bad checksum"), (ANALOG[:-2] + "00", "bad trailer"), ("55AA22000C2F", "unknown TM ApID"), ("55AA22000D20", "wrong length"), (ANALOG[:60], "frame not complete"), ("55AA33", "unknown type")):
    code, out, _ = run("decode", frame)
    check(code == 1 and text in out, f"{text}: {out}")
check(run("decode", ANALOG[:-6] + "00FBF2" + clk)[1].endswith("clk (0x10)\n"), "goes on after a bad TM frame")

check(run("decode", "55AZ")[0] == 2 and run("decode", "55A")[0] == 2, "not hex")

print(f"{checks} checks, {failures} failures")
sys.exit(failures != 0)
