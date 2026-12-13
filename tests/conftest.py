import json
from pathlib import Path

import pytest

from cad_to_usd_bridge.convert import ConvertSettings, convert

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "testdata" / "assets"
PAIR = ROOT / "testdata" / "pair_v0"


@pytest.fixture(scope="session")
def manifest() -> dict:
    return json.loads((ASSETS / "manifest.json").read_text())


@pytest.fixture(scope="session")
def convert_to(tmp_path_factory):
    """convert_to(step_path, name, settings=None) -> (usd_path, report). Cached per (path, name)."""
    cache: dict = {}
    base = tmp_path_factory.mktemp("out")

    def _convert(step: Path, name: str, settings: ConvertSettings | None = None):
        key = (str(step), name)
        if key not in cache:
            out = base / name
            report = convert(step, out, settings or ConvertSettings())
            cache[key] = (out, report)
        return cache[key]

    return _convert
