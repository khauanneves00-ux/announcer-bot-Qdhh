import asyncio, time
import discord
from discord import ui
import db

EMOJI_NAMES = ("config", "ticket")
EMOJIS = {}  # preenchido no início do bot (main.Bot.load_emojis)

def fmt_date(ts): return f"<t:{int(ts)}:R>"

async def give_role(guild, uid, role_id):
    """Dá o cargo do plano. Devolve None se deu certo ou uma frase explicando o problema."""
    if not role_id: return None
    role = guild.get_role(role_id)
    if not role: return "O cargo configurado para esse plano não existe mais."
    try:
        member = guild.get_member(uid) or await guild.fetch_member(uid)
        await member.add_roles(role, reason="Plano Announcer")
    except discord.NotFound: return "A pessoa não está no servidor, então não recebeu o cargo."
    except discord.Forbidden: return "Não consegui dar o cargo: preciso de Gerenciar Cargos e do meu cargo acima do cargo do plano."
    except discord.HTTPException: return "Não consegui dar o cargo (erro do Discord)."
    return None

async def take_role(guild, uid, role_id):
    """Tira o cargo do plano, a menos que a pessoa ainda tenha outra assinatura ativa com o mesmo cargo."""
    if not role_id or db.has_active_role(guild.id, uid, role_id): return
    role = guild.get_role(role_id)
    if not role: return
    try:
        member = guild.get_member(uid) or await guild.fetch_member(uid)
        await member.remove_roles(role, reason="Plano Announcer expirado ou removido")
    except discord.HTTPException: pass

def announcement(ad) -> ui.LayoutView:
    """Anúncio de cliente enviado automaticamente: mensagem normal (sem embed/contêiner) com
    componentes V2: foto, separador, título, descrição, valor, separador, rodapé e o botão Abrir Proposta."""
    g = db.guild(ad["guild_id"])
    v = ui.LayoutView(timeout=None)
    if ad["image"]:
        v.add_item(ui.MediaGallery(discord.MediaGalleryItem(ad["image"])))
        v.add_item(ui.Separator())
    v.add_item(ui.TextDisplay(f"## {ad['title']}"))
    v.add_item(ui.TextDisplay(ad["body"]))
    price, disc = ad["price_cents"], ad["discount_cents"]
    if price:
        if disc and disc < price:
            v.add_item(ui.TextDisplay(f"-# ~~{db.brl(price)}~~ · {round((price - disc) * 100 / price)}% OFF\n## {db.brl(disc)}"))
        else:
            v.add_item(ui.TextDisplay(f"## {db.brl(price)}"))
    v.add_item(ui.Separator())
    foot = f"-# Anunciado por <@{ad['user_id']}>" + (f" · {g['footer']}" if g["footer"] else "")
    v.add_item(ui.TextDisplay(foot))
    if ad["id"] is not None:
        v.add_item(ui.ActionRow(ProposalButton(ad["id"])))
    return v

class ProposalButton(ui.DynamicItem[ui.Button], template=r"announcer:proposal:(?P<id>[0-9]+)"):
    """Botão Abrir Proposta de um anúncio. Continua funcionando depois de reiniciar o bot."""
    def __init__(self, ad_id):
        super().__init__(ui.Button(label="Abrir Proposta", style=discord.ButtonStyle.secondary, custom_id=f"announcer:proposal:{ad_id}"))
        self.ad_id = ad_id
    @classmethod
    async def from_custom_id(cls, interaction, item, match): return cls(int(match["id"]))
    async def callback(self, i: discord.Interaction):
        ad = db.one("SELECT * FROM ads WHERE id=?", self.ad_id)
        if not ad or ad["guild_id"] != i.guild_id:
            return await i.response.send_message("Esse anúncio não está mais disponível.", ephemeral=True)
        await open_deal(i, ad)

# ---- Proposta de um anúncio: ticket com valor e confirmação
def deal_view(d, stage, mention=None):
    """Mensagem do ticket em cada etapa: value (definir valor), check (conferir valor), summary (resumo)."""
    v = ui.LayoutView(timeout=None)
    if mention: v.add_item(ui.TextDisplay(mention))  # mensagem V2 não aceita texto solto: a menção vai dentro da view
    c = ui.Container(accent_colour=discord.Colour(db.guild(d["guild_id"])["color"]))
    if stage == "value":
        c.add_item(ui.TextDisplay("## Defina o valor da proposta"))
        c.add_item(ui.Separator())
        c.add_item(ui.TextDisplay(f"Anúncio: **{d['ad_title']}**\nInforme o valor que você quer propor ou cancele a solicitação (o canal será apagado)."))
        c.add_item(ui.Separator())
        c.add_item(ui.ActionRow(DealButton("setvalue", d["id"], "Definir valor"), DealButton("cancel", d["id"], "Cancelar")))
    elif stage == "check":
        c.add_item(ui.TextDisplay("## Confirmar Valor"))
        c.add_item(ui.Separator())
        c.add_item(ui.TextDisplay(f"> O valor inserido foi **{db.brl(d['value_cents'])}**, caso o valor esteja correto deseja continuar?"))
        c.add_item(ui.Separator())
        c.add_item(ui.ActionRow(DealButton("confirmvalue", d["id"], "Confirmar valor"), DealButton("editvalue", d["id"], "Editar")))
    else:
        listed = db.brl(d["ad_price_cents"]) if d["ad_price_cents"] else "Não informado"
        c.add_item(ui.TextDisplay(
            "# Informações do Anúncio\n\n"
            "> Confira os detalhes do anúncio ao qual esta proposta está vinculada:\n\n"
            f"* Anúncio: {d['ad_title']}\n* Vendedor: <@{d['seller_id']}>\n* Valor anunciado: {listed}\n\n"
            "**Informações da Proposta**\n\n"
            "> Confira os dados da oferta enviada pelo interessado:\n\n"
            f"* Comprador: <@{d['buyer_id']}>\n* Valor ofertado: {db.brl(d['value_cents'])}"))
        c.add_item(ui.Separator())
        c.add_item(ui.ActionRow(DealButton("ok", d["id"], "Confirmar"), DealButton("no", d["id"], "Cancelar")))
    v.add_item(c)
    return v

