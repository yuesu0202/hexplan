"""Entry point of the packaged app (hexplan.exe): the tray app, data in %LOCALAPPDATA%\\hexplan.

`hexplan.exe --selftest OUT.txt` loads everything the app needs (OCR models, tray, GUI toolkit, statistics code)
without opening a window or touching the game, writes "ok" or the error to OUT.txt and exits. The exe has no
console, so the result goes to a file. The build checks the exe this way.
"""

import sys


def selftest(out: str) -> int:
    try:
        import tkinter  # noqa: F401

        import numpy as np
        import pystray  # noqa: F401
        from PIL import ImageTk  # noqa: F401  (item pictures in the panels)

        from hexplan import __version__
        from hexplan.live import icons  # noqa: F401
        from hexplan.live.app import App  # noqa: F401
        from hexplan.live.icon import image
        from hexplan.live.ocr import Reader
        from hexplan.pipeline import refresh  # noqa: F401

        image(32)
        text, _ = Reader().read_line(np.zeros((40, 200, 3), np.uint8))
        msg = f"ok hexplan {__version__}"
        code = 0
    except Exception as e:
        import traceback

        msg = f"FAILED {e.__class__.__name__}: {e}\n{traceback.format_exc()}"
        code = 1
    with open(out, "w", encoding="utf-8") as f:
        f.write(msg + "\n")
    return code


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        sys.exit(selftest(sys.argv[2]))
    from hexplan.live.app import main

    sys.exit(main())
