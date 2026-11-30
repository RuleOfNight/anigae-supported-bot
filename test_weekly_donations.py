"""Run: python test_weekly_donations.py --db (isolated collections in real MongoDB)."""
import asyncio
import os
import sys
from datetime import datetime, timezone
from uuid import uuid4

from motor.motor_asyncio import AsyncIOMotorClient

from db_methods import general, guilds, weekly_donations
from misc.time_calculations import get_breach_waiver_week_start
from scheduler_jobs import format_weekly_donation_member


def check_display_and_dates():
    member = {"guild_member_name": "daily_quest", "donations": 50_000}
    line = format_weekly_donation_member(member, 100_000)
    assert line == "❌ **daily_quest** — **50,000/100,000**"
    assert format_weekly_donation_member(member, 100_000, True) == "✅ **daily_quest** — miễn nhờ Breach"
    assert format_weekly_donation_member(member, 50_000) == "✅ **daily_quest** — đã đóng trước"
    member["donations"] = -50_000
    assert "0/100,000" in format_weekly_donation_member(member, 100_000)
    member["donations"] = 200_000
    assert format_weekly_donation_member(member, 100_000) == "✅ **daily_quest** — đã đóng trước"

    def utc(value):
        return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)

    monday = int(utc("2026-11-30T01:00:00").timestamp())
    for timestamp in ("2026-11-29T15:00:00", "2026-11-30T00:00:00",
                      "2026-11-30T16:00:00", "2026-11-30T17:00:00", "2026-12-01T00:59:59"):
        assert get_breach_waiver_week_start(utc(timestamp)) == monday, timestamp
    assert get_breach_waiver_week_start(utc("2026-12-01T01:00:00")) == monday + 604800


async def check_database():
    client = AsyncIOMotorClient(os.environ["MONGODB_URI"], serverSelectionTimeoutMS=15000)
    prefix = "test_weekly_" + uuid4().hex
    collection = client.discordbot[prefix + "_guilds"]
    tracking = client.discordbot[prefix + "_tracking"]
    general.guilds_collection = collection
    weekly_donations.init_collection(tracking)
    try:
        members = [
            {"guild_member_name": "waived", "guild_member_id": 1, "donations": 200_000},
            {"guild_member_name": "partial", "guild_member_id": 2, "donations": 50_000},
            {"guild_member_name": "secondary", "guild_member_id": 3, "donations": 50_000},
        ]
        await collection.insert_one({
            "guild_id": 1, "guild_reset": "weekly", "guild_threshold": 100_000,
            "guild_threshold_2": 50_000, "threshold_members": [3],
            "guild_advanced_donation": False, "guild_member": members,
        })
        week = get_breach_waiver_week_start()
        assert await weekly_donations.grant_next_week_waiver("waived", 1, 10, 400_000)
        assert not await weekly_donations.grant_next_week_waiver("waived", 1, 10, 400_000)
        waived = await weekly_donations.get_weekly_waivers(10, week)
        assert waived == {"waived"}
        assert not await weekly_donations.get_weekly_waivers(10, week + 604800)
        await guilds.update_donations_weekly_automated(1, waived, week)
        doc = await collection.find_one({"guild_id": 1})
        assert [m["donations"] for m in doc["guild_member"]] == [200_000, -50_000, 0]
        await guilds.update_donations_weekly_automated(1, waived, week)
        assert await collection.find_one({"guild_id": 1}) == doc
        assert await guilds.get_guild_member_balance("partial") == -50_000
        await guilds.set_breach_manual_waivers(1, ["partial"], week)
        assert await guilds.get_breach_manual_waivers(1, week) == {"partial"}
        assert await guilds.get_breach_manual_waivers(1, week + 604800) is None
        await guilds.set_breach_manual_waivers(1, [], week, mode="no_breach")
        assert await guilds.get_breach_manual_waivers(1, week) == set()
        await guilds.update_donations_weekly_automated(1, (), week + 604800)
        doc = await collection.find_one({"guild_id": 1})
        assert [m["donations"] for m in doc["guild_member"]] == [0, -150_000, -50_000]
    finally:
        await collection.drop()
        await tracking.drop()
        client.close()


if __name__ == "__main__":
    check_display_and_dates()
    if "--db" in sys.argv:
        asyncio.run(check_database())
    print("Weekly donation checks passed.")
