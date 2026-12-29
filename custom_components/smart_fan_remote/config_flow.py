"""Cài đặt trên giao diện: chọn quạt, remote, chức năng, công suất và học lệnh."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector as sel
from homeassistant.util import slugify

from .const import (
    CONF_BRAND,
    CONF_CODE_DEVICE,
    CONF_CODES,
    CONF_COMMAND_TYPE,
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
    CONF_WATTS,
    DOMAIN,
    F_LIGHT,
    F_OFF,
    F_TOGGLE,
    FEATURES_BY_TYPE,
    MODE_CYCLE,
    MODE_DIRECT,
    MODE_UPDOWN,
    TYPE_CEILING,
    TYPE_STAND,
    commands_for,
    normalize_code,
    power_attributes,
    remote_command,
)

# Hãng chỉ là nhãn; gõ tên khác cũng được.
BRANDS = [
    "Asia", "Hatari", "KDK", "Kangaroo", "Midea", "Mitsubishi Electric",
    "Panasonic", "Senko", "Sunhouse", "Toshiba", "Xiaomi", "Other",
]


def _select(options: list[str], key: str | None = None, **kwargs) -> sel.SelectSelector:
    if key:
        kwargs["translation_key"] = key
    return sel.SelectSelector(sel.SelectSelectorConfig(options=options, **kwargs))


def _number(low: float, high: float, step: float, unit: str | None = None):
    config = sel.NumberSelectorConfig(
        min=low, max=high, step=step, mode=sel.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return sel.NumberSelector(config)


def _feature_schema(fan_type: str, enabled: list[str]) -> vol.Schema:
    """Mỗi chức năng một công tắc bật/tắt."""
    return vol.Schema(
        {
            vol.Required(f, default=f in enabled): sel.BooleanSelector()
            for f in FEATURES_BY_TYPE[fan_type]
        }
    )


def _feature_error(features: list[str], conf: dict[str, Any]) -> str | None:
    if not {F_OFF, F_TOGGLE} & set(features) and not conf.get(CONF_POWER_SWITCH):
        return "no_way_to_turn_off"
    if F_LIGHT in features and conf.get(CONF_POWER_SENSOR):
        return "light_with_power"
    return None


class SettingsSteps:
    """Các bước thông số, dùng chung cho lúc tạo mới và lúc sửa."""

    def __init__(self) -> None:
        self.conf: dict[str, Any] = {}

    async def async_step_device(self, user_input=None) -> ConfigFlowResult:
        """Hãng, loại quạt, bộ phát."""
        if user_input is not None:
            if not user_input.get(CONF_CODE_DEVICE):
                user_input[CONF_CODE_DEVICE] = slugify(self.fan_name)
            self.conf.pop(CONF_MODEL, None)  # xóa trống ô thì bỏ model cũ
            self.conf.update(user_input)
            return await self.async_step_control()
        schema = vol.Schema(
            {
                vol.Required(CONF_BRAND): _select(
                    BRANDS, custom_value=True, mode=sel.SelectSelectorMode.DROPDOWN
                ),
                vol.Optional(CONF_MODEL): sel.TextSelector(),
                vol.Required(CONF_FAN_TYPE, default=TYPE_STAND): _select(
                    [TYPE_STAND, TYPE_CEILING], CONF_FAN_TYPE
                ),
                vol.Required(CONF_REMOTE): sel.EntitySelector(
                    sel.EntitySelectorConfig(domain="remote", integration="broadlink")
                ),
                vol.Required(CONF_COMMAND_TYPE, default="ir"): _select(
                    ["ir", "rf"], CONF_COMMAND_TYPE
                ),
                vol.Optional(CONF_CODE_DEVICE): sel.TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="device",
            data_schema=self.add_suggested_values_to_schema(schema, self.conf),
        )

    async def async_step_control(self, user_input=None) -> ConfigFlowResult:
        """Kiểu chỉnh số, chức năng, nguồn và cảm biến."""
        errors: dict[str, str] = {}
        values = self.conf
        if user_input is not None:
            features = [f for f, on in user_input[CONF_FEATURES].items() if on]
            values = user_input = {**user_input, CONF_FEATURES: features}
            if error := _feature_error(features, user_input):
                errors["base"] = error
            elif self._attribute_missing(user_input.get(CONF_POWER_SENSOR)):
                errors[CONF_POWER_SENSOR] = "no_power_attribute"
            else:
                for key in (CONF_POWER_SWITCH, CONF_POWER_SENSOR):
                    self.conf.pop(key, None)
                self.conf.update(user_input)
                self.conf[CONF_SPEED_COUNT] = int(user_input[CONF_SPEED_COUNT])
                if self.conf.get(CONF_POWER_SENSOR):
                    return await self.async_step_power()
                for key in (
                    CONF_OFF_WATTS,
                    CONF_WATTS,
                    CONF_SETTLE,
                    CONF_POWER_ATTRIBUTE,
                ):
                    self.conf.pop(key, None)
                return await self.async_step_codes()
        schema = vol.Schema(
            {
                vol.Required(CONF_SPEED_MODE, default=MODE_DIRECT): _select(
                    [MODE_DIRECT, MODE_UPDOWN, MODE_CYCLE], CONF_SPEED_MODE
                ),
                vol.Required(CONF_SPEED_COUNT, default=3): _number(2, 12, 1),
                vol.Required(CONF_FEATURES): section(
                    _feature_schema(
                        self.conf[CONF_FAN_TYPE], values.get(CONF_FEATURES, [])
                    ),
                    {"collapsed": False},
                ),
                vol.Required(CONF_REMEMBER, default=True): sel.BooleanSelector(),
                vol.Required(CONF_PRESS_DELAY, default=0.5): _number(0.2, 3, 0.1, "s"),
                vol.Optional(CONF_POWER_SWITCH): sel.EntitySelector(
                    sel.EntitySelectorConfig(domain="switch")
                ),
                vol.Optional(CONF_POWER_SENSOR): sel.EntitySelector(
                    sel.EntitySelectorConfig(
                        filter=[
                            {"domain": "sensor", "device_class": "power"},
                            {"domain": "switch"},
                        ]
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="control",
            data_schema=self.add_suggested_values_to_schema(
                schema, {k: v for k, v in values.items() if k != CONF_FEATURES}
            ),
            errors=errors,
        )

    def _power_attributes(self, entity_id: str) -> list[str]:
        """Thuộc tính số của ổ cắm; rỗng nếu entity là cảm biến riêng."""
        state = self.hass.states.get(entity_id)
        if entity_id.startswith("sensor.") or state is None:
            return []
        return power_attributes(state.attributes)

    def _attribute_missing(self, entity_id: str | None) -> bool:
        return (
            bool(entity_id)
            and not entity_id.startswith("sensor.")
            and not self._power_attributes(entity_id)
        )

    async def async_step_power(self, user_input=None) -> ConfigFlowResult:
        """Công suất của từng số."""
        errors: dict[str, str] = {}
        entity_id = self.conf[CONF_POWER_SENSOR]
        attributes = self._power_attributes(entity_id)
        state = self.hass.states.get(entity_id)
        if (saved := self.conf.get(CONF_POWER_ATTRIBUTE)) not in attributes:
            saved = attributes[0] if attributes else None
        keys = [f"watts_{i}" for i in range(1, self.conf[CONF_SPEED_COUNT] + 1)]
        values = {
            **self.conf,
            **dict(zip(keys, self.conf.get(CONF_WATTS, []))),
        }
        if user_input is not None:
            values = user_input
            saved = user_input.get(CONF_POWER_ATTRIBUTE, saved)
            watts = [user_input[key] for key in keys]
            steps = [user_input[CONF_OFF_WATTS], *watts]
            if any(low >= high for low, high in zip(steps, steps[1:])):
                errors["base"] = "watts_not_ascending"
            else:
                self.conf[CONF_OFF_WATTS] = user_input[CONF_OFF_WATTS]
                self.conf[CONF_SETTLE] = user_input[CONF_SETTLE]
                self.conf[CONF_WATTS] = watts
                self.conf.pop(CONF_POWER_ATTRIBUTE, None)
                if attributes:
                    self.conf[CONF_POWER_ATTRIBUTE] = user_input[CONF_POWER_ATTRIBUTE]
                return await self.async_step_codes()
        fields: dict[Any, Any] = {}
        if attributes:
            fields[vol.Required(CONF_POWER_ATTRIBUTE, default=saved)] = (
                sel.SelectSelector(
                    sel.SelectSelectorConfig(
                        options=[
                            sel.SelectOptionDict(
                                value=name, label=f"{name} = {state.attributes[name]}"
                            )
                            for name in attributes
                        ],
                        mode=sel.SelectSelectorMode.DROPDOWN,
                    )
                )
            )
        schema = vol.Schema(
            {
                **fields,
                vol.Required(CONF_OFF_WATTS, default=2): _number(0, 100, 0.1, "W"),
                **{vol.Required(key): _number(0.1, 500, 0.1, "W") for key in keys},
                vol.Required(CONF_SETTLE, default=15): _number(3, 120, 1, "s"),
            }
        )
        if state is None:
            current = "?"
        elif attributes:
            current = str(state.attributes[saved])
        else:
            current = state.state
        return self.async_show_form(
            step_id="power",
            data_schema=self.add_suggested_values_to_schema(
                schema, {**values, CONF_POWER_ATTRIBUTE: saved}
            ),
            errors=errors,
            description_placeholders={
                "sensor": entity_id,
                "current": current,
            },
        )

    async def async_step_codes(self, user_input=None) -> ConfigFlowResult:
        """Dán mã IR/RF cho từng nút; để trống thì dùng lệnh đã học."""
        errors: dict[str, str] = {}
        commands = commands_for(self.conf)
        values = self.conf.get(CONF_CODES, {})
        if user_input is not None:
            # Giữ mã của các nút đang tắt để bật lại không phải nhập lại.
            codes = {k: v for k, v in values.items() if k not in commands}
            for command, text in user_input.items():
                if not text.strip():
                    continue
                try:
                    codes[command] = normalize_code(text, self.conf[CONF_COMMAND_TYPE])
                except ValueError as err:
                    errors[command] = str(err)
            values = user_input
            if not errors:
                self.conf[CONF_CODES] = codes
                return self.finish()
        schema = vol.Schema(
            {vol.Optional(command): sel.TextSelector() for command in commands}
        )
        return self.async_show_form(
            step_id="codes",
            data_schema=self.add_suggested_values_to_schema(schema, values),
            errors=errors,
            description_placeholders={"device": self.conf[CONF_CODE_DEVICE]},
        )


class SmartFanRemoteConfigFlow(SettingsSteps, ConfigFlow, domain=DOMAIN):
    """Tạo quạt mới."""

    VERSION = 1

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            self.fan_name = user_input[CONF_NAME]
            return await self.async_step_device()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_NAME): sel.TextSelector()}),
        )

    @callback
    def finish(self) -> ConfigFlowResult:
        return self.async_create_entry(title=self.fan_name, data={}, options=self.conf)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> SmartFanRemoteOptionsFlow:
        return SmartFanRemoteOptionsFlow()


class SmartFanRemoteOptionsFlow(SettingsSteps, OptionsFlowWithReload):
    """Sửa thông số, học lệnh, thử lệnh."""

    def __init__(self) -> None:
        super().__init__()
        self._queue: list[str] = []
        self._task: asyncio.Task | None = None
        self._error: str | None = None

    @property
    def fan_name(self) -> str:
        return self.config_entry.title

    @callback
    def finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self.conf)

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        self.conf = dict(self.config_entry.options)
        return self.async_show_menu(
            step_id="init", menu_options=["features", "codes", "learn", "test", "device"]
        )

    async def async_step_features(self, user_input=None) -> ConfigFlowResult:
        """Bật/tắt nhanh từng chức năng."""
        errors: dict[str, str] = {}
        enabled = self.conf[CONF_FEATURES]
        if user_input is not None:
            enabled = [f for f, on in user_input.items() if on]
            if error := _feature_error(enabled, self.conf):
                errors["base"] = error
            else:
                self.conf[CONF_FEATURES] = enabled
                return self.finish()
        return self.async_show_form(
            step_id="features",
            data_schema=_feature_schema(self.conf[CONF_FAN_TYPE], enabled),
            errors=errors,
        )

    def _commands(self, multiple: bool) -> sel.SelectSelector:
        return _select(
            commands_for(self.conf),
            "command",
            multiple=multiple,
            mode=sel.SelectSelectorMode.LIST,
        )

    async def async_step_learn(self, user_input=None) -> ConfigFlowResult:
        """Chọn các nút cần học."""
        if user_input is not None and user_input["commands"]:
            self._queue = list(user_input["commands"])
            self._error = None
            return await self.async_step_learning()
        return self.async_show_form(
            step_id="learn",
            data_schema=vol.Schema(
                {
                    vol.Required("commands", default=self._queue): self._commands(True),
                }
            ),
            errors={"base": "learn_failed"} if self._error else {},
            description_placeholders={"error": self._error or ""},
        )

    @callback
    def _drop_code(self, command: str) -> None:
        """Vừa học lại nút nào thì bỏ mã nhập tay của nút đó."""
        codes = dict(self.conf.get(CONF_CODES, {}))
        if codes.pop(command, None):
            self.conf[CONF_CODES] = codes
            self.hass.config_entries.async_update_entry(
                self.config_entry, options=dict(self.conf)
            )

    async def async_step_learning(self, user_input=None) -> ConfigFlowResult:
        """Học lần lượt từng nút trong hàng đợi."""
        if self._task and self._task.done():
            try:
                self._task.result()
            except (HomeAssistantError, vol.Invalid, TimeoutError) as err:
                # Giữ lại nút hỏng và các nút chưa học để bấm học tiếp.
                self._task = None
                self._error = str(err) or type(err).__name__
                return self.async_show_progress_done(next_step_id="learn")
            self._task = None
            self._drop_code(self._queue.pop(0))
            if not self._queue:
                return self.async_show_progress_done(next_step_id="init")
        if self._task is None:
            self._task = self.hass.async_create_task(
                self.hass.services.async_call(
                    "remote",
                    "learn_command",
                    {
                        "entity_id": self.conf[CONF_REMOTE],
                        "device": self.conf[CONF_CODE_DEVICE],
                        "command": [self._queue[0]],
                        "command_type": self.conf[CONF_COMMAND_TYPE],
                    },
                    blocking=True,
                )
            )
        return self.async_show_progress(
            step_id="learning",
            progress_action="learning",
            progress_task=self._task,
            description_placeholders={
                "command": self._queue[0],
                "left": str(len(self._queue)),
            },
        )

    async def async_step_test(self, user_input=None) -> ConfigFlowResult:
        """Phát thử một lệnh."""
        errors: dict[str, str] = {}
        error = ""
        if user_input is not None:
            if not user_input.get("command"):
                return await self.async_step_init()
            try:
                await self.hass.services.async_call(
                    "remote",
                    "send_command",
                    {
                        "entity_id": self.conf[CONF_REMOTE],
                        "device": self.conf[CONF_CODE_DEVICE],
                        "command": [
                            remote_command(self.conf, user_input["command"])
                        ],
                    },
                    blocking=True,
                )
            except HomeAssistantError as err:
                errors["base"] = "send_failed"
                error = str(err)
        return self.async_show_form(
            step_id="test",
            data_schema=vol.Schema({vol.Optional("command"): self._commands(False)}),
            errors=errors,
            description_placeholders={"error": error},
        )
