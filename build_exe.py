"""Builds FS8C_MPA/: FS8C_MPA.exe + runtime/ (Python, tkinter, the app). The folder runs on a PC without Python.

Usage: py -3.12 build_exe.py    (python.org Python; needs gcc in PATH)
Uses only what is installed here: the Python that runs this script is the one that gets packed.
"""
import pathlib
import py_compile
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "FS8C_MPA"
RUNTIME = OUT / "runtime"
APP = RUNTIME / "app"
PYTHON = pathlib.Path(sys.base_prefix)
PYTHON_DLL = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
# stdlib parts the window never uses; everything else goes in, so a lazy import cannot fail on another PC
UNUSED = {"test", "idlelib", "site-packages", "ensurepip", "lib2to3", "turtledemo", "pydoc_data", "venv", "__pycache__"}
CFLAGS = ["-std=c99", "-O2", "-s", "-static", "-Wall", "-Wextra"]


def gcc(output, *args):
    subprocess.run(["gcc", *CFLAGS, "-o", str(output), *args], cwd=HERE, check=True)


def pack_stdlib(target):
    library = PYTHON / "Lib"
    with tempfile.TemporaryDirectory() as temp, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        compiled = pathlib.Path(temp) / "module.pyc"
        for source in sorted(library.rglob("*.py")):
            name = source.relative_to(library)
            if UNUSED.isdisjoint(name.parts):
                # unchecked hash: the source is not shipped, so there is no timestamp to compare
                py_compile.compile(str(source), str(compiled), dfile=str(name), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
                archive.write(compiled, name.with_suffix(".pyc").as_posix())


def main():
    if not (PYTHON / PYTHON_DLL).is_file() or not (PYTHON / "DLLs" / "_tkinter.pyd").is_file():
        sys.exit(f"{sys.executable} is not a python.org Python; run: py -3.12 build_exe.py")
    if OUT.exists():
        try:
            (OUT / "FS8C_MPA.exe").unlink(missing_ok=True)  # locked while the window is open -> stop before anything else is removed
        except PermissionError:
            sys.exit("FS8C_MPA.exe is running; close its window first")
        shutil.rmtree(OUT)
    APP.mkdir(parents=True)

    gcc(HERE / "mpa_tc.exe", "mpa_tc.c", "tc_codec.c", "tm_codec.c")
    gcc(OUT / "FS8C_MPA.exe", "-municode", "-mwindows", f'-DPYTHON_DLL=L"{PYTHON_DLL}"', "launcher.c")
    for name in ("mpa_tc_gui.py", "serial_port.py", "mpa_tc.exe"):
        shutil.copy2(HERE / name, APP)

    for pattern in (PYTHON_DLL, "vcruntime140*.dll", "LICENSE.txt", "DLLs/_tkinter.pyd", "DLLs/_ctypes.pyd", "DLLs/libffi-*.dll", "DLLs/tcl8*.dll", "DLLs/tk8*.dll", "DLLs/zlib1.dll"):
        files = list(PYTHON.glob(pattern))
        if not files:
            sys.exit(f"{PYTHON / pattern} not found")
        for file in files:
            shutil.copy2(file, RUNTIME)
    for name in ("tcl8.6", "tk8.6"):  # _tkinter looks for them in <prefix>/tcl
        shutil.copytree(PYTHON / "tcl" / name, RUNTIME / "tcl" / name, ignore=shutil.ignore_patterns("demos", "tzdata"))
    pack_stdlib(RUNTIME / "stdlib.zip")
    # a ._pth file beside the DLL fixes sys.path and the prefix: an installed Python, PYTHONPATH or PYTHONHOME cannot interfere
    (RUNTIME / PYTHON_DLL.replace(".dll", "._pth")).write_text("stdlib.zip\n.\napp\n", encoding="utf-8")

    size = sum(file.stat().st_size for file in OUT.rglob("*") if file.is_file())
    print(f"{OUT / 'FS8C_MPA.exe'}  (folder: {size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