def notice(gid, title, text):
    """Aviso do ticket da proposta: embed (contêiner) com título e descrição."""
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"]))
    c.add_item(ui.TextDisplay(f"## {title}")); c.add_item(ui.Separator()); c.add_item(ui.TextDisplay(text))
    v.add_item(c)
    return v

async def open_deal(i, ad):
    """Clique em Abrir Proposta: cria o ticket privado só com quem clicou e manda a etapa de definir o valor."""
    if ad["user_id"] == i.user.id:
        return await i.response.send_message("Você não pode abrir proposta no seu próprio anúncio.", ephemeral=True)
    for d in db.open_deals(i.guild_id, ad["id"], i.user.id):
        if i.guild.get_channel(d["channel_id"]):
            return await i.response.send_message(f"Você já tem uma proposta aberta para esse anúncio: <#{d['channel_id']}>", ephemeral=True)
    g = db.guild(i.guild_id); guild = i.guild
    cat = guild.get_channel(g["ticket_category"]) if g["ticket_category"] else None
    ow = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
          i.user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
          guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True)}
    try:
        ch = await guild.create_text_channel(f"proposta-{i.user.name}"[:90], overwrites=ow,
                category=cat if isinstance(cat, discord.CategoryChannel) else None, reason="Proposta de anúncio")
    except discord.HTTPException:
        return await i.response.send_message("Não consegui criar o ticket (preciso de Gerenciar Canais).", ephemeral=True)
    d = db.deal(db.add_deal(i.guild_id, ch.id, ad, i.user.id))
    v = deal_view(d, "value", i.user.mention)
    try: await ch.send(view=v, allowed_mentions=discord.AllowedMentions(users=[i.user]))
    except discord.HTTPException:
        db.set_deal(d["id"], status="cancelled")
        try: await ch.delete(reason="Falha ao montar a proposta")
        except discord.HTTPException: pass
        return await i.response.send_message("Não consegui montar o ticket da proposta. Tente de novo.", ephemeral=True)
    await i.response.send_message(f"Ticket criado: {ch.mention}", ephemeral=True)

class ValueModal(ui.Modal, title="Valor da proposta"):
    value = ui.TextInput(label="Valor em R$ (ex: 49,90)", max_length=12)
    def __init__(self, d):
        super().__init__(); self.did = d["id"]
        if d["value_cents"]: self.value.default = f"{d['value_cents'] / 100:.2f}".replace(".", ",")
    async def on_submit(self, i):
        d = db.deal(self.did)
        if not d or d["status"] not in ("value", "check"):
            return await i.response.send_message("Essa etapa já passou.", ephemeral=True)
        cents = db.parse_money(str(self.value))
        if cents is None or cents <= 0:
            return await i.response.send_message("Valor inválido. Use um número, por exemplo 49,90.", ephemeral=True)
        edit = d["status"] == "check"  # veio do botão Editar: atualiza a embed do valor; senão, a embed de definir valor fica e outra aparece
        db.set_deal(d["id"], value_cents=cents, status="check")
        view = deal_view(db.deal(d["id"]), "check")
        if edit: await i.response.edit_message(view=view)
        else: await i.response.send_message(view=view)

async def clear_channel(ch, bot_id):
    """Apaga as mensagens do ticket. Sem Gerenciar Mensagens, apaga só as do próprio bot."""
    try: await ch.purge(limit=None)
    except discord.Forbidden:
        try: await ch.purge(limit=None, check=lambda m: m.author.id == bot_id, bulk=False)
        except discord.HTTPException: pass
    except discord.HTTPException: pass

async def drop_deal(i, d, text):
    """Cancela a proposta e apaga o canal do ticket."""
    db.set_deal(d["id"], status="cancelled")
    await i.response.send_message(view=notice(d["guild_id"], "Proposta cancelada", text))
    await asyncio.sleep(3)
    try: await i.channel.delete(reason="Proposta cancelada")
    except discord.HTTPException: pass

