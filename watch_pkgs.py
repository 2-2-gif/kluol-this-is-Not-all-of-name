import argparse
import hashlib
import json
import time
from pathlib import Path

PKGS_DIR = Path("pkgs")
INDEX_FILE = Path("index.json")
POLL_INTERVAL = 1.0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def load_index() -> dict:
    if INDEX_FILE.exists():
        try:
            with INDEX_FILE.open("r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and isinstance(data.get("packages"), dict):
                    return data
        except Exception:
            pass
    return {"packages": {}}


def save_index(data: dict) -> None:
    tmp_file = INDEX_FILE.with_suffix(".json.tmp")
    with tmp_file.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp_file.replace(INDEX_FILE)


def sync_packages(wait_for_write: bool = True) -> bool:
    PKGS_DIR.mkdir(parents=True, exist_ok=True)
    index_data = load_index()
    packages = index_data["packages"]
    changed = False

    current_files = {}
    for file_path in sorted(PKGS_DIR.glob("*.kg")):
        if not file_path.is_file():
            continue

        if wait_for_write:
            size = file_path.stat().st_size
            time.sleep(0.15)
            if file_path.stat().st_size != size:
                continue

        file_hash = sha256_file(file_path)
        pkg_name = file_path.stem
        rel_path = f"{PKGS_DIR.as_posix()}/{file_path.name}"

        existing = packages.get(pkg_name)
        if not existing or existing.get("sha256") != file_hash or existing.get("file") != rel_path:
            packages[pkg_name] = {
                "name": pkg_name,
                "file": rel_path,
                "size": file_path.stat().st_size,
                "sha256": file_hash,
                "updated_at": int(time.time()),
            }
            changed = True
            print(f"[+] تم تجهيز الحزمة: {pkg_name} ({rel_path})")

        current_files[pkg_name] = True

    for pkg_name in list(packages.keys()):
        if pkg_name not in current_files:
            del packages[pkg_name]
            changed = True
            print(f"[-] تم حذف الحزمة من الفهرس: {pkg_name}")

    if changed:
        save_index(index_data)
        print("[✓] تم تحديث index.json بنجاح.")
    else:
        print("[i] لا توجد تغييرات جديدة في الحزم.")

    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description="مزامنة ملفات .kg مع index.json")
    parser.add_argument("--once", action="store_true", help="تشغيل المزامنة مرة واحدة والخروج")
    args = parser.parse_args()

    if args.once:
        sync_packages(wait_for_write=False)
        return

    print(f"يراقب الآن المجلد: {PKGS_DIR.resolve()} ... (اضغط Ctrl+C للإيقاف)")
    while True:
        try:
            sync_packages(wait_for_write=True)
        except Exception as e:
            print(f"[!] خطأ أثناء المراقبة: {e}")
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
