import asyncio
from types import SimpleNamespace as NS

import discord
import pytest

from Commands import definitions
from Commands.v2 import talent_learner as learner

LINE = "<:NEW_TALENT:753838218293543022> **{}** [PSV]: Every round, deal __2__% damage."
CARDS = "**Cards with this variant:** Alucard, Angel Devil"


def talent_text(title, *names):
    lines = "\n\n".join(f"{LINE.format(name)}\n\n{CARDS}" for name in names)
    return f"## {title}\n**Full Talent Descriptions ({len(names)} variant):**\n\n{lines}"


def v2_message(text, author=learner.TARGET_BOT_ID):
    reactions = []

    async def add_reaction(emoji):
        reactions.append(emoji)
    section = NS(children=[NS(content=text)], accessory=None)
    return NS(id=1, author=NS(id=author), embeds=[], components=[NS(children=[section])],
              add_reaction=add_reaction, reactions=reactions)


class Guild:
    def __init__(self, used=1, limit=50):
        self.name, self.emoji_limit = "emotes", limit
        self.me = NS(guild_permissions=NS(create_expressions=True, manage_expressions=False))
        self.emojis = [NS(name=f"e{i}", animated=False) for i in range(used)]
        self.created = 0

    async def create_custom_emoji(self, name, image, reason):
        await asyncio.sleep(0)
        self.created += 1
        return discord.PartialEmoji(name=name, id=42)


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(definitions, "_SKILL_EMOJI_MAP", dict(definitions._SKILL_EMOJI_MAP))
    guild, app, saved = Guild(), [], {}

    async def update_one(query, update, upsert):
        saved[query["_id"]] = update["$set"]["emoji"]

    async def fetch():
        return []

    async def create(name, image):
        app.append(name)
        return discord.PartialEmoji(name=name, id=43)

    async def download(url):
        assert url == "https://cdn.discordapp.com/emojis/753838218293543022.png"
        return b"png"
    monkeypatch.setattr(learner.runtime, "bot", NS(
        get_emoji=lambda _id: NS(guild=guild), fetch_application_emojis=fetch, create_application_emoji=create))
    monkeypatch.setattr(learner.general, "talent_emojis_collection", NS(update_one=update_one))
    monkeypatch.setattr(learner, "_download", download)
    return NS(guild=guild, app=app, saved=saved)


def test_learns_new_talent_once_even_when_two_people_ask(world):
    messages = [v2_message(talent_text("New Talent", "New Talent")) for _ in range(2)]

    async def run():
        await asyncio.gather(*(learner.maybe_learn_talent(message) for message in messages))
        return await definitions.skill_converter_from_database("New Talent")
    assert asyncio.run(run()) == "<:New_Talent:42>"
    assert world.saved == {"New Talent": "<:New_Talent:42>"}
    assert world.guild.created == 1
    assert [len(message.reactions) for message in messages] == [1, 0]


def test_reads_classic_embeds_and_several_variants_of_one_talent():
    body = talent_text("X", "New Talent", "New Talent").split("\n", 1)[1]
    embed = discord.Embed(title="New Talent", description=body)
    name, emoji = learner.parse_talent(learner._message_text(NS(embeds=[embed], components=[])))
    assert (name, emoji.id) == ("New Talent", 753838218293543022)


@pytest.mark.parametrize("text", [
    talent_text("New Talent", "New Talent", "Other Talent"),
    talent_text("Search results", "New Talent", "Other Talent"),
    talent_text("New Talent, Other Talent", "New Talent"),
    talent_text("New Talent", "New Talent") + "\n" + talent_text("Other Talent", "Other Talent"),
    f"## Talents\n{LINE.format('New Talent')}\n{LINE.format('Other Talent')}",
    "## New Talent\n**Full Talent Descriptions (0 variant):**",
])
def test_ignores_anything_but_a_single_talent(world, text):
    asyncio.run(learner.maybe_learn_talent(v2_message(text)))
    assert not world.saved and not world.guild.created and not world.app


def test_ignores_known_talents_and_other_authors(world):
    asyncio.run(learner.maybe_learn_talent(v2_message(talent_text("Life Sap", "Life Sap"))))
    asyncio.run(learner.maybe_learn_talent(v2_message(talent_text("New Talent", "New Talent"), author=5)))
    assert not world.saved and not world.guild.created


def test_full_server_falls_back_to_application_emojis(world):
    world.guild.emoji_limit = 1
    asyncio.run(learner.maybe_learn_talent(v2_message(talent_text("New Talent", "New Talent"))))
    assert world.app == ["New_Talent"] and world.saved == {"New Talent": "<:New_Talent:43>"}


def test_reuses_an_emoji_with_the_same_name(world):
    world.guild.emojis.append(discord.PartialEmoji(name="New_Talent", id=7))
    asyncio.run(learner.maybe_learn_talent(v2_message(talent_text("New Talent", "New Talent"))))
    assert world.saved == {"New Talent": "<:New_Talent:7>"} and not world.guild.created
