"""Bắt mã từ remote: mỗi nút chỉ cần bấm một lần.

Không dùng remote.learn_command vì với RF nó phải dò tần số trước (giữ nút) rồi
mới bắt mã (bấm lại). Bước dò hay trượt, và cục Broadlink tự thoát chế độ học mà
không báo. Ở đây bắt thẳng ở tần số đã biết và nhắc lại chế độ học định kỳ.
"""

from __future__ import annotations

import asyncio
from base64 import b64decode, b64encode
from contextlib import suppress

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .const import signature

TIMEOUT = 30
REARM = 12
POLL = 0.5


class LearnError(HomeAssistantError):
    """key là mã lỗi hiện trên form, detail là nội dung kèm theo."""

    def __init__(self, key: str, detail: str = "") -> None:
        super().__init__(detail or key)
        self.key = key
        self.detail = detail


async def learn_code(
    hass: HomeAssistant,
    entity_id: str,
    command_type: str,
    frequency: float,
    previous: str | None = None,
) -> str:
    """Chờ một lần bấm và trả về mã base64."""
    entity = er.async_get(hass).async_get(entity_id)
    data = hass.data.get("broadlink")
    device = getattr(data, "devices", {}).get(entity.config_entry_id if entity else None)
    if device is None:
        raise LearnError("learn_failed", f"{entity_id}: Broadlink offline")

    from broadlink_async.exceptions import (  # noqa: PLC0415  có sẵn khi đã cài Broadlink
        BroadlinkException,
        NetworkTimeoutError,
        ReadError,
        StorageError,
    )

    api = device.api
    if command_type == "rf":
        if not hasattr(api, "find_rf_packet"):
            raise LearnError("rf_not_supported")
        arm = (api.find_rf_packet, frequency)
    else:
        arm = (api.enter_learning,)
    # Người dùng có thể còn giữ nút vừa học: bỏ qua nếu bắt lại đúng nút đó.
    skip = signature(b64decode(previous)) if previous else None

    loop = asyncio.get_running_loop()
    deadline = loop.time() + TIMEOUT
    armed_at: float | None = None
    try:
        while loop.time() < deadline:
            if armed_at is None or loop.time() - armed_at >= REARM:
                await device.async_request(*arm)
                armed_at = loop.time()
            await asyncio.sleep(POLL)
            try:
                code = await device.async_request(api.check_data)
            except (ReadError, StorageError):
                continue  # chưa có gì
            except NetworkTimeoutError:
                armed_at = None
                continue
            if not code or (skip and signature(code) == skip):
                armed_at = None
                continue
            return b64encode(code).decode()
        raise LearnError(f"no_signal_{command_type}")
    except (BroadlinkException, OSError) as err:
        raise LearnError("learn_failed", str(err) or type(err).__name__) from err
    finally:
        cancel = getattr(api, "cancel_learning", None) or getattr(
            api, "cancel_sweep_frequency", None
        )
        if cancel:
            with suppress(BroadlinkException, OSError):
                await device.async_request(cancel)
