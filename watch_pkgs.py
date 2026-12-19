import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_REPO = "2-2-gif/kluol-this-is-Not-all-of-name"
DEFAULT_KARAS_VERSION = "1.2.1"
ARCHIVE_DIR_NAME = ".archive"


def sha512_file(path: Path) -> str:
    h = hashlib.sha512()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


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


def _sync_manifest_sha512(
    manifest_path: Path,
    digest: str,
    version: str | None = None,
    description: str | None = None,
    entry: str | None = None,
    create_if_missing: bool = False,
) -> dict:
    """يقرأ manifest.json إن وجد (أو ينشئه للحزم المجلدية)، ويحدّث sha512 والبيانات الناقصة."""
    data = {}
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    if not manifest_path.is_file() and not create_if_missing:
        return data

    changed = False
    if digest and data.get("sha512") != digest:
        data["sha512"] = digest
        changed = True

    if version and not data.get("version"):
        data["version"] = version
        changed = True

    if description and not data.get("description"):
        data["description"] = description
        changed = True

    if entry and not data.get("entry"):
        data["entry"] = entry
        changed = True

    if changed or (create_if_missing and not manifest_path.exists()):
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return data


def _archive_package_copy(
    pkgs_dir: Path,
    pkg_name: str,
    version: str,
    digest: str,
    source_file: Path,
    base_url: str,
    max_history: int | None = None,
) -> dict | None:
    """ينسخ نسخة مؤرشفة حسب (version + sha512) ويرجع بياناتها للسجل."""
    if not source_file.is_file() or not digest:
        return None

    safe_ver = re.sub(r"[^A-Za-z0-9._-]+", "_", (version or "0.1.0").strip() or "0.1.0")
    short_hash = digest[:12]
    archive_dir = pkgs_dir / ARCHIVE_DIR_NAME / pkg_name
    archive_dir.mkdir(parents=True, exist_ok=True)

    suffix = source_file.suffix or ".kg"
    archived_name = f"{safe_ver}_{short_hash}{suffix}"
    archived_path = archive_dir / archived_name

    if not archived_path.exists():
        archived_path.write_bytes(source_file.read_bytes())

    rel_file = f"{ARCHIVE_DIR_NAME}/{pkg_name}/{archived_name}"
    url = f"{base_url.rstrip('/')}/{rel_file}" if base_url else f"pkgs/{rel_file}"

    return {
        "version": version,
        "sha512": digest,
        "file": rel_file,
        "url": url,
        "archived_at": datetime.now(timezone.utc).isoformat(),
    }


def _merge_history(
    existing_history: list,
    entries: list[dict | None],
    max_history: int | None = None,
) -> list[dict]:
    history = [h for h in existing_history if isinstance(h, dict) and h.get("sha512")]
    seen = {str(h["sha512"]).lower() for h in history}

    for entry in entries:
        if not entry:
            continue
        digest = str(entry.get("sha512", "")).lower()
        if digest and digest not in seen:
            history.append(entry)
            seen.add(digest)

    if max_history is not None and max_history > 0 and len(history) > max_history:
        history = history[-max_history:]
    return history


