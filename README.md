# Allen & Heath AHM-32 for Home Assistant (custom integration, v0.1.0)

Local-push integration for the Allen & Heath AHM-32 (and other AHM processors) using the
documented **[AHM TCP/IP protocol v1.5](https://www.allen-heath.com/content/uploads/2024/10/AHM-TCP-Protocol-V1.5.pdf)** (MIDI bytes over TCP, port **51325**). No external
Python requirements.

## What you get
- **Switches** – a mute switch per configured input / zone / control group (**ON = muted**).
- **Numbers** – a fader level slider per channel, raw `0-127` (0 = -inf, 105 = 0 dB, 127 = +10 dB).
  Attributes `level_db` (interpolated from the protocol's table, `null` = -inf) and `level_raw`.
- **Buttons** – "Recall preset N" for presets 1..N (default 10, up to 500).
- **Bus event `ahm_event`** for *every* mute / level / preset change the unit reports, including
  channels you didn't create entities for (e.g. a dummy mute used as a button):
  ```yaml
  type: mute | level | preset
  group: input | zone | control_group | room | preset
  number: 32        # 1-based channel (or preset) number
  value: true       # mute: true = muted; level: raw 0-127; preset: preset number
  ```
  The event fires only for messages *from the unit*, not for changes you make from HA
  (entities still update). If the unit echoes your own commands back, those echoes do fire it.
- Persistent connection with automatic reconnect (exponential back-off 1 s → 60 s), TCP keepalive
  plus an application keepalive, and an initial state query on every (re)connect.

## Install
1. Copy `custom_components/ahm/` into your Home Assistant `config/custom_components/`
   (result: `config/custom_components/ahm/manifest.json`).
2. Restart Home Assistant.
3. *Settings → Devices & services → Add integration → "Allen & Heath AHM"*; enter the AHM's IP and
   port `51325`. Give the AHM a fixed IP.
4. Use the integration's **Configure** button to choose channels. Defaults: inputs `1-8`, zones `1-4`,
   control groups `1-4`, 10 preset buttons. Syntax: `1-8, 12, 32`; blank = none.
   (Enable the TCP/IP control port in AHM System Manager first if it isn't reachable.)

## Example: automation on a dummy control-group mute (control group 32)
Map a button (IP controller / Custom Control) to toggle control group 32's mute. Every press
changes the mute and the unit reports it, firing `ahm_event`:

```yaml
automation:
  - alias: "AHM button - control group 32 toggled"
    trigger:
      - platform: event
        event_type: ahm_event
        event_data:
          type: mute
          group: control_group
          number: 32
    action:
      - service: light.toggle
        target:
          entity_id: light.stage_wash
      # Optional: reset the dummy mute so every press is a change (needs CG 32 in the options)
      # - service: switch.turn_off
      #   target:
      #     entity_id: switch.ahm_32_control_group_32_mute
```
Add `value: true` (or `false`) under `event_data` to react to only one direction. Check the real
entity IDs under Developer Tools → States; watch events live under Developer Tools → Events →
listen to `ahm_event`.

## Layout
```
custom_components/ahm/
  manifest.json  const.py  __init__.py  config_flow.py  client.py  protocol.py
  entity.py  switch.py  number.py  button.py  strings.json  translations/en.json
tests/test_ahm.py      # stand-alone, no HA needed:  python3 tests/test_ahm.py
```
`protocol.py` (parser, message builders, level table) and `client.py` import nothing from Home
Assistant, so they are unit-testable on their own.

## Limitations (v0.1.0)
- Plain TCP only (51325). TLS port 51327 + `UserProfile,Password` / `AuthOK` is **not implemented**.
- Not yet tested against a real AHM or a live Home Assistant instance - only the protocol layer and
  client were tested (against a fake TCP server). Byte formats follow the v1.5 PDF; confirm on
  your unit and please report anything that differs.
- Entities exist only for channels you select; states are read once on connect and then updated
  by the unit's push messages. If a channel doesn't answer a query it shows "unknown".
- Level is raw 0-127; dB is interpolated between the table's published points.
- A toggle only produces an event when the value actually changes (a mute that is already on
  can't be "pressed on" again) - use momentary mapping or reset the dummy mute in the automation.
- Entities go unavailable while disconnected; the unit allows up to 100 TCP clients.
- No rooms entities, trim / preamp gain / pad / phantom, send levels/mutes, source selectors,
  room dividers/combiners, channel names/colours or audio playback yet.

## TODO
- [ ] TLS (port 51327) with `UserProfile,Password` first-message auth and `AuthOK` check.
- [ ] Input -> zone and zone -> zone send levels and mutes (SysEx `02`/`03`, get `01 0F`).
- [ ] Source selector per zone (select entity; SysEx `00 08`, get `01 0F 08`).
- [ ] Room source selector and room dividers/combiners (SysEx `00 0D`, `00 0E`), room entities.
- [ ] Channel names and colours via SysEx (`09`/`0A`, `0B`/`0C`) to name entities and the device.
- [ ] Input trim (NRPN 18), preamp gain (19), pad (1A), phantom power (1B).
- [ ] Level increment/decrement (NRPN 20) services.
- [ ] Exact dB table / `number` in dB option; services for set level in dB.
- [ ] Audio file playback service (SysEx `00 06`).
- [ ] Parse and surface source-selector SysEx responses; fire `ahm_event` for them.
- [ ] Optional per-channel "button" mode for dummy mutes (auto-reset), and a `Platform.EVENT` entity.
- [ ] HA-level tests (pytest-homeassistant-custom-component), hassfest / HACS validation, icons.
