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
from datetime import datetime, timedelta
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
        1: {"show_on_global_ranking": False},
        2: {"show_on_global_ranking": True},
        3: {},  # Existing installations without the key remain private.
    })
    client = Mock()
    client.get_guild.side_effect = lambda guild_id: type("Guild", (), {"name": "Visible Guild"})()
    monkeypatch.setattr(bot_module, "bot", client)
    return client


def test_opted_out_and_legacy_guilds_are_anonymous(ranking_state):
    assert bot_module.get_guild_display_name(1) == "Private server"
    assert bot_module.get_guild_display_name(3) == "Private server"
    ranking_state.get_guild.assert_not_called()


def test_opted_in_guild_name_is_returned(ranking_state):
    assert bot_module.get_guild_display_name(2) == "Visible Guild"


def test_opted_in_missing_guild_has_safe_fallback(ranking_state):
    ranking_state.get_guild.side_effect = None
    ranking_state.get_guild.return_value = None
    assert bot_module.get_guild_display_name(2) == "Unknown server"


def test_current_server_label_reflects_public_opt_in(ranking_state):
    assert bot_module.get_guild_display_name(1, viewer_guild_id=1) == "This server (anonymous to other servers)"
    assert bot_module.get_guild_display_name(2, viewer_guild_id=2) == "This server"


def test_new_guilds_default_to_private_ranking(monkeypatch):
    monkeypatch.setattr(bot_module, "guild_data", {})
    with patch.object(bot_module, "write_guild_data"):
        bot_module.add_guild_to_guild_data(99)
    assert bot_module.guild_data[99]["show_on_global_ranking"] is False


def test_global_opt_in_command_saves_admin_choice(monkeypatch):
    guild = Mock(id=1)
    user = Mock()
    user.guild_permissions.administrator = True
    interaction = Mock(guild=guild, user=user)
    interaction.response.send_message = AsyncMock()
    monkeypatch.setattr(bot_module, "guild_data", {1: {"show_on_global_ranking": False}})
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    with patch.object(bot_module, "write_guild_data") as write:
        cog = bot_module.SetCog(bot_module.bot)
        asyncio.run(bot_module.SetCog.set_global_ranking.callback(cog, interaction, True))
    assert bot_module.guild_data[1]["show_on_global_ranking"] is True
    write.assert_called_once()
    interaction.response.send_message.assert_called_once()


def test_global_opt_in_command_rejects_non_admin(monkeypatch):
    interaction = Mock(guild=Mock(id=1), user=Mock())
    interaction.response.send_message = AsyncMock()
    interaction.user.guild_permissions.administrator = False
    monkeypatch.setattr(bot_module, "guild_data", {1: {"show_on_global_ranking": False}})
    monkeypatch.setattr(bot_module, "check_bot_ready", lambda _: asyncio.sleep(0, result=True))
    with patch.object(bot_module, "write_guild_data") as write:
        cog = bot_module.SetCog(bot_module.bot)
        asyncio.run(bot_module.SetCog.set_global_ranking.callback(cog, interaction, True))
    assert bot_module.guild_data[1]["show_on_global_ranking"] is False
    write.assert_not_called()


def test_leaderboard_ranks_top_ten_and_hides_private_names(monkeypatch):
    guild_ids = list(range(1, 13))
    data = {gid: {"highest_count": gid, "current_count": gid, "users": {10_000 + gid: {"correct_counts": gid, "incorrect_counts": 0}}, "show_on_global_ranking": gid == 12} for gid in guild_ids}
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
    assert listing.count("Highest count:") == 10
    assert "Guild12" in listing and "Private server" in listing
    assert "This server (anonymous to other servers)" in listing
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
    source = {1: {"show_on_global_ranking": True, "previous_message": datetime(2026, 1, 2)}}
    bot_module.write_guild_data(source)
    loaded = bot_module.json.loads((tmp_path / "guild_data.json").read_text())
    assert loaded["1"]["show_on_global_ranking"] is True
    assert loaded["1"]["previous_message"] == "2026-01-02T00:00:00"
