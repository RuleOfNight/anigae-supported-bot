"""Learn new talents from AniGame's `.talent <name>` reply: copy the emoji, then remember it in MongoDB."""
import asyncio
import re

import aiohttp
import discord

import runtime
from Commands import definitions
from Commands.v2.utils import get_all_component_text
from db_methods import general

TARGET_BOT_ID = 571027211407196161
HEADER = "Full Talent Descriptions"
MAX_EMOJI_BYTES = 256 * 1024

# "<:LIFE_SAP:753838218293543022> **Life Sap** [PSV]: Every round, ..."
_TALENT_LINE = re.compile(
    r"^[*\s]*<(a?):(\w+):(\d+)>[*\s]*\*\*([^*\n]+?):?\*\*\s*(?:\[[^\]\n]*\])?\s*:?", re.MULTILINE)
_VALID_NAME = re.compile(r"[A-Za-z][A-Za-z0-9' -]{1,39}")
_lock = asyncio.Lock()


def _message_text(message) -> str:
    parts = []
    for embed in getattr(message, "embeds", None) or ():
        parts += [embed.title, embed.description]
        for field in embed.fields:
            parts += [field.name, field.value]
    parts.append(get_all_component_text(message))
    return "\n".join(part for part in parts if part)


def parse_talent(text: str) -> tuple[str, discord.PartialEmoji] | None:
    """Return (name, AniGame emoji) only if the text describes exactly one talent.

    A typo can make AniGame answer with several talents. The title and every
    talent line must therefore carry the same name, otherwise nothing is learned.
    """
    if text.count(HEADER) != 1:
        return None
    before, after = text.split(HEADER)
    title_lines = [line.strip(" #*_") for line in before.splitlines()]
    title_lines = [line for line in title_lines if line]
    if len(title_lines) != 1 or not _VALID_NAME.fullmatch(title_lines[0]):
        return None
    title = title_lines[0]
    found = _TALENT_LINE.findall(after)
    if not found or any(name.strip().casefold() != title.casefold() for *_, name in found):
        return None
    animated, emoji_name, emoji_id, _ = found[0]
    return title, discord.PartialEmoji(name=emoji_name, id=int(emoji_id), animated=bool(animated))


async def _download(url: str) -> bytes:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        async with session.get(url) as response:
            response.raise_for_status()
            data = await response.read()
    if len(data) > MAX_EMOJI_BYTES:
        raise ValueError("emoji is larger than 256 KB")
    return data


def _talent_guilds(bot) -> list:
    """Servers that already hold our talent emojis, the one with the newest entry first."""
    guilds = []
    for text in reversed(definitions.talent_emotes()):
        emoji = bot.get_emoji(discord.PartialEmoji.from_str(text.strip()).id or 0)
        if emoji and emoji.guild and emoji.guild not in guilds:
            guilds.append(emoji.guild)
    return guilds


def _can_add(guild, animated: bool) -> bool:
    permissions = guild.me.guild_permissions
    used = sum(emoji.animated == animated for emoji in guild.emojis)
    return (permissions.create_expressions or permissions.manage_expressions) and used < guild.emoji_limit


async def _get_or_create_emoji(bot, talent: str, source: discord.PartialEmoji):
    """Put the emoji on a talent server; when none has room, on the bot's own application."""
    name = re.sub(r"[^A-Za-z0-9]+", "_", talent).strip("_")[:32]
    guilds = _talent_guilds(bot)
    # Left over from an earlier attempt whose database write failed, or uploaded by hand.
    for guild in guilds:
        if existing := discord.utils.get(guild.emojis, name=name):
            return existing
    image = await _download(source.url)
    for guild in guilds:
        if not _can_add(guild, source.animated):
            continue
        try:
            return await guild.create_custom_emoji(name=name, image=image, reason=f"New talent: {talent}")
        except discord.HTTPException as error:
            print(f"[TALENT] Could not add {name} to {guild.name}: {error}")
    existing = discord.utils.get(await bot.fetch_application_emojis(), name=name)
    return existing or await bot.create_application_emoji(name=name, image=image)


async def load_learned_talents():
    count = 0
    async for doc in general.get_talent_emojis_collection().find({}):
        count += definitions.register_talent(doc["_id"], doc["emoji"])
    print(f"[TALENT] Loaded {count} learned talents.")


async def maybe_learn_talent(message):
    if message.author.id != TARGET_BOT_ID:
        return
    text = _message_text(message)
    if HEADER not in text:
        return
    parsed = parse_talent(text)
    if parsed is None:
        print(f"[TALENT] Ignored message {message.id}: it does not describe exactly one talent.")
        return
    talent, source = parsed
    try:
        async with _lock:
            if definitions.is_known_talent(talent):
                return
            emoji = await _get_or_create_emoji(runtime.bot, talent, source)
            definitions.register_talent(talent, str(emoji))
            await general.get_talent_emojis_collection().update_one(
                {"_id": talent}, {"$set": {"emoji": str(emoji)}}, upsert=True)
        print(f"[TALENT] Learned {talent}: {emoji}")
        await message.add_reaction(emoji)
    except Exception as error:  # must never stop the other message handlers
        print(f"[TALENT] Failed while learning {talent}: {error!r}")
