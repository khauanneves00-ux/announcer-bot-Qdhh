import time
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
    """Anúncio de cliente enviado automaticamente (Components V2)."""
    g = db.guild(ad["guild_id"])
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(g["color"]))
    c.add_item(ui.TextDisplay(f"## {ad['title']}"))
    c.add_item(ui.Separator())
    c.add_item(ui.TextDisplay(ad["body"]))
    if ad["image"]:
        c.add_item(ui.MediaGallery(discord.MediaGalleryItem(ad["image"])))
    c.add_item(ui.Separator(visible=False))
    foot = f"-# Anunciado por <@{ad['user_id']}>" + (f" · {g['footer']}" if g["footer"] else "")
    c.add_item(ui.TextDisplay(foot))
    v.add_item(c)
    return v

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
        await i.response.send_message(f"Plano **{self.name}** criado. Reabra Planos Announcer para ver.", ephemeral=True)

def plan_text(p):
    return f"**{p['name']}** · {p['price']}\n• Um anúncio a cada {p['interval_min']} min\n• {p['duration_days']} dias · até {p['max_ads']} anúncio(s) ativo(s)"

class Plans(Base):
    def render(self):
        ps = db.plans(self.gid)
        c = self.container("Planos Announcer", "Planos que seus clientes podem contratar." if ps else "Nenhum plano criado ainda. Clique em **Criar plano**.")
        for p in ps: c.add_item(ui.TextDisplay(plan_text(p)))
        async def create(i): await i.response.send_modal(PlanModal(self.gid))
        async def assign(i): await self.go(i, Assign)
        async def remove(i): await self.go(i, RemovePlan)
        c.add_item(ui.Separator())
        async def tiers(i): await self.go(i, PlanTiers)
        c.add_item(ui.ActionRow(btn("Basic, Plus e Premium", tiers),
                                btn("Criar plano", create),
                                btn("Liberar para cliente", assign),
                                btn("Remover plano", remove)))
        subs = db.active_subs(self.gid)[:10]
        if subs:
            c.add_item(ui.TextDisplay("**Clientes ativos**\n" + "\n".join(f"• <@{s['user_id']}> · {s['name']} · expira {fmt_date(s['expires_at'])}" for s in subs)))
            async def revoke(i): await self.go(i, Revoke)
            c.add_item(ui.ActionRow(btn("Revogar assinatura", revoke)))
        self.add_item(c); self.add_item(self.back_row())

class TierModal(ui.Modal):
    """Cria ou edita o plano Basic, Plus ou Premium."""
    def __init__(self, gid, key, label):
        super().__init__(title=f"Plano {label}")
        self.gid, self.key, self.label = gid, key, label
        p = db.tier_plan(gid, key)
        self.price = ui.TextInput(label="Valor da assinatura em R$ (ex: 19,90)", max_length=12,
                                  default=f"{p['price_cents'] / 100:.2f}".replace(".", ",") if p else "")
        self.days = ui.TextInput(label="Duração da assinatura (dias)", max_length=4, default=str(p["duration_days"]) if p else "30")
        self.interval = ui.TextInput(label="Intervalo entre anúncios (minutos)", max_length=5, default=str(p["interval_min"]) if p else "60")
        self.max_ads = ui.TextInput(label="Máximo de anúncios ativos", max_length=3, default=str(p["max_ads"]) if p else "1")
        for it in (self.price, self.days, self.interval, self.max_ads): self.add_item(it)
    async def on_submit(self, i):
        try:
            d, iv, m = int(str(self.days)), int(str(self.interval)), int(str(self.max_ads))
            assert d >= 1 and iv >= 1 and m >= 1
        except (ValueError, AssertionError):
            return await i.response.send_message("Duração, intervalo e máximo precisam ser números maiores que 0.", ephemeral=True)
        cents = db.parse_money(str(self.price))
        if cents is None or cents < 0:
            return await i.response.send_message("Valor inválido. Use um número, por exemplo 19,90.", ephemeral=True)
        db.save_tier_plan(self.gid, self.key, self.label, cents, iv, d, m)
        await i.response.edit_message(view=PlanTiers(i.user.id, self.gid, i.guild))

