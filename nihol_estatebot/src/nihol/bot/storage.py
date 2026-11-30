"""aiogram FSM holatini bazadagi kv jadvalida saqlash (Redis o'rniga).

Bot qayta ishga tushsa ham foydalanuvchi e'lon qo'shishning qaysi qadamida bo'lgani yo'qolmaydi.
Holat 1 kundan keyin avtomatik eskiradi.
"""
from __future__ import annotations

from typing import Any

import orjson
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

from nihol.cache import kv_delete, kv_get, kv_set

TTL = 86400


def _key(key: StorageKey, part: str) -> str:
    return f"fsm:{key.bot_id}:{key.chat_id}:{key.thread_id or 0}:{key.user_id}:{key.destiny}:{part}"


class KVStorage(BaseStorage):
    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        value = state.state if isinstance(state, State) else state
        if value is None:
            await kv_delete(_key(key, "state"))
        else:
            await kv_set(_key(key, "state"), value, ttl=TTL)

    async def get_state(self, key: StorageKey) -> str | None:
        return await kv_get(_key(key, "state"))

    async def set_data(self, key: StorageKey, data: dict[str, Any]) -> None:
        if not data:
            await kv_delete(_key(key, "data"))
        else:
            await kv_set(_key(key, "data"), orjson.dumps(data).decode(), ttl=TTL)

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        raw = await kv_get(_key(key, "data"))
        return orjson.loads(raw) if raw else {}

    async def close(self) -> None:
        pass
