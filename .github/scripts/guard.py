"""The merge gate's file checks for one pull request: python3 guard.py BASE HEAD

Runs in .github/workflows/guard.yml from the *base* branch's copy (pull_request_target), so a pull request cannot
change the rules it is checked against. It only reads git objects; nothing from the pull request is executed.

Fails (exit 1) when the change
  - adds files that must never be in the repo: data/, .env, dist/, build/, archives, executables, bytecode, feed
    samples, screenshots (they hold other players' names), or any file over 1 MB;
  - adds a line that looks like a secret (Riot API key, GitHub token, private key, ...) or a personal folder path;
  - touches the release machinery, dependencies or the license without the `owner-ok` label, which only the
    reviewer adds after reading those files.

Environment: LABELS = JSON list of the pull request's label names.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

MAX_BYTES = 1_000_000
FORBIDDEN = [
    (r"^data/", "statistics and game logs stay local (data/)"),
    (r"(^|/)\.env($|\.)(?!example$)", "API keys live only in a local .env"),
    (r"^(dist|build)/", "build output goes to GitHub Releases, not the repo"),
    (r"\.(zip|7z|rar|exe|dll|pyd|msi|whl|pyc)$", "archives, executables and bytecode are not committed"),
    (r"(^|/)__pycache__/", "bytecode is not committed"),
    (r"(^|/)feed-[^/]*\.json$", "Live Client feed samples contain other players' names"),
    (r"\.(png|jpe?g|bmp|gif|webp)$", "screenshots can show other players' names; images need owner-ok"),
    (r"(^|/)lockfile$", "the League client lockfile holds a password"),
]
NEEDS_OWNER = [
    (r"^\.github/", "workflows and the merge gate"),
    (r"^packaging/", "the exe build (runs with release permissions)"),
    (r"^(pyproject\.toml|uv\.lock)$", "dependencies"),
    (r"^LICENSE", "the license"),
]
SECRETS = [
    (r"RGAPI-[0-9a-fA-F]{8}-[0-9a-fA-F-]{20,}", "Riot API key"),
    (r"\bgh[pousr]_[A-Za-z0-9]{30,}", "GitHub token"),
    (r"\bgithub_pat_[A-Za-z0-9_]{40,}", "GitHub token"),
    (r"\bAKIA[0-9A-Z]{16}\b", "AWS key"),
    (r"\bxox[abprs]-[A-Za-z0-9-]{10,}", "Slack token"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"\bsk-(ant-)?[A-Za-z0-9_-]{32,}", "API secret key"),
    (r"(?i)[a-z]:[\\/]+users[\\/]+(?!public\b|default\b|<)[^\\/\s'\"]+", "a personal folder path (C:\\Users\\name)"),
    (r"(?i)/(home|Users)/(?!runner\b|user\b|<)[a-z0-9._-]+/", "a personal folder path (/home/name)"),
]
# Files that may quote the patterns above (this script).
SECRET_SCAN_SKIP = {".github/scripts/guard.py"}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


def main(base: str, head: str) -> int:
    labels = set(json.loads(os.environ.get("LABELS") or "[]"))
    merge_base = git("merge-base", base, head).strip()
    problems: list[str] = []
    notes: list[str] = []

    changed = []
    for line in git("diff", "--name-status", "-M", merge_base, head).splitlines():
        parts = line.split("\t")
        status, path = parts[0], parts[-1]
        changed.append(path)
        if status.startswith("D"):
            continue
        for pat, why in FORBIDDEN:
            if re.search(pat, path, re.IGNORECASE):
                if why.endswith("need owner-ok") and "owner-ok" in labels:
                    continue
                problems.append(f"{path}: {why}")
        size = int(git("cat-file", "-s", f"{head}:{path}").strip() or 0)
        if size > MAX_BYTES:
            problems.append(f"{path}: {size:,} bytes; files over {MAX_BYTES:,} bytes are not committed")

    sensitive = sorted({f"{p} ({why})" for p in changed for pat, why in NEEDS_OWNER if re.search(pat, p)})
    if sensitive and "owner-ok" not in labels:
        problems.append("needs the owner-ok label after review: " + ", ".join(sensitive))
    elif sensitive:
        notes.append("owner-ok given for: " + ", ".join(sensitive))

    path = None
    for line in git("diff", "-U0", "--no-color", merge_base, head).splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
            continue
        if not line.startswith("+") or path is None or path in SECRET_SCAN_SKIP:
            continue
        for pat, what in SECRETS:
            if re.search(pat, line[1:]):
                problems.append(f"{path}: added line looks like {what}")

    print(f"guard: {len(changed)} files changed between {merge_base[:7]} and {head}")
    for n in notes:
        print("note: " + n)
    for p in problems:
        print("FAIL: " + p)
    if not problems:
        print("guard: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
