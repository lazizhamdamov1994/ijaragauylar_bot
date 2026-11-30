"""Bot jarayoni. Ishga tushirish: python -m nihol.bot.main

Token admin paneldagi sozlamadan olinadi. Token o'zgarsa admin panel Redis orqali signal beradi,
bot to'xtaydi va Docker (restart: unless-stopped) uni yangi token bilan qayta ishga tushiradi.
"""
from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import BotCommand

from nihol.bot.common import ContextMiddleware
from nihol.bot.handlers import agent, client
from nihol.cache import CH_SETTINGS, redis
from nihol.config import get_env
from nihol.db import engine
from nihol.services.settings import load_all

log = logging.getLogger("nihol.bot")


async def watch_restart(dp: Dispatcher) -> None:
    pubsub = redis.pubsub()
    await pubsub.subscribe(CH_SETTINGS)
    async for m in pubsub.listen():
        if m.get("type") == "message" and m.get("data") == b"restart:bot":
            log.warning("Sozlama o'zgardi — bot qayta ishga tushirilmoqda")
            await dp.stop_polling()
            return


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)  # har bir update ni logga yozmaslik (token ham chiqmaydi)

    token = (await load_all(force=True)).get("bot_token")
    if not token:
        log.error("Bot token kiritilmagan. Admin panel -> Sozlamalar -> Ulanishlar. 60 soniyadan so'ng qayta tekshiriladi.")
        await asyncio.sleep(60)
        sys.exit(1)

    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    dp = Dispatcher(storage=RedisStorage.from_url(get_env().redis_url, state_ttl=86400, data_ttl=86400))
    dp.update.outer_middleware(ContextMiddleware())
    dp.include_router(agent.router)   # agent holatlari birinchi tekshiriladi
    dp.include_router(client.router)

    me = await bot.get_me()
    log.info("Bot ishga tushdi: @%s", me.username)
    await bot.set_my_commands([BotCommand(command="start", description="Bosh menyu")])

    watcher = asyncio.create_task(watch_restart(dp))
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(), handle_signals=True)
    finally:
        watcher.cancel()
        await bot.session.close()
        await dp.storage.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