class DealButton(ui.DynamicItem[ui.Button], template=r"announcer:deal:(?P<act>[a-z]+):(?P<id>[0-9]+)"):
    """Botões do ticket da proposta. Continuam funcionando depois de reiniciar o bot."""
    def __init__(self, act, did, label=None, style=discord.ButtonStyle.secondary):
        super().__init__(ui.Button(label=label, style=style, custom_id=f"announcer:deal:{act}:{did}"))
        self.act, self.did = act, did
    @classmethod
    async def from_custom_id(cls, interaction, item, match): return cls(match["act"], int(match["id"]), item.label)
    async def callback(self, i: discord.Interaction):
        d = db.deal(self.did)
        if not d or d["channel_id"] != i.channel_id or d["status"] == "cancelled":
            return await i.response.send_message("Essa proposta não está mais aberta.", ephemeral=True)
        who = (d["buyer_id"], d["seller_id"]) if self.act in ("ok", "no") else (d["buyer_id"],)
        if i.user.id not in who:
            return await i.response.send_message("Só quem abriu a proposta pode usar esse botão." if len(who) == 1 else "Só quem participa da proposta pode usar esse botão.", ephemeral=True)
        stage = {"setvalue": ("value",), "cancel": ("value",), "editvalue": ("check",), "confirmvalue": ("check",),
                 "ok": ("summary",), "no": ("summary",)}.get(self.act)
        if not stage or d["status"] not in stage:
            return await i.response.send_message("Essa etapa já passou.", ephemeral=True)
        if self.act in ("setvalue", "editvalue"):
            return await i.response.send_modal(ValueModal(d))
        if self.act == "cancel":
            return await drop_deal(i, d, "A solicitação foi cancelada. O canal será apagado.")
        if self.act == "no":
            return await drop_deal(i, d, f"{i.user.mention} cancelou a proposta. O canal será apagado.")
        if self.act == "confirmvalue":
            try: seller = i.guild.get_member(d["seller_id"]) or await i.guild.fetch_member(d["seller_id"])
            except discord.HTTPException:
                return await i.response.send_message("O dono do anúncio não está mais no servidor, não consigo adicioná-lo.", ephemeral=True)
            try: await i.channel.set_permissions(seller, view_channel=True, send_messages=True)
            except discord.HTTPException:
                return await i.response.send_message("Não consegui adicionar o dono do anúncio ao ticket (o bot precisa de Gerenciar Canais e Gerenciar Cargos).", ephemeral=True)
            db.set_deal(d["id"], status="summary")
            await i.response.defer()
            await clear_channel(i.channel, i.client.user.id)  # apaga as mensagens anteriores do ticket
            await i.channel.send(view=deal_view(db.deal(d["id"]), "summary"))
            return await i.channel.send(view=notice(d["guild_id"], "Participante adicionado", f"{seller.mention} foi adicionado(a) ao ticket, vocês podem conversar sobre a proposta."),
                                        allowed_mentions=discord.AllowedMentions(users=[seller]))
        # ok: cada pessoa confirma uma vez
        done = [x for x in d["confirmed"].split(",") if x]
        if str(i.user.id) in done:
            return await i.response.send_message("Você já confirmou essa proposta.", ephemeral=True)
        done.append(str(i.user.id))
        db.set_deal(d["id"], confirmed=",".join(done))
        await i.response.send_message(view=notice(d["guild_id"], f"Confirmação {len(done)}/2", f"{i.user.mention} confirmou a proposta"),
                                      allowed_mentions=discord.AllowedMentions.none())

def btn(label, cb, style=discord.ButtonStyle.secondary, emoji=None, disabled=False):
    b = ui.Button(label=label, style=style, emoji=emoji, disabled=disabled); b.callback = cb; return b

class Owned(ui.LayoutView):
    def __init__(self, owner, gid, guild=None):
        super().__init__(timeout=300)
        self.owner, self.gid, self.bot_guild = owner, gid, guild
        self.render()
    async def interaction_check(self, i):
        if i.user.id != self.owner:
            await i.response.send_message("Esse painel é de outra pessoa.", ephemeral=True); return False
        return True
    def container(self, title, text):
        c = ui.Container(accent_colour=discord.Colour(db.guild(self.gid)["color"]))
        c.add_item(ui.TextDisplay(f"## {title}")); c.add_item(ui.TextDisplay(text)); c.add_item(ui.Separator())
        return c
    async def go(self, i, cls): await i.response.edit_message(view=cls(self.owner, self.gid, i.guild))

class Base(Owned):
    async def home(self, i): await self.go(i, Home)
    def back_row(self): return ui.ActionRow(btn("Voltar", self.home))

class Home(Base):
    """Texto simples (sem contêiner) com um botão por categoria.
    Cada botão edita esta mesma mensagem; as categorias têm botão Voltar."""
    def render(self):
        self.add_item(ui.TextDisplay("Configure o sistema de **anúncios automáticos** por meio deste painel."))
        row = ui.ActionRow()
        for label, cls, emoji in [("Configurações", Settings, "config"), ("Ticket Proposta", Ticket, "ticket"),
                                  ("Planos Announcer", Plans, None), ("Personalização", Custom, None)]:
            async def cb(i, cls=cls): await self.go(i, cls)
            row.add_item(btn(label, cb, emoji=EMOJIS.get(emoji) if emoji else None))
        self.add_item(row)

class Settings(Base):
    def render(self):
        ids = db.allowed(self.gid)
        total, on = db.count_ads(self.gid)
        lst = "\n".join(f"• <#{i}>" for i in ids) or "Nenhum canal permitido ainda."
        c = self.container("Configurações", "Canais permitidos e controle dos anúncios.")
        c.add_item(ui.TextDisplay(f"**Canais permitidos**\n{lst}"))
        c.add_item(ui.Separator())
        if total == 0: status = "Nenhum anúncio cadastrado"
        elif on == total: status = "Todos ativos"
        elif on == 0: status = "Todos desativados"
        else: status = "Parcial (alguns ativos, outros desativados)"
        c.add_item(ui.TextDisplay(f"**Status geral dos anúncios:** {status}\n• **Cadastrados:** {total}\n• **Ativos:** {on}\n• **Desativados:** {total - on}"))
        async def chans(i): await self.go(i, Channels)
        async def off(i): db.set_all_ads(self.gid, False); await self.go(i, Settings)
        async def on_(i): db.set_all_ads(self.gid, True); await self.go(i, Settings)
        async def stats(i): await self.go(i, Analytics)
        c.add_item(ui.ActionRow(btn("Configurar canais", chans),
                                btn("Desativar anúncios", off, disabled=on == 0),
                                btn("Reativar anúncios", on_, disabled=total == on),
                                btn("Análises", stats)))
        self.add_item(c); self.add_item(self.back_row())

class Analytics(Base):
    def render(self):
        a = db.analytics(self.gid)
        c = ui.Container(accent_colour=discord.Colour(db.guild(self.gid)["color"]))
        c.add_item(ui.TextDisplay("## Análises"))
        c.add_item(ui.Separator())
        c.add_item(ui.TextDisplay(f"### Visão geral\n• **Planos cadastrados:** {a['plans']}\n• **Assinaturas ativas agora:** {a['active_subs']}"))
        for label, n, total in a["periods"]:
            c.add_item(ui.Separator())
            c.add_item(ui.TextDisplay(f"### {label}\n• **Assinaturas:** {n}\n• **Vendas:** {db.brl(total)}"))
        if a["unpriced"]:
            c.add_item(ui.Separator(visible=False))
            c.add_item(ui.TextDisplay(f"-# {a['unpriced']} plano(s) sem valor definido contam como R$ 0,00."))
        self.add_item(c)
        async def back(i): await self.go(i, Settings)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

