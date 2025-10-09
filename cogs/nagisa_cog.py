from discord.ext import commands, tasks
import discord
from dataclasses import dataclass
from json import load, dump
import random
from discord.ext.commands import has_permissions
from discord.app_commands import command, describe


@dataclass
class GuildConfig:
    guild_id: int
    queue_channel_id: int = 0
    voice_category_id: int = 0
    channel_name: str = "Voice Channel"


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
        self.channels = dict()
        self.periodic_task.start()

    @tasks.loop(minutes=10)
    async def periodic_task(self):
        for guild in self.bot.guilds:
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

            for channel in self.channels.get(guild.id, []):
                for member in channel.members:
                    people.append(member)
                    await member.move_to(queue_channel)

                try:
                    await channel.delete()
                except discord.Forbidden:
                    pass
                except discord.HTTPException:
                    pass
                self.channels[guild.id].remove(channel)

            # create new voice channels for a pair
            random.shuffle(people)
            category_id = self.guild_configs.get(guild.id, GuildConfig(guild.id)).voice_category_id
            category = guild.get_channel(category_id) if category_id != 0 else None
            self.channels[guild.id] = list()
            for i in range(0, len(people) - 1, 2):
                if len(people) - i == 1:
                    await people[i].move_to(queue_channel)

                channel_name = f"Voice Channel {people[i].name} & {people[i+1].name}"
                new_channel = await guild.create_voice_channel(channel_name, category=category)
                self.channels[guild.id].append(new_channel)
                await new_channel.set_permissions(people[i], connect=True)
                await new_channel.set_permissions(people[i+1], connect=True)
                await people[i].move_to(new_channel)
                await people[i+1].move_to(new_channel)
                await new_channel.edit(user_limit=2)

        print("Periodic task completed.")

    @has_permissions(administrator=True)
    @describe(channel="The voice channel to be used as the queue")
    @command(name="set_queue_channel", description="Set the voice channel to be used as the queue")
    async def set_queue_channel(self, ctx, channel: discord.VoiceChannel):
        guild_id = ctx.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].queue_channel_id = channel.id
        save_config(self.guild_configs)
        await ctx.response.send(f"Queue channel set to {channel.name}.")
        save_config(self.guild_configs)

    @has_permissions(administrator=True)
    @describe(category="The category under which new voice channels will be created")
    @command(name="set_voice_category", description="Set the category under which new voice channels will be created")
    async def set_voice_category(self, ctx, category: discord.CategoryChannel):
        guild_id = ctx.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].voice_category_id = category.id
        save_config(self.guild_configs)
        await ctx.response.send(f"Voice category set to {category.name}.")
        save_config(self.guild_configs)

    @has_permissions(administrator=True)
    @describe(name="The base name for newly created voice channels")
    @command(name="set_channel_name", description="Set the base name for newly created voice channels")
    async def set_channel_name(self, ctx, *, name: str):
        guild_id = ctx.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].channel_name = name
        await ctx.response.send(f"Channel name set to {name}.")
        save_config(self.guild_configs)

    @has_permissions(administrator=True)
    @command(name="show_config", description="Show the current configuration for this guild")
    async def show_config(self, ctx):
        guild_id = ctx.guild.id
        config = self.guild_configs.get(guild_id, GuildConfig(guild_id))
        queue_channel = ctx.guild.get_channel(config.queue_channel_id) if config.queue_channel_id != 0 else None
        voice_category = ctx.guild.get_channel(config.voice_category_id) if config.voice_category_id != 0 else None

        embed = discord.Embed(title="Current Configuration", color=discord.Color.blue())
        embed.add_field(name="Queue Channel", value=queue_channel.name if queue_channel else "Not Set", inline=False)
        embed.add_field(name="Voice Category", value=voice_category.name if voice_category else "Not Set", inline=False)
        embed.add_field(name="Channel Name", value=config.channel_name, inline=False)

        await ctx.response.send(embed=embed)

async def setup(bot):
    await bot.add_cog(NagisaCog(bot))
