"""One version number for the server, its Docker image and the browser extension."""

import json
import re
from pathlib import Path

from app.version import VERSION

ROOT = Path(__file__).resolve().parent.parent


def test_the_extension_has_the_server_version() -> None:
    manifest = json.loads((ROOT / "extension/manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == VERSION


def test_the_docker_image_carries_the_version() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.findall(r'org\.opencontainers\.image\.version="([^"]*)"', dockerfile) == [VERSION]