class Channels(Base):
    def render(self):
        ids = db.allowed(self.gid)
        lst = "\n".join(f"• <#{i}>" for i in ids) or "Nenhum canal permitido ainda."
        c = self.container("Configurar canais", f"Escolha no menu os canais onde os clientes podem anunciar. A seleção substitui a lista atual.\n\n**Atualmente:**\n{lst}")
        defaults = [ch for ch in (self.bot_guild.get_channel(i) for i in ids) if ch]
        sel = ui.ChannelSelect(channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                               placeholder="Selecione os canais", min_values=0, max_values=25,
                               default_values=defaults)
        async def on_sel(i):
            db.set_allowed(self.gid, [ch.id for ch in sel.values]); await self.go(i, Channels)
        sel.callback = on_sel
        c.add_item(ui.ActionRow(sel))
        self.add_item(c)
        async def back(i): await self.go(i, Settings)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

class Ticket(Base):
    def render(self):
        c = self.container("Ticket de proposta", "Clientes descrevem a proposta e abrem um canal privado com a equipe. Depois você libera o plano em Planos Announcer.")
        async def open_(i): await i.response.send_modal(ProposalModal(self.gid))
        async def setcat(i):
            if not i.channel.category:
                return await i.response.send_message("Rode /painel num canal que esteja em uma categoria.", ephemeral=True)
            db.set_guild(self.gid, ticket_category=i.channel.category.id)
            await i.response.send_message(f"Tickets irão para **{i.channel.category.name}**.", ephemeral=True)
        c.add_item(ui.ActionRow(btn("Abrir proposta", open_),
                                btn("Categoria = deste canal", setcat)))
        self.add_item(c); self.add_item(self.back_row())

class ProposalModal(ui.Modal, title="Nova proposta"):
    text = ui.TextInput(label="Sua proposta", style=discord.TextStyle.paragraph, max_length=1500)
    def __init__(self, gid, plan=None): super().__init__(); self.gid, self.plan = gid, plan
    async def on_submit(self, i):
        g = db.guild(self.gid); guild = i.guild
        cat = guild.get_channel(g["ticket_category"]) if g["ticket_category"] else None
        ow = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
              i.user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
              guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True)}
        try:
            ch = await guild.create_text_channel(f"proposta-{i.user.name}"[:90], overwrites=ow,
                    category=cat if isinstance(cat, discord.CategoryChannel) else None, reason="Ticket de proposta")
        except discord.HTTPException:
            return await i.response.send_message("Não consegui criar o ticket (preciso de Gerenciar Canais).", ephemeral=True)
        v = ui.LayoutView(timeout=None)
        c = ui.Container(accent_colour=discord.Colour(g["color"]))
        c.add_item(ui.TextDisplay(f"## Proposta de {i.user.mention}" + (f" · Plano {self.plan}" if self.plan else ""))); c.add_item(ui.Separator()); c.add_item(ui.TextDisplay(str(self.text)))
        v.add_item(c)
        await ch.send(view=v, allowed_mentions=discord.AllowedMentions.none())
        await i.response.send_message(f"Ticket criado: {ch.mention}", ephemeral=True)

# ---- Planos
class PlanModal(ui.Modal, title="Criar plano Announcer"):
    name = ui.TextInput(label="Nome do plano", max_length=40)
    price = ui.TextInput(label="Valor do plano em R$ (ex: 19,90)", max_length=12)
    interval = ui.TextInput(label="Intervalo entre anúncios (minutos)", max_length=5, default="60")
    days = ui.TextInput(label="Duração (dias)", max_length=4, default="30")
    max_ads = ui.TextInput(label="Máximo de anúncios ativos", max_length=3, default="1")
    def __init__(self, gid): super().__init__(); self.gid = gid
    async def on_submit(self, i):
        try:
            iv, d, m = int(str(self.interval)), int(str(self.days)), int(str(self.max_ads))
            assert iv >= 1 and d >= 1 and m >= 1
        except (ValueError, AssertionError):
            return await i.response.send_message("Intervalo, duração e máximo precisam ser números maiores que 0.", ephemeral=True)
        cents = db.parse_money(str(self.price))
        if cents is None or cents < 0:
            return await i.response.send_message("Valor inválido. Use um número, por exemplo 19,90.", ephemeral=True)
        if len(db.plans(self.gid)) >= 20:
            return await i.response.send_message("Limite de 20 planos.", ephemeral=True)
        db.add_plan(self.gid, str(self.name), cents, iv, d, m)
        await i.response.edit_message(view=Plans(i.user.id, self.gid, i.guild))

def plan_text(p):
    return f"**{p['name']}** · {p['price']}\n• Um anúncio a cada {p['interval_min']} min\n• {p['duration_days']} dias · até {p['max_ads']} anúncio(s) ativo(s)"

class Plans(Base):
    def render(self):
        ps = db.plans(self.gid)
        c = self.container("Planos Announcer", "Planos que seus clientes podem contratar." if ps else "Nenhum plano criado ainda. Clique em **Criar plano**.")
        for p in ps: c.add_item(ui.TextDisplay(plan_text(p) + (f"\n• Cargo: <@&{p['role_id']}>" if p["role_id"] else "")))
        async def create(i): await i.response.send_modal(PlanModal(self.gid))
        async def assign(i): await self.go(i, Assign)
        async def remove(i): await self.go(i, RemovePlan)
        async def revoke(i): await self.go(i, Revoke)
        c.add_item(ui.Separator())
        async def roles(i): await self.go(i, PlanRoles)
        c.add_item(ui.ActionRow(btn("Cargos dos planos", roles),
                                btn("Criar plano", create),
                                btn("Liberar para cliente", assign),
                                btn("Remover plano", remove),
                                btn("Revogar assinatura", revoke)))
        self.add_item(c); self.add_item(self.back_row())

