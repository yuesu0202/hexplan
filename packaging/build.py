"""Build the Windows app: dist/hexplan/hexplan.exe and a portable zip, dist/hexplan-<version>-win64.zip.

    uv sync --extra live --extra build
    uv run python packaging/build.py

The exe has no console window. It bundles Python, the OCR models (in the rapidocr package) and the icon, but no
statistics: those download on the first start into %LOCALAPPDATA%\\hexplan, as with `hexplan-live.cmd`.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from hexplan import __version__  # noqa: E402
from hexplan.live.icon import save_ico  # noqa: E402
from hexplan.update import parse_version  # noqa: E402


def main() -> int:
    build, dist = ROOT / "build", ROOT / "dist"
    build.mkdir(exist_ok=True)
    ico = build / "hexplan.ico"
    save_ico(ico)
    version_file = build / "version.txt"
    version_file.write_text(version_info(__version__), encoding="utf-8")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "hexplan",
           "--icon", str(ico), "--version-file", str(version_file),
           "--paths", str(ROOT / "src"),
           "--collect-all", "rapidocr", "--collect-data", "onnxruntime",
           "--hidden-import", "pystray._win32", "--hidden-import", "PIL._tkinter_finder",
           "--exclude-module", "matplotlib", "--exclude-module", "pytest",
           "--distpath", str(dist), "--workpath", str(build / "pyinstaller"), "--specpath", str(build),
           str(ROOT / "packaging" / "hexplan_app.py")]
    print(" ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    app = dist / "hexplan"
    result = build / "selftest.txt"
    result.unlink(missing_ok=True)
    subprocess.run([str(app / "hexplan.exe"), "--selftest", str(result)], check=False, timeout=180)
    status = result.read_text(encoding="utf-8").strip() if result.is_file() else "no result"
    print(f"selftest: {status}", flush=True)
    if not status.startswith("ok"):
        return 1
    for name in ("README.md", "LICENSE"):
        shutil.copy(ROOT / name, app / name)
    (app / "PRIVACY.md").write_text((ROOT / "PRIVACY.md").read_text(encoding="utf-8"), encoding="utf-8")
    zpath = dist / f"hexplan-{__version__}-win64.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(app.rglob("*")):
            if f.is_file():
                z.write(f, Path("hexplan") / f.relative_to(app))
    print(f"Built {app / 'hexplan.exe'} and {zpath} ({zpath.stat().st_size / 1e6:.0f} MB)")
    return 0


VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}), prodvers=({v}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'hexplan (open source)'),
      StringStruct('FileDescription', 'hexplan: ARAM Mayhem augment and item helper'),
      StringStruct('FileVersion', '{s}'),
      StringStruct('InternalName', 'hexplan'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', 'hexplan.exe'),
      StringStruct('ProductName', 'hexplan'),
      StringStruct('ProductVersion', '{s}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def version_info(version: str) -> str:
    """The exe's version file. Windows wants four plain numbers; a suffix (0.6.0-beta.1) is only in the text fields."""
    numbers = [str(n) for n in (*parse_version(version), 0, 0, 0, 0)][:4]
    return VERSION_INFO.format(v=", ".join(numbers), s=version)


if __name__ == "__main__":
    sys.exit(main())
