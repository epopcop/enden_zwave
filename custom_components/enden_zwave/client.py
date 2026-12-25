"""Client for the Z-Wave JS server."""

from __future__ import annotations

from zwave_js_server.client import Client


class ZwaveClient(Client):
    """Client that can handle events while it is still connecting.

    Old servers send events from the moment the connection is open. The library
    takes the next message for the reply to its command, so an event at the wrong
    moment made the setup fail. These events can be ignored: the server sends its
    complete state after them.
    """

    async def _receive_json_or_raise(self) -> dict:
        """Receive json or raise, without events until the state is received."""
        while True:
            data = await super()._receive_json_or_raise()
            if self.driver is not None or data.get("type") != "event":
                return data
