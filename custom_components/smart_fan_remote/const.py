"""Hằng số và phần tính toán thuần (không phụ thuộc Home Assistant)."""

import base64
import binascii

DOMAIN = "smart_fan_remote"

CONF_BRAND = "brand"
CONF_MODEL = "model"
CONF_FAN_TYPE = "fan_type"
CONF_REMOTE = "remote"
CONF_CODE_DEVICE = "code_device"
CONF_COMMAND_TYPE = "command_type"
CONF_SPEED_MODE = "speed_mode"
CONF_SPEED_COUNT = "speed_count"
CONF_FEATURES = "features"
CONF_REMEMBER = "remember_speed"
CONF_PRESS_DELAY = "press_delay"
CONF_POWER_SWITCH = "power_switch"
CONF_POWER_SENSOR = "power_sensor"
CONF_POWER_ATTRIBUTE = "power_attribute"
CONF_OFF_WATTS = "off_watts"
CONF_WATTS = "watts"
CONF_SETTLE = "settle_time"
CONF_CODES = "codes"

# Byte đầu của gói Broadlink: 0x26 là IR, còn lại là RF 433/315 MHz.
CODE_PREFIXES = {"ir": {0x26}, "rf": {0xB1, 0xB2, 0xB4, 0xD7}}

TYPE_STAND = "quat_cay"
TYPE_CEILING = "quat_tran"

MODE_DIRECT = "direct"
MODE_UPDOWN = "updown"
MODE_CYCLE = "cycle"

# Tên chức năng cũng là tên lệnh lưu trong Broadlink (trừ hen_gio).
F_ON = "bat"
F_OFF = "tat"
F_TOGGLE = "nguon"
F_NATURAL = "tu_nhien"
F_BREEZE = "gio_thoang"
F_SWING = "tuoc_nang"
F_REVERSE = "dao_chieu"
F_FORWARD = "thuan"
F_BACKWARD = "nguoc"
F_LIGHT = "den"
F_TIMER = "hen_gio"

CMD_UP = "tang"
CMD_DOWN = "giam"
CMD_CYCLE = "toc_do"

# Mọi tên lệnh mà component có thể dùng, để nhận ra bộ mã nào là của quạt.
ALL_COMMANDS = {
    F_ON,
    F_OFF,
    F_TOGGLE,
    F_FORWARD,
    F_BACKWARD,
    F_REVERSE,
    F_NATURAL,
    F_BREEZE,
    F_SWING,
    F_LIGHT,
    CMD_UP,
    CMD_DOWN,
    CMD_CYCLE,
    *(f"toc_do_{i}" for i in range(1, 13)),
}

PRESETS = {"natural": F_NATURAL, "breeze": F_BREEZE}

_POWER = [F_ON, F_OFF, F_TOGGLE]
_WIND = [F_NATURAL, F_BREEZE, F_TIMER]
FEATURES_BY_TYPE = {
    TYPE_STAND: [*_POWER, *_WIND, F_SWING],
    TYPE_CEILING: [
        *_POWER,
        F_FORWARD,
        F_BACKWARD,
        F_REVERSE,
        *_WIND,
        F_LIGHT,
    ],
}


def power_attributes(attributes: dict) -> list[str]:
    """Các thuộc tính dạng số, tên giống công suất nhất đứng đầu."""

    def rank(name: str) -> int:
        key = name.lower()
        if any(word in key for word in ("consumed", "consumption", "energy", "factor")):
            return 1 if key.endswith(("electric_power", "load_power")) else 2
        return 0 if "power" in key or "watt" in key else 2

    names = [
        name
        for name, value in attributes.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        and name != "supported_features"
    ]
    return sorted(names, key=rank)


def commands_for(conf: dict) -> list[str]:
    """Các lệnh remote mà cấu hình này cần học."""
    features = conf[CONF_FEATURES]
    commands = [f for f in (F_ON, F_OFF, F_TOGGLE) if f in features]
    if conf[CONF_SPEED_MODE] == MODE_DIRECT:
        commands += [f"toc_do_{i}" for i in range(1, conf[CONF_SPEED_COUNT] + 1)]
    elif conf[CONF_SPEED_MODE] == MODE_UPDOWN:
        commands += [CMD_UP, CMD_DOWN]
    else:
        commands.append(CMD_CYCLE)
    commands += [
        f
        for f in (
            F_FORWARD,
            F_BACKWARD,
            F_REVERSE,
            F_NATURAL,
            F_BREEZE,
            F_SWING,
            F_LIGHT,
        )
        if f in features
    ]
    return commands


def normalize_code(text: str, command_type: str) -> str:
    """Kiểm tra mã Broadlink (base64 hoặc hex) và trả về base64. Sai thì ValueError."""
    text = "".join(text.split()).removeprefix("b64:")
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        try:
            raw = base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
        except binascii.Error as err:
            raise ValueError("invalid_code") from err
    if len(raw) < 6 or raw[0] not in set().union(*CODE_PREFIXES.values()):
        raise ValueError("invalid_code")
    if raw[0] not in CODE_PREFIXES[command_type]:
        raise ValueError("wrong_code_type")
    return base64.b64encode(raw).decode()


def remote_command(conf: dict, command: str) -> str:
    """Mã đã nhập nếu có, không thì tên lệnh đã học trong Broadlink."""
    code = conf.get(CONF_CODES, {}).get(command)
    return f"b64:{code}" if code else command


def speed_presses(
    mode: str, current: int, target: int, count: int, trusted: bool
) -> tuple[str, int]:
    """Nút cần bấm và số lần bấm để đi từ số current sang target (0 = đang tắt)."""
    if mode == MODE_DIRECT:
        return f"toc_do_{target}", 1
    if mode == MODE_CYCLE:
        return CMD_CYCLE, target if current == 0 else (target - current) % count
    if current == 0:
        return CMD_UP, target
    # Không có cảm biến công suất: về hai đầu thì bấm dư cho chắc, tự hết lệch.
    if not trusted and target == 1:
        return CMD_DOWN, count - 1
    if not trusted and target == count:
        return CMD_UP, count - 1
    return (CMD_UP if target > current else CMD_DOWN), abs(target - current)


def detect_level(power: float, off_watts: float, watts: list[float]) -> int:
    """Suy ra số quạt từ công suất: 0 = tắt, còn lại là số có mức W gần nhất."""
    if power <= off_watts:
        return 0
    return min(range(len(watts)), key=lambda i: abs(watts[i] - power)) + 1
