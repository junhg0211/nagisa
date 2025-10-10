from discord.ext import commands, tasks
import asyncio
import discord
from dataclasses import dataclass
from json import load, dump
import random
from discord.ext.commands import has_permissions
from discord.app_commands import command, describe
from datetime import datetime, timedelta


@dataclass
class GuildConfig:
    guild_id: int
    queue_channel_id: int = 0
    voice_category_id: int = 0
    channel_name: str = "Voice Channel"
    message: str = "Pairing in 1 minute! Please be ready."
    pairing_interval: int = 7
    indicator_channel_id: int = 0


def load_config():
    try:
        with open('guild_configs.json', 'r') as f:
            data = load(f)
            return {int(k): GuildConfig(**v) for k, v in data.items()}
    except FileNotFoundError:
        return {}


def save_config(configs):
    with open('guild_configs.json', 'w') as f:
        dump({k: v.__dict__ for k, v in configs.items()}, f)


class NagisaCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.guild_configs = load_config()
        self.minutes = dict()
        self.last_run = datetime.now()
        self.enlonged = list()

    @commands.Cog.listener()
    async def on_ready(self):
        self.periodic_task.start()

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot:
            return
        if after.channel is not None and len(after.channel.members) == 2:
            category_id = self.guild_configs.get(member.guild.id, GuildConfig(member.guild.id)).voice_category_id
            if category_id != 0 and after.channel.category_id == category_id:
                category = member.guild.get_channel(category_id)
                if category and isinstance(category, discord.CategoryChannel):
                    new_channel = await member.guild.create_voice_channel(
                        f"{self.guild_configs.get(member.guild.id, GuildConfig(member.guild.id)).channel_name} {member.name}",
                        category=category)
                    for m in after.channel.members:
                        await new_channel.set_permissions(m, connect=True)
                        await m.move_to(new_channel)
                    await new_channel.edit(user_limit=2)


    @tasks.loop(minutes=1)
    async def periodic_task(self):
        self.last_run = datetime.now()

        for guild in self.bot.guilds:
            if guild.id not in self.guild_configs:
                continue
            if guild.id not in self.minutes:
                self.minutes[guild.id] = self.guild_configs[guild.id].pairing_interval
            if self.minutes[guild.id] == 1:
                tasks = list()
                queue_channel_id = self.guild_configs.get(guild.id, GuildConfig(guild.id)).queue_channel_id
                if queue_channel_id != 0:
                    queue_channel = guild.get_channel(queue_channel_id)
                    if queue_channel and len(queue_channel.members) > 0:
                        tasks.append(queue_channel.send(f"{self.guild_configs[guild.id].message}"))
                category_id = self.guild_configs.get(guild.id, GuildConfig(guild.id)).voice_category_id
                category = guild.get_channel(category_id) if category_id != 0 else None
                if category and isinstance(category, discord.CategoryChannel):
                    for channel in category.channels:
                        if isinstance(channel, discord.VoiceChannel) and len(channel.members) > 0:
                            tasks.append(channel.send(f"{self.guild_configs[guild.id].message}"))
                if tasks:
                    await asyncio.gather(*tasks)

            if self.minutes[guild.id] > 0:
                self.minutes[guild.id] -= 1
                continue
            self.minutes[guild.id] = self.guild_configs[guild.id].pairing_interval - 1

            if self.guild_configs[guild.id].indicator_channel_id != 0:
                indicator_channel = guild.get_channel(self.guild_configs[guild.id].indicator_channel_id)
                if indicator_channel and isinstance(indicator_channel, discord.VoiceChannel):
                    next_time = datetime.now() + timedelta(minutes=self.guild_configs[guild.id].pairing_interval)
                    await indicator_channel.edit(name=f"Next Pairing: {next_time.strftime('%H:%M:%S')}")

            people = list()
            guild = self.bot.get_guild(guild.id)
            if not guild:
                continue
            queue_channel_id = self.guild_configs.get(guild.id, GuildConfig(guild.id)).queue_channel_id
            if queue_channel_id == 0:
                continue
            queue_channel = guild.get_channel(queue_channel_id)
            if not queue_channel:
                self.guild_configs[guild.id].queue_channel_id = 0
                save_config(self.guild_configs)
                continue
            for member in queue_channel.members:
                if not member.bot:
                    people.append(member)

            category_id = self.guild_configs.get(guild.id, GuildConfig(guild.id)).voice_category_id
            category = guild.get_channel(category_id) if category_id != 0 else None
            if not category or not isinstance(category, discord.CategoryChannel):
                self.guild_configs[guild.id].voice_category_id = 0
                save_config(self.guild_configs)
                continue
            channels = list()
            for channel in category.channels:
                if channel.id == queue_channel.id:
                    continue
                if not isinstance(channel, discord.VoiceChannel):
                    continue
                if channel.id in self.enlonged:
                    self.enlonged.remove(channel.id)
                    continue
                for member in channel.members:
                    people.append(member)
                channels.append(channel)

            # create new voice channels for a pair
            random.shuffle(people)
            last_channel = None
            for i in range(0, len(people), 2):
                if len(people) - i == 1:
                    if last_channel:
                        await last_channel.set_permissions(people[i], connect=True)
                        await people[i].move_to(last_channel)
                    else:
                        await people[i].move_to(queue_channel)
                    break
                channel_name = f"{self.guild_configs[category.guild.id].channel_name} {people[i].name} & {people[i+1].name}"
                new_channel = await guild.create_voice_channel(channel_name, category=category)
                await new_channel.set_permissions(people[i], connect=True)
                await new_channel.set_permissions(people[i+1], connect=True)
                await people[i].move_to(new_channel)
                await people[i+1].move_to(new_channel)
                await new_channel.edit(user_limit=2)
                last_channel = new_channel

            # clean up empty channels
            tasks = list()
            for channel in channels:
                if len(channel.members) == 0:
                    tasks.append(channel.delete())
            await asyncio.gather(*tasks)

    @has_permissions(administrator=True)
    @describe(channel="The voice channel to be used as the queue")
    @command(name="set_queue_channel", description="Set the voice channel to be used as the queue")
    async def set_queue_channel(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].queue_channel_id = channel.id
        save_config(self.guild_configs)
        await interaction.response.send_message(f"Queue channel set to {channel.name}.")

    @has_permissions(administrator=True)
    @describe(category="The category under which new voice channels will be created")
    @command(name="set_voice_category", description="Set the category under which new voice channels will be created")
    async def set_voice_category(self, interaction: discord.Interaction, category: discord.CategoryChannel):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].voice_category_id = category.id
        save_config(self.guild_configs)
        await interaction.response.send_message(f"Voice category set to {category.name}.")

    @has_permissions(administrator=True)
    @describe(name="The base name for newly created voice channels")
    @command(name="set_channel_name", description="Set the base name for newly created voice channels")
    async def set_channel_name(self, interaction: discord.Interaction, name: str):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].channel_name = name
        save_config(self.guild_configs)
        await interaction.response.send_message(f"Channel name set to {name}.")

    @has_permissions(administrator=True)
    @command(name="show_config", description="Show the current configuration for this guild")
    async def show_config(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        config = self.guild_configs.get(guild_id, GuildConfig(guild_id))
        queue_channel = interaction.guild.get_channel(config.queue_channel_id) if config.queue_channel_id != 0 else None
        voice_category = interaction.guild.get_channel(config.voice_category_id) if config.voice_category_id != 0 else None

        embed = discord.Embed(title="Current Configuration", color=discord.Color.blue())
        embed.add_field(name="Queue Channel", value=queue_channel.name if queue_channel else "Not Set", inline=False)
        embed.add_field(name="Voice Category", value=voice_category.name if voice_category else "Not Set", inline=False)
        embed.add_field(name="Channel Name", value=config.channel_name, inline=False)
        embed.add_field(name="Announcement Message", value=config.message, inline=False)
        embed.add_field(name="Pairing Interval (minutes)", value=str(config.pairing_interval), inline=False)
        indicator_channel = interaction.guild.get_channel(config.indicator_channel_id)
        if indicator_channel is not None and isinstance(indicator_channel, discord.VoiceChannel):
            embed.add_field(name="Indicator Channel", value=(indicator_channel.name if config.indicator_channel_id != 0 and interaction.guild.get_channel(config.indicator_channel_id) else "Not Set"), inline=False)
        else:
            embed.add_field(name="Indicator Channel", value="Not Set", inline=False)

        await interaction.response.send_message(embed=embed)

    @has_permissions(administrator=True)
    @describe(minutes="The interval in minutes for pairing users")
    @command(name="set_interval", description="Set the interval in minutes for pairing users")
    async def set_interval(self, interaction: discord.Interaction, minutes: int):
        if minutes < 1:
            await interaction.response.send_message("Interval must be at least 1 minute.")
            return
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        self.guild_configs.setdefault(guild_id, GuildConfig(guild_id)).pairing_interval = minutes
        save_config(self.guild_configs)
        await interaction.response.send_message(f"Interval set to {minutes} minutes.")

    @has_permissions(administrator=True)
    @describe(message="The announcement message to be sent")
    @command(name="set_announcement_message", description="Set the announcement message to be sent")
    async def set_announcement_message(self, interaction: discord.Interaction, message: str):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].message = message
        save_config(self.guild_configs)
        await interaction.response.send_message("Announcement message updated.")

    @has_permissions(administrator=True)
    @command(name="force_pair", description="Force immediate pairing of users in the queue")
    async def force_pair(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        await interaction.response.defer()
        guild_id = interaction.guild.id
        self.minutes[guild_id] = 0
        await self.periodic_task()
        await interaction.edit_original_response(content="Forced pairing executed.")

    @command(name="time", description="Show the time remaining until the next pairing")
    async def time(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.minutes:
            await interaction.response.send_message("Pairing has not been set up for this guild.", ephemeral=True)
            return
        time_left = 60 * self.minutes[guild_id] - (datetime.now() - self.last_run).total_seconds() + 60
        if time_left < 0:
            time_left = 0
        minutes, seconds = divmod(int(time_left), 60)
        await interaction.response.send_message(f"Time remaining until next pairing: {minutes} minutes and {seconds} seconds.")

    @command(name="enlong", description="Extend your stay in the current voice channel by 5 minutes")
    async def enlong(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        if interaction.channel is None or not isinstance(interaction.channel, discord.VoiceChannel):
            await interaction.response.send_message("You must be in a voice channel to use this command.", ephemeral=True)
            return
        category_id = self.guild_configs.get(interaction.guild.id, GuildConfig(interaction.guild.id)).voice_category_id
        if category_id == 0 or interaction.channel.category_id != category_id:
            await interaction.response.send_message("This command can only be used in the designated voice category.", ephemeral=True)
            return
        self.enlonged.append(interaction.channel.id)
        await interaction.response.send_message("Your stay in this voice channel has been extended by a session.")

    @has_permissions(administrator=True)
    @describe(channel="The voice channel where the last time will be indicated")
    @command(name="set_indicator_channel", description="Set the voice channel where the last time will be indicated")
    async def set_indicator_channel(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a guild.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].indicator_channel_id = channel.id
        save_config(self.guild_configs)
        await interaction.response.send_message(f"Indicator channel set to {channel.name}.")


async def setup(bot):
    await bot.add_cog(NagisaCog(bot))
