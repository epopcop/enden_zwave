# Enden-JS

A custom version of [Homeassistant Zwave JS](https://github.com/home-assistant/core/tree/dev/homeassistant/components/zwave_js)

## Timed blinds (Domex wall switches)

The blind channels of these switches have no real position. They report a counter that
runs between 0 and 99 for about 62 seconds, however long the blind takes. This
integration adds a cover for each blind channel and works out the position from the
counter.

1. Time a full open and a full close of the blind, in seconds.
2. Enter them in the **Open time** and **Close time** settings on the device page. The
   default is 60 seconds.
3. Open or close the blind fully once, so the position starts from a known point.

The position is calculated, so expect partial moves to be off by about a second of
travel. Every full open or close corrects it. The light entities these channels had
before are still created, so existing automations keep working.

## Lights and switches

A relay channel doesn't say what is connected to it, so every channel starts as a switch.
To show some of them as lights, open the integration's **Configure** menu, choose
**Lights and switches** and select them. Keep things like a water heater a switch, so
"turn on all the lights" can't reach them.

A changed channel gets a new entity ID (`switch.x` becomes `light.x`). Its name, area,
icon and labels are kept. Update automations, scenes and dashboards that use the old ID.

## Tests

```shell
pip install -r tests/requirements.txt
pytest tests
```
