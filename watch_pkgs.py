import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def sha512_file(path: Path) -> str:
    h = hashlib.sha512()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_manifest_header(content: str) -> dict:
    """يقرأ وصف أو إصدار أو مؤلف من أول تعليقات ملف .kg لو موجود."""
    meta = {}
    for line in content.splitlines()[:10]:
        line = line.strip()
        if not line.startswith("#"):
            break
        m = re.match(r"^#\s*(description|version|author)\s*:\s*(.+)$", line, re.I)
        if m:
            meta[m.group(1).lower()] = m.group(2).strip()
    return meta


def _load_existing_packages(output_path: Path) -> dict:
    if not output_path.is_file():
        return {}
    try:
        data = json.loads(output_path.read_text(encoding="utf-8"))
        pkgs = data.get("packages", {})
        return pkgs if isinstance(pkgs, dict) else {}
    except Exception:
        return {}


def _archive_package_copy(
    pkgs_dir: Path,
    pkg_name: str,
    version: str,
    digest: str,
    source_file: Path,
    base_url: str,
    archive_dir_name: str = ".archive",
) -> dict | None:
    """ينسخ نسخة مؤرشفة حسب (version + sha512) ويرجع بياناتها للسجل."""
    if not source_file.is_file() or not digest:
        return None

    safe_ver = re.sub(r"[^A-Za-z0-9._-]+", "_", version.strip() or "0.1.0")
    short_hash = digest[:12]
    archive_dir = pkgs_dir / archive_dir_name / pkg_name
    archive_dir.mkdir(parents=True, exist_ok=True)

    archived_name = f"{safe_ver}_{short_hash}{source_file.suffix or '.kg'}"
    archived_path = archive_dir / archived_name

    if not archived_path.exists():
        archived_path.write_bytes(source_file.read_bytes())

    rel_file = f"{archive_dir_name}/{pkg_name}/{archived_name}"
    url = f"{base_url.rstrip('/')}/{rel_file}" if base_url else f"pkgs/{rel_file}"

    return {
        "version": version,
        "sha512": digest,
        "file": rel_file,
        "url": url,
        "archived_at": datetime.now(timezone.utc).isoformat(),
    }


def build_index(
    pkgs_dir: Path,
    output_path: Path,
    karas_version: str = "1.1.8",
    base_url: str = "",
) -> dict:
    pkgs_dir.mkdir(parents=True, exist_ok=True)
    old_packages = _load_existing_packages(output_path)
    packages = {}

    for pkg_path in sorted(pkgs_dir.glob("*.kg")):
        name = pkg_path.stem
        content = pkg_path.read_text(encoding="utf-8", errors="replace")
        header_meta = parse_manifest_header(content)

        manifest_path = pkgs_dir / name / "manifest.json"
        manifest_meta = {}
        if manifest_path.is_file():
            manifest_meta = json.loads(manifest_path.read_text(encoding="utf-8"))

        version = manifest_meta.get("version") or header_meta.get("version") or "0.1.0"
        digest = sha512_file(pkg_path)
        url = f"{base_url.rstrip('/')}/{pkg_path.name}" if base_url else f"pkgs/{pkg_path.name}"

        old_pkg = old_packages.get(name, {})
        history = list(old_pkg.get("history") or [])

        # لو في نسخة قديمة بهـاش مختلف، أرشِفها قبل التجاوز
        old_digest = str(old_pkg.get("sha512") or "").lower()
        old_version = str(old_pkg.get("version") or "0.1.0")
        old_file = pkgs_dir / str(old_pkg.get("file") or pkg_path.name)
        if old_digest and old_digest != digest:
            arch_source = old_file if old_file.is_file() else pkg_path
            old_entry = _archive_package_copy(
                pkgs_dir=pkgs_dir,
                pkg_name=name,
                version=old_version,
                digest=old_digest,
                source_file=arch_source,
                base_url=base_url,
            )
            if old_entry and not any(h.get("sha512") == old_digest for h in history):
                history.append(old_entry)

        # تأكد إن النسخة الحالية نفسها متأرشفة في السجل كمرجع ثابت
        current_entry = _archive_package_copy(
            pkgs_dir=pkgs_dir,
            pkg_name=name,
            version=version,
            digest=digest,
            source_file=pkg_path,
            base_url=base_url,
        )
        if current_entry and not any(h.get("sha512") == digest for h in history):
            history.append(current_entry)

        packages[name] = {
            "name": name,
            "file": pkg_path.name,
            "version": version,
            "description": manifest_meta.get("description") or header_meta.get("description") or "",
            "sha512": digest,
            "size_bytes": pkg_path.stat().st_size,
            "url": url,
            "history": history,
        }

    # فحص أي حزم مجلدية داخل pkgs/<name>/manifest.json
    for sub in sorted(pkgs_dir.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        manifest_path = sub / "manifest.json"
        if not manifest_path.is_file():
            continue
        name = sub.name
        if name in packages:
            continue
        manifest_meta = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry_file = sub / manifest_meta.get("entry", f"{name}.kg")
        digest = sha512_file(entry_file) if entry_file.is_file() else ""
        version = manifest_meta.get("version", "0.1.0")

        old_pkg = old_packages.get(name, {})
        history = list(old_pkg.get("history") or [])
        old_digest = str(old_pkg.get("sha512") or "").lower()
        if old_digest and old_digest != digest and entry_file.is_file():
            old_entry = _archive_package_copy(
                pkgs_dir=pkgs_dir,
                pkg_name=name,
                version=str(old_pkg.get("version") or "0.1.0"),
                digest=old_digest,
                source_file=entry_file,
                base_url=base_url,
            )
            if old_entry and not any(h.get("sha512") == old_digest for h in history):
                history.append(old_entry)

        packages[name] = {
            "name": name,
            "file": f"{name}/{entry_file.name}",
            "version": version,
            "description": manifest_meta.get("description", ""),
            "sha512": digest,
            "size_bytes": entry_file.stat().st_size if entry_file.is_file() else 0,
            "url": f"{base_url.rstrip('/')}/{name}/{entry_file.name}" if base_url else f"pkgs/{name}/{entry_file.name}",
            "history": history,
        }

    payload = {
        "schema": "kluol-index-v1",
        "karas_version": karas_version,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "packages": packages,
    }
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parent
    data = build_index(
        pkgs_dir=repo_root / "pkgs",
        output_path=repo_root / "index.json",
        karas_version="1.1.8",
        base_url="https://raw.githubusercontent.com/2-2-gif/kluol-this-is-Not-all-of-name/main/pkgs",
    )
    print(f"Synced {len(data['packages'])} package(s) with archives.")
