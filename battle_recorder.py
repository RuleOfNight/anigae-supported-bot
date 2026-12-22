"""Record every edit of AniGame battle messages in one channel.

Read-only: it never sends, reacts or runs commands, so it can run next to the
live bot on the same token.

    python battle_recorder.py <channel_id>

Anything a person types in the channel is kept as a note for the battles that
follow, e.g. "dg battle rarity:Ultra Rare evo:3 ascension:5 lvl:1200 cards:2b".
Output: battle_logs/<start time>.jsonl, one line per create/edit/delete/note.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ANIGAME_BOT_ID = "571027211407196161"
LOG_DIR = Path(__file__).resolve().parent / "battle_logs"
CONTENT_KEYS = ("content", "embeds", "components")
EVENTS = {"MESSAGE_CREATE": "create", "MESSAGE_UPDATE": "edit", "MESSAGE_DELETE": "delete"}


class BattleRecorder:
    """Turns raw gateway events into log lines. Has no Discord dependency."""

    def __init__(self, channel_id, write):
        self.channel_id = str(channel_id)
        self.write = write
        self.messages = {}  # message_id -> {"seq": int, "state": dict}

    def handle(self, packet: dict) -> dict | None:
        event = EVENTS.get(packet.get("t"))
        data = packet.get("d") or {}
        if not event or str(data.get("channel_id")) != self.channel_id:
            return None

        message_id = str(data["id"])
        author_id = str((data.get("author") or {}).get("id", ""))
        tracked = self.messages.get(message_id)

        if event == "create" and author_id != ANIGAME_BOT_ID:
            text = (data.get("content") or "").strip()
            if not text or (data.get("author") or {}).get("bot"):
                return None
            return self._emit("note", message_id, 0, {"text": text})
        if tracked is None and (event == "delete" or author_id != ANIGAME_BOT_ID):
            return None

        if event == "delete":
            return self._emit("delete", message_id, tracked["seq"] + 1, {})

        # Updates can be partial, so merge them over the last known state.
        previous = tracked["state"] if tracked else {}
        state = {**previous, **{key: data[key] for key in CONTENT_KEYS if key in data}}
        if tracked and state == previous:
            return None

        seq = tracked["seq"] + 1 if tracked else 0
        self.messages[message_id] = {"seq": seq, "state": state}
        interaction = data.get("interaction_metadata") or {}
        extra = {
            "edited_at": data.get("edited_timestamp"),
            "command": (data.get("interaction") or {}).get("name") or interaction.get("name"),
            **state,
        }
        return self._emit(event, message_id, seq, extra)

    def _emit(self, event, message_id, seq, extra):
        record = {
            "received_at": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "message_id": message_id,
            "seq": seq,
            **extra,
        }
        self.write(record)
        return record


def main():
    import discord
    from dotenv import load_dotenv

    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel_id", type=int)
    args = parser.parse_args()

    if not hasattr(discord, "Intents"):
        sys.exit("Python này đang dùng discord.py-self. Hãy chạy bằng môi trường ảo có discord.py chuẩn.")

    load_dotenv(Path(__file__).resolve().parent / ".env")
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        sys.exit("Thiếu DISCORD_TOKEN trong .env")

    LOG_DIR.mkdir(exist_ok=True)
    path = LOG_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"

    def write(record):
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")

    recorder = BattleRecorder(args.channel_id, write)
    intents = discord.Intents.none()
    intents.guilds = True
    intents.guild_messages = True
    intents.message_content = True
    # Debug events expose the raw gateway JSON, including every component field.
    client = discord.Client(intents=intents, enable_debug_events=True)

    @client.event
    async def on_ready():
        channel = client.get_channel(args.channel_id)
        if channel is None:
            print(f"Bot không thấy kênh {args.channel_id}. Kiểm tra lại ID và quyền xem kênh.")
            await client.close()
            return
        print(f"Đang ghi #{channel.name} -> {path}\nNhấn Ctrl+C để dừng.")

    @client.event
    async def on_socket_raw_receive(message):
        record = recorder.handle(json.loads(message))
        if record:
            print(f"{record['event']:6} message={record['message_id']} seq={record['seq']}")

    client.run(token)


if __name__ == "__main__":
    main()