class PlanTiers(Base):
    def render(self):
        c = self.container("Planos Basic, Plus e Premium", "Crie e edite cada plano: valor, duração da assinatura, intervalo entre anúncios, máximo de anúncios e o cargo que a pessoa recebe.")
        for key, label, _ in TIERS:
            p = db.tier_plan(self.gid, key); role = db.tier_role(self.gid, key)
            c.add_item(ui.Separator())
            info = (f"• **Valor:** {p['price']}\n• **Duração:** {p['duration_days']} dias\n"
                    f"• **Anúncios:** até {p['max_ads']}, um a cada {p['interval_min']} min" if p else "Ainda não criado.")
            c.add_item(ui.TextDisplay(f"### {label}\n{info}\n• **Cargo:** " + (f"<@&{role}>" if role else "não definido")))
        row = ui.ActionRow()
        for key, label, _ in TIERS:
            async def cb(i, key=key, label=label): await i.response.send_modal(TierModal(self.gid, key, label))
            row.add_item(btn(("Editar " if db.tier_plan(self.gid, key) else "Criar ") + label, cb))
        c.add_item(ui.Separator()); c.add_item(row)
        async def roles(i): await self.go(i, TierRoles)
        c.add_item(ui.ActionRow(btn("Cargos dos planos", roles)))
        self.add_item(c)
        async def back(i): await self.go(i, Plans)
        self.add_item(ui.ActionRow(btn("Voltar", back)))

class TierRoles(Base):
    def render(self):
        c = self.container("Cargos dos planos", "Escolha o cargo de cada plano. A pessoa recebe o cargo quando o plano é liberado e o perde quando a assinatura expira ou é revogada. Meu cargo precisa estar acima desses cargos.")
        for key, label, _ in TIERS:
            role = self.bot_guild.get_role(db.tier_role(self.gid, key) or 0)
            sel = ui.RoleSelect(placeholder=f"Cargo do plano {label}", min_values=0, max_values=1,
                                default_values=[role] if role else [])
            async def cb(i, key=key, sel=sel):
                r = sel.values[0] if sel.values else None
                if r and (r.is_default() or r.managed or r >= i.guild.me.top_role):
                    return await i.response.send_message("Não consigo dar esse cargo: escolha um cargo abaixo do meu cargo (que não seja @everyone nem de integração).", ephemeral=True)
                db.set_tier_role(self.gid, key, r.id if r else None); await self.go(i, TierRoles)
            sel.callback = cb
            c.add_item(ui.Separator()); c.add_item(ui.TextDisplay(f"**{label}**")); c.add_item(ui.ActionRow(sel))
        self.add_item(c)
        async def back(i): await self.go(i, PlanTiers)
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
                err = await give_role(i.guild, self.user.id, db.tier_role(self.gid, db.tier_of(p["name"])))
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
        prev = announcement({"guild_id": self.gid, "user_id": self.owner, "title": "Produto de exemplo", "body": "Assim aparece o anúncio de um cliente.", "image": None})
        for it in prev.children: self.add_item(it)
        async def edit(i): await i.response.send_modal(CustomModal(self.gid))
        c.add_item(ui.ActionRow(btn("Editar visual", edit)))
        self.add_item(self.back_row())

