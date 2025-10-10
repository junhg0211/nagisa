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
    channel_name: str = "통화방"
    message: str = "1분 남았습니다! 대화를 마무리해주세요."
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
        self.enlonged = set()

    @commands.Cog.listener()
    async def on_ready(self):
        self.periodic_task.start()

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, _, after):
        if member.bot:
            return
        if after.channel is not None \
                and isinstance(after.channel, discord.VoiceChannel) \
                and after.channel.id == self.guild_configs.get(after.channel.guild.id, GuildConfig(0)).queue_channel_id \
                and (category_id := self.guild_configs.get(member.guild.id, GuildConfig(member.guild.id)).voice_category_id) != 0 \
                and (category := member.guild.get_channel(category_id)) is not None \
                and isinstance(category, discord.CategoryChannel):
            if len(after.channel.members) >= 2:
                new_channel = await member.guild.create_voice_channel(
                    f"{self.guild_configs.get(member.guild.id, GuildConfig(member.guild.id)).channel_name} {member.name}",
                    category=category)
                for m in after.channel.members:
                    await new_channel.set_permissions(m, connect=True)
                    await m.move_to(new_channel)
                await new_channel.edit(user_limit=2)
            elif len(after.channel.members) == 1 and len(category.channels) >= 1:
                await member.move_to(random.choice(category.channels))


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
                        if isinstance(channel, discord.VoiceChannel) and len(channel.members) > 0 and channel.id not in self.enlonged:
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
                    await indicator_channel.edit(name=f"다음 매칭 시간: {next_time.strftime('%H:%M:%S')}")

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
    @describe(channel="대기실 설정할 음성 채널")
    @command(name="대기실_채널_설정", description="대기실로 사용할 음성 채널을 설정합니다.")
    async def set_queue_channel(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].queue_channel_id = channel.id
        save_config(self.guild_configs)
        await interaction.response.send_message(f"대기실 채널이 {channel.name}(으)로 설정되었습니다.")

    @has_permissions(administrator=True)
    @describe(category="통화방이 만들어질 카테고리")
    @command(name="카테고리_설정", description="통화방이 만들어질 카테고리를 설정합니다.")
    async def set_voice_category(self, interaction: discord.Interaction, category: discord.CategoryChannel):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].voice_category_id = category.id
        save_config(self.guild_configs)
        await interaction.response.send_message(f"통화방 카테고리가 {category.name}(으)로 설정되었습니다.")

    @has_permissions(administrator=True)
    @describe(name="새로 만들어질 음성 채널의 기본 이름")
    @command(name="통화방_이름_설정", description="새로 만들어질 음성 채널의 기본 이름을 설정합니다.")
    async def set_channel_name(self, interaction: discord.Interaction, name: str):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].channel_name = name
        save_config(self.guild_configs)
        await interaction.response.send_message(f"통화방 이름이 '{name}'(으)로 설정되었습니다.")

    @has_permissions(administrator=True)
    @command(name="정보", description="현재 설정된 정보를 보여줍니다.")
    async def show_config(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        config = self.guild_configs.get(guild_id, GuildConfig(guild_id))
        queue_channel = interaction.guild.get_channel(config.queue_channel_id) if config.queue_channel_id != 0 else None
        voice_category = interaction.guild.get_channel(config.voice_category_id) if config.voice_category_id != 0 else None

        embed = discord.Embed(title="현재 설정", color=discord.Color.blue())
        embed.add_field(name="대기실", value=queue_channel.mention if queue_channel else "Not Set", inline=False)
        embed.add_field(name="카테고리", value=voice_category.mention if voice_category else "Not Set", inline=False)
        embed.add_field(name="통화방 이름", value=config.channel_name, inline=False)
        embed.add_field(name="1분 안내 메시지", value=config.message, inline=False)
        embed.add_field(name="매칭 주기 (분)", value=str(config.pairing_interval), inline=False)
        indicator_channel = interaction.guild.get_channel(config.indicator_channel_id)
        if indicator_channel is not None and isinstance(indicator_channel, discord.VoiceChannel):
            embed.add_field(name="시간 표시 채널", value=(indicator_channel.name if config.indicator_channel_id != 0 and interaction.guild.get_channel(config.indicator_channel_id) else "Not Set"), inline=False)
        else:
            embed.add_field(name="시간 표시 채널", value="설정 안됨", inline=False)

        await interaction.response.send_message(embed=embed)

    @has_permissions(administrator=True)
    @describe(minutes="매칭 주기 (분 단위)")
    @command(name="매칭_주기_설정", description="매칭 주기를 분 단위로 설정합니다.")
    async def set_interval(self, interaction: discord.Interaction, minutes: int):
        if minutes < 5:
            await interaction.response.send_message("매칭 주기는 최소 5분 이상이어야 합니다.")
            return
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        self.guild_configs.setdefault(guild_id, GuildConfig(guild_id)).pairing_interval = minutes
        save_config(self.guild_configs)
        await interaction.response.send_message(f"매칭 주기가 {minutes}분으로 설정되었습니다.")

    @has_permissions(administrator=True)
    @describe(message="보낼 안내 메시지")
    @command(name="안내_메시지_설정", description="1분 전 안내 메시지를 설정합니다.")
    async def set_announcement_message(self, interaction: discord.Interaction, message: str):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].message = message
        save_config(self.guild_configs)
        await interaction.response.send_message("안내 메시지가 설정되었습니다.")

    @has_permissions(administrator=True)
    @command(name="강제매칭", description="즉시 매칭을 실행합니다.")
    async def force_pair(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        await interaction.response.defer()
        guild_id = interaction.guild.id
        self.minutes[guild_id] = 0
        await self.periodic_task()
        await interaction.edit_original_response(content="강제 매칭이 완료되었습니다.")

    @command(name="시간", description="다음 매칭까지 남은 시간을 확인합니다.")
    async def time(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.minutes:
            await interaction.response.send_message("서버에서 매칭 기능이 설정되지 않았습니다.", ephemeral=True)
            return
        time_left = 60 * self.minutes[guild_id] - (datetime.now() - self.last_run).total_seconds() + 60
        if time_left < 0:
            time_left = 0
        minutes, seconds = divmod(int(time_left), 60)
        await interaction.response.send_message(f"다음 매칭까지 남은 시간: {minutes}분 {seconds}초")

    @command(name="연장", description="현재 음성 채널에서의 체류 시간을 세션 단위로 연장합니다.")
    async def enlong(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        if interaction.channel is None or not isinstance(interaction.channel, discord.VoiceChannel):
            await interaction.response.send_message("음성 채널에서만 사용할 수 있는 명령어입니다.", ephemeral=True)
            return
        category_id = self.guild_configs.get(interaction.guild.id, GuildConfig(interaction.guild.id)).voice_category_id
        if category_id == 0 or interaction.channel.category_id != category_id:
            await interaction.response.send_message("음성 채널에서만 사용할 수 있는 명령어입니다.", ephemeral=True)
            return
        self.enlonged.add(interaction.channel.id)
        await interaction.response.send_message("현재 음성 채널에서의 체류 시간이 연장되었습니다.")

    @has_permissions(administrator=True)
    @describe(channel="시간 표시를 할 음성 채널")
    @command(name="시간_표시_채널_설정", description="시간 표시를 할 음성 채널을 설정합니다.")
    async def set_indicator_channel(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        if interaction.guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있는 명령어입니다.")
            return
        guild_id = interaction.guild.id
        if guild_id not in self.guild_configs:
            self.guild_configs[guild_id] = GuildConfig(guild_id)
        self.guild_configs[guild_id].indicator_channel_id = channel.id
        save_config(self.guild_configs)
        await interaction.response.send_message(f"시간 표시 채널이 {channel.name}(으)로 설정되었습니다.")


async def setup(bot):
    await bot.add_cog(NagisaCog(bot))