def build_index(
    pkgs_dir: Path,
    output_path: Path,
    karas_version: str = DEFAULT_KARAS_VERSION,
    base_url: str = "",
    max_history: int | None = None,
) -> dict:
    pkgs_dir.mkdir(parents=True, exist_ok=True)
    old_packages = _load_existing_packages(output_path)
    packages = {}

    # 1) الحزم الفردية: pkgs/<name>.kg
    for pkg_path in sorted(pkgs_dir.glob("*.kg")):
        name = pkg_path.stem
        content = pkg_path.read_text(encoding="utf-8", errors="replace")
        header_meta = parse_manifest_header(content)

        digest = sha512_file(pkg_path)
        manifest_path = pkgs_dir / name / "manifest.json"
        existing_manifest = {}
        if manifest_path.is_file():
            try:
                existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                existing_manifest = {}

        version = (
            existing_manifest.get("version")
            or header_meta.get("version")
            or "0.1.0"
        )
        description = (
            existing_manifest.get("description")
            or header_meta.get("description")
            or ""
        )

        # لو في manifest.json موجود مسبقاً لهذه الحزمة، حدّث sha512 فيه
        if manifest_path.is_file():
            _sync_manifest_sha512(
                manifest_path=manifest_path,
                digest=digest,
                version=version,
                description=description,
                entry=pkg_path.name,
                create_if_missing=False,
            )

        url = f"{base_url.rstrip('/')}/{pkg_path.name}" if base_url else f"pkgs/{pkg_path.name}"

        old_pkg = old_packages.get(name, {})
        old_digest = str(old_pkg.get("sha512") or "").lower()
        old_version = str(old_pkg.get("version") or "0.1.0")
        old_file = pkgs_dir / str(old_pkg.get("file") or pkg_path.name)

        new_entries = []
        if old_digest and old_digest != digest:
            arch_source = old_file if old_file.is_file() else pkg_path
            new_entries.append(
                _archive_package_copy(
                    pkgs_dir=pkgs_dir,
                    pkg_name=name,
                    version=old_version,
                    digest=old_digest,
                    source_file=arch_source,
                    base_url=base_url,
                )
            )

        new_entries.append(
            _archive_package_copy(
                pkgs_dir=pkgs_dir,
                pkg_name=name,
                version=version,
                digest=digest,
                source_file=pkg_path,
                base_url=base_url,
            )
        )

        history = _merge_history(old_pkg.get("history") or [], new_entries, max_history=max_history)

        packages[name] = {
            "name": name,
            "file": pkg_path.name,
            "version": version,
            "description": description,
            "sha512": digest,
            "size_bytes": pkg_path.stat().st_size,
            "url": url,
            "history": history,
        }

    # 2) الحزم المجلدية: pkgs/<name>/manifest.json
    for sub in sorted(pkgs_dir.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        manifest_path = sub / "manifest.json"
        if not manifest_path.is_file():
            continue

        name = sub.name
        if name in packages:
            continue

        try:
            manifest_meta = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest_meta = {}

        entry_name = str(manifest_meta.get("entry") or f"{name}.kg")
        entry_file = sub / entry_name
        digest = sha512_file(entry_file) if entry_file.is_file() else ""
        version = str(manifest_meta.get("version") or "0.1.0")
        description = str(manifest_meta.get("description") or "")

        if digest:
            _sync_manifest_sha512(
                manifest_path=manifest_path,
                digest=digest,
                version=version,
                description=description,
                entry=entry_name,
                create_if_missing=False,
            )

        old_pkg = old_packages.get(name, {})
        old_digest = str(old_pkg.get("sha512") or "").lower()
        old_version = str(old_pkg.get("version") or "0.1.0")
        old_file = pkgs_dir / str(old_pkg.get("file") or f"{name}/{entry_name}")

        new_entries = []
        if old_digest and old_digest != digest:
            arch_source = old_file if old_file.is_file() else entry_file
            new_entries.append(
                _archive_package_copy(
                    pkgs_dir=pkgs_dir,
                    pkg_name=name,
                    version=old_version,
                    digest=old_digest,
                    source_file=arch_source,
                    base_url=base_url,
                )
            )

        if entry_file.is_file() and digest:
            new_entries.append(
                _archive_package_copy(
                    pkgs_dir=pkgs_dir,
                    pkg_name=name,
                    version=version,
                    digest=digest,
                    source_file=entry_file,
                    base_url=base_url,
                )
            )

        history = _merge_history(old_pkg.get("history") or [], new_entries, max_history=max_history)
        rel_file = f"{name}/{entry_name}"

        packages[name] = {
            "name": name,
            "file": rel_file,
            "version": version,
            "description": description,
            "sha512": digest,
            "size_bytes": entry_file.stat().st_size if entry_file.is_file() else 0,
            "url": f"{base_url.rstrip('/')}/{rel_file}" if base_url else f"pkgs/{rel_file}",
            "history": history,
        }

    # 3) manifest.json في الجذر لو موجود ومرتبط بحزمة
    root_manifest = output_path.parent / "manifest.json"
    if root_manifest.is_file():
        try:
            rmeta = json.loads(root_manifest.read_text(encoding="utf-8"))
            rname = rmeta.get("name")
            if rname and rname in packages:
                _sync_manifest_sha512(
                    manifest_path=root_manifest,
                    digest=packages[rname]["sha512"],
                    version=packages[rname]["version"],
                    description=packages[rname]["description"],
                    create_if_missing=False,
                )
        except Exception:
            pass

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
    repo_slug = os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO)
    karas_ver = os.environ.get("KARAS_VERSION", DEFAULT_KARAS_VERSION)
    max_hist_env = os.environ.get("KLUOL_MAX_HISTORY", "").strip()
    max_hist = int(max_hist_env) if max_hist_env.isdigit() else None

    data = build_index(
        pkgs_dir=repo_root / "pkgs",
        output_path=repo_root / "index.json",
        karas_version=karas_ver,
        base_url=f"https://raw.githubusercontent.com/{repo_slug}/main/pkgs",
        max_history=max_hist,
    )
    print(f"Synced {len(data['packages'])} package(s) with SHA-512 manifests and archives.")
def call_workflow_dispatch(
    pkg_name: str,
    code_text: str,
    version: str = "1.0.0",
    description: str = "",
    repo_slug: str | None = None,
    workflow_file: str = "sync_pkgs.yml",
    token: str | None = None,
    event_type: str = "publish",
) -> dict:
    """يبعت مكالمة (workflow_dispatch أو repository_dispatch) للـ yml."""
    import base64
    import urllib.request

    slug = (repo_slug or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO).strip()
    tok = (token or os.environ.get("GH_DISPATCH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if not tok:
        raise RuntimeError("Missing GH_DISPATCH_TOKEN / GITHUB_TOKEN")

    b64 = base64.b64encode(code_text.encode("utf-8")).decode("ascii")

    if event_type == "standby":
        url = f"https://api.github.com/repos/{slug}/dispatches"
        payload = {
            "event_type": "kluol_standby",
            "client_payload": {"from": "watch_pkgs.py", "pkg_name": pkg_name},
        }
    else:
        url = f"https://api.github.com/repos/{slug}/actions/workflows/{workflow_file}/dispatches"
        payload = {
            "ref": "main",
            "inputs": {
                "pkg_name": pkg_name,
                "pkg_version": version,
                "pkg_description": description,
                "pkg_code_b64": b64,
            },
        }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {tok}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "kluol-watch-pkgs",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return {"status": resp.status, "url": url}
