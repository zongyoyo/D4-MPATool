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
check("not a TC frame" in run("decode", "55AA22000C20")[1], "TM frame")
check(run("decode", "55AZ")[0] == 2 and run("decode", "55A")[0] == 2, "not hex")

print(f"{checks} checks, {failures} failures")
sys.exit(failures != 0)
