"""Nihol Estate — hammasini bitta buyruq bilan ishga tushirish (noutbuk yoki oddiy server).

    python run.py              # sayt + bot + worker   (http://localhost:8000, admin: /admin)
    python run.py web          # faqat sayt
    python run.py bot worker   # faqat bot va worker

Nima qiladi:
  1. Bazani yangilaydi (Alembic migratsiyalari) — baza fayli: data/nihol.db
  2. Birorta admin bo'lmasa, terminalda login va parol so'rab birinchi adminni yaratadi
  3. Servislarni alohida jarayonlarda ishga tushiradi va kuzatadi: biri to'xtasa (masalan admin panelda
     bot token o'zgarganda bot o'zi to'xtaydi) — bir necha soniyadan so'ng qayta ishga tushiradi
  4. Ctrl + C — hammasini to'xtatadi

Alohida baza yoki Redis o'rnatish shart emas: faqat Python 3.12+ va `pip install -r requirements.txt`.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""),
       "PYTHONUNBUFFERED": "1"}
PY = sys.executable


def services(port: str) -> dict[str, list[str]]:
    return {
        "web": [PY, "-m", "uvicorn", "nihol.web.app:app", "--host", os.environ.get("HOST", "0.0.0.0"),
                "--port", port, "--no-server-header"],
        "bot": [PY, "-m", "nihol.bot.main"],
        "worker": [PY, "-m", "nihol.worker.main"],
    }


def step(cmd: list[str], title: str) -> None:
    print(f"• {title} ...", flush=True)
    if subprocess.call(cmd, cwd=ROOT, env=ENV) != 0:
        sys.exit(f"✗ {title} — xato. Yuqoridagi xabarni o'qing.")


def ensure_env_file() -> None:
    env_file = ROOT / ".env"
    if env_file.exists():
        return
    import secrets
    env_file.write_text(
        "# Avtomatik yaratildi. Serverda BASE_URL ni domeningizga o'zgartiring.\n"
        f"SECRET_KEY={secrets.token_urlsafe(48)}\n"
        "BASE_URL=http://localhost:8000\n"
        "DEBUG=true\n", encoding="utf-8")
    print("• .env fayli yaratildi (maxfiy kalit avtomatik generatsiya qilindi)")


def main() -> None:
    os.chdir(ROOT)
    ensure_env_file()
    wanted = [a for a in sys.argv[1:] if not a.startswith("-")] or ["web", "bot", "worker"]
    port = os.environ.get("PORT", "8000")
    all_services = services(port)
    unknown = [w for w in wanted if w not in all_services]
    if unknown:
        sys.exit(f"Noma'lum servis: {', '.join(unknown)}. Mavjud: web, bot, worker")

    step([PY, "-m", "alembic", "upgrade", "head"], "Baza yangilanmoqda")
    step([PY, "-m", "nihol.cli", "ensure-admin"], "Admin tekshirilmoqda")

    procs: dict[str, subprocess.Popen] = {}
    restarts: dict[str, float] = {}

    def start(name: str) -> None:
        procs[name] = subprocess.Popen(all_services[name], cwd=ROOT, env=ENV)

    for name in wanted:
        start(name)
    if "web" in wanted:
        print(f"\n  ✅ Sayt:        http://localhost:{port}\n  ✅ Admin panel: http://localhost:{port}/admin\n"
              "  (To'xtatish: Ctrl + C)\n", flush=True)
    try:
        while True:
            time.sleep(1)
            for name, p in list(procs.items()):
                code = p.poll()
                if code is None:
                    continue
                # Tez-tez yiqilsa (masalan token kiritilmagan) — kutish uzayadi, terminal to'lib ketmaydi
                wait = 3 if time.monotonic() - restarts.get(name, 0) > 120 else 30
                restarts[name] = time.monotonic()
                print(f"• {name} to'xtadi (kod {code}) — {wait} soniyadan so'ng qayta ishga tushadi", flush=True)
                time.sleep(wait)
                start(name)
    except KeyboardInterrupt:
        print("\n• To'xtatilmoqda ...")
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
        for p in procs.values():
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()
