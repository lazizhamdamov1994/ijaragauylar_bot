"""Server holati: xotira (RAM), protsessor, disk, baza va media hajmi, servislar tirikligi, zaxiralar.

Qo'shimcha kutubxonasiz ishlaydi: Linux'da /proc va cgroup (Docker konteyner chegarasi) o'qiladi.
Windows/Mac noutbukda mavjud bo'lmagan ko'rsatkichlar "—" bo'lib chiqadi.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import text

from nihol.cache import kv_get, queue_sizes
from nihol.config import get_env
from nihol.db import engine


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def memory() -> dict | None:
    """RAM: avval konteyner chegarasi (cgroup v2), bo'lmasa butun server (/proc/meminfo)."""
    cur, limit = _read("/sys/fs/cgroup/memory.current"), _read("/sys/fs/cgroup/memory.max")
    info = {}
    meminfo = _read("/proc/meminfo")
    if meminfo:
        for line in meminfo.splitlines():
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) * 1024
    host_total, host_avail = info.get("MemTotal"), info.get("MemAvailable")
    if cur and limit and limit != "max" and host_total and int(limit) < host_total:
        used, total, scope = int(cur), int(limit), "konteyner"
    elif host_total and host_avail is not None:
        used, total, scope = host_total - host_avail, host_total, "server"
    else:
        return None
    return {"used": used, "total": total, "percent": round(used * 100 / total), "scope": scope}


def cpu() -> dict | None:
    try:
        load1, load5, load15 = os.getloadavg()
    except (OSError, AttributeError):  # Windows
        return None
    cores = os.cpu_count() or 1
    return {"load1": round(load1, 2), "load5": round(load5, 2), "load15": round(load15, 2), "cores": cores,
            "percent": min(100, round(load5 * 100 / cores))}


def disk() -> dict:
    root = get_env().media_root
    root.mkdir(parents=True, exist_ok=True)
    u = shutil.disk_usage(root)
    # df kabi: band / (band + foydalanuvchiga bo'sh) — tizim uchun ajratilgan zaxira hisobga olinmaydi
    return {"used": u.used, "total": u.used + u.free, "free": u.free, "percent": round(u.used * 100 / (u.used + u.free))}


def uptime() -> int | None:
    raw = _read("/proc/uptime")
    return int(float(raw.split()[0])) if raw else None


def dir_size(path: Path) -> tuple[int, int]:
    total = files = 0
    if path.exists():
        for root, _, names in os.walk(path):
            for n in names:
                try:
                    total += os.path.getsize(os.path.join(root, n))
                    files += 1
                except OSError:
                    pass
    return total, files


async def db_size() -> int | None:
    env = get_env()
    if env.is_sqlite:
        base = env.database_url.split(":///", 1)[1]
        return sum(os.path.getsize(p) for p in (base, base + "-wal") if os.path.exists(p))
    async with engine.connect() as c:
        return (await c.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()


def latest_backup() -> dict | None:
    d = get_env().backup_dir
    files = sorted(d.glob("nihol_*.db"), key=lambda p: p.stat().st_mtime) if d.exists() else []
    if not files:
        return None
    f = files[-1]
    return {"name": f.name, "size": f.stat().st_size, "age_h": round((time.time() - f.stat().st_mtime) / 3600, 1),
            "count": len(files)}


def make_backup() -> Path:
    """SQLite backup API: ishlab turgan bazadan ham izchil nusxa. 14 kundan eskilari o'chiriladi."""
    env = get_env()
    if not env.is_sqlite:
        raise RuntimeError("PostgreSQL uchun pg_dump ishlating")
    src_path = env.database_url.split(":///", 1)[1]
    env.backup_dir.mkdir(parents=True, exist_ok=True)
    target = env.backup_dir / f"nihol_{datetime.now():%Y%m%d_%H%M}.db"
    src, dst = sqlite3.connect(src_path), sqlite3.connect(target)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    cutoff = time.time() - 14 * 86400
    for old in env.backup_dir.glob("nihol_*.db"):
        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)
    return target


async def heartbeats() -> dict[str, float | None]:
    """Servis oxirgi marta qachon "tirikman" degani (soniya oldin). None — 10 daqiqadan beri jim."""
    out = {}
    for svc in ("web", "bot", "worker"):
        raw = await kv_get(f"heartbeat:{svc}")
        out[svc] = round(time.time() - float(raw)) if raw else None
    return out


async def snapshot(with_media: bool = True) -> dict:
    media = dir_size(get_env().media_root) if with_media else (None, None)
    return {
        "memory": memory(), "cpu": cpu(), "disk": disk(), "uptime": uptime(), "db_size": await db_size(),
        "media_size": media[0], "media_files": media[1], "backup": latest_backup(),
        "queues": await queue_sizes(), "heartbeats": await heartbeats(),
        "db_kind": "SQLite" if get_env().is_sqlite else "PostgreSQL",
    }


def human(n: int | float | None) -> str:
    if n is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)