# ================= CLIENTE =================
class AdModal(ui.Modal, title="Novo anúncio"):
    t = ui.TextInput(label="Título do produto", max_length=100)
    b = ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, max_length=1500)
    img = ui.TextInput(label="URL da imagem (opcional)", required=False, max_length=400)
    def __init__(self, gid, ch, sub): super().__init__(); self.gid, self.ch, self.sub = gid, ch, sub
    async def on_submit(self, i):
        img = str(self.img).strip() or None
        if img and not img.startswith(("http://", "https://")):
            return await i.response.send_message("A imagem precisa ser uma URL http(s).", ephemeral=True)
        sub = db.active_sub(self.gid, i.user.id)
        if not sub: return await i.response.send_message("Sua assinatura expirou.", ephemeral=True)
        if len(db.ads_of(self.gid, i.user.id)) >= sub["max_ads"]:
            return await i.response.send_message("Você atingiu o limite de anúncios do plano.", ephemeral=True)
        if self.ch not in db.allowed(self.gid):
            return await i.response.send_message("Esse canal não é mais permitido.", ephemeral=True)
        db.add_ad(self.gid, i.user.id, sub["id"], self.ch, str(self.t), str(self.b), img)
        await i.response.send_message(f"Anúncio criado. Ele será publicado em <#{self.ch}> a cada {sub['interval_min']} min.", ephemeral=True)

class Client(Owned):
    channel = None
    def render(self):
        sub = db.active_sub(self.gid, self.owner)
        if not sub:
            c = self.container("Anunciar", "Você não tem um plano ativo. Abra um **Ticket de proposta** com a equipe para contratar.")
            self.add_item(c); return
        ads = db.ads_of(self.gid, self.owner)
        c = self.container("Seus anúncios", f"**Plano:** {sub['name']} · expira {fmt_date(sub['expires_at'])}\n**Anúncios:** {len(ads)}/{sub['max_ads']} · publicados a cada {sub['interval_min']} min")
        for a in ads: c.add_item(ui.TextDisplay(f"• **{a['title']}** em <#{a['channel_id']}>" + ("" if a["active"] else " · desativado pela equipe")))
        allowed = [self.bot_guild.get_channel(i) for i in db.allowed(self.gid)]
        allowed = [ch for ch in allowed if ch][:25]
        if allowed:
            sel = ui.Select(placeholder="Canal do novo anúncio", options=[discord.SelectOption(label=f"#{ch.name}", value=str(ch.id)) for ch in allowed])
            async def pick(i): self.channel = int(sel.values[0]); await i.response.defer()
            sel.callback = pick; c.add_item(ui.ActionRow(sel))
            async def new(i):
                if not self.channel: return await i.response.send_message("Escolha o canal primeiro.", ephemeral=True)
                await i.response.send_modal(AdModal(self.gid, self.channel, sub))
            row = [btn("Novo anúncio", new)]
        else:
            c.add_item(ui.TextDisplay("Nenhum canal liberado pela equipe ainda.")); row = []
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

class Register(Owned):
    channel = None
    def render(self):
        sub = db.active_sub(self.gid, self.owner)
        if not sub:
            self.add_item(self.container("Cadastrar Announcer", "Você não tem uma assinatura ativa. Veja os **Planos Announcer** e abra uma proposta para contratar.")); return
        used = len(db.ads_of(self.gid, self.owner))
        c = self.container("Cadastrar Announcer", f"**Plano:** {sub['name']}\n• **Anúncios:** {used}/{sub['max_ads']}\n• **Publicação:** a cada {sub['interval_min']} min")
        if used >= sub["max_ads"]:
            c.add_item(ui.TextDisplay("Você atingiu o limite de anúncios do plano. Remova um em **Meus Announcers** para cadastrar outro."))
            self.add_item(c); return
        chans = [ch for ch in (self.bot_guild.get_channel(i) for i in db.allowed(self.gid)) if ch][:25]
        if not chans:
            c.add_item(ui.TextDisplay("Nenhum canal foi liberado pela equipe ainda."))
            self.add_item(c); return
        sel = ui.Select(placeholder="Escolha o canal do anúncio",
                        options=[discord.SelectOption(label=f"#{ch.name}", value=str(ch.id)) for ch in chans])
        async def pick(i): self.channel = int(sel.values[0]); await i.response.defer()
        sel.callback = pick
        async def go_on(i):
            if not self.channel: return await i.response.send_message("Escolha o canal primeiro.", ephemeral=True)
            await i.response.send_modal(AdModal(self.gid, self.channel, sub))
        c.add_item(ui.ActionRow(sel)); c.add_item(ui.ActionRow(btn("Continuar", go_on)))
        self.add_item(c)