class PlanRoles(Base):
    """Cargo de cada plano criado: escolhe o plano e depois o cargo."""
    plan_id = None
    def __init__(self, owner, gid, guild=None, plan_id=None):
        self.plan_id = plan_id
        super().__init__(owner, gid, guild)
    def render(self):
        ps = db.plans(self.gid)
        lines = "\n".join(f"• **{p['name']}:** " + (f"<@&{p['role_id']}>" if p["role_id"] else "sem cargo") for p in ps)
        c = self.container("Cargos dos planos", ("A pessoa recebe o cargo do plano quando ele é liberado e o perde quando a assinatura expira ou é revogada. Meu cargo precisa estar acima dos cargos dos planos.\n\n" + lines) if ps else "Nenhum plano criado ainda. Crie um em **Criar plano**.")
        if ps:
            sel = ui.Select(placeholder="Escolha o plano", options=[discord.SelectOption(label=p["name"][:100], value=str(p["id"]), default=p["id"] == self.plan_id) for p in ps])
            async def pick(i): await i.response.edit_message(view=PlanRoles(self.owner, self.gid, i.guild, int(sel.values[0])))
            sel.callback = pick
            c.add_item(ui.ActionRow(sel))
            plan = db.plan(self.plan_id) if self.plan_id else None
            if plan and plan["guild_id"] == self.gid:
                role = self.bot_guild.get_role(plan["role_id"] or 0)
                rs = ui.RoleSelect(placeholder=f"Cargo do plano {plan['name']}"[:150], min_values=0, max_values=1,
                                   default_values=[role] if role else [])
                async def setrole(i):
                    r = rs.values[0] if rs.values else None
                    if r and (r.is_default() or r.managed or r >= i.guild.me.top_role):
                        return await i.response.send_message("Não consigo dar esse cargo: escolha um cargo abaixo do meu cargo (que não seja @everyone nem de integração).", ephemeral=True)
                    db.set_plan_role(plan["id"], r.id if r else None)
                    await i.response.edit_message(view=PlanRoles(self.owner, self.gid, i.guild, plan["id"]))
                rs.callback = setrole
                c.add_item(ui.ActionRow(rs))
        self.add_item(c)
        async def back(i): await self.go(i, Plans)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

