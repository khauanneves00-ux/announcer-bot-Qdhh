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
    async def load_emojis(self):
        """Garante os emojis do aplicativo (assets/emojis/*.png) e os disponibiliza em panel.EMOJIS."""
        try:
            have = {e.name: e for e in await self.fetch_application_emojis()}
            for name in panel.EMOJI_NAMES:
                e = have.get(name)
                if e is None:
                    with open(os.path.join(os.path.dirname(__file__), "assets", "emojis", f"{name}.png"), "rb") as f:
                        e = await self.create_application_emoji(name=name, image=f.read())
                panel.EMOJIS[name] = discord.PartialEmoji(name=e.name, id=e.id, animated=e.animated)
        except Exception as e:  # sem emoji o painel continua funcionando
            logging.warning("emojis do aplicativo indisponíveis: %s", e)

    async def setup_hook(self):
        await self.load_emojis()
        self.add_view(panel.InfoPanel())  # só atende mensagens antigas
        self.add_view(panel.ManagePanel())
        self.add_view(panel.FaqPanel())
        self.add_dynamic_items(panel.PlanButton, panel.ProposalButton, panel.DealButton)
        self.add_view(panel.LegacyPanel())
        await self.tree.sync()
        self.announcer.start()
        self.expire_roles.start()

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

    @tasks.loop(minutes=1)
    async def expire_roles(self):
        """Tira o cargo de quem teve a assinatura expirada."""
        for s in db.expired_role_subs():
            guild = self.get_guild(s["guild_id"])
            if guild: await panel.take_role(guild, s["user_id"], s["role_id"])
            db.clear_sub_role(s["id"])
    @expire_roles.before_loop
    async def _w2(self): await self.wait_until_ready()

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

async def send_panels(i, views, ok):
    if not i.user.guild_permissions.manage_guild:
        return await i.response.send_message("Você precisa de Gerenciar Servidor.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    try:
        for v in views: await i.channel.send(view=v)
    except discord.HTTPException:
        return await i.followup.send("Não consegui enviar neste canal (preciso de Ver Canal e Enviar Mensagens).", ephemeral=True)
    await i.followup.send(ok, ephemeral=True)

@setup.command(name="announcer", description="Envia neste canal o painel de cadastrar e configurar announcers")
async def setup_announcer(i: discord.Interaction):
    await send_panels(i, [panel.ManagePanel(i.guild_id)], "Painel de announcers enviado neste canal.")

@setup.command(name="planos", description="Envia neste canal as embeds de assinatura dos planos")
async def setup_planos(i: discord.Interaction):
    if i.user.guild_permissions.manage_guild and not db.plans(i.guild_id):
        return await i.response.send_message("Crie os planos primeiro em `/painel`, em Planos Announcer, no botão Criar plano.", ephemeral=True)
    await send_panels(i, [panel.PlansHeader(i.guild_id)] + panel.PlansPanels(i.guild_id) + [panel.FaqPanel(i.guild_id)], "Embeds dos planos enviadas neste canal.")

bot.tree.add_command(setup)

@bot.tree.command(name="anunciar", description="Gerencie seus anúncios automáticos")
@app_commands.guild_only()
async def anunciar(i: discord.Interaction):
    if not db.active_sub(i.guild_id, i.user.id): return await panel.no_plan(i)
    await i.response.send_message(view=panel.Client(i.user.id, i.guild_id, i.guild), ephemeral=True)

@bot.event
async def on_ready(): print(f"Online como {bot.user}")

bot.run(TOKEN)
