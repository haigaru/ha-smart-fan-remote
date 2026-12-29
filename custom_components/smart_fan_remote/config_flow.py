"""Cài đặt trên giao diện: chọn quạt, remote, chức năng, công suất và học lệnh."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant.components import persistent_notification
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, selector as sel
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import slugify

from .const import (
    ALL_COMMANDS,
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
    F_BACKWARD,
    F_FORWARD,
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
    if (F_FORWARD in features) != (F_BACKWARD in features):
        return "direction_pair"
    return None


class SettingsSteps:
    """Các bước thông số, dùng chung cho lúc tạo mới và lúc sửa."""

    def __init__(self) -> None:
        self.conf: dict[str, Any] = {}
        self._queue: list[str] = []
        self._learned: list[str] = []
        self._task: asyncio.Task | None = None
        self._error: str | None = None
        self._learn_from = "codes"
        self._prompt = "learning"

    async def async_step_device(self, user_input=None) -> ConfigFlowResult:
        """Hãng, loại quạt, bộ phát."""
        errors: dict[str, str] = {}
        if user_input is not None and self._rf_unsupported(user_input):
            errors[CONF_REMOTE] = "rf_not_supported"
        elif user_input is not None:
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
                vol.Optional(CONF_CODE_DEVICE): await self._code_set_selector(),
            }
        )
        return self.async_show_form(
            step_id="device",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.conf
            ),
            errors=errors,
        )

    def _rf_unsupported(self, user_input: dict[str, Any]) -> bool:
        """Chọn RF nhưng cục Broadlink chỉ có IR (RM Mini)."""
        registry = er.async_get(self.hass)
        entity = registry.async_get(user_input[CONF_REMOTE])
        if user_input[CONF_COMMAND_TYPE] != "rf" or not entity or not entity.device_id:
            return False
        return not any(
            e.domain == "radio_frequency"
            for e in er.async_entries_for_device(
                registry, entity.device_id, include_disabled_entities=True
            )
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
        """Mỗi nút: dán mã, hoặc bật công tắc để học ngay từ remote."""
        errors: dict[str, str] = {}
        commands = commands_for(self.conf)
        saved = self.conf.get(CONF_CODES, {})
        # Điền sẵn mã vừa học hoặc đã học trước đó, mã đã lưu được ưu tiên.
        values = {**await self._broadlink_codes(commands), **saved}
        learn = self._queue
        if user_input is not None:
            learn = [c for c in commands if user_input.get(f"learn_{c}")]
            typed = {
                c: user_input[c]
                for c in commands
                if c not in learn and user_input.get(c, "").strip()
            }
            # Giữ mã của các nút đang tắt để bật lại không phải nhập lại, và mã cũ
            # của nút sắp học để học hỏng thì không mất.
            codes = {
                k: v for k, v in saved.items() if k not in commands or k in learn
            }
            for command, text in typed.items():
                try:
                    codes[command] = normalize_code(text, self.conf[CONF_COMMAND_TYPE])
                except ValueError as err:
                    errors[command] = str(err)
            values = user_input
            if not errors:
                self.conf[CONF_CODES] = codes
                if not learn:
                    return self.finish()
                return await self._start_learning(learn, "codes")
        elif self._error:
            errors["base"] = "learn_failed"
        fields: dict[Any, Any] = {}
        for command in commands:
            fields[vol.Optional(command)] = sel.TextSelector()
            fields[vol.Optional(f"learn_{command}", default=command in learn)] = (
                sel.BooleanSelector()
            )
        names = [await self._command_name(c) for c in self._learned]
        return self.async_show_form(
            step_id="codes",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), values),
            errors=errors,
            description_placeholders={
                "device": self.conf[CONF_CODE_DEVICE],
                "learned": f"✅ {', '.join(names)}" if names else "",
                "error": self._error or "",
            },
        )

    async def _broadlink_storage(self, unique_id: str) -> dict[str, dict[str, Any]]:
        """Các bộ mã của một cục Broadlink: {tên bộ: {lệnh: mã}}."""
        try:
            stored = await Store(
                self.hass, 1, f"broadlink_remote_{unique_id}_codes"
            ).async_load()
        except (HomeAssistantError, NotImplementedError):
            return {}  # Broadlink đổi cách lưu: ô để trống, lệnh vẫn gửi theo tên
        return stored if isinstance(stored, dict) else {}

    async def _code_set_selector(self) -> sel.Selector:
        """Danh sách bộ mã quạt đã học để chọn, vẫn gõ được tên mới."""
        counts: dict[str, int] = {}
        for entity in list(er.async_get(self.hass).entities.values()):
            if entity.domain != "remote" or entity.platform != "broadlink":
                continue
            for name, codes in (
                await self._broadlink_storage(entity.unique_id)
            ).items():
                if found := len(ALL_COMMANDS & set(codes)):
                    counts[name] = max(found, counts.get(name, 0))
        if not counts:
            return sel.TextSelector()
        return sel.SelectSelector(
            sel.SelectSelectorConfig(
                options=[
                    sel.SelectOptionDict(value=name, label=f"{name} ({count})")
                    for name, count in sorted(counts.items(), key=lambda i: -i[1])
                ],
                custom_value=True,
                mode=sel.SelectSelectorMode.DROPDOWN,
            )
        )

    async def _broadlink_codes(self, commands: list[str]) -> dict[str, str]:
        """Đọc (không ghi) các mã Broadlink đã lưu cho bộ mã này."""
        entity = er.async_get(self.hass).async_get(self.conf[CONF_REMOTE])
        if entity is None or entity.platform != "broadlink":
            return {}
        stored = await self._broadlink_storage(entity.unique_id)
        learned = stored.get(self.conf[CONF_CODE_DEVICE], {})
        codes = {}
        for command in commands:
            try:
                codes[command] = normalize_code(
                    learned[command], self.conf[CONF_COMMAND_TYPE]
                )
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
        return codes

    async def _command_name(self, command: str) -> str:
        """Tên nút theo ngôn ngữ của Home Assistant."""
        names = await async_get_translations(
            self.hass, self.hass.config.language, "selector", [DOMAIN]
        )
        key = f"component.{DOMAIN}.selector.command.options.{command}"
        return names.get(key, command)

    async def _start_learning(
        self, commands: list[str], return_to: str
    ) -> ConfigFlowResult:
        self._queue = list(commands)
        self._learned = []
        self._error = None
        self._learn_from = return_to
        return await self.async_step_learning()

    @callback
    def async_remove(self) -> None:
        """Đóng cửa sổ giữa chừng thì ngừng học, để bộ phát không bị kẹt."""
        if self._task:
            self._task.cancel()

    async def _next_prompt(self, task: asyncio.Task) -> None:
        """Chờ học xong hoặc tới lượt bấm tiếp theo.

        Broadlink chỉ nhắc bấm nút qua Thông báo, mà cửa sổ cài đặt lại che mất,
        nên nghe các thông báo đó để đổi lời nhắc ngay trong cửa sổ.
        """
        changed = asyncio.Event()

        @callback
        def check(*_: Any) -> None:
            shown = self.hass.data.get(persistent_notification.DOMAIN) or {}
            prompt = self._prompt
            if "sweep_frequency" in shown:
                prompt = "hold_rf"
            elif "learn_command" in shown:
                prompt = f"press_{self.conf[CONF_COMMAND_TYPE]}"
            if prompt != self._prompt:
                self._prompt = prompt
                changed.set()

        unsub = persistent_notification.async_register_callback(self.hass, check)
        waiter = self.hass.async_create_task(changed.wait())
        try:
            check()
            await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            unsub()
            waiter.cancel()

    @callback
    def _command_learned(self, command: str) -> None:
        """Vừa học nút nào thì bỏ mã nhập tay của nút đó."""
        self._learned.append(command)
        codes = dict(self.conf.get(CONF_CODES, {}))
        codes.pop(command, None)
        self.conf[CONF_CODES] = codes

    async def async_step_learning(self, user_input=None) -> ConfigFlowResult:
        """Học lần lượt từng nút trong hàng đợi."""
        if self._task and self._task.done():
            try:
                self._task.result()
            except (HomeAssistantError, vol.Invalid, TimeoutError) as err:
                # Giữ lại nút hỏng và các nút chưa học để bấm học tiếp.
                self._task = None
                self._error = str(err) or type(err).__name__
                return self.async_show_progress_done(next_step_id=self._learn_from)
            self._task = None
            self._command_learned(self._queue.pop(0))
            if not self._queue:
                return self.async_show_progress_done(
                    next_step_id="codes" if self._learn_from == "codes" else "init"
                )
        if self._task is None:
            self._prompt = "learning"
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
            progress_action=self._prompt,
            progress_task=self.hass.async_create_task(self._next_prompt(self._task)),
            description_placeholders={
                "command": await self._command_name(self._queue[0]),
                "left": str(len(self._queue)),
            },
        )


class SmartFanRemoteConfigFlow(SettingsSteps, ConfigFlow, domain=DOMAIN):
    """Tạo quạt mới."""

    VERSION = 1
    MINOR_VERSION = 2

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

    @property
    def fan_name(self) -> str:
        return self.config_entry.title

    @callback
    def finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self.conf)

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        self.conf = dict(self.config_entry.options)
        self._queue, self._learned, self._error = [], [], None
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
            return await self._start_learning(user_input["commands"], "learn")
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
    def _command_learned(self, command: str) -> None:
        """Lưu ngay, vì mã nhập tay còn lại sẽ che mất lệnh vừa học."""
        super()._command_learned(command)
        options = dict(self.config_entry.options)
        if command in options.get(CONF_CODES, {}):
            options[CONF_CODES] = {
                k: v for k, v in options[CONF_CODES].items() if k != command
            }
            self.hass.config_entries.async_update_entry(
                self.config_entry, options=options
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
