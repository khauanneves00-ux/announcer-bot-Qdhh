import os, re, sqlite3, time

def parse_money(text):
    """'19,90', '19.90', 'R$ 1.234,56' -> centavos (int); None se não houver número."""
    s = re.sub(r"[^\d.,]", "", str(text))
    if not re.search(r"\d", s): return None
    if "," in s: s = s.replace(".", "").replace(",", ".")
    try: return int(round(float(s) * 100))
    except ValueError: return None

def brl(cents):
    return "R$ " + f"{cents / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

PATH = os.environ.get("DB_PATH", "bot.db")
_c = sqlite3.connect(PATH)
_c.row_factory = sqlite3.Row
_c.executescript("""
CREATE TABLE IF NOT EXISTS guilds (guild_id INTEGER PRIMARY KEY, color INTEGER DEFAULT 10289407,
  footer TEXT DEFAULT '', ticket_category INTEGER);
CREATE TABLE IF NOT EXISTS channels (guild_id INTEGER, channel_id INTEGER, PRIMARY KEY(guild_id, channel_id));
CREATE TABLE IF NOT EXISTS plans (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, name TEXT, price TEXT,
  interval_min INTEGER, duration_days INTEGER, max_ads INTEGER);
CREATE TABLE IF NOT EXISTS subs (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  plan_id INTEGER, expires_at REAL);
CREATE TABLE IF NOT EXISTS ads (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER, sub_id INTEGER,
  channel_id INTEGER, title TEXT, body TEXT, image TEXT, last_sent REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tier_roles (guild_id INTEGER, tier TEXT, role_id INTEGER, PRIMARY KEY(guild_id, tier));
CREATE TABLE IF NOT EXISTS sales (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  plan_name TEXT, price_cents INTEGER DEFAULT 0, created_at REAL);
""")
if "price_cents" not in [r["name"] for r in _c.execute("PRAGMA table_info(plans)")]:
    _c.execute("ALTER TABLE plans ADD COLUMN price_cents INTEGER DEFAULT 0")
if "role_id" not in [r["name"] for r in _c.execute("PRAGMA table_info(subs)")]:
    _c.execute("ALTER TABLE subs ADD COLUMN role_id INTEGER")  # cargo dado ao liberar o plano
if "role_id" not in [r["name"] for r in _c.execute("PRAGMA table_info(plans)")]:
    _c.execute("ALTER TABLE plans ADD COLUMN role_id INTEGER")  # cargo do plano
    # migração única: cargos que estavam por nome (basic, plus, premium) passam para o plano de mesmo nome
    for r in _c.execute("SELECT * FROM tier_roles").fetchall():
        _c.execute("UPDATE plans SET role_id=? WHERE guild_id=? AND role_id IS NULL AND lower(name) LIKE ?",
                   (r["role_id"], r["guild_id"], f"%{r['tier']}%"))
for col in ("price_cents", "discount_cents"):
    if col not in [r["name"] for r in _c.execute("PRAGMA table_info(ads)")]:
        _c.execute(f"ALTER TABLE ads ADD COLUMN {col} INTEGER")  # valor e valor com desconto do anúncio
if "active" not in [r["name"] for r in _c.execute("PRAGMA table_info(ads)")]:
    _c.execute("ALTER TABLE ads ADD COLUMN active INTEGER DEFAULT 1")
if _c.execute("PRAGMA user_version").fetchone()[0] < 2:
    # migração única: servidores que ainda usam uma cor padrão antiga (azul ou o primeiro roxo) passam para #9D00FF
    _c.execute("UPDATE guilds SET color=10289407 WHERE color IN (5793266, 10181046)")
    _c.execute("PRAGMA user_version=2")
if _c.execute("PRAGMA user_version").fetchone()[0] < 3:
    # migração única: valor numérico dos planos existentes (a partir do texto) e histórico de vendas das assinaturas já criadas
    for r in _c.execute("SELECT id, price FROM plans WHERE COALESCE(price_cents,0)=0").fetchall():
        _c.execute("UPDATE plans SET price_cents=? WHERE id=?", (parse_money(r["price"] or "") or 0, r["id"]))
    _c.execute("""INSERT INTO sales(guild_id,user_id,plan_name,price_cents,created_at)
                  SELECT s.guild_id, s.user_id, p.name, p.price_cents, s.expires_at - p.duration_days*86400
                  FROM subs s JOIN plans p ON p.id=s.plan_id""")
    _c.execute("PRAGMA user_version=3")
