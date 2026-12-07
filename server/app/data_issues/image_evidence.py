"""Keep Data Issue image evidence within a safe browser decoding budget."""

import warnings
from pathlib import PurePosixPath
from typing import IO

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MAX_IMAGE_PIXELS = 20_000_000
MAX_IMAGE_DIMENSION = 8192


def image_extension(filename: str | None, media_type: str | None) -> str | None:
    # Historical records may identify an image by filename or stored media type.
    extension = PurePosixPath(filename or "").suffix.lower()
    if extension in IMAGE_TYPES:
        return extension
    return next(
        (suffix for suffix, kind in IMAGE_TYPES.items() if kind == media_type), None
    )


def validate_image(content: IO[bytes], extension: str) -> None:
    # Check dimensions before decoding; compressed byte limits alone do not bound image memory.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(content, formats=("PNG", "JPEG")) as image:
                width, height = image.size
                expected = "PNG" if extension == ".png" else "JPEG"
                if (
                    image.format != expected
                    or min(width, height) < 1
                    or max(width, height) > MAX_IMAGE_DIMENSION
                    or width * height > MAX_IMAGE_PIXELS
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise ValueError("Unsupported image dimensions or format")
                image.verify()
            # A bounded full decode also rejects truncated images before viewers encounter them.
            content.seek(0)
            with Image.open(content, formats=("PNG", "JPEG")) as image:
                image.load()
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
    ):
        raise HTTPException(
            422,
            "Choose a valid, non-animated PNG or JPEG image with at most "
            "20 million pixels and no dimension above 8192 pixels.",
        ) from None
    finally:
        # Evidence remains byte-for-byte unchanged and ready for storage or download.
        content.seek(0)