async def register(i: discord.Interaction):
    if not db.active_sub(i.guild_id, i.user.id): return await no_plan(i)
    await i.response.send_message(view=Register(i.user.id, i.guild_id, i.guild), ephemeral=True)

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

TIERS = [("basic", "Basic", "Para começar a divulgar seu produto."),
         ("plus", "Plus", "Mais alcance para quem quer anunciar com frequência."),
         ("premium", "Premium", "O máximo de exposição e de anúncios ativos.")]

def find_plan(gid, key):
    for p in db.plans(gid):
        if key in p["name"].lower(): return p
    return None

def subscribe_cb(key):
    label = next(t[1] for t in TIERS if t[0] == key)
    async def subscribe(i: discord.Interaction):
        p = find_plan(i.guild_id, key)
        if not p:
            return await i.response.send_message(f"O plano {label} ainda não está disponível.", ephemeral=True)
        await i.response.send_modal(ProposalModal(i.guild_id, p["name"]))
    return subscribe

async def hire(i: discord.Interaction):
    """Planos Announcer: só quem clicou vê (mensagem efêmera)."""
    v = ui.LayoutView(timeout=300)
    c = ui.Container(accent_colour=discord.Colour(db.guild(i.guild_id)["color"]))
    c.add_item(ui.TextDisplay("## Planos Announcer"))
    for key, label, tagline in TIERS:
        p = find_plan(i.guild_id, key)
        c.add_item(ui.Separator())
        c.add_item(ui.TextDisplay(f"### Plano {label}\n{tagline}\n\n" + (plan_text(p) if p else "Plano ainda não configurado pela equipe.")))
        c.add_item(ui.ActionRow(btn(f"Assinar {label}", subscribe_cb(key), disabled=p is None)))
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

def PlanPanel(key, gid=None):
    """Embed persistente de um plano (Basic, Plus ou Premium): descrição e botão Assinar embaixo."""
    _, label, tagline = next(t for t in TIERS if t[0] == key)
    p = find_plan(gid, key) if gid else None
    v = ui.LayoutView(timeout=None)
    c = ui.Container(accent_colour=discord.Colour(db.guild(gid)["color"] if gid else DEFAULT_COLOR))
    c.add_item(ui.TextDisplay(f"## Plano {label}"))
    c.add_item(ui.Separator())
    c.add_item(ui.TextDisplay(f"{tagline}\n\n" + (plan_text(p) if p else "Plano ainda não configurado pela equipe.")))
    c.add_item(ui.Separator())
    b = ui.Button(label=f"Assinar {label}", style=discord.ButtonStyle.secondary, custom_id=f"announcer:plan:{key}")
    b.callback = subscribe_cb(key)
    c.add_item(ui.ActionRow(b))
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

def PlansPanels(gid=None):
    return [PlanPanel(k, gid) for k, _, _ in TIERS]

def InfoPanel(gid=None):
    """Painel 1: o que é o Announcer, com seções de Planos e FAQ."""
    return _panel(gid, "Announcer",
        "O **Announcer** divulga o seu produto automaticamente.\n"
        "• Você assina um plano e cadastra o seu anúncio.\n"
        "• O bot publica o anúncio sozinho no canal escolhido, no intervalo do plano.\n"
        "• Você acompanha, altera e remove seus anúncios quando quiser.",
        [("Planos Announcer", "announcer:hire", hire,
          "**Planos Announcer**\nVeja os planos Basic, Plus e Premium e assine o seu."),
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
        self.add_item(r1)
