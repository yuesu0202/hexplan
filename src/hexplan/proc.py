"""Run a helper program (git, powershell) without a window.

hexplan.exe has no console, so on Windows every console program it starts would get its own black console window.
Closing that window kills the program (exit code 0xC000013A), and it also pops up over the game. CREATE_NO_WINDOW
avoids both; stdin is closed because the app has none to pass on.
"""

from __future__ import annotations

import subprocess
import sys


def run(args, **kw) -> subprocess.CompletedProcess:
    if sys.platform == "win32":
        kw.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    kw.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(args, **kw)
