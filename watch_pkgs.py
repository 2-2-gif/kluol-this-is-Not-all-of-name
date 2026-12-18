from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def calc_sha512(file_path: Path) -> str:
    digest = hashlib.sha512()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_index(
    pkgs_dir: Path,
    output_path: Path,
    karas_version: str = "1.1.8",
    base_url: str = "",
) -> dict[str, Any]:
    packages: dict[str, dict[str, Any]] = {}

    for archive in sorted(pkgs_dir.glob("*")):
        if not archive.is_file() or archive.name == "index.json":
            continue
        if not archive.name.endswith((".tar.gz", ".tgz", ".zip", ".kluol")):
            continue

        name = archive.name.split("-", 1)[0]
        sha512_hex = calc_sha512(archive)
        url = f"{base_url.rstrip('/')}/{archive.name}" if base_url else archive.name

        packages[name] = {
            "name": name,
            "file": archive.name,
            "url": url,
            "size": archive.stat().st_size,
            "sha512": sha512_hex,
        }

    payload: dict[str, Any] = {
        "schema": "kluol-index-v1",
        "karas_version": karas_version,
        "hash_algorithm": "sha512",
        "packages": packages,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return payload


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    build_index(
        pkgs_dir=root / "pkgs",
        output_path=root / "index.json",
        karas_version="1.1.8",
    )
