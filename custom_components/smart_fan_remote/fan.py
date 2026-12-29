"""Entity quạt."""

from __future__ import annotations

import math
from typing import Any

import voluptuous as vol

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.const import STATE_ON
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from .const import F_DIRECTION, F_REVERSE, F_SWING, PRESETS
from .controller import ControllerEntityMixin, FanController


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([SmartFanRemote(entry.runtime_data)])
    entity_platform.async_get_current_platform().async_register_entity_service(
        "sync_state",
        {
            vol.Optional("is_on"): cv.boolean,
            vol.Optional("percentage"): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=100)
            ),
            vol.Optional("oscillating"): cv.boolean,
        },
        "async_sync_state",
    )


class SmartFanRemote(ControllerEntityMixin, FanEntity, RestoreEntity):
    """Quạt điều khiển một chiều, có thể đối chiếu bằng công suất."""

    _attr_name = None
    _attr_translation_key = "fan"

    def __init__(self, controller: FanController) -> None:
        self._init_controller(controller, "fan")
        self._range = (1, controller.count)
        self._attr_speed_count = controller.count
        self._attr_assumed_state = controller.sensor is None
        features = (
            FanEntityFeature.SET_SPEED
            | FanEntityFeature.TURN_ON
            | FanEntityFeature.TURN_OFF
        )
        presets = [n for n, cmd in PRESETS.items() if cmd in controller.features]
        if presets:
            features |= FanEntityFeature.PRESET_MODE
            self._attr_preset_modes = presets
        if F_SWING in controller.features:
            features |= FanEntityFeature.OSCILLATE
        if F_DIRECTION in controller.features or F_REVERSE in controller.features:
            features |= FanEntityFeature.DIRECTION
        self._attr_supported_features = features

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is None:
            return
        ctl, attrs = self.controller, last.attributes
        ctl.is_on = last.state == STATE_ON and not ctl.switch_is_off
        if level := attrs.get("speed_level"):
            ctl.level = min(int(level), ctl.count)
        if ctl.is_on and attrs.get("preset_mode") in (self.preset_modes or []):
            ctl.preset = attrs["preset_mode"]
        ctl.oscillating = bool(attrs.get("oscillating"))
        ctl.direction = attrs.get("direction") or "forward"
        ctl.notify()

    @property
    def is_on(self) -> bool:
        return self.controller.is_on

    @property
    def percentage(self) -> int:
        if not self.controller.is_on:
            return 0
        return ranged_value_to_percentage(self._range, self.controller.level)

    @property
    def preset_mode(self) -> str | None:
        return self.controller.preset

    @property
    def oscillating(self) -> bool:
        return self.controller.oscillating

    @property
    def current_direction(self) -> str:
        return self.controller.direction

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"speed_level": self.controller.level}

    def _level(self, percentage: int) -> int:
        return max(1, math.ceil(percentage_to_ranged_value(self._range, percentage)))

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        if preset_mode is not None:
            await self.controller.async_set_preset(preset_mode)
        elif percentage is not None:
            await self.async_set_percentage(percentage)
        else:
            await self.controller.async_turn_on()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.controller.async_turn_off()

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage == 0:
            await self.controller.async_turn_off()
        else:
            await self.controller.async_set_level(self._level(percentage))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self.controller.async_set_preset(preset_mode)

    async def async_oscillate(self, oscillating: bool) -> None:
        await self.controller.async_oscillate(oscillating)

    async def async_set_direction(self, direction: str) -> None:
        await self.controller.async_set_direction(direction)

    async def async_sync_state(
        self,
        is_on: bool | None = None,
        percentage: int | None = None,
        oscillating: bool | None = None,
    ) -> None:
        self.controller.async_sync(
            is_on, self._level(percentage) if percentage else None, oscillating
        )