class Assign(Base):
    user = None; plan_id = None
    def render(self):
        ps = db.plans(self.gid)
        c = self.container("Liberar plano", "Escolha o cliente e o plano, depois confirme." if ps else "Crie um plano primeiro.")
        if ps:
            us = ui.UserSelect(placeholder="Cliente")
            async def u(i): self.user = us.values[0]; await i.response.defer()
            us.callback = u
            ps_sel = ui.Select(placeholder="Plano", options=[discord.SelectOption(label=p["name"], value=str(p["id"]), description=p["price"]) for p in ps])
            async def pl(i): self.plan_id = int(ps_sel.values[0]); await i.response.defer()
            ps_sel.callback = pl
            async def ok(i):
                if not self.user or not self.plan_id:
                    return await i.response.send_message("Selecione cliente e plano.", ephemeral=True)
                if self.user.bot:
                    return await i.response.send_message("Escolha uma pessoa, não um bot.", ephemeral=True)
                db.give(self.gid, self.user.id, self.plan_id)
                p = db.plan(self.plan_id)
                err = await give_role(i.guild, self.user.id, p["role_id"])
                await i.response.send_message(f"Plano liberado para {self.user.mention}. Ele já pode usar `/anunciar`." + (f"\n{err}" if err else ""), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            c.add_item(ui.ActionRow(us)); c.add_item(ui.ActionRow(ps_sel))
            c.add_item(ui.ActionRow(btn("Confirmar", ok)))
        self.add_item(c)
        async def back(i): await self.go(i, Plans)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

class RemovePlan(Base):
    def render(self):
        ps = db.plans(self.gid)
        c = self.container("Remover plano", "Remove o plano, as assinaturas e os anúncios ligados a ele." if ps else "Nenhum plano.")
        if ps:
            sel = ui.Select(placeholder="Plano a remover", options=[discord.SelectOption(label=p["name"], value=str(p["id"])) for p in ps])
            async def cb(i):
                p = db.plan(int(sel.values[0]))
                if p and p["guild_id"] == self.gid:
                    subs = db.plan_subs(p["id"]); db.del_plan(p["id"])
                    for s_ in subs: await take_role(i.guild, s_["user_id"], s_["role_id"])
                await self.go(i, Plans)
            sel.callback = cb; c.add_item(ui.ActionRow(sel))
        self.add_item(c)
        async def back(i): await self.go(i, Plans)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

class Revoke(Base):
    def render(self):
        subs = db.active_subs(self.gid)[:25]
        c = self.container("Revogar assinatura", "Remove a assinatura e os anúncios do cliente." if subs else "Nenhuma assinatura ativa.")
        if subs:
            names = {s["id"]: s for s in subs}
            sel = ui.Select(placeholder="Assinatura", options=[discord.SelectOption(label=f"{s['name']} · id {s['user_id']}", value=str(s["id"])) for s in subs])
            async def cb(i):
                if int(sel.values[0]) in names:
                    s_ = db.revoke(int(sel.values[0]))
                    if s_: await take_role(i.guild, s_["user_id"], s_["role_id"])
                await self.go(i, Plans)
            sel.callback = cb; c.add_item(ui.ActionRow(sel))
        self.add_item(c)
        async def back(i): await self.go(i, Plans)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

# ---- Personalização
class CustomModal(ui.Modal, title="Personalizar anúncios"):
    def __init__(self, gid):
        super().__init__(); self.gid = gid; g = db.guild(gid)
        self.col = ui.TextInput(label="Cor (hex, ex: #9D00FF)", default=f"#{g['color']:06X}", max_length=7)
        self.foot = ui.TextInput(label="Rodapé dos anúncios (opcional)", default=g["footer"], required=False, max_length=100)
        self.add_item(self.col); self.add_item(self.foot)
    async def on_submit(self, i):
        try: color = int(str(self.col).lstrip("#"), 16) & 0xFFFFFF
        except ValueError: return await i.response.send_message("Cor inválida.", ephemeral=True)
        db.set_guild(self.gid, color=color, footer=str(self.foot))
        await i.response.send_message("Salvo. Reabra o painel para ver a prévia.", ephemeral=True)

class Custom(Base):
    def render(self):
        c = self.container("Personalização", "Visual aplicado a todos os anúncios. Prévia:")
        self.add_item(c)
        prev = announcement({"guild_id": self.gid, "user_id": self.owner, "title": "Produto de exemplo", "body": "Assim aparece o anúncio de um cliente.", "image": None, "id": None, "price_cents": 4990, "discount_cents": 3990})
        for it in prev.children: self.add_item(it)
        async def edit(i): await i.response.send_modal(CustomModal(self.gid))
        c.add_item(ui.ActionRow(btn("Editar visual", edit)))
        self.add_item(self.back_row())

# ================= CLIENTE =================
def new_ad_block(gid, uid):
    """Devolve (assinatura, None) se a pessoa pode cadastrar outro anúncio, ou (None, aviso)."""
    sub = db.active_sub(gid, uid)
    if not sub: return None, NO_PLAN
    if len(db.ads_of(gid, uid)) >= sub["max_ads"]:
        return None, "Você atingiu o limite de anúncios do plano. Remova um em Configurar para cadastrar outro."
    if not db.allowed(gid): return None, "Nenhum canal foi liberado pela equipe ainda."
    return sub, None

async def create_ad(i, draft, ch):
    """Cria o anúncio no canal escolhido. Devolve a frase de resultado."""
    sub, why = new_ad_block(i.guild_id, i.user.id)
    if not sub: return why
    if ch not in db.allowed(i.guild_id): return "Esse canal não é mais permitido."
    db.add_ad(i.guild_id, i.user.id, sub["id"], ch, draft["title"], draft["body"], draft["image"], draft["price"], draft["discount"])
    return f"Anúncio criado. Ele será publicado em <#{ch}> a cada {sub['interval_min']} min."

class AdModal(ui.Modal, title="Novo anúncio"):
    t = ui.TextInput(label="Título do anúncio", max_length=100)
    b = ui.TextInput(label="Descrição do anúncio", style=discord.TextStyle.paragraph, max_length=1500)
    img = ui.TextInput(label="Foto do anúncio (link da imagem, opcional)", required=False, max_length=400)
    price = ui.TextInput(label="Valor do anúncio em R$ (ex: 49,90)", max_length=12)
    disc = ui.TextInput(label="Valor com desconto em R$ (opcional)", required=False, max_length=12)
    def __init__(self, gid): super().__init__(); self.gid = gid
    async def on_submit(self, i):
        img = str(self.img).strip() or None
        if img and not img.startswith(("http://", "https://")):
            return await i.response.send_message("A foto precisa ser um link http(s) de imagem.", ephemeral=True)
        price = db.parse_money(str(self.price))
        if price is None or price <= 0:
            return await i.response.send_message("Valor inválido. Use um número, por exemplo 49,90.", ephemeral=True)
        disc = None
        if str(self.disc).strip():
            disc = db.parse_money(str(self.disc))
            if disc is None or disc <= 0 or disc >= price:
                return await i.response.send_message("O valor com desconto precisa ser um número menor que o valor do anúncio.", ephemeral=True)
        sub, why = new_ad_block(self.gid, i.user.id)
        if not sub: return await i.response.send_message(why, ephemeral=True)
        draft = {"title": str(self.t), "body": str(self.b), "image": img, "price": price, "discount": disc}
        chans = [ch for ch in (i.guild.get_channel(c) for c in db.allowed(self.gid)) if ch][:25]
        if len(chans) == 1:
            return await i.response.send_message(await create_ad(i, draft, chans[0].id), ephemeral=True)
        await i.response.send_message(view=AdChannel(i.user.id, self.gid, i.guild, draft), ephemeral=True)

class AdChannel(Owned):
    """Último passo do cadastro: escolher o canal onde o anúncio será publicado."""
    def __init__(self, owner, gid, guild=None, draft=None):
        self.draft = draft
        super().__init__(owner, gid, guild)
    def render(self):
        chans = [ch for ch in (self.bot_guild.get_channel(c) for c in db.allowed(self.gid)) if ch][:25]
        c = self.container("Canal do anúncio", "Escolha o canal onde o anúncio será publicado.")
        sel = ui.Select(placeholder="Escolha o canal", options=[discord.SelectOption(label=f"#{ch.name}", value=str(ch.id)) for ch in chans])
        async def pick(i):
            msg = await create_ad(i, self.draft, int(sel.values[0]))
            v, _ = _simple(self.gid, "Anúncio", msg)
            await i.response.edit_message(view=v)
        sel.callback = pick
        c.add_item(ui.ActionRow(sel)); self.add_item(c)

class Client(Owned):
    def render(self):
        sub = db.active_sub(self.gid, self.owner)
        if not sub:
            c = self.container("Anunciar", "Você não tem um plano ativo. Abra um **Ticket de proposta** com a equipe para contratar.")
            self.add_item(c); return
        ads = db.ads_of(self.gid, self.owner)
        c = self.container("Seus anúncios", f"**Plano:** {sub['name']} · expira {fmt_date(sub['expires_at'])}\n**Anúncios:** {len(ads)}/{sub['max_ads']} · publicados a cada {sub['interval_min']} min")
        for a in ads: c.add_item(ui.TextDisplay(f"• **{a['title']}** em <#{a['channel_id']}>" + ("" if a["active"] else " · desativado pela equipe")))
        sub_ok, why = new_ad_block(self.gid, self.owner)
        async def new(i):
            _, why = new_ad_block(i.guild_id, i.user.id)
            if why: return await i.response.send_message(why, ephemeral=True)
            await i.response.send_modal(AdModal(self.gid))
        row = [btn("Novo anúncio", new, disabled=sub_ok is None)]
        if sub_ok is None: c.add_item(ui.TextDisplay(why))
        if ads:
            async def rm(i): await self.go(i, ClientRemove)
            row.append(btn("Remover anúncio", rm))
        if row: c.add_item(ui.ActionRow(*row))
        self.add_item(c)

class ClientRemove(Owned):
    def render(self):
        ads = db.ads_of(self.gid, self.owner)[:25]
        c = self.container("Remover anúncio", "Escolha o anúncio." if ads else "Você não tem anúncios.")
        if ads:
            sel = ui.Select(placeholder="Anúncio", options=[discord.SelectOption(label=a["title"][:90], value=str(a["id"])) for a in ads])
            async def cb(i): db.del_ad(int(sel.values[0]), self.owner); await self.go(i, Client)
            sel.callback = cb; c.add_item(ui.ActionRow(sel))
        self.add_item(c)
        async def back(i): await self.go(i, Client)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

# ================= PAINEL PÚBLICO DOS ASSINANTES (/setup announcer) =================
DEFAULT_COLOR = 10289407  # roxo #9D00FF

def _simple(gid, title, text):
    v = ui.LayoutView(timeout=300)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"]))
    c.add_item(ui.TextDisplay(f"## {title}")); c.add_item(ui.Separator()); c.add_item(ui.TextDisplay(text))
    v.add_item(c)
    return v, c

NO_PLAN = "Você não tem um plano ativo. Veja os planos e assine o seu para anunciar."

async def no_plan(i: discord.Interaction):
    """Mensagem simples (sem embed nem título), só para quem clicou."""
    await i.response.send_message(NO_PLAN, ephemeral=True)

async def sub_status(i: discord.Interaction):
    sub = db.active_sub(i.guild_id, i.user.id)
    if not sub: return await no_plan(i)
    used = len(db.ads_of(i.guild_id, i.user.id))
    text = (f"**Plano:** {sub['name']}\n• **Expira:** {fmt_date(sub['expires_at'])}\n"
            f"• **Anúncios:** {used}/{sub['max_ads']}\n• **Publicação:** a cada {sub['interval_min']} min")
    v, _ = _simple(i.guild_id, "Minha assinatura", text)
    await i.response.send_message(view=v, ephemeral=True)

async def register(i: discord.Interaction):
    """Cadastrar: abre direto o formulário do anúncio."""
    sub, why = new_ad_block(i.guild_id, i.user.id)
    if not sub: return await i.response.send_message(why, ephemeral=True)
    await i.response.send_modal(AdModal(i.guild_id))

async def my_ads(i: discord.Interaction):
    if not db.active_sub(i.guild_id, i.user.id): return await no_plan(i)
    await i.response.send_message(view=Client(i.user.id, i.guild_id, i.guild), ephemeral=True)

async def faq(i: discord.Interaction):
    """FAQ: só quem clicou vê (mensagem efêmera)."""
    text = ("**Como funciona?**\nVocê assina um plano, cadastra seu anúncio e o bot o publica sozinho no canal escolhido, "
            "no intervalo do plano.\n\n"
            "**Como contrato?**\nEm **Planos Announcer**, clique em Assinar no plano desejado e abra uma proposta. A equipe libera o plano para você.\n\n"
            "**Como cadastro meu anúncio?**\nDepois de liberado, use **Configurar** e clique em Novo anúncio.\n\n"
            "**Como altero ou removo um anúncio?**\nTambém em **Configurar**.")
    v, _ = _simple(i.guild_id, "FAQ - Announcer Automatic", text)
    await i.response.send_message(view=v, ephemeral=True)

class PlanButton(ui.DynamicItem[ui.Button], template=r"announcer:plan:(?P<id>[0-9]+)"):
    """Botão Assinar de um plano. Um por plano criado; continua funcionando depois de reiniciar o bot."""
    def __init__(self, plan_id, label="Assinar"):
        super().__init__(ui.Button(label=label, style=discord.ButtonStyle.secondary, custom_id=f"announcer:plan:{plan_id}"))
        self.plan_id = plan_id
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), item.label)
    async def callback(self, i: discord.Interaction):
        p = db.plan(self.plan_id)
        if not p or p["guild_id"] != i.guild_id:
            return await i.response.send_message("Esse plano não está mais disponível.", ephemeral=True)
        await i.response.send_modal(ProposalModal(i.guild_id, p["name"]))

