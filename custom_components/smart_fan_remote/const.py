"""Hằng số và phần tính toán thuần (không phụ thuộc Home Assistant)."""

import base64
import binascii
from collections import Counter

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
CONF_WAKE = "wake_after"
CONF_POWER_SWITCH = "power_switch"
CONF_POWER_SENSOR = "power_sensor"
CONF_POWER_ATTRIBUTE = "power_attribute"
CONF_OFF_WATTS = "off_watts"
CONF_WATTS = "watts"
CONF_SETTLE = "settle_time"
CONF_CODES = "codes"
CONF_FREQUENCY = "rf_frequency"

DEFAULT_FREQUENCY = "433.92"  # MHz

SAME_WATTS = 3  # lệch nhau trong mức này thì coi như không phân biệt được

IR_TYPE = 0x26  # byte đầu của gói IR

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


def _has_carrier(raw: bytes) -> bool:
    """RM4 Pro ghi tần số (kHz) vào byte 4-7 của gói RF."""
    return raw[1] == 0xC0 and 300_000 <= int.from_bytes(raw[4:8], "little") <= 950_000


def _is_rf(raw: bytes) -> bool:
    return raw[0] & 0xF0 in (0xB0, 0xD0) or _has_carrier(raw)


def signature(raw: bytes) -> str:
    """Dãy ngắn/dài của khung lặp lại nhiều nhất, để so hai lần bấm có cùng nút."""
    ticks, i = [], 8 if _has_carrier(raw) else 4
    while i < len(raw):
        if raw[i]:
            ticks.append(raw[i])
            i += 1
        else:  # 0x00 mở đầu số 2 byte
            ticks.append(int.from_bytes(raw[i + 1 : i + 3], "big"))
            i += 3
    frames, frame = Counter(), []
    for tick in [*ticks, 0xFFFF]:
        if 0 < tick <= 100:
            frame.append(tick)
            continue
        if len(frame) >= 8:
            short = sorted(frame)[len(frame) // 10]
            frames["".join("L" if x > 2 * short else "s" for x in frame)] += 1
        frame = []
    return frames.most_common(1)[0][0] if frames else ""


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
    if len(raw) < 6 or not (raw[0] == IR_TYPE or _is_rf(raw)):
        raise ValueError("invalid_code")
    if (raw[0] == IR_TYPE) != (command_type == "ir"):
        raise ValueError("wrong_code_type")
    return base64.b64encode(raw).decode()


def remote_command(conf: dict, command: str) -> str:
    """Mã đã nhập nếu có, không thì tên lệnh đã học trong Broadlink."""
    code = conf.get(CONF_CODES, {}).get(command)
    return f"b64:{code}" if code else command


def speed_presses(
    mode: str, current: int, target: int, count: int
) -> tuple[str, int]:
    """Nút cần bấm và số lần bấm để đi từ số current sang target (0 = đang tắt)."""
    if mode == MODE_DIRECT:
        return f"toc_do_{target}", 1
    if mode == MODE_CYCLE:
        return CMD_CYCLE, target if current == 0 else (target - current) % count
    if current == 0:
        return CMD_UP, target
    return (CMD_UP if target > current else CMD_DOWN), abs(target - current)


def detect_level(
    power: float, off_watts: float, watts: list[float], current: int
) -> int:
    """Suy ra số quạt từ công suất: 0 = tắt, còn lại là số có mức W gần nhất.

    Các số tốn điện gần bằng nhau thì không phân biệt được, nên giữ số hiện tại
    nếu nó cùng mức. watts rỗng thì chỉ biết bật hay tắt.
    """
    if power <= off_watts:
        return 0
    if not watts:
        return current
    level = min(range(len(watts)), key=lambda i: abs(watts[i] - power)) + 1
    if abs(watts[current - 1] - watts[level - 1]) <= SAME_WATTS:
        return current
    return level


def wake_command(mode: str, command: str, level: int) -> str:
    """Nút bấm để đánh thức màn hình trước khi gửi command.

    Nút số/tăng/giảm tự đánh thức bằng chính nó. Nút khác (nguồn, quay...) mượn
    nút tốc độ: lỡ màn hình đang sáng thì không thành tắt rồi bật lại.
    """
    if command in (CMD_UP, CMD_DOWN, CMD_CYCLE) or command.startswith("toc_do_"):
        return command
    if mode == MODE_DIRECT:
        return f"toc_do_{level}"
    return CMD_CYCLE if mode == MODE_CYCLE else CMD_UP
