"""Media: rasmlarni siqish va watermark, videoni 720p ga o'tkazish, disk nazorati.

Diskda faqat siqilgan nusxalar saqlanadi (asl fayl o'chiriladi):
  rasm  -> {path}_sm.webp (480px), {path}_md.webp (1024px), {path}_lg.webp (1600px)
  video -> {path}.mp4 (720p H.264), {path}_poster.webp
5 MB li telefon rasmi taxminan 250-450 KB ga tushadi.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from nihol.config import get_env

SIZES = {"sm": 480, "md": 1024, "lg": 1600}
WEBP_QUALITY = 78


def media_root() -> Path:
    root = get_env().media_root
    root.mkdir(parents=True, exist_ok=True)
    return root


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _watermark(img: Image.Image, text: str) -> Image.Image:
    if not text:
        return img
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    size = max(14, base.width // 28)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        font = ImageFont.load_default(size=size)
    box = draw.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    pad = size // 2
    x, y = base.width - w - pad * 2, base.height - h - pad * 2
    draw.rounded_rectangle((x - pad, y - pad // 2, x + w + pad, y + h + pad), radius=pad, fill=(0, 0, 0, 70))
    draw.text((x, y - box[1] // 2), text, font=font, fill=(255, 255, 255, 190))
    return Image.alpha_composite(base, layer).convert("RGB")


def process_image(data: bytes, rel_path: str, watermark: str = "") -> dict:
    """Rasmni 3 o'lchamda WebP qilib saqlaydi. Sinxron (worker uni thread'da chaqiradi)."""
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGB")  # telefon burilishini tuzatadi, EXIF (GPS!) o'chadi
    src_w, src_h = img.size
    out_dir = media_root() / Path(rel_path).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    total = 0
    for name, width in SIZES.items():
        im = img.copy()
        im.thumbnail((width, width * 2), Image.Resampling.LANCZOS)
        if name != "sm":
            im = _watermark(im, watermark)
        target = media_root() / f"{rel_path}_{name}.webp"
        im.save(target, "WEBP", quality=WEBP_QUALITY, method=5)
        total += target.stat().st_size
    return {"width": src_w, "height": src_h, "size_bytes": total}


async def process_video(src: Path, rel_path: str, max_sec: int) -> dict:
    """ffmpeg: 720p, H.264, CRF 28, tez start (faststart). CPU ni band qilmaslik uchun nice bilan."""
    out = media_root() / f"{rel_path}.mp4"
    poster = media_root() / f"{rel_path}_poster.webp"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg o'rnatilmagan: video qayta ishlanmadi (rasmlar ishlayveradi)")
    nice = ["nice", "-n", "15"] if shutil.which("nice") else []  # Windows'da nice yo'q
    cmd = [
        *nice, "ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-t", str(max_sec),
        "-vf", "scale='min(1280,iw)':-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
        "-threads", "1", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out),
    ]
    proc = await asyncio.create_subprocess_exec(*cmd, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(err.decode()[-200:])
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", str(out), "-frames:v", "1",
        "-vf", "scale=1024:-2", str(poster),
    )
    await proc.wait()
    return {"size_bytes": out.stat().st_size + (poster.stat().st_size if poster.exists() else 0)}


def delete_files(rel_path: str) -> int:
    """Media fayllarini o'chiradi, bo'shatilgan baytlarni qaytaradi."""
    freed = 0
    for f in media_root().glob(f"{rel_path}*"):
        freed += f.stat().st_size
        f.unlink(missing_ok=True)
    return freed


def disk_usage_percent() -> int:
    u = shutil.disk_usage(media_root())
    return round(u.used * 100 / (u.used + u.free))  # df bilan bir xil hisob