async def hire(i: discord.Interaction):
    """Planos Announcer: só quem clicou vê (mensagem efêmera)."""
    ps = db.plans(i.guild_id)
    v = ui.LayoutView(timeout=300)
    c = ui.Container(accent_colour=discord.Colour(db.guild(i.guild_id)["color"]))
    c.add_item(ui.TextDisplay("## Planos Announcer"))
    c.add_item(ui.Separator())
    c.add_item(ui.TextDisplay("\n\n".join(plan_text(p) for p in ps) if ps else "Nenhum plano disponível no momento."))
    if ps:
        c.add_item(ui.Separator())
        sel = ui.Select(placeholder="Escolha o plano para assinar", options=[discord.SelectOption(label=p["name"][:100], value=str(p["id"]), description=p["price"]) for p in ps[:25]])
        async def pick(j): await j.response.send_modal(ProposalModal(j.guild_id, db.plan(int(sel.values[0]))["name"]))
        sel.callback = pick
        c.add_item(ui.ActionRow(sel))
    v.add_item(c)
    await i.response.send_message(view=v, ephemeral=True)

def _panel(gid, title, intro, sections):
    """Painel persistente: título e introdução, depois uma seção por botão
    (descrição com o botão logo abaixo), separadas por linhas."""
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"] if gid else DEFAULT_COLOR))
    c.add_item(ui.TextDisplay(f"## {title}"))
    c.add_item(ui.TextDisplay(intro))
    for label, cid, cb, desc in sections:
        c.add_item(ui.Separator())
        b = ui.Button(label=label, style=discord.ButtonStyle.secondary, custom_id=cid)
        b.callback = cb
        c.add_item(ui.TextDisplay(desc))
        c.add_item(ui.ActionRow(b))
    v.add_item(c)
    return v

