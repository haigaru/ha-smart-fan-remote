# Smart Fan Remote

[Tiếng Việt](README.vi.md)

A Home Assistant custom integration that turns fans with an infrared (IR) or radio (RF) remote into real `fan` entities, using a Broadlink transmitter. Add a power-metering plug and it works out the actual speed from the wattage, even when someone uses the original remote.

> **About this project:** I'm a hobbyist, not a programmer, and I can't write code. I described what I wanted for my own home, and [Claude](https://claude.ai) (Anthropic's AI) wrote all of the code. Please keep that in mind when you use it. Bug reports, code reviews and pull requests are very welcome.

## Features

- Stand fans and ceiling fans, 2 to 12 speeds
- Three speed button layouts: one button per speed, up/down buttons, one cycling button
- Every feature can be turned on or off:

| Fan type | Features |
|---|---|
| Both | On, Off, one-button Power, natural wind, breeze, off timer |
| Stand fan | Oscillation |
| Ceiling fan | Forward and reverse, one-button direction change, light |

- Button codes: paste a Broadlink code (base64 or hex), learn from the remote, or reuse commands you already learned
- Power switch: turned on before a command is sent
- Power sensor: works out the speed from the wattage
- Setup screens in English and Vietnamese

## Screenshots

Screenshots show the Vietnamese interface. The setup screens are also available in English.

<table>
<tr><th>Fan controls</th><th>Device page with off timer</th></tr>
<tr>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/fan-card.png" alt="Fan controls" width="280"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/device.png" alt="Device page with off timer" width="520"></td>
</tr>
</table>

<table>
<tr><th>Fan and transmitter</th><th>Remote layout and features</th><th>Button codes</th></tr>
<tr>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/setup-2-fan.png" alt="Fan and transmitter" width="260"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/setup-3-features.png" alt="Remote layout and features" width="260"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/setup-4-codes.png" alt="Button codes" width="260"></td>
</tr>
</table>

## Requirements

- Home Assistant 2026.10 or newer
- A Broadlink device already set up in Home Assistant. RF remotes need a Pro model (RM Pro, RM4 Pro).

## Installation

**HACS:** ⋮ → Custom repositories → add `https://github.com/haigaru/ha-smart-fan-remote` as an **Integration** → download → restart Home Assistant.

**Manual:** copy `custom_components/smart_fan_remote` into your `custom_components` folder and restart.

Then go to **Settings → Devices & services → Add integration → Smart Fan Remote**. On the **Button codes** page, paste a code for each button or turn on **Learn from remote** below it to learn it right there. Learned codes are filled in automatically, including ones already stored in Broadlink. You can also do this later under **Configure**.

## Learning buttons

Turn on **Learn from remote** for the buttons you need and submit. Press each button **once** when asked. For RF remotes the frequency is fixed at 433.92 MHz by default, so there is no separate frequency scan. If nothing is received, set it to 315 under **Edit settings**.

## Reusing learned commands

In **Learned code set**, choose the `device` name you used when learning. Commands must have these names:

| Button | Command | Button | Command |
|---|---|---|---|
| Speed 1, 2, 3... | `toc_do_1`, `toc_do_2`... | Natural wind | `tu_nhien` |
| Speed up / down | `tang` / `giam` | Breeze | `gio_thoang` |
| Cycling speed | `toc_do` | Oscillate | `tuoc_nang` |
| On / off | `bat` / `tat` | Forward / reverse | `thuan` / `nguoc` |
| Power (one button) | `nguon` | Reverse (one button) | `dao_chieu` |
| Light | `den` | | |

## Speed from power

1. Plug the fan into a metering plug and choose its power sensor. If the plug only reports power as an attribute of its switch (such as `load_power`), choose the switch, then pick the attribute.
2. Run each speed for about 1 minute, then enter the wattage.
3. Set **Settling time** longer than the plug's reporting interval.

The speed with the closest wattage wins. In natural wind and breeze modes the power keeps changing, so only on or off is detected.

This also follows changes made with the handheld remote. Speeds within 3 W of each other can't be told apart: the current speed is kept until the power moves to another level. Leave all of them empty to only tell on from off.

## Fans that turn off their display

Some fans turn off their display after a while, and the first press only wakes it. Enter that time in **Fan display turns off after**. If it has passed since the last command, Home Assistant presses exactly once more before sending the command. Within that time it adds nothing.

## Correcting the state

Without a power sensor, Home Assistant only knows the last command it sent. If that drifts, correct it without sending anything:

```yaml
action: smart_fan_remote.sync_state
target:
  entity_id: fan.living_room_fan
data:
  is_on: true
  percentage: 67
```

## Limitations

- Broadlink transmitters only.
- Brand and model are just labels. No brand code library is included.
- The light button can't be combined with a power sensor, because the light distorts the reading.

## License

[MIT](LICENSE)
