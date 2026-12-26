"""Offline regression coverage for verified cross-vault moves."""

import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from desktop import server
from desktop.catalog import Catalog

SOURCE_VAULT = "-1000000000101"
DESTINATION_VAULT = "-1000000000202"
SOURCE = SimpleNamespace(id=101)
DESTINATION = SimpleNamespace(id=202)
PAYLOAD = b"disposable verification file"
Message = namedtuple("Message", "id chat contents document size edit_date")


class TelegramFixture:
    def __init__(self, destination_bytes=PAYLOAD):
        self.events = []
        self.destination_bytes = destination_bytes
        self.messages = {(101, 1): Message(1, 101, PAYLOAD, SimpleNamespace(id=8), len(PAYLOAD), None)}

    def status(self):
        return {
            "authorized": True,
            "vault": {"id": SOURCE_VAULT, "channel_id": 101},
            "vaults": [{"id": SOURCE_VAULT}, {"id": DESTINATION_VAULT}],
        }

    async def pane_message(self, entity, message_id):
        return self.messages.get((entity.id, message_id))

    def describe(self, message, chat_id):
        if message is None:
            return None
        return {"chat_id": chat_id, "message_id": message.id, "doc_id": message.document.id,
                "name": "synthetic.txt", "folder": "Test", "size": message.size, "kind": "document"}

    async def stream_chunks(self, message, start, size):
        self.events.append(("bytes", message.chat))
        yield message.contents

    async def pane_forward(self, source, destination, message_id):
        copied = self.messages[(source.id, message_id)]._replace(
            id=2, chat=destination.id, contents=self.destination_bytes
        )
        self.messages[(destination.id, copied.id)] = copied
        return copied

    async def pane_remove(self, source, message_id):
        self.events.append(("delete", source.id))
        del self.messages[(source.id, message_id)]


class VerifiedMoveTests(unittest.IsolatedAsyncioTestCase):
    async def move(self, telegram):
        with tempfile.TemporaryDirectory() as root:
            catalog = Catalog(Path(root) / "library.db")
            item_id = catalog.upsert(telegram.describe(telegram.messages[(101, 1)], 101))
            state = SimpleNamespace(catalog=catalog, service=telegram, locked=False)
            with patch.object(server.applock, "has_pin", return_value=False),                  patch.object(server.appconfig, "default_vault", return_value=""):
                outcome = await server._transfer_pane_message(
                    state, catalog.get(item_id), "Test", SOURCE, DESTINATION, 101, 202,
                    SOURCE_VAULT, SOURCE_VAULT, DESTINATION_VAULT, True,
                )
            return outcome, catalog.get(item_id)

    async def test_reads_destination_before_deleting_source(self):
        telegram = TelegramFixture()
        outcome, original = await self.move(telegram)
        self.assertEqual(outcome["state"], "moved")
        self.assertTrue(outcome["verified"])
        self.assertIsNone(original)
        self.assertEqual(telegram.events, [("bytes", 101), ("bytes", 202), ("delete", 101)])

    async def test_failed_readbacks_preserve_source(self):
        for copied in (b"x" * len(PAYLOAD), PAYLOAD[:-1]):
            with self.subTest(copied=copied):
                telegram = TelegramFixture(copied)
                outcome, original = await self.move(telegram)
                self.assertEqual(outcome["state"], "unverified")
                self.assertFalse(outcome["verified"])
                self.assertIsNotNone(original)
                self.assertIn((101, 1), telegram.messages)
                self.assertNotIn(("delete", 101), telegram.events)


if __name__ == "__main__":
    unittest.main()
