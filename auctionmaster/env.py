"""Environment loading helpers for AuctionMaster."""

from __future__ import annotations

import os
from pathlib import Path


ENV_FILE_NAME = ".env"
_ENV_LOADED = False


def find_dotenv(start_dir: str | Path | None = None) -> Path | None:
    """Find the nearest `.env` file starting from the repo or current directory."""
    candidates: list[Path] = []

    if start_dir is not None:
        candidates.append(Path(start_dir).resolve())

    candidates.append(Path.cwd().resolve())
    candidates.append(Path(__file__).resolve().parents[1])

    checked: set[Path] = set()
    for base in candidates:
        for directory in [base, *base.parents]:
            if directory in checked:
                continue
            checked.add(directory)
            path = directory / ENV_FILE_NAME
            if path.exists():
                return path

    return None


def load_dotenv(env_path: str | Path | None = None, override: bool = False) -> Path | None:
    """Load key-value pairs from `.env` into `os.environ`."""
    global _ENV_LOADED

    if _ENV_LOADED and env_path is None and not override:
        return find_dotenv()

    path = Path(env_path).resolve() if env_path else find_dotenv()
    if path is None or not path.exists():
        return None

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue

        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]

        if override or key not in os.environ:
            os.environ[key] = value

    _ENV_LOADED = True
    return path
