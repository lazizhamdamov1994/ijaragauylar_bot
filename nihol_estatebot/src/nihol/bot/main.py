"""Bot jarayoni. Ishga tushirish: python -m nihol.bot.main

Token admin paneldagi sozlamadan olinadi. Token o'zgarsa admin panel bazaga signal yozadi,
bot uni bir necha soniyada sezib to'xtaydi; Docker (restart: unless-stopped) yoki run.py uni
yangi token bilan qayta ishga tushiradi.
"""
from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from nihol.bot.common import ContextMiddleware
from nihol.bot.handlers import agent, client, setup
from nihol.bot.storage import KVStorage
from nihol.cache import heartbeat, signal_value
from nihol.db import engine
from nihol.services.settings import load_all

log = logging.getLogger("nihol.bot")


async def watch_restart(dp: Dispatcher) -> None:
    """Admin panel token/sozlamani o'zgartirsa (signal), polling to'xtatiladi -> jarayon qayta ishga tushadi."""
    start_value = await signal_value("restart:bot")
    n = 0
    while True:
        await asyncio.sleep(3)
        if await signal_value("restart:bot") != start_value:
            log.warning("Sozlama o'zgardi — bot qayta ishga tushirilmoqda")
            await dp.stop_polling()
            return
        if n % 20 == 0:  # har daqiqada "tirikman" belgisi (Tizim holati sahifasi uchun)
            await heartbeat("bot")
        n += 1


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)  # har bir update ni logga yozmaslik (token ham chiqmaydi)

    token = (await load_all(force=True)).get("bot_token")
    if not token:
        log.error("Bot token kiritilmagan. Admin panel -> Sozlamalar -> Ulanishlar. 60 soniyadan so'ng qayta tekshiriladi.")
        await asyncio.sleep(60)
        sys.exit(1)

    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    dp = Dispatcher(storage=KVStorage())
    dp.update.outer_middleware(ContextMiddleware())
    dp.include_router(setup.router)   # xodim taklifi, guruh/kanal ulash
    dp.include_router(agent.router)   # agent holatlari birinchi tekshiriladi
    dp.include_router(client.router)

    watcher = asyncio.create_task(watch_restart(dp))
    try:
        me = await bot.get_me()
        log.info("Bot ishga tushdi: @%s", me.username)
        await bot.set_my_commands([BotCommand(command="start", description="Bosh menyu")])
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(), handle_signals=True)
    finally:
        watcher.cancel()
        await bot.session.close()
        await dp.storage.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
