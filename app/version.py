"""Application version and build number."""

from __future__ import annotations

import subprocess
from pathlib import Path

# Sürüm elle artırılır; extension/manifest.json ve Dockerfile aynı numarayı taşır (tests/test_version.py). Build numarası git commit sayısıdır.
VERSION = "1.7.0"

_BUILD_FILE = Path(__file__).resolve().parent / "BUILD"


def _read_build() -> str:
    # Sunucuya giden pakette .git yoktur; deploy.ps1 numarayı app/BUILD dosyasına koyar.
    if _BUILD_FILE.is_file():
        return _BUILD_FILE.read_text(encoding="utf-8").strip()
    try:
        proc = subprocess.run(
            ["git", "rev-list", "--count", "HEAD"],
            cwd=_BUILD_FILE.parent,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "dev"
    return proc.stdout.strip()


BUILD = _read_build()
