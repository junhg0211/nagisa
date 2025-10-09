import discord
from discord.ext.commands import Bot
import dotenv
import os

dotenv.load_dotenv()
intents = discord.Intents.default()
bot = Bot(command_prefix="!", intents=intents)

async def main():
    await bot.load_extension("cogs.nagisa_cog")
    print("Cog loaded successfully.")

    token = os.getenv("BOT_TOKEN")
    if token is None:
        raise ValueError("BOT_TOKEN environment variable not set")
    await bot.start(token)


@bot.event
async def on_ready():
    await bot.tree.sync()

    print(f'Connected to {len(bot.guilds)} guild(s):')
    for guild in bot.guilds:
        print(f'- {guild.name} (id: {guild.id})')
    print(f'Bot is ready. Logged in as {bot.user}')


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
