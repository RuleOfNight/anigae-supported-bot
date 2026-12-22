import unittest

from battle_recorder import ANIGAME_BOT_ID, BattleRecorder


def packet(kind, message_id="1", channel="10", author=ANIGAME_BOT_ID, **data):
    body = {"id": message_id, "channel_id": channel, **data}
    if author:
        body["author"] = {"id": author}
    return {"t": kind, "d": body}


class BattleRecorderTest(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.recorder = BattleRecorder(10, self.lines.append)

    def test_keeps_every_round_in_order(self):
        self.recorder.handle(packet("MESSAGE_CREATE", embeds=[{"description": "Round 1"}]))
        self.recorder.handle(packet("MESSAGE_UPDATE", embeds=[{"description": "Round 2"}]))
        self.recorder.handle(packet("MESSAGE_UPDATE", embeds=[{"description": "Round 3"}]))
        self.assertEqual([line["seq"] for line in self.lines], [0, 1, 2])
        self.assertEqual(
            [line["embeds"][0]["description"] for line in self.lines],
            ["Round 1", "Round 2", "Round 3"],
        )

    def test_merges_partial_update_and_skips_duplicates(self):
        self.recorder.handle(packet("MESSAGE_CREATE", content="a", components=[{"type": 17}]))
        self.recorder.handle(packet("MESSAGE_UPDATE", author=None, content="b"))
        self.recorder.handle(packet("MESSAGE_UPDATE", author=None, content="b"))
        self.assertEqual(len(self.lines), 2)
        self.assertEqual(self.lines[1]["components"], [{"type": 17}])

    def test_records_battle_started_before_recorder(self):
        self.recorder.handle(packet("MESSAGE_UPDATE", content="Round 5"))
        self.assertEqual(self.lines[0]["content"], "Round 5")

    def test_ignores_other_channels_and_authors(self):
        self.recorder.handle(packet("MESSAGE_CREATE", channel="11", content="x"))
        other_bot = packet("MESSAGE_CREATE", author="99", content="hello")
        other_bot["d"]["author"]["bot"] = True
        self.recorder.handle(other_bot)
        self.recorder.handle(packet("MESSAGE_UPDATE", message_id="2", author="99", content="x"))
        self.recorder.handle({"t": None, "d": None})
        self.assertEqual(self.lines, [])

    def test_records_notes_and_deletes(self):
        self.recorder.handle(packet("MESSAGE_CREATE", author="99", content="dg battle lvl:1200 cards:2b"))
        self.recorder.handle(packet("MESSAGE_CREATE", message_id="2", content="x"))
        self.recorder.handle(packet("MESSAGE_DELETE", message_id="2", author=None))
        self.assertEqual([line["event"] for line in self.lines], ["note", "create", "delete"])
        self.assertEqual(self.lines[0]["text"], "dg battle lvl:1200 cards:2b")


if __name__ == "__main__":
    unittest.main()