if _c.execute("PRAGMA user_version").fetchone()[0] < 4:
    # migração única: cores padrão antigas (azul, roxos) passam para o verde neon #2CFF05
    _c.execute("UPDATE guilds SET color=2948869 WHERE color IN (5793266, 10181046, 10289407)")
    _c.execute("PRAGMA user_version=4")
if _c.execute("PRAGMA user_version").fetchone()[0] < 5:
    # migração única: a cor padrão volta a ser o roxo #9D00FF
    _c.execute("UPDATE guilds SET color=10289407 WHERE color=2948869")
    _c.execute("PRAGMA user_version=5")
if _c.execute("PRAGMA user_version").fetchone()[0] < 6:
    # propostas abertas pelo botão do anúncio (ticket com valor e confirmação)
    _c.execute("""CREATE TABLE IF NOT EXISTS deals (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER,
      ad_id INTEGER, ad_title TEXT, buyer_id INTEGER, seller_id INTEGER, value_cents INTEGER,
      status TEXT DEFAULT 'value', confirmed TEXT DEFAULT '')""")
    _c.execute("PRAGMA user_version=6")
if _c.execute("PRAGMA user_version").fetchone()[0] < 7:
    # valor anunciado, guardado na proposta para o resumo (o anúncio pode ser apagado depois)
    if "ad_price_cents" not in [r["name"] for r in _c.execute("PRAGMA table_info(deals)")]:
        _c.execute("ALTER TABLE deals ADD COLUMN ad_price_cents INTEGER")
    _c.execute("PRAGMA user_version=7")
_c.commit()

def q(sql, *a): return _c.execute(sql, a).fetchall()
def one(sql, *a): return _c.execute(sql, a).fetchone()
def run(sql, *a):
    cur = _c.execute(sql, a); _c.commit(); return cur.lastrowid

# guild
def guild(gid):
    _c.execute("INSERT OR IGNORE INTO guilds(guild_id, color) VALUES(?, 10289407)", (gid,)); _c.commit()
    return one("SELECT * FROM guilds WHERE guild_id=?", gid)
def set_guild(gid, **kw):
    assert set(kw) <= {"color", "footer", "ticket_category"}
    guild(gid)
    run(f"UPDATE guilds SET {', '.join(k+'=?' for k in kw)} WHERE guild_id=?", *kw.values(), gid)

# canais permitidos
def allowed(gid): return [r["channel_id"] for r in q("SELECT channel_id FROM channels WHERE guild_id=?", gid)]
def set_allowed(gid, ids):
    _c.execute("DELETE FROM channels WHERE guild_id=?", (gid,))
    _c.executemany("INSERT INTO channels VALUES(?,?)", [(gid, i) for i in ids]); _c.commit()

# planos
def plans(gid): return q("SELECT * FROM plans WHERE guild_id=? ORDER BY id", gid)
def plan(pid): return one("SELECT * FROM plans WHERE id=?", pid)
def add_plan(gid, name, price_cents, interval, days, max_ads):
    return run("INSERT INTO plans(guild_id,name,price,price_cents,interval_min,duration_days,max_ads) VALUES(?,?,?,?,?,?,?)",
               gid, name, brl(price_cents), price_cents, interval, days, max_ads)
def set_plan_role(pid, role_id): run("UPDATE plans SET role_id=? WHERE id=?", role_id, pid)
def plan_subs(pid): return q("SELECT * FROM subs WHERE plan_id=?", pid)
def del_plan(pid):
    sids = [r["id"] for r in q("SELECT id FROM subs WHERE plan_id=?", pid)]
    for s in sids: run("DELETE FROM ads WHERE sub_id=?", s)
    run("DELETE FROM subs WHERE plan_id=?", pid); run("DELETE FROM plans WHERE id=?", pid)

# assinaturas
def give(gid, uid, pid):
    p = plan(pid)
    run("INSERT INTO sales(guild_id,user_id,plan_name,price_cents,created_at) VALUES(?,?,?,?,?)",
        gid, uid, p["name"], p["price_cents"] or 0, time.time())
    return run("INSERT INTO subs(guild_id,user_id,plan_id,expires_at,role_id) VALUES(?,?,?,?,?)",
               gid, uid, pid, time.time() + p["duration_days"] * 86400, p["role_id"])