def PlanPanel(plan, gid=None):
    """Embed persistente de um plano criado: título, descrição e botão Assinar."""
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"] if gid else DEFAULT_COLOR))
    c.add_item(ui.TextDisplay(f"## Plano {plan['name']}"))
    c.add_item(ui.Separator())
    c.add_item(ui.TextDisplay(plan_text(plan)))
    c.add_item(ui.Separator())
    c.add_item(ui.ActionRow(PlanButton(plan["id"], f"Assinar {plan['name']}"[:80])))
    v.add_item(c)
    return v

def PlansHeader(gid=None):
    """Embed de título dos planos, enviada antes das embeds de cada plano (sem botões)."""
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"] if gid else DEFAULT_COLOR))
    c.add_item(ui.TextDisplay("## Planos Announcer"))
    c.add_item(ui.Separator())
    c.add_item(ui.TextDisplay("Escolha o plano ideal para divulgar o seu produto com anúncios automáticos. "
                              "Clique em **Assinar** no plano desejado para abrir uma proposta com a equipe."))
    v.add_item(c)
    return v

def FaqPanel(gid=None):
    """Última embed do /setup planos: descrição curta e botão FAQ."""
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"] if gid else DEFAULT_COLOR))
    c.add_item(ui.TextDisplay("## FAQ - Announcer Automatic"))
    c.add_item(ui.Separator())
    c.add_item(ui.TextDisplay("Ficou com alguma dúvida? Veja as respostas para as perguntas mais comuns sobre os planos e os anúncios."))
    c.add_item(ui.Separator())
    b = ui.Button(label="FAQ", style=discord.ButtonStyle.secondary, custom_id="announcer:faq")
    b.callback = faq
    c.add_item(ui.ActionRow(b))
    v.add_item(c)
    return v

def PlansPanels(gid):
    """Uma embed para cada plano criado no servidor."""
    return [PlanPanel(p, gid) for p in db.plans(gid)]

def InfoPanel(gid=None):
    """Painel 1: o que é o Announcer, com seções de Planos e FAQ."""
    return _panel(gid, "Announcer",
        "O **Announcer** divulga o seu produto automaticamente.\n"
        "• Você assina um plano e cadastra o seu anúncio.\n"
        "• O bot publica o anúncio sozinho no canal escolhido, no intervalo do plano.\n"
        "• Você acompanha, altera e remove seus anúncios quando quiser.",
        [("Planos Announcer", "announcer:hire", hire,
          "**Planos Announcer**\nVeja os planos disponíveis e assine o seu."),
         ("FAQ", "announcer:faq", faq,
          "**FAQ**\nEntenda como funcionam os planos e os anúncios.")])

def ManagePanel(gid=None):
    """Painel de cadastrar e configurar announcers, com os dois botões lado a lado."""
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"] if gid else DEFAULT_COLOR))
    c.add_item(ui.TextDisplay("## Configurar Announcers"))
    c.add_item(ui.Separator())
    c.add_item(ui.TextDisplay("Gerencie os seus anúncios por aqui.\n"
        "• **Cadastrar:** crie um novo anúncio (precisa de um plano ativo).\n"
        "• **Configurar:** veja, crie e remova os anúncios que você já tem."))
    c.add_item(ui.Separator())
    row = ui.ActionRow()
    for label, cid, cb in [("Cadastrar", "announcer:register", register),
                           ("Configurar", "announcer:ads", my_ads)]:
        b = ui.Button(label=label, style=discord.ButtonStyle.secondary, custom_id=cid)
        b.callback = cb; row.add_item(b)
    c.add_item(row)
    v.add_item(c)
    return v

class LegacyPanel(ui.LayoutView):
    """Atende os botões de painéis enviados em versões anteriores (custom_id antigos)."""
    def __init__(self):
        super().__init__(timeout=None)
        r1 = ui.ActionRow()
        for label, cid, cb in [("Minha assinatura", "announcer:sub", sub_status),
                               ("Cadastrar Announcer", "announcer:register", register)]:
            b = ui.Button(label=label, custom_id=cid); b.callback = cb; r1.add_item(b)
        r2 = ui.ActionRow()
        for key in ("basic", "plus", "premium"):  # botões Assinar das embeds antigas, que eram por nome
            async def cb(i, key=key):
                p = next((p for p in db.plans(i.guild_id) if key in p["name"].lower()), None)
                if not p: return await i.response.send_message("Esse plano não está mais disponível.", ephemeral=True)
                await i.response.send_modal(ProposalModal(i.guild_id, p["name"]))
            b = ui.Button(label=f"Assinar {key}", custom_id=f"announcer:plan:{key}"); b.callback = cb; r2.add_item(b)
        self.add_item(r1); self.add_item(r2)
