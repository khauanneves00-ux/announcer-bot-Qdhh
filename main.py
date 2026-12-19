import asyncio, logging, os, time
import discord
from discord import app_commands
from discord.ext import tasks
import db, panel

TOKEN = os.environ.get("DISCORD_TOKEN")
if not TOKEN:
    raise SystemExit("DISCORD_TOKEN não definido. Adicione-o nas variáveis do serviço.")

class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)
    async def setup_hook(self):
        self.add_view(panel.SetupPanel())
        self.add_view(panel.LegacyPanel())
        await self.tree.sync()
        self.announcer.start()

    @tasks.loop(seconds=30)
    async def announcer(self):
        for ad in db.due_ads():
            ch = self.get_channel(ad["channel_id"])
            if ch is not None:
                try:
                    await ch.send(view=panel.announcement(ad), allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException as e:
                    logging.warning("falha ao anunciar (ad %s): %s", ad["id"], e)
            db.mark_sent(ad["id"])
    @announcer.before_loop
    async def _w(self): await self.wait_until_ready()

bot = Bot()

@bot.tree.command(name="painel", description="Abre o painel do Announcer")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def painel(i: discord.Interaction):
    if not i.user.guild_permissions.manage_guild:
        return await i.response.send_message("Você precisa de Gerenciar Servidor.", ephemeral=True)
    await i.response.send_message(view=panel.Home(i.user.id, i.guild_id, i.guild), ephemeral=True)

setup = app_commands.Group(name="setup", description="Configuração do bot", guild_only=True,
                           default_permissions=discord.Permissions(manage_guild=True))

@setup.command(name="announcer", description="Envia neste canal o painel dos assinantes")
async def setup_announcer(i: discord.Interaction):
    if not i.user.guild_permissions.manage_guild:
        return await i.response.send_message("Você precisa de Gerenciar Servidor.", ephemeral=True)
    try:
        await i.channel.send(view=panel.SetupPanel(i.guild_id))
    except discord.HTTPException:
        return await i.response.send_message("Não consegui enviar neste canal (preciso de Ver Canal e Enviar Mensagens).", ephemeral=True)
    await i.response.send_message("Painel dos assinantes enviado neste canal.", ephemeral=True)

bot.tree.add_command(setup)

@bot.tree.command(name="anunciar", description="Gerencie seus anúncios automáticos")
@app_commands.guild_only()
async def anunciar(i: discord.Interaction):
    await i.response.send_message(view=panel.Client(i.user.id, i.guild_id, i.guild), ephemeral=True)

@bot.event
async def on_ready(): print(f"Online como {bot.user}")

bot.run(TOKEN)