def active_sub(gid, uid):
    return one("""SELECT s.*, p.name, p.interval_min, p.max_ads FROM subs s JOIN plans p ON p.id=s.plan_id
                  WHERE s.guild_id=? AND s.user_id=? AND s.expires_at>? ORDER BY s.expires_at DESC LIMIT 1""",
               gid, uid, time.time())
def active_subs(gid):
    return q("""SELECT s.*, p.name FROM subs s JOIN plans p ON p.id=s.plan_id
                WHERE s.guild_id=? AND s.expires_at>? ORDER BY s.expires_at""", gid, time.time())
def revoke(sid):
    s = one("SELECT * FROM subs WHERE id=?", sid)
    run("DELETE FROM ads WHERE sub_id=?", sid); run("DELETE FROM subs WHERE id=?", sid)
    return s
def has_active_role(gid, uid, role_id):
    return one("SELECT 1 FROM subs WHERE guild_id=? AND user_id=? AND role_id=? AND expires_at>?",
               gid, uid, role_id, time.time()) is not None
def expired_role_subs(): return q("SELECT * FROM subs WHERE role_id IS NOT NULL AND expires_at<=?", time.time())
def clear_sub_role(sid): run("UPDATE subs SET role_id=NULL WHERE id=?", sid)

# anúncios
def ads_of(gid, uid): return q("SELECT * FROM ads WHERE guild_id=? AND user_id=? ORDER BY id", gid, uid)
def add_ad(gid, uid, sid, ch, title, body, image, price_cents=None, discount_cents=None):
    return run("INSERT INTO ads(guild_id,user_id,sub_id,channel_id,title,body,image,price_cents,discount_cents) VALUES(?,?,?,?,?,?,?,?,?)",
               gid, uid, sid, ch, title, body, image, price_cents, discount_cents)
def count_ads(gid):
    r = one("SELECT COUNT(*) n, COALESCE(SUM(active),0) on_ FROM ads WHERE guild_id=?", gid)
    return r["n"], r["on_"]
def set_all_ads(gid, active):
    run("UPDATE ads SET active=? WHERE guild_id=?", 1 if active else 0, gid)
def del_ad(aid, uid): run("DELETE FROM ads WHERE id=? AND user_id=?", aid, uid)
def mark_sent(aid): run("UPDATE ads SET last_sent=? WHERE id=?", time.time(), aid)
def due_ads():
    now = time.time()
    run("DELETE FROM ads WHERE sub_id IN (SELECT id FROM subs WHERE expires_at<=?)", now)
    return q("""SELECT a.* FROM ads a JOIN subs s ON s.id=a.sub_id JOIN plans p ON p.id=s.plan_id
                WHERE a.active=1 AND ? - a.last_sent >= p.interval_min*60""", now)

# análises
PERIODS = [("Últimas 24 horas", 86400), ("Últimos 7 dias", 7 * 86400), ("Últimos 30 dias", 30 * 86400), ("Total", None)]
def analytics(gid):
    now = time.time()
    out = {"plans": len(plans(gid)), "active_subs": len(active_subs(gid)), "periods": []}
    for label, secs in PERIODS:
        since = 0 if secs is None else now - secs
        r = one("SELECT COUNT(*) n, COALESCE(SUM(price_cents),0) total FROM sales WHERE guild_id=? AND created_at>=?", gid, since)
        out["periods"].append((label, r["n"], r["total"]))
    out["unpriced"] = one("SELECT COUNT(*) n FROM plans WHERE guild_id=? AND COALESCE(price_cents,0)=0", gid)["n"]
    return out

# propostas (tickets abertos pelo botão do anúncio)
def add_deal(gid, ch, ad, buyer):
    price = ad["discount_cents"] if ad["discount_cents"] and ad["discount_cents"] < (ad["price_cents"] or 0) else ad["price_cents"]
    return run("INSERT INTO deals(guild_id,channel_id,ad_id,ad_title,buyer_id,seller_id,ad_price_cents) VALUES(?,?,?,?,?,?,?)",
               gid, ch, ad["id"], ad["title"], buyer, ad["user_id"], price)
def deal(did): return one("SELECT * FROM deals WHERE id=?", did)
def open_deals(gid, ad_id, buyer):
    return q("SELECT * FROM deals WHERE guild_id=? AND ad_id=? AND buyer_id=? AND status!='cancelled'", gid, ad_id, buyer)
def set_deal(did, **kw):
    assert set(kw) <= {"value_cents", "status", "confirmed"}
    run(f"UPDATE deals SET {', '.join(k+'=?' for k in kw)} WHERE id=?", *kw.values(), did)
