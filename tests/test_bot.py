# Copyright 2026 Julian Calvin Rill

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Offline pytest regression tests for ChadCounting core behavior."""

import importlib
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

# Importing bot.py normally starts the Discord client. Keep tests offline.
with patch("discord.ext.commands.Bot.run"):
    sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    bot_module = importlib.import_module("bot")


def test_extract_number_reads_only_leading_digits():
    assert bot_module.extract_number_from_string("123 hello") == 123
    assert bot_module.extract_number_from_string("hello 123") is None
    assert bot_module.extract_number_from_string("") is None


def test_markdown_is_escaped():
    assert bot_module.escape_markdown("a*_~`b") == "a\\*\\_\\~\\`b"


def test_duration_and_message_count_formatting():
    assert bot_module.minutes_to_fancy_string(61) == "1 hour and 1 minute"
    assert bot_module.minutes_to_fancy_string(120, short=True) == "2h"
    assert bot_module.message_count_to_string(1) == "1 message"
    assert bot_module.message_count_to_string(2, suffix=True) == "2 messages were correct counts."


def test_user_penalty_has_minimum_cap_and_troll_multiplier():
    calc = bot_module.calculate_user_penalization
    assert calc(10, 10, 2, 20, 1.1, 7) == 2
    assert calc(100, 0, 1, 5, 2, 7) == 5
    assert calc(10, 10, 1, 20, 1.1, 7, "1000") == 140


def test_average_count_is_zero_or_mean(monkeypatch):
    monkeypatch.setattr(bot_module, "guild_data", {1: {"previous_counts": []}})
    assert bot_module.calculate_average_count_of_guild(1) == 0
    bot_module.guild_data[1]["previous_counts"] = [2, 4, 6]
    assert bot_module.calculate_average_count_of_guild(1) == 4


def test_number_conversion_handles_nested_keys():
    assert bot_module.convert_keys_to_int({"1": {"2": ["3"]}}) == {1: {2: ["3"]}}


@pytest.fixture
def ranking_state(monkeypatch):
    monkeypatch.setattr(bot_module, "guild_data", {
        1: {"global_ranking_visibility": "hidden"},
        2: {"global_ranking_visibility": "named"},
        3: {"global_ranking_visibility": "hidden"},
    })
    client = Mock()
    client.get_guild.side_effect = lambda guild_id: type("Guild", (), {"name": "Visible Guild"})()
    monkeypatch.setattr(bot_module, "bot", client)
    return client


def test_hidden_and_legacy_guilds_are_excluded_from_global_ranking(ranking_state):
    assert bot_module.get_guild_display_name(1) == ""
    assert bot_module.get_guild_display_name(3) == ""
    ranking_state.get_guild.assert_not_called()


def test_anonymous_ranking_mode_shows_private_server_label(monkeypatch, ranking_state):
    bot_module.guild_data[1]["global_ranking_visibility"] = "anonymous"
    assert bot_module.get_guild_display_name(1) == "Private server"


def test_opted_in_guild_name_is_returned(ranking_state):
    bot_module.guild_data[2]["global_ranking_visibility"] = "named"
    assert bot_module.get_guild_display_name(2) == "Visible Guild"


def test_opted_in_missing_guild_has_safe_fallback(ranking_state):
    bot_module.guild_data[2]["global_ranking_visibility"] = "named"
    ranking_state.get_guild.side_effect = None
    ranking_state.get_guild.return_value = None
    assert bot_module.get_guild_display_name(2) == "Unknown server"


def test_current_server_label_reflects_public_opt_in(ranking_state):
    bot_module.guild_data[1]["global_ranking_visibility"] = "anonymous"
    bot_module.guild_data[2]["global_ranking_visibility"] = "named"
    assert bot_module.get_guild_display_name(1, viewer_guild_id=1) == "This server (Private server)"
    assert bot_module.get_guild_display_name(2, viewer_guild_id=2) == "This server"


def test_new_guilds_default_to_hidden_from_global_ranking(monkeypatch):
    monkeypatch.setattr(bot_module, "guild_data", {})
    with patch.object(bot_module, "write_guild_data"):
        bot_module.add_guild_to_guild_data(99)
    assert bot_module.guild_data[99]["global_ranking_visibility"] == "hidden"


def test_global_opt_in_command_saves_admin_choice(monkeypatch):
    guild = Mock(id=1)
    user = Mock()
    user.guild_permissions.administrator = True
    interaction = Mock(guild=guild, user=user)
    interaction.response.send_message = AsyncMock()
    monkeypatch.setattr(bot_module, "guild_data", {1: {"global_ranking_visibility": "hidden"}})
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    with patch.object(bot_module, "write_guild_data") as write:
        cog = bot_module.SetCog(bot_module.bot)
        asyncio.run(bot_module.SetCog.set_global_ranking.callback(cog, interaction, bot_module.app_commands.Choice(name="Show server name and stats", value="named")))
    assert bot_module.guild_data[1]["global_ranking_visibility"] == "named"
    write.assert_called_once()
    interaction.response.send_message.assert_called_once()


def test_global_opt_in_command_rejects_non_admin(monkeypatch):
    interaction = Mock(guild=Mock(id=1), user=Mock())
    interaction.response.send_message = AsyncMock()
    interaction.user.guild_permissions.administrator = False
    monkeypatch.setattr(bot_module, "guild_data", {1: {"global_ranking_visibility": "hidden"}})
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    with patch.object(bot_module, "write_guild_data") as write:
        cog = bot_module.SetCog(bot_module.bot)
        asyncio.run(bot_module.SetCog.set_global_ranking.callback(cog, interaction, bot_module.app_commands.Choice(name="Show server name and stats", value="named")))
    assert bot_module.guild_data[1]["global_ranking_visibility"] == "hidden"
    write.assert_not_called()


def test_leaderboard_ranks_top_ten_and_hides_private_names(monkeypatch):
    guild_ids = list(range(1, 13))
    data = {gid: {"highest_count": gid, "current_count": gid, "users": {10_000 + gid: {"correct_counts": gid, "incorrect_counts": 0}}, "global_ranking_visibility": "hidden" if gid < 3 else "anonymous" if gid == 3 else "named" if gid == 12 else "hidden"} for gid in guild_ids}
    monkeypatch.setattr(bot_module, "guild_data", data)
    monkeypatch.setattr(bot_module, "bot", Mock(guilds=[SimpleNamespace(id=gid) for gid in guild_ids], is_ready=lambda: True, get_guild=lambda gid: SimpleNamespace(name=f"Guild{gid}")))
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    monkeypatch.setattr(bot_module, "check_correct_channel", lambda _: asyncio.sleep(0, result=True))
    interaction = Mock(guild=SimpleNamespace(id=3))
    interaction.response.send_message = AsyncMock()
    cog = bot_module.StatsCog(bot_module.bot)
    asyncio.run(bot_module.StatsCog.serverstats.callback(cog, interaction))
    embed = interaction.response.send_message.call_args.kwargs["embed"]
    listing = embed.fields[0].value
    assert listing.count("Highest count:") == 2
    assert "Guild12" in listing and "Private server" in listing
    assert "This server (Private server)" in listing
    assert "Guild1**" not in listing


@pytest.fixture
def ban_state(monkeypatch):
    monkeypatch.setattr(bot_module, "guild_data", {1: {"users": {2: {"time_banned": None, "ban_time": 0}}}})


def test_ban_state_and_expiry(ban_state):
    with patch.object(bot_module, "write_guild_data"):
        assert bot_module.ban_user(2, 1, 10)
    assert bot_module.check_user_banned(2, 1) > 0
    bot_module.guild_data[1]["users"][2]["time_banned"] = datetime.now() - timedelta(minutes=20)
    assert bot_module.check_user_banned(2, 1) == 0


def test_unknown_user_cannot_be_banned(ban_state):
    assert not bot_module.ban_user(404, 1, 10)


def test_date_encoder_and_jsonability():
    encoded = bot_module.json.dumps({"at": datetime(2026, 1, 2)}, cls=bot_module.DateTimeEncoder)
    assert "2026-01-02T00:00:00" in encoded
    assert bot_module.is_jsonable({"ok": [1, 2]})
    assert not bot_module.is_jsonable({"bad": object()})


def _counting_message(content, user_id=20):
    return SimpleNamespace(
        guild=SimpleNamespace(id=1), channel=SimpleNamespace(id=55),
        author=SimpleNamespace(id=user_id, bot=False, mention="<@20>", name="tester"),
        content=content, created_at=datetime.now(),
    )


@pytest.fixture
def counting_state(monkeypatch):
    state = {"counting_channel": 55, "current_count": 4, "highest_count": 4,
             "previous_user": 10, "previous_message": None, "users": {},
             "s_banning": False, "s_pass_doublecount": False,
             "s_correct_reaction": ["🙂"], "s_incorrect_reaction": ["💀"], "previous_counts": []}
    monkeypatch.setattr(bot_module, "guild_data", {1: state})
    monkeypatch.setattr(bot_module, "dev_active_single_guild", False)
    monkeypatch.setattr(bot_module, "add_user_in_guild_data_json", lambda uid, gid: state["users"].setdefault(uid, {"correct_counts": 0, "incorrect_counts": 0, "time_banned": None, "ban_time": 0}))
    monkeypatch.setattr(bot_module, "check_user_banned", lambda uid, gid: 0)
    monkeypatch.setattr(bot_module, "write_guild_data", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot_module, "add_reactions", AsyncMock())
    return state


def test_correct_count_advances_and_updates_user_stats(counting_state):
    assert asyncio.run(bot_module.check_count_message(_counting_message("5"))) is True
    assert counting_state["current_count"] == 5
    assert counting_state["highest_count"] == 5
    assert counting_state["users"][20]["correct_counts"] == 1


def test_wrong_count_is_forwarded_to_incorrect_handler(monkeypatch, counting_state):
    handler = AsyncMock()
    monkeypatch.setattr(bot_module, "handle_incorrect_count", handler)
    assert asyncio.run(bot_module.check_count_message(_counting_message("7"))) is False
    handler.assert_awaited_once()


def test_same_user_count_uses_double_count_rule(monkeypatch, counting_state):
    counting_state["previous_user"] = 20
    handler = AsyncMock()
    monkeypatch.setattr(bot_module, "handle_incorrect_count", handler)
    message = _counting_message("5")
    assert asyncio.run(bot_module.check_count_message(message)) is False
    handler.assert_awaited_once_with(message, 4, 4, False)


def test_non_count_channel_and_bot_messages_are_ignored(counting_state):
    message = _counting_message("5")
    message.channel.id = 99
    assert asyncio.run(bot_module.check_count_message(message)) is None
    message.channel.id = 55
    message.author.bot = True
    assert asyncio.run(bot_module.check_count_message(message)) is None


def test_guild_data_write_round_trips_opt_in_setting(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = {1: {"global_ranking_visibility": "named", "previous_message": datetime(2026, 1, 2)}}
    bot_module.write_guild_data(source)
    loaded = bot_module.json.loads((tmp_path / "guild_data.json").read_text())
    assert loaded["1"]["global_ranking_visibility"] == "named"
    assert loaded["1"]["previous_message"] == "2026-01-02T00:00:00"


def test_subtract_calendar_months_handles_month_ends_and_leap_years():
    subtract = bot_module.subtract_calendar_months
    assert subtract(datetime(2025, 1, 31, tzinfo=timezone.utc), 1) == datetime(2024, 12, 31, tzinfo=timezone.utc)
    assert subtract(datetime(2025, 3, 31, tzinfo=timezone.utc), 1) == datetime(2025, 2, 28, tzinfo=timezone.utc)
    assert subtract(datetime(2024, 3, 31, tzinfo=timezone.utc), 1) == datetime(2024, 2, 29, tzinfo=timezone.utc)


def test_purge_removes_expired_record_but_keeps_recent_and_other_guild_records(tmp_path, monkeypatch):
    now = datetime(2026, 3, 15, 3, 0, tzinfo=timezone.utc)
    cutoff = bot_module.subtract_calendar_months(now, 24)
    old_user_id = 7
    recent_user_id = 8
    state = {
        1: {
            "previous_user": old_user_id,
            "previous_message": now - timedelta(days=1),
            "users": {
                old_user_id: {"correct_counts": 3, "last_activity": cutoff - timedelta(seconds=1)},
                recent_user_id: {"correct_counts": 4, "last_activity": cutoff + timedelta(seconds=1)},
            },
        },
        2: {"previous_user": None, "users": {old_user_id: {"correct_counts": 9, "last_activity": now}}},
    }
    monkeypatch.setattr(bot_module, "guild_data", state)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "guild_data.json.bak20260101").write_text("old snapshot")
    (tmp_path / "guild_data.json.err").write_text("diagnostic snapshot")

    removed = bot_module.purge_inactive_user_data(now)

    assert removed == 1
    assert old_user_id not in state[1]["users"]
    assert recent_user_id in state[1]["users"]
    assert state[1]["previous_user"] is None
    assert state[1]["previous_message"] is None
    assert old_user_id in state[2]["users"]
    assert not list(tmp_path.glob("guild_data.json.bak*"))
    assert not (tmp_path / "guild_data.json.err").exists()
    persisted = bot_module.json.loads((tmp_path / "guild_data.json").read_text())
    assert str(old_user_id) not in persisted["1"]["users"]


def test_purge_removes_record_exactly_at_24_month_cutoff(monkeypatch):
    now = datetime(2026, 3, 15, 3, 0, tzinfo=timezone.utc)
    cutoff = bot_module.subtract_calendar_months(now, 24)
    monkeypatch.setattr(bot_module, "guild_data", {1: {"users": {42: {"last_activity": cutoff}}}})
    with patch.object(bot_module, "write_guild_data"):
        assert bot_module.purge_inactive_user_data(now) == 1
    assert bot_module.guild_data[1]["users"] == {}


def test_count_attempt_updates_activity_timestamp(counting_state):
    before = datetime.now(timezone.utc)
    asyncio.run(bot_module.check_count_message(_counting_message("5")))
    last_activity = counting_state["users"][20]["last_activity"]
    assert before <= last_activity <= datetime.now(timezone.utc)
    assert counting_state["users"][20]["retention_baseline"] == last_activity


def test_stats_user_displays_last_activity_in_utc(monkeypatch):
    last_activity = datetime(2026, 5, 4, 12, 30, tzinfo=timezone.utc)
    user = SimpleNamespace(id=7, name="tester", mention="<@7>")
    interaction = Mock(guild=SimpleNamespace(id=1), user=user)
    interaction.response.send_message = AsyncMock()
    monkeypatch.setattr(bot_module, "guild_data", {1: {
        "counting_channel": 55,
        "users": {7: {"correct_counts": 4, "incorrect_counts": 1, "last_activity": last_activity, "stats_visibility": "hidden"}},
    }})
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    monkeypatch.setattr(bot_module, "check_correct_channel", lambda _: asyncio.sleep(0, result=True))

    cog = bot_module.StatsCog(bot_module.bot)
    asyncio.run(bot_module.StatsCog.stats_user.callback(cog, interaction))

    embed = interaction.response.send_message.call_args.kwargs["embed"]
    assert "Last counting activity:** 2026-05-04 12:30 UTC" in embed.fields[0].value
    assert interaction.response.send_message.call_args.kwargs["ephemeral"] is True


def test_existing_records_default_to_private_choices(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "guild_data.json").write_text(bot_module.json.dumps({
        "1": {"users": {"10": {"time_banned": None, "correct_counts": 3, "incorrect_counts": 1}}},
        "2": {"users": {"20": {"time_banned": None, "correct_counts": 5, "incorrect_counts": 0}}},
    }))
    monkeypatch.setattr(bot_module, "bot", Mock(guilds=[]))
    monkeypatch.setattr(bot_module, "update_guild_data", True)

    bot_module.init_guild_data()

    assert bot_module.get_guild_ranking_visibility(1) == "hidden"
    assert bot_module.get_guild_ranking_visibility(2) == "hidden"
    assert bot_module.guild_data[1]["users"][10]["stats_visibility"] == "hidden"
    assert bot_module.guild_data[2]["users"][20]["stats_visibility"] == "hidden"
    assert len(list(tmp_path.glob("guild_data.json.bak*"))) == 1


def test_legacy_database_requires_one_time_update_migration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "guild_data.json").write_text(bot_module.json.dumps({
        "1": {"users": {"10": {"time_banned": None, "correct_counts": 3, "incorrect_counts": 1}}},
    }))
    monkeypatch.setattr(bot_module, "bot", Mock(guilds=[]))
    monkeypatch.setattr(bot_module, "update_guild_data", False)

    with pytest.raises(RuntimeError, match="update_guild_data = True"):
        bot_module.init_guild_data()


def test_on_ready_logs_migration_error_and_closes_without_syncing(monkeypatch, caplog):
    client = Mock()
    client.close = AsyncMock()
    client.tree.sync = AsyncMock(return_value=[])
    monkeypatch.setattr(bot_module, "bot", client)
    monkeypatch.setattr(
        bot_module,
        "init_guild_data",
        Mock(side_effect=bot_module.DatabaseSchemaMigrationRequired("enable update_guild_data")),
    )
    monkeypatch.setattr(bot_module, "setup_grouped_commands", AsyncMock())

    asyncio.run(bot_module.on_ready())

    client.close.assert_awaited_once()
    client.tree.sync.assert_not_awaited()
    bot_module.setup_grouped_commands.assert_not_awaited()
    assert "Startup stopped: enable update_guild_data" in caplog.text


def test_user_can_opt_in_and_withdraw_public_stats(monkeypatch):
    user = SimpleNamespace(id=70)
    interaction = Mock(guild=SimpleNamespace(id=1), user=user)
    interaction.response.send_message = AsyncMock()
    monkeypatch.setattr(bot_module, "guild_data", {1: {"users": {}}})
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    with patch.object(bot_module, "write_guild_data"):
        cog = bot_module.StatsCog(bot_module.bot)
        asyncio.run(bot_module.StatsCog.set_stats_visibility.callback(
            cog, interaction, bot_module.app_commands.Choice(name="Private user", value="anonymous")
        ))
        user_data = bot_module.guild_data[1]["users"][70]
        assert user_data["stats_visibility"] == "anonymous"
        assert user_data["stats_consent_at"] is not None
        assert user_data["stats_consent_version"] == bot_module.public_stats_consent_version
        assert user_data["stats_withdrawn_at"] is None

        asyncio.run(bot_module.StatsCog.set_stats_visibility.callback(
            cog, interaction, bot_module.app_commands.Choice(name="Hidden", value="hidden")
        ))
    assert user_data["stats_visibility"] == "hidden"
    assert user_data["stats_withdrawn_at"] is not None
    assert interaction.response.send_message.await_count == 2
    assert all(call.kwargs["ephemeral"] for call in interaction.response.send_message.call_args_list)


def test_server_stats_excludes_hidden_users_and_anonymizes_opted_in_users(monkeypatch):
    users = {
        1: {"correct_counts": 100, "incorrect_counts": 0, "stats_visibility": "hidden"},
        2: {"correct_counts": 8, "incorrect_counts": 2, "stats_visibility": "anonymous"},
        3: {"correct_counts": 7, "incorrect_counts": 3, "stats_visibility": "named"},
    }
    interaction = Mock(guild=SimpleNamespace(id=1))
    interaction.response.send_message = AsyncMock()
    monkeypatch.setattr(bot_module, "guild_data", {1: {"counting_channel": 55, "users": users}})
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    monkeypatch.setattr(bot_module, "check_correct_channel", lambda _: asyncio.sleep(0, result=True))
    class DiscordUser:
        def __str__(self):
            return "NamedUser"

    client = Mock()
    client.fetch_user = AsyncMock(return_value=DiscordUser())
    monkeypatch.setattr(bot_module, "bot", client)

    cog = bot_module.StatsCog(bot_module.bot)
    asyncio.run(bot_module.StatsCog.stats_server.callback(cog, interaction))

    listing = interaction.response.send_message.call_args.kwargs["embed"].fields[0].value
    assert "HiddenUser" not in listing
    assert "Private user" in listing
    assert "NamedUser" in listing
    client.fetch_user.assert_awaited_once_with(3)


def test_global_ranking_excludes_hidden_servers_and_supports_both_opt_ins(monkeypatch):
    guild_ids = [1, 2, 3]
    data = {
        1: {"global_ranking_visibility": "hidden", "highest_count": 100, "current_count": 100, "users": {1: {"correct_counts": 10, "incorrect_counts": 0}}},
        2: {"global_ranking_visibility": "anonymous", "highest_count": 20, "current_count": 5, "users": {2: {"correct_counts": 8, "incorrect_counts": 2}}},
        3: {"global_ranking_visibility": "named", "highest_count": 10, "current_count": 3, "users": {3: {"correct_counts": 7, "incorrect_counts": 3}}},
    }
    monkeypatch.setattr(bot_module, "guild_data", data)
    monkeypatch.setattr(bot_module, "bot", Mock(guilds=[SimpleNamespace(id=gid) for gid in guild_ids], is_ready=lambda: True, get_guild=lambda gid: SimpleNamespace(name=f"Guild{gid}")))
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    monkeypatch.setattr(bot_module, "check_correct_channel", lambda _: asyncio.sleep(0, result=True))
    interaction = Mock(guild=SimpleNamespace(id=99))
    interaction.response.send_message = AsyncMock()

    cog = bot_module.StatsCog(bot_module.bot)
    asyncio.run(bot_module.StatsCog.serverstats.callback(cog, interaction))

    listing = interaction.response.send_message.call_args.kwargs["embed"].fields[0].value
    assert listing.count("Highest count:") == 2
    assert "Private server" in listing
    assert "Guild3" in listing
    assert "Guild1" not in listing
