"""Tests for the client."""

import asyncio
from unittest.mock import patch

from zwave_js_server.client import Client

from custom_components.enden_zwave.client import ZwaveClient


def test_events_are_ignored_until_the_state_is_received() -> None:
    """An event isn't taken for the reply to a command."""
    event = {"type": "event", "event": {}}
    reply = {"type": "result", "success": True}

    async def run() -> list[dict]:
        client = ZwaveClient("ws://test", None)
        with patch.object(
            Client, "_receive_json_or_raise", side_effect=[event, event, reply, event]
        ):
            first = await client._receive_json_or_raise()
            client.driver = object()
            return [first, await client._receive_json_or_raise()]

    assert asyncio.run(run()) == [reply, event]
