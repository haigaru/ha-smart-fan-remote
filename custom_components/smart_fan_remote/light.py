"""Đèn trên quạt trần (một nút bật/tắt chung)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.const import STATE_ON
from homeassistant.core import callback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import F_LIGHT
from .controller import ControllerEntityMixin, FanController


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([FanLight(entry.runtime_data)])


class FanLight(ControllerEntityMixin, LightEntity, RestoreEntity):
    """Đèn không có phản hồi trạng thái."""

    _attr_translation_key = "light"
    _attr_assumed_state = True
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}
    _attr_is_on = False

    def __init__(self, controller: FanController) -> None:
        self._init_controller(controller, "light")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self._attr_is_on = bool(
            last and last.state == STATE_ON and not self.controller.switch_is_off
        )

    async def _set(self, on: bool) -> None:
        if on != self._attr_is_on:
            await self.controller.async_press(F_LIGHT)
            self._attr_is_on = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    @callback
    def _changed(self) -> None:
        if self.controller.switch_is_off:
            self._attr_is_on = False
        self.async_write_ha_state()
