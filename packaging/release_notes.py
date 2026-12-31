"""Release notes for one version: its CHANGELOG.md section, unwrapped, plus how to install. Stops if the version is
not the one in the code: the zip and the app's update check use that one.

    python packaging/release_notes.py 0.5.0 > notes.md

GitHub release pages keep single line breaks, so the CHANGELOG's wrapped lines are joined back into one line
per paragraph or list item.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from hexplan import __version__  # noqa: E402

INSTALL = """## Install

Windows 10/11, 64-bit.

1. Download **hexplan-{v}-win64.zip** below and unzip it anywhere.
2. In League, set **Video > Window Mode** to **Borderless** (or Windowed).
3. Run **hexplan.exe**. The first start downloads the statistics (a few minutes). hexplan then waits in the tray; \
Windows 11 puts new tray icons behind the **^** arrow next to the clock.

If Windows says "Windows protected your PC", click **More info**, then **Run anyway**: the app isn't code-signed. \
This zip was built from the source of this tag by GitHub Actions. More in the \
[README](https://github.com/yuesu0202/hexplan#readme) ([简体中文](https://github.com/yuesu0202/hexplan/blob/main/README.zh-CN.md)).

Unofficial tool, not affiliated with Riot Games or Tencent. Data: [AramMeta](https://arammeta.com/?ref=hexplan) \
· [arammayhem.com](https://arammayhem.com/data/)
"""


def section(changelog: str, version: str) -> list[str]:
    out, on = [], False
    for line in changelog.splitlines():
        if line.startswith("## "):
            on = line[3:].startswith(version + " ") or line[3:] == version
            continue
        if on:
            out.append(line.rstrip())
    return out


def unwrap(lines: list[str]) -> str:
    out: list[str] = []
    for line in lines:
        s = line.strip()
        starts_new = not s or s.startswith(("- ", "* ", "#", "|", "```")) or s[:2].rstrip(".").isdigit()
        if out and out[-1].strip() and not starts_new:
            out[-1] += " " + s
        else:
            out.append(line)
    return "\n".join(out).strip()


def notes(version: str, changelog: str) -> str:
    if version != __version__:
        raise SystemExit(f"The tag says {version}, but src/hexplan/__init__.py says {__version__}")
    body = unwrap(section(changelog, version))
    if not body:
        raise SystemExit(f"CHANGELOG.md has no section for {version}")
    return body + "\n\n" + INSTALL.format(v=version)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(notes(sys.argv[1].lstrip("v"), (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")))
