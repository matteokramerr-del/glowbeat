"""Starts Glowbeat without a console window (double click, Start menu, or Windows startup).

If an update.zip sits next to this file, it is unpacked over the app first.
"""
import os
import shutil
import subprocess
import sys
import time
import traceback
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ALLOWED_TOP = ("glowbeat", "run_glowbeat.pyw", "requirements.txt", "glowbeat.ico", "pycheck.py")


def _note(msg: str) -> None:
    try:
        base = os.environ.get("LOCALAPPDATA") or HERE
        with open(os.path.join(base, "Glowbeat", "update.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def _read(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def apply_update() -> None:
    upd = os.path.join(HERE, "update.zip")
    dropped = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Glowbeat", "update.zip")
    if not os.path.exists(upd) and os.environ.get("LOCALAPPDATA") and os.path.exists(dropped):
        # updates can also be dropped into the settings folder
        try:
            shutil.move(dropped, upd)
        except OSError:
            return
    if not os.path.exists(upd):
        return
    tmp = os.path.join(HERE, "_update_tmp")
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(upd) as z:
            for info in z.infolist():
                name = info.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p]
                if not parts or name.startswith("/") or ".." in parts or ":" in name:
                    continue
                if parts[0] not in ALLOWED_TOP:
                    continue
                z.extract(info, tmp)
        old_req = _read(os.path.join(HERE, "requirements.txt"))
        new_pkg = os.path.join(tmp, "glowbeat")
        if os.path.exists(os.path.join(new_pkg, "__init__.py")):
            old = os.path.join(HERE, "glowbeat")
            bak = os.path.join(HERE, "glowbeat_old")
            shutil.rmtree(bak, ignore_errors=True)
            if os.path.exists(old):
                os.replace(old, bak)
            shutil.move(new_pkg, old)
            shutil.rmtree(bak, ignore_errors=True)
        for f in ALLOWED_TOP[1:]:
            src = os.path.join(tmp, f)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(HERE, f))
        new_req = _read(os.path.join(HERE, "requirements.txt"))
        bundled = os.path.basename(sys.executable).lower() == "glowbeat.exe"
        if bundled and new_req and new_req != old_req:
            _note("this update needs new libraries; install the newest Glowbeat Setup instead")
        elif new_req and new_req != old_req:
            py = sys.executable
            if py.lower().endswith("pythonw.exe"):
                py = py[:-11] + "python.exe"
            r = subprocess.run([py, "-m", "pip", "install", "-r", os.path.join(HERE, "requirements.txt"),
                                "--disable-pip-version-check", "-q"],
                               creationflags=0x08000000, capture_output=True, text=True, timeout=900)
            _note(f"pip exit {r.returncode} {r.stderr[-400:]}")
        os.remove(upd)
        _note("update applied")
    except Exception:
        _note("update failed: " + traceback.format_exc())
        try:
            os.replace(upd, upd + ".failed")  # never retry a broken update in a loop
        except OSError:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _hand_off_if_wrong_python() -> None:
    """Opened with a Python that lacks Glowbeat's libraries (for example a copy in Downloads)?
    Start the installed Glowbeat instead."""
    if os.path.basename(sys.executable).lower() == "glowbeat.exe":
        return
    try:
        import numpy  # noqa: F401
        import PySide6  # noqa: F401
        return
    except ImportError:
        pass
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Glowbeat")
    pyw = os.path.join(base, "venv", "Scripts", "pythonw.exe")
    script = os.path.join(base, "app", "run_glowbeat.pyw")
    if os.path.exists(pyw) and os.path.exists(script) and os.path.abspath(sys.executable).lower() != pyw.lower():
        subprocess.Popen([pyw, script] + sys.argv[1:], close_fds=True)
        sys.exit(0)


apply_update()
_hand_off_if_wrong_python()
sys.path.insert(0, HERE)

from glowbeat.__main__ import main  # noqa: E402

sys.exit(main())
