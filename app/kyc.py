"""Eligibility and bounded, private image handling for synthetic KYC testing."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from uuid import uuid4
import os
import re
import warnings
from PIL import Image, ImageOps, UnidentifiedImageError
from flask import current_app

REGIONS = ("Hhohho", "Manzini", "Lubombo", "Shiselweni")
RELATIONSHIPS = ("Parent", "Legal guardian")
MAX_BYTES = 2 * 1024 * 1024
MAX_PIXELS = 6_000_000

def today_eswatini():
    return datetime.now(ZoneInfo("Africa/Mbabane")).date()

def age_on(birth, today=None):
    today = today or today_eswatini()
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))

def eligible(birth, citizenship, today=None):
    return citizenship == "Eswatini" and birth <= (today or today_eswatini()) and 16 <= age_on(birth, today) <= 38

def private_path(key, directory=None):
    if not key or not re.fullmatch(r"[a-f0-9]{32}\.jpg", key):
        raise ValueError("Invalid evidence key.")
    return Path(directory or current_app.config["KYC_STORAGE_DIRECTORY"]) / key

def save_image(upload, directory=None):
    if not upload or not upload.filename:
        raise ValueError("All required images must be provided.")
    # Bound input and decoded size. Only static JPEG/PNG; no executable
    # documents, original filenames or metadata are retained.
    raw = upload.stream.read(MAX_BYTES + 1)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Each image must be no larger than 2 MB.")
    from io import BytesIO
    key = uuid4().hex + ".jpg"
    path = private_path(key, directory)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as image:
                if image.format not in ("JPEG", "PNG") or getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Use a static JPEG or PNG image.")
                if image.width * image.height > MAX_PIXELS or min(image.size) < 100:
                    raise ValueError("Images must be at least 100 pixels per side and no more than 6 megapixels.")
                image.load()
                image = ImageOps.exif_transpose(image)
                image.thumbnail((1800, 1800))
                # Copy pixels into a new image, stripping EXIF and other metadata.
                clean = Image.new("RGB", image.size, "white")
                if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                    rgba = image.convert("RGBA")
                    clean.paste(rgba, mask=rgba.getchannel("A"))
                else:
                    clean.paste(image.convert("RGB"))
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as target:
                    clean.save(target, "JPEG", quality=88, optimize=False)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        path.unlink(missing_ok=True)
        raise ValueError("The uploaded image could not be processed.") from None
    return key

def delete_images(keys, directory=None):
    for key in keys:
        private_path(key, directory).unlink(missing_ok=True)
