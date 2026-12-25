"""Tests for relay channels and names."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from zwave_js_server.model.node import Node

from custom_components.enden_zwave.discovery import (
    async_discover_values,
    async_get_relay_channels,
)
from custom_components.enden_zwave.entity import ZWaveBaseEntity


def device_class(generic: int, specific: int) -> dict:
    """Create a device class."""
    return {
        "basic": {"key": 4, "label": "Routing Slave"},
        "generic": {"key": generic, "label": str(generic)},
        "specific": {"key": specific, "label": str(specific)},
        "mandatorySupportedCCs": [],
        "mandatoryControlledCCs": [],
    }


def make_node(product_id: int = 6) -> Node:
    """Create a switch with a dimmer for everything, a relay and a blind."""
    relay, blind = device_class(16, 1), device_class(17, 5)

    def value(endpoint: int, command_class: int) -> dict:
        return {
            "endpoint": endpoint,
            "commandClass": command_class,
            "commandClassName": "",
            "property": "currentValue",
            "propertyName": "currentValue",
            "metadata": {
                "type": "number" if command_class == 38 else "boolean",
                "readable": True,
                "writeable": False,
            },
            "value": 0,
        }

    return Node(
        MagicMock(),
        {
            "nodeId": 10,
            "index": 0,
            "manufacturerId": 0,
            "productId": product_id,
            "productType": 4,
            "firmwareVersion": "1.0",
            "deviceClass": relay,
            "endpoints": [
                {"nodeId": 10, "index": 0, "deviceClass": relay},
                {"nodeId": 10, "index": 1, "deviceClass": relay},
                {"nodeId": 10, "index": 2, "deviceClass": blind},
            ],
            "values": [value(0, 38), value(1, 37), value(2, 37), value(2, 38)],
        },
    )


def discover(node: Node, light_channels: tuple = ()) -> list[tuple]:
    """Return the platform and endpoint of every entity."""
    return [
        (info.platform, info.primary_value.command_class, info.primary_value.endpoint)
        for info in async_discover_values(node, light_channels)
    ]


def test_duplicate_channels_are_left_out() -> None:
    """The dimmer for everything and the relay of a blind get no entity."""
    assert discover(make_node()) == [
        ("switch", 37, 1),
        ("number", 38, 2),
        ("cover", 38, 2),
        ("light", 38, 2),
    ]
    # Other products keep all of their values
    assert ("light", 38, 0) in discover(make_node(product_id=7))


def test_relay_channel_as_light() -> None:
    """Only the selected channels become a light."""
    node = make_node()
    (channel,) = async_get_relay_channels(node)
    assert discover(node, (channel.value_id,))[0] == ("light", 37, 1)


@pytest.mark.parametrize(
    ("endpoint", "kwargs", "name"),
    [
        (1, {}, None),
        (3, {}, "Endpoint 3"),
        (3, {"include_value_name": True}, "Label Endpoint 3"),
        (0, {"include_value_name": True, "additional_info": ["Info"]}, "Label - Info"),
    ],
)
def test_names(endpoint: int, kwargs: dict, name: str | None) -> None:
    """Names don't repeat the device name."""
    entity = ZWaveBaseEntity.__new__(ZWaveBaseEntity)
    entity.info = SimpleNamespace(
        primary_value=SimpleNamespace(
            endpoint=endpoint, metadata=SimpleNamespace(label="Label")
        )
    )
    assert entity.generate_name(**kwargs) == name
