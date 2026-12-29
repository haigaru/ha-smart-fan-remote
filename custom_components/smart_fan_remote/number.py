"""Thanh hẹn giờ tắt. HA tự đếm, không dùng nút hẹn giờ trên remote."""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTime
from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .controller import ControllerEntityMixin, FanController


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([OffTimer(entry.runtime_data)])


class OffTimer(ControllerEntityMixin, NumberEntity, RestoreEntity):
    """Số phút còn lại trước khi tắt quạt, 0 = không hẹn."""

    _attr_translation_key = "off_timer"
    _attr_icon = "mdi:fan-clock"
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 480
    _attr_native_step = 5
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, controller: FanController) -> None:
        self._init_controller(controller, "off_timer")
        self._deadline: datetime | None = None
        self._unsubs: list = []

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._stop)
        last = await self.async_get_last_state()
        if last and (end := dt_util.parse_datetime(last.attributes.get("end") or "")):
            if end > dt_util.utcnow():
                self._start(end)
            else:  # hết giờ trong lúc HA tắt
                self.async_on_remove(async_at_started(self.hass, self._expired))

    @property
    def native_value(self) -> int:
        if self._deadline is None:
            return 0
        left = (self._deadline - dt_util.utcnow()).total_seconds()
        return max(0, math.ceil(left / 60))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"end": self._deadline.isoformat() if self._deadline else None}

    async def async_set_native_value(self, value: float) -> None:
        if value and not self.controller.is_on:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="fan_is_off"
            )
        self._stop()
        if value:
            self._start(dt_util.utcnow() + timedelta(minutes=value))
        self.async_write_ha_state()

    @callback
    def _start(self, deadline: datetime) -> None:
        self._deadline = deadline
        self._unsubs = [
            async_track_point_in_utc_time(self.hass, self._expired, deadline),
            async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)),
        ]

    @callback
    def _stop(self) -> None:
        self._deadline = None
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _tick(self, _now) -> None:
        self.async_write_ha_state()

    async def _expired(self, _now) -> None:
        self._stop()
        self.async_write_ha_state()
        if self.controller.is_on:
            await self.controller.async_turn_off()

    @callback
    def _changed(self) -> None:
        if not self.controller.is_on:
            self._stop()
        self.async_write_ha_state()
