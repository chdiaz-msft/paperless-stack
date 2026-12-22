"""Generate local-only configuration without changing an existing installation."""

import secrets
from pathlib import Path

folder = Path(__file__).resolve().parent / ".local"
folder.mkdir(exist_ok=True)
if not (folder / "lab.env").exists():
    with (folder / "lab.env").open("x", encoding="ascii") as config:
        for key in ("LAB_PASSWORD", "LAB_SECRET"):
            print(f"{key}={secrets.token_urlsafe(48)}", file=config)
