"""Quạt điều khiển bằng remote IR/RF qua Broadlink."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_FEATURES, F_LIGHT, F_TIMER
from .controller import FanController

type FanConfigEntry = ConfigEntry[FanController]


def _platforms(entry: ConfigEntry) -> list[Platform]:
    features = entry.options[CONF_FEATURES]
    platforms = [Platform.FAN]
    if F_TIMER in features:
        platforms.append(Platform.NUMBER)
    if F_LIGHT in features:
        platforms.append(Platform.LIGHT)
    return platforms


async def async_setup_entry(hass: HomeAssistant, entry: FanConfigEntry) -> bool:
    entry.runtime_data = controller = FanController(hass, entry)
    controller.loaded_platforms = _platforms(entry)
    # Xóa entity của chức năng vừa tắt để không còn bản "không khả dụng".
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain not in controller.loaded_platforms:
            registry.async_remove(entity.entity_id)
    # Quạt phải khôi phục trạng thái trước, vì hẹn giờ và đèn dựa vào nó.
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.FAN])
    if others := controller.loaded_platforms[1:]:
        await hass.config_entries.async_forward_entry_setups(entry, others)
    controller.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FanConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(
        entry, entry.runtime_data.loaded_platforms
    )
