"""Bộ điều khiển: gửi lệnh, giữ trạng thái, đối chiếu với cảm biến công suất."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    UnitOfPower,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter

from .const import (
    CONF_BRAND,
    CONF_CODE_DEVICE,
    CONF_FAN_TYPE,
    CONF_FEATURES,
    CONF_MODEL,
    CONF_OFF_WATTS,
    CONF_POWER_ATTRIBUTE,
    CONF_POWER_SENSOR,
    CONF_POWER_SWITCH,
    CONF_PRESS_DELAY,
    CONF_REMEMBER,
    CONF_REMOTE,
    CONF_SETTLE,
    CONF_SPEED_COUNT,
    CONF_SPEED_MODE,
    CONF_WAKE,
    CONF_WATTS,
    DOMAIN,
    F_BACKWARD,
    F_FORWARD,
    F_OFF,
    F_ON,
    F_REVERSE,
    F_SWING,
    F_TOGGLE,
    PRESETS,
    TYPE_CEILING,
    detect_level,
    remote_command,
    speed_presses,
    wake_command,
)

POWER_ON_DELAY = 2  # giây chờ mạch quạt khởi động sau khi cấp nguồn


class FanController:
    """Trạng thái dùng chung cho các entity của một quạt."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.conf = entry.options
        self.features: list[str] = self.conf[CONF_FEATURES]
        self.count = int(self.conf[CONF_SPEED_COUNT])
        self.switch: str | None = self.conf.get(CONF_POWER_SWITCH)
        self.sensor: str | None = self.conf.get(CONF_POWER_SENSOR)
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=self.conf[CONF_BRAND],
            model=self.conf.get(CONF_MODEL)
            or (
                "Ceiling fan"
                if self.conf[CONF_FAN_TYPE] == TYPE_CEILING
                else "Stand fan"
            ),
        )

        self.is_on = False
        self.level = 1
        self.preset: str | None = None
        self.oscillating = False
        self.direction = "forward"

        self._wake = self.conf.get(CONF_WAKE, 0)
        self._last_press: float | None = None  # None: coi như màn hình đã tắt
        self._last_command = dt_util.utc_from_timestamp(0)
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []
        self._check_unsub: CALLBACK_TYPE | None = None
        self._candidate: int | None = None

    # ---- vòng đời ----

    @callback
    def async_start(self) -> None:
        """Theo dõi bộ phát, công tắc nguồn và cảm biến công suất."""
        self.entry.async_on_unload(self._cancel_check)
        self.entry.async_on_unload(
            async_track_state_change_event(
                self.hass, self.conf[CONF_REMOTE], lambda _: self.notify()
            )
        )
        if self.switch:
            self.entry.async_on_unload(
                async_track_state_change_event(
                    self.hass, self.switch, self._switch_changed
                )
            )
        if self.sensor:
            self.entry.async_on_unload(
                async_track_state_change_event(
                    self.hass, self.sensor, self._power_changed
                )
            )
            self._schedule_check()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @property
    def available(self) -> bool:
        state = self.hass.states.get(self.conf[CONF_REMOTE])
        return state is not None and state.state != STATE_UNAVAILABLE

    @property
    def switch_is_off(self) -> bool:
        return bool(self.switch) and self.hass.states.is_state(self.switch, STATE_OFF)

    # ---- phản hồi từ công tắc nguồn và cảm biến ----

    @callback
    def _switch_changed(self, event) -> None:
        new = event.data["new_state"]
        if new is not None and new.state == STATE_OFF:
            self._set_off()
            self.oscillating = False
            self.notify()

    @callback
    def _read_level(self) -> int | None:
        """Số quạt theo công suất đang đo, None nếu cảm biến không có số liệu."""
        if self.switch_is_off:
            return 0
        state = self.hass.states.get(self.sensor)
        # Ổ cắm có thể vài phút mới báo lại: số đo trước lệnh cuối không còn đúng.
        if state is None or state.last_reported <= self._last_command:
            return None
        attribute = self.conf.get(CONF_POWER_ATTRIBUTE)
        try:
            if attribute:  # công suất nằm trong thuộc tính của ổ cắm, tính theo W
                power = float(state.attributes[attribute])
            else:
                power = PowerConverter.convert(
                    float(state.state),
                    state.attributes.get(ATTR_UNIT_OF_MEASUREMENT, UnitOfPower.WATT),
                    UnitOfPower.WATT,
                )
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
        return detect_level(
            power, self.conf[CONF_OFF_WATTS], self.conf[CONF_WATTS], self.level
        )

    @callback
    def _power_changed(self, _event) -> None:
        level = self._read_level()
        # Chỉ đếm lại khi số suy ra thay đổi, để W dao động nhẹ không làm hoãn mãi.
        if level is not None and level != self._candidate:
            self._candidate = level
            self._schedule_check()

    @callback
    def _cancel_check(self) -> None:
        if self._check_unsub:
            self._check_unsub()
            self._check_unsub = None

    @callback
    def _schedule_check(self) -> None:
        if not self.sensor:
            return
        self._cancel_check()
        self._check_unsub = async_call_later(
            self.hass, self.conf[CONF_SETTLE], self._apply_power
        )

    @callback
    def _apply_power(self, _now) -> None:
        self._check_unsub = None
        if self._lock.locked():  # đang gửi lệnh dở, đo lại sau
            self._schedule_check()
            return
        level = self._read_level()
        if level is None:
            return
        if level == 0:
            self._set_off()
        else:
            # Vừa có người bấm remote tay, màn hình còn sáng.
            if not self.is_on or (self.preset is None and level != self.level):
                self._last_press = self._now() - self.conf[CONF_SETTLE]
            self.is_on = True
            # Gió tự nhiên/thoảng làm công suất lên xuống nên không suy ra số.
            if self.preset is None:
                self.level = level
        self.notify()

    @callback
    def _set_off(self) -> None:
        self.is_on = False
        self.preset = None

    @callback
    def _commanded(self) -> None:
        """Sau mỗi lệnh: báo trạng thái mới và hẹn đối chiếu với công suất."""
        self._candidate = None
        self._last_command = dt_util.utcnow()
        self._schedule_check()
        self.notify()

    # ---- gửi lệnh ----

    async def _send(self, command: str, presses: int = 1) -> None:
        if presses < 1:
            return
        commands = [command]
        # Màn hình quạt đã tắt thì lần bấm đầu chỉ đánh thức, phải bấm thêm một lần.
        # Quạt đang tắt hẳn thì nút nguồn ăn ngay.
        if self._wake and self.is_on and self._screen_off:
            wake = wake_command(self.conf[CONF_SPEED_MODE], command, self.level)
            if wake == command:
                presses += 1
            else:
                commands.insert(0, wake)
        await self.hass.services.async_call(
            "remote",
            "send_command",
            {
                "entity_id": self.conf[CONF_REMOTE],
                "device": self.conf[CONF_CODE_DEVICE],
                "command": [remote_command(self.entry.options, c) for c in commands],
                "num_repeats": presses,
                "delay_secs": self.conf[CONF_PRESS_DELAY],
            },
            blocking=True,
        )
        self._last_press = self._now()

    def _now(self) -> float:
        return self.hass.loop.time()

    @property
    def _screen_off(self) -> bool:
        return (
            self._last_press is None
            or self._now() - self._last_press >= self._wake
        )

    async def _ensure_power(self) -> bool:
        """Bật công tắc nguồn nếu đang tắt. Trả về True nếu vừa cấp nguồn."""
        if not self.switch or self.hass.states.is_state(self.switch, STATE_ON):
            return False
        was_off = self.switch_is_off  # "unknown" thì vẫn gửi lệnh bật cho chắc
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": self.switch}, blocking=True
        )
        await asyncio.sleep(POWER_ON_DELAY)
        return was_off

    async def _ensure_on(self) -> int:
        """Bật quạt nếu đang tắt. Trả về số hiện tại, 0 nếu nút số sẽ tự bật quạt."""
        powered = await self._ensure_power()
        if self.is_on and not powered:
            return self.level
        command = next((c for c in (F_ON, F_TOGGLE) if c in self.features), None)
        if command is None:
            return 0
        await self._send(command)
        self.is_on = True
        if powered or not self.conf[CONF_REMEMBER]:
            self.level = 1
        await asyncio.sleep(self.conf[CONF_PRESS_DELAY])
        return self.level

    async def _go_to(self, target: int) -> None:
        current = await self._ensure_on()
        command, presses = speed_presses(
            self.conf[CONF_SPEED_MODE],
            current,
            target,
            self.count,
        )
        await self._send(command, presses)
        self.is_on = True
        self.level = target
        self.preset = None

    async def async_set_level(self, target: int) -> None:
        async with self._lock:
            try:
                await self._go_to(target)
            finally:
                self._commanded()

    async def async_turn_on(self) -> None:
        if not self.is_on or self.switch_is_off:
            await self.async_set_level(self.level)

    async def async_turn_off(self) -> None:
        async with self._lock:
            if F_OFF in self.features:
                await self._send(F_OFF)
            elif F_TOGGLE in self.features:
                if self.is_on:  # nút chung: đang tắt mà bấm nữa là bật ngược
                    await self._send(F_TOGGLE)
            else:
                await self.hass.services.async_call(
                    "switch", "turn_off", {"entity_id": self.switch}, blocking=True
                )
            self._set_off()
            self._commanded()

    async def async_set_preset(self, preset: str) -> None:
        async with self._lock:
            try:
                if await self._ensure_on() == 0:
                    await self._go_to(self.level)
                    await asyncio.sleep(self.conf[CONF_PRESS_DELAY])
                await self._send(PRESETS[preset])
                self.preset = preset
            finally:
                self._commanded()

    async def async_oscillate(self, oscillating: bool) -> None:
        async with self._lock:
            if oscillating != self.oscillating:
                await self._send(F_SWING)
                self.oscillating = oscillating
            self._commanded()

    async def async_set_direction(self, direction: str) -> None:
        async with self._lock:
            if F_FORWARD in self.features:
                await self._send(
                    F_FORWARD if direction == "forward" else F_BACKWARD
                )
            elif direction != self.direction:
                await self._send(F_REVERSE)
            self.direction = direction
            self._commanded()

    async def async_press(self, command: str) -> None:
        """Bấm một nút không đổi trạng thái quạt (đèn)."""
        async with self._lock:
            await self._ensure_power()
            await self._send(command)

    @callback
    def async_sync(
        self,
        is_on: bool | None = None,
        level: int | None = None,
        oscillating: bool | None = None,
    ) -> None:
        """Sửa trạng thái trong HA mà không phát lệnh."""
        if level:
            self.level = level
            self.preset = None
        if oscillating is not None:
            self.oscillating = oscillating
        if is_on:
            self.is_on = True
        elif is_on is False:
            self._set_off()
        self.notify()


class ControllerEntityMixin:
    """Phần chung của các entity thuộc một quạt."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def _init_controller(self, controller: FanController, key: str) -> None:
        self.controller = controller
        self._attr_unique_id = f"{controller.entry.entry_id}_{key}"
        self._attr_device_info = controller.device_info

    @property
    def available(self) -> bool:
        return self.controller.available

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.controller.async_add_listener(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()
