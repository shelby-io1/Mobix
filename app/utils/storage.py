"""Product image storage helpers (offline, local copies)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from ..core.config import get_paths
from ..core.exceptions import ValidationError

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def save_product_image(product_id: int, source_path: str) -> str:
    """Copy an image into the managed data folder.

    Returns the path relative to the data directory.
    """
    source = Path(source_path)
    if not source.is_file():
        raise ValidationError(f"Image file not found: {source_path}")
    ext = source.suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError(f"Unsupported image type '{ext}'.")

    dest_dir = get_paths().data_dir / "product_images" / str(product_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{int(time.time() * 1000)}{ext}"
    dest = dest_dir / filename
    shutil.copy2(source, dest)
    return dest.relative_to(get_paths().data_dir).as_posix()


def resolve_product_image(relative_path: str) -> Path:
    return get_paths().data_dir / Path(relative_path)
