"""Tests for the discovery of timed blinds."""

from unittest.mock import MagicMock

from zwave_js_server.model.node import Node

from custom_components.enden_zwave.discovery import async_discover_values

RELAY = {
    "basic": {"key": 4, "label": "Routing Slave"},
    "generic": {"key": 16, "label": "Binary Switch"},
    "specific": {"key": 1, "label": "Binary Power Switch"},
    "mandatorySupportedCCs": [],
    "mandatoryControlledCCs": [],
}
BLIND = {
    **RELAY,
    "generic": {"key": 17, "label": "Multilevel Switch"},
    "specific": {"key": 5, "label": "Motor Control Class A"},
}


def discover(product_id: int, endpoint_class: dict | None) -> list[tuple]:
    """Discover a wall switch with one multilevel channel."""
    endpoint = {"nodeId": 10, "index": 1}
    if endpoint_class:
        endpoint["deviceClass"] = endpoint_class
    node = Node(
        MagicMock(),
        {
            "nodeId": 10,
            "index": 0,
            "manufacturerId": 0,
            "productId": product_id,
            "productType": 4,
            "firmwareVersion": "1.0",
            "deviceClass": RELAY,
            "endpoints": [{"nodeId": 10, "index": 0, "deviceClass": RELAY}, endpoint],
            "values": [
                {
                    "endpoint": 1,
                    "commandClass": 38,
                    "commandClassName": "Multilevel Switch",
                    "property": "currentValue",
                    "propertyName": "currentValue",
                    "metadata": {
                        "type": "number",
                        "readable": True,
                        "writeable": False,
                    },
                    "value": 0,
                }
            ],
        },
    )
    return [(info.platform, info.platform_hint) for info in async_discover_values(node)]


def test_blind_channel() -> None:
    """A blind channel is a cover with settings, and keeps its light."""
    assert discover(6, BLIND) == [
        ("number", "timed_blind"),
        ("cover", "timed_blind"),
        ("light", None),
    ]


def test_other_channels_stay_lights() -> None:
    """Other channels and other products are not affected."""
    assert discover(6, RELAY) == [("light", None)]
    assert discover(6, None) == [("light", None)]
    assert discover(7, BLIND) == [("light", None)]
