from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path
from datetime import UTC, datetime

from app.core.config import get_config

MAX_XLSX_UNCOMPRESSED_BYTES = 150 * 1024 * 1024  # 150 MB zip-bomb ceiling
MAX_XLSX_ENTRIES = 5000


def sanitize_filename(filename: str) -> str:
    base = Path(filename or "attachment.bin").name
    cleaned = re.sub(r"[^A-Za-zА-Яа-яЁё0-9._-]+", "_", base).strip("._")
    return cleaned[:160] or "attachment.bin"


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_zip_safety(file_path: Path) -> None:
    """Предотвращает Zip-бомбы при открытии .xlsx."""
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_XLSX_ENTRIES:
                raise ValueError(f"ZIP archive contains too many entries: {len(infos)}")
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
                raise ValueError(
                    f"ZIP uncompressed size {total_uncompressed} exceeds safety limit"
                )
    except zipfile.BadZipFile as exc:
        raise ValueError("Corrupted ZIP/XLSX container") from exc


def save_bytes_to_storage(
    data: bytes,
    filename: str,
    subdir: str = "attachments",
    storage_dir: str | Path | None = None,
) -> tuple[Path, str]:
    cfg = get_config()
    max_bytes = cfg.app.max_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise ValueError(f"File size {len(data)} exceeds limit of {cfg.app.max_upload_mb} MB")

    root = Path(storage_dir or cfg.app.storage_dir)
    now = datetime.now(UTC)
    digest = compute_sha256(data)
    safe_name = sanitize_filename(filename)

    target_dir = root / subdir / f"{now:%Y}" / f"{now:%m}"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{digest[:16]}_{safe_name}"

    if not target_path.exists():
        target_path.write_bytes(data)

    return target_path, digest
