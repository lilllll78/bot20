import discord
from discord.ext import commands
from discord import app_commands
import asyncio
import datetime
import os

TOKEN = os.getenv("DISCORD_TOKEN")
DEFAULT_PREFIX = "!"

intents = discord.Intents.all()

# ── Imports captcha ──
import random
import string

# ── Stockage en mémoire ──
prefixes       = {}
warnings_db    = {}
logs_db        = {}
admins_db      = {}
antispam_db    = {}
spam_tracker   = {}
antiraid_db    = {}
join_tracker   = {}
verif_db       = {}
ticket_db      = {}
open_tickets   = {}
reaction_roles = {}  # {gid: {message_id: {emoji: role_id}}}
ticket_config  = {}  # {gid: {panel_channel, category, log_channel, support_role}}
captcha_config = {}  # {gid: {role_id, channel_id}}
captcha_codes  = {}  # {user_id: code}
invites_cache  = {}  # {gid: {code: uses}} snapshot des invites
invites_db     = {}  # {gid: {inviter_id: {total, left, codes: []}}}

def get_prefix(bot, message):
    return prefixes.get(str(message.guild.id), DEFAULT_PREFIX) if message.guild else DEFAULT_PREFIX

bot = commands.Bot(command_prefix=get_prefix, intents=intents, help_command=None)
tree = bot.tree

# ──────────────────────────────────────────────
#  HELPERS
# ──────────────────────────────────────────────

def add_log(guild_id, action):
    gid = str(guild_id)
    if gid not in logs_db:
        logs_db[gid] = []
    logs_db[gid].append({"action": action, "date": datetime.datetime.utcnow().strftime("%d/%m/%Y %H:%M:%S")})
    if len(logs_db[gid]) > 100:
        logs_db[gid] = logs_db[gid][-100:]

def is_admin_or_owner(inter_or_ctx):
    if hasattr(inter_or_ctx, 'user'):
        user = inter_or_ctx.user
        guild = inter_or_ctx.guild
    else:
        user = inter_or_ctx.author
        guild = inter_or_ctx.guild
    if user == guild.owner: return True
    if user.guild_permissions.administrator: return True
    gid = str(guild.id)
    return gid in admins_db and user.id in admins_db[gid]

def get_level(inter_or_ctx):
    if hasattr(inter_or_ctx, 'user'):
        user = inter_or_ctx.user
        guild = inter_or_ctx.guild
    else:
        user = inter_or_ctx.author
        guild = inter_or_ctx.guild
    if user == guild.owner: return "👑 Owner"
    if user.guild_permissions.administrator: return "🛡️ Admin"
    gid = str(guild.id)
    if gid in admins_db and user.id in admins_db[gid]: return "🛡️ Admin"
    if user.guild_permissions.manage_messages: return "⚙️ Mod"
    return "👤 Member"

# ──────────────────────────────────────────────
#  EVENTS
# ──────────────────────────────────────────────

@bot.event
async def on_ready():
    bot.add_view(TicketButton())
    bot.add_view(CloseTicketButton())
    bot.add_view(CaptchaButton())
    await bot.change_presence(activity=discord.Game(name="/panel | botlilllLLL78"))
    for guild in bot.guilds:
        try:
            tree.copy_global_to(guild=guild)
            await tree.sync(guild=guild)
            print(f"✅ Slash commands synced → {guild.name}")
        except Exception as e:
            print(f"❌ Sync failed for {guild.name}: {e}")
    # Build invite cache for all guilds
    for guild in bot.guilds:
        await build_invite_cache(guild)
    print(f"✅ Connecté : {bot.user}")

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound): return
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ Permission insuffisante.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send("❌ Argument manquant.")
    else:
        await ctx.send(f"❌ Erreur : `{error}`")

@bot.event
async def on_member_join(member):
    guild = member.guild
    gid = str(guild.id)
    if antiraid_db.get(gid, False):
        now = datetime.datetime.utcnow().timestamp()
        if gid not in join_tracker: join_tracker[gid] = []
        join_tracker[gid] = [t for t in join_tracker[gid] if now - t < 10]
        join_tracker[gid].append(now)
        if len(join_tracker[gid]) >= 8:
            try:
                await member.kick(reason="🛡️ Anti-Raid")
                add_log(guild.id, f"Anti-Raid : {member} kické")
            except: pass
            return
    cfg = verif_db.get(gid, {})
    if cfg.get("enabled") and cfg.get("role"):
        role = guild.get_role(cfg["role"])
        verif_channel = guild.get_channel(cfg.get("channel"))
        if role and verif_channel:
            await verif_channel.send(f"👋 Bienvenue {member.mention} ! Tape `/verify` pour accéder au serveur.", delete_after=60)
        return
    channel = discord.utils.get(guild.text_channels, name="général") or guild.system_channel
    if channel:
        embed = discord.Embed(title="👋 Bienvenue !", description=f"Bienvenue sur **{guild.name}**, {member.mention} !", color=discord.Color.green(), timestamp=datetime.datetime.utcnow())
        embed.set_thumbnail(url=member.display_avatar.url)
        await channel.send(embed=embed)

@bot.event
async def on_message(message):
    if message.author.bot or not message.guild:
        await bot.process_commands(message)
        return
    gid = str(message.guild.id)
    if antispam_db.get(gid, False):
        uid = message.author.id
        now = datetime.datetime.utcnow().timestamp()
        if gid not in spam_tracker: spam_tracker[gid] = {}
        if uid not in spam_tracker[gid]: spam_tracker[gid][uid] = []
        spam_tracker[gid][uid] = [t for t in spam_tracker[gid][uid] if now - t < 5]
        spam_tracker[gid][uid].append(now)
        if len(spam_tracker[gid][uid]) >= 5:
            mute_role = discord.utils.get(message.guild.roles, name="Muted")
            if not mute_role:
                mute_role = await message.guild.create_role(name="Muted")
                for ch in message.guild.channels:
                    await ch.set_permissions(mute_role, send_messages=False, speak=False)
            await message.author.add_roles(mute_role)
            await message.channel.send(f"⚙️ Anti-spam : {message.author.mention} mute automatiquement.")
            spam_tracker[gid][uid] = []
    await bot.process_commands(message)

@bot.event
async def on_raw_reaction_add(payload):
    if payload.member.bot: return
    gid = str(payload.guild_id)
    mid = str(payload.message_id)
    emoji = str(payload.emoji)
    rr = reaction_roles.get(gid, {}).get(mid, {})
    role_id = rr.get(emoji)
    if not role_id: return
    guild = bot.get_guild(payload.guild_id)
    role = guild.get_role(role_id)
    if role:
        await payload.member.add_roles(role)

@bot.event
async def on_raw_reaction_remove(payload):
    gid = str(payload.guild_id)
    mid = str(payload.message_id)
    emoji = str(payload.emoji)
    rr = reaction_roles.get(gid, {}).get(mid, {})
    role_id = rr.get(emoji)
    if not role_id: return
    guild = bot.get_guild(payload.guild_id)
    member = guild.get_member(payload.user_id)
    if not member: return
    role = guild.get_role(role_id)
    if role:
        await member.remove_roles(role)

# ──────────────────────────────────────────────
#  TICKET BUTTON VIEW
# ──────────────────────────────────────────────

class TicketButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🎫 Ouvrir un ticket", style=discord.ButtonStyle.primary, custom_id="open_ticket")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid = str(guild.id)
        cfg = ticket_config.get(gid, {})
        if not cfg.get("category"):
            await interaction.response.send_message("❌ Les tickets ne sont pas configurés.", ephemeral=True)
            return
        if gid in open_tickets and interaction.user.id in open_tickets[gid]:
            existing = guild.get_channel(open_tickets[gid][interaction.user.id])
            if existing:
                await interaction.response.send_message(f"⚠️ Tu as déjà un ticket ouvert : {existing.mention}", ephemeral=True)
                return
        category = guild.get_channel(cfg["category"])
        if not category:
            await interaction.response.send_message("❌ Catégorie introuvable.", ephemeral=True)
            return
        if gid not in ticket_db: ticket_db[gid] = {"count": 0}
        ticket_db[gid]["count"] = ticket_db[gid].get("count", 0) + 1
        num = ticket_db[gid]["count"]
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True),
        }
        support_role_id = cfg.get("support_role")
        if support_role_id:
            support_role = guild.get_role(support_role_id)
            if support_role:
                overwrites[support_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
        for role in guild.roles:
            if role.permissions.administrator:
                overwrites[role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
        ticket_channel = await guild.create_text_channel(
            f"ticket-{num:04d}-{interaction.user.name}",
            category=category,
            overwrites=overwrites,
            topic=f"Ticket de {interaction.user} | ID: {interaction.user.id}"
        )
        if gid not in open_tickets: open_tickets[gid] = {}
        open_tickets[gid][interaction.user.id] = ticket_channel.id
        add_log(guild.id, f"{interaction.user} → ticket #{num} ouvert")
        embed = discord.Embed(
            title=f"🎫 Ticket #{num:04d}",
            description=f"Bienvenue {interaction.user.mention} !\nExplique ton problème et l'équipe te répondra.\n\nPour fermer : `/closeticket`",
            color=discord.Color.blue(),
            timestamp=datetime.datetime.utcnow()
        )
        embed.set_footer(text=f"botlilllLLL78 | Ticket de {interaction.user}")
        await ticket_channel.send(embed=embed, view=CloseTicketButton())
        await interaction.response.send_message(f"✅ Ticket créé : {ticket_channel.mention}", ephemeral=True)
        log_ch_id = cfg.get("log_channel")
        if log_ch_id:
            log_ch = guild.get_channel(log_ch_id)
            if log_ch:
                await log_ch.send(f"🎫 Ticket `#{num:04d}` ouvert par {interaction.user.mention} → {ticket_channel.mention}")

class CloseTicketButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🔒 Fermer le ticket", style=discord.ButtonStyle.danger, custom_id="close_ticket")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.channel.name.startswith("ticket-"):
            await interaction.response.send_message("❌ Pas un salon ticket.", ephemeral=True)
            return
        gid = str(interaction.guild.id)
        cfg = ticket_config.get(gid, {})
        add_log(interaction.guild.id, f"{interaction.user} → ticket fermé {interaction.channel.name}")
        log_ch_id = cfg.get("log_channel")
        await interaction.response.send_message("🔒 Ticket fermé. Génération du transcript...")
        if log_ch_id:
            log_ch = interaction.guild.get_channel(log_ch_id)
            if log_ch:
                await send_transcript(interaction.channel, interaction.user, log_ch)
                await log_ch.send(f"🔒 Ticket `{interaction.channel.name}` fermé par {interaction.user.mention}.")
        if gid in open_tickets:
            to_remove = [uid for uid, cid in open_tickets[gid].items() if cid == interaction.channel.id]
            for uid in to_remove:
                del open_tickets[gid][uid]
        await asyncio.sleep(3)
        await interaction.channel.delete()

# ──────────────────────────────────────────────
#  SLASH — PANEL
# ──────────────────────────────────────────────

@tree.command(name="panel", description="Affiche le panneau de contrôle admin")
async def panel(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True)
        return
    p = prefixes.get(str(interaction.guild.id), DEFAULT_PREFIX)
    gid = str(interaction.guild.id)
    embed = discord.Embed(title="📊 Panel — botlilllLLL78", color=discord.Color.dark_gold(), timestamp=datetime.datetime.utcnow())
    if interaction.guild.icon:
        embed.set_thumbnail(url=interaction.guild.icon.url)
    embed.add_field(name="🏠 Serveur", value=interaction.guild.name, inline=True)
    embed.add_field(name="👥 Membres", value=interaction.guild.member_count, inline=True)
    embed.add_field(name="⚙️ Préfixe", value=p, inline=True)
    embed.add_field(name="🚫 Anti-spam", value="✅" if antispam_db.get(gid, False) else "❌", inline=True)
    embed.add_field(name="🛡️ Anti-Raid", value="✅" if antiraid_db.get(gid, False) else "❌", inline=True)
    embed.add_field(name="✅ Vérification", value="✅" if verif_db.get(gid, {}).get("enabled") else "❌", inline=True)
    embed.add_field(name="🎫 Tickets ouverts", value=len(open_tickets.get(gid, {})), inline=True)
    embed.add_field(name="🎭 Rôles", value=len(interaction.guild.roles), inline=True)
    embed.add_field(name="📜 Logs", value=len(logs_db.get(gid, [])), inline=True)
    admins_list = admins_db.get(gid, [])
    mentions = [interaction.guild.get_member(uid).mention for uid in admins_list if interaction.guild.get_member(uid)]
    embed.add_field(name="🛡️ Admins Panel", value=" ".join(mentions) if mentions else "Aucun", inline=False)
    rr_count = sum(len(v) for v in reaction_roles.get(gid, {}).values())
    embed.add_field(name="🎭 Reaction Roles", value=f"{rr_count} configuré(s)", inline=True)
    tc = ticket_config.get(gid, {})
    embed.add_field(name="🎫 Ticket Panel", value="✅ Configuré" if tc.get("category") else "❌ Non configuré", inline=True)
    embed.set_footer(text=f"Demandé par {interaction.user} | {get_level(interaction)}")
    await interaction.response.send_message(embed=embed)

# ──────────────────────────────────────────────
#  SLASH — MODÉRATION
# ──────────────────────────────────────────────

@tree.command(name="ban", description="Bannir un membre")
@app_commands.describe(membre="Le membre à bannir", raison="Raison du ban")
async def ban(interaction: discord.Interaction, membre: discord.Member, raison: str = "Aucune raison"):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await membre.ban(reason=raison)
    add_log(interaction.guild.id, f"{interaction.user} → ban {membre} | {raison}")
    await interaction.response.send_message(f"✅ `{membre}` banni.\n⚙️ Raison : `{raison}`")

@tree.command(name="unban", description="Débannir un utilisateur")
@app_commands.describe(username="Nom#tag de l'utilisateur")
async def unban(interaction: discord.Interaction, username: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    async for entry in interaction.guild.bans():
        if str(entry.user) == username:
            await interaction.guild.unban(entry.user)
            add_log(interaction.guild.id, f"{interaction.user} → unban {entry.user}")
            await interaction.response.send_message(f"✅ `{entry.user}` débanni.")
            return
    await interaction.response.send_message(f"❌ `{username}` non trouvé.", ephemeral=True)

@tree.command(name="kick", description="Expulser un membre")
@app_commands.describe(membre="Le membre à expulser", raison="Raison")
async def kick(interaction: discord.Interaction, membre: discord.Member, raison: str = "Aucune raison"):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await membre.kick(reason=raison)
    add_log(interaction.guild.id, f"{interaction.user} → kick {membre} | {raison}")
    await interaction.response.send_message(f"✅ `{membre}` expulsé.\n⚙️ Raison : `{raison}`")

@tree.command(name="mute", description="Muter un membre")
@app_commands.describe(membre="Le membre à muter", duree="Durée en minutes (défaut: 10)")
async def mute(interaction: discord.Interaction, membre: discord.Member, duree: int = 10):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    mute_role = discord.utils.get(interaction.guild.roles, name="Muted")
    if not mute_role:
        mute_role = await interaction.guild.create_role(name="Muted")
        for ch in interaction.guild.channels:
            await ch.set_permissions(mute_role, send_messages=False, speak=False)
    await membre.add_roles(mute_role)
    add_log(interaction.guild.id, f"{interaction.user} → mute {membre} {duree}min")
    await interaction.response.send_message(f"✅ {membre.mention} mute pour **{duree} min**.")
    await asyncio.sleep(duree * 60)
    if mute_role in membre.roles:
        await membre.remove_roles(mute_role)

@tree.command(name="unmute", description="Démuter un membre")
@app_commands.describe(membre="Le membre à démuter")
async def unmute(interaction: discord.Interaction, membre: discord.Member):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    mute_role = discord.utils.get(interaction.guild.roles, name="Muted")
    if mute_role and mute_role in membre.roles:
        await membre.remove_roles(mute_role)
        add_log(interaction.guild.id, f"{interaction.user} → unmute {membre}")
        await interaction.response.send_message(f"✅ {membre.mention} unmute.")
    else:
        await interaction.response.send_message(f"❌ {membre.mention} n'est pas mute.", ephemeral=True)

@tree.command(name="warn", description="Avertir un membre")
@app_commands.describe(membre="Le membre à avertir", raison="Raison")
async def warn(interaction: discord.Interaction, membre: discord.Member, raison: str = "Aucune raison"):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid, uid = str(interaction.guild.id), str(membre.id)
    if gid not in warnings_db: warnings_db[gid] = {}
    if uid not in warnings_db[gid]: warnings_db[gid][uid] = []
    warnings_db[gid][uid].append({"raison": raison, "date": datetime.datetime.utcnow().strftime("%d/%m/%Y %H:%M"), "par": str(interaction.user)})
    count = len(warnings_db[gid][uid])
    add_log(interaction.guild.id, f"{interaction.user} → warn {membre} | {raison}")
    await interaction.response.send_message(f"✅ {membre.mention} averti. (`{count}` au total)\n⚙️ Raison : `{raison}`")

@tree.command(name="warnings", description="Voir les avertissements d'un membre")
@app_commands.describe(membre="Le membre")
async def warnings_cmd(interaction: discord.Interaction, membre: discord.Member):
    gid, uid = str(interaction.guild.id), str(membre.id)
    warns = warnings_db.get(gid, {}).get(uid, [])
    if not warns:
        await interaction.response.send_message(f"✅ {membre.mention} n'a aucun avertissement.", ephemeral=True); return
    embed = discord.Embed(title=f"⚠️ Avertissements de {membre}", color=discord.Color.orange())
    for i, w in enumerate(warns, 1):
        embed.add_field(name=f"#{i} — {w['date']}", value=f"Raison : `{w['raison']}` | Par : {w['par']}", inline=False)
    await interaction.response.send_message(embed=embed)

@tree.command(name="clear", description="Supprimer des messages")
@app_commands.describe(nombre="Nombre de messages à supprimer")
async def clear(interaction: discord.Interaction, nombre: int = 10):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=nombre)
    add_log(interaction.guild.id, f"{interaction.user} → clear {len(deleted)} msgs")
    await interaction.followup.send(f"✅ `{len(deleted)}` message(s) supprimé(s).", ephemeral=True)

# ──────────────────────────────────────────────
#  SLASH — RÔLES
# ──────────────────────────────────────────────

@tree.command(name="setrole", description="Attribuer un rôle à un membre")
@app_commands.describe(membre="Le membre", role="Le rôle à attribuer")
async def setrole(interaction: discord.Interaction, membre: discord.Member, role: discord.Role):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await membre.add_roles(role)
    add_log(interaction.guild.id, f"{interaction.user} → setrole '{role.name}' à {membre}")
    await interaction.response.send_message(f"✅ Rôle `{role.name}` attribué à {membre.mention}.")

@tree.command(name="removerole", description="Retirer un rôle à un membre")
@app_commands.describe(membre="Le membre", role="Le rôle à retirer")
async def removerole(interaction: discord.Interaction, membre: discord.Member, role: discord.Role):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await membre.remove_roles(role)
    add_log(interaction.guild.id, f"{interaction.user} → removerole '{role.name}' à {membre}")
    await interaction.response.send_message(f"✅ Rôle `{role.name}` retiré à {membre.mention}.")

@tree.command(name="createrole", description="Créer un rôle")
@app_commands.describe(nom="Nom du rôle", couleur="Couleur hex (ex: ff0000)", admin="Donner les permissions admin ?")
async def createrole(interaction: discord.Interaction, nom: str, couleur: str = "000000", admin: bool = False):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    try:
        color = discord.Color(int(couleur.strip("#"), 16))
    except:
        color = discord.Color.default()
    perms = discord.Permissions(administrator=True) if admin else discord.Permissions()
    role = await interaction.guild.create_role(name=nom, color=color, permissions=perms)
    add_log(interaction.guild.id, f"{interaction.user} → createrole '{nom}'")
    await interaction.response.send_message(f"✅ Rôle {role.mention} créé.")

@tree.command(name="deleterole", description="Supprimer un rôle")
@app_commands.describe(role="Le rôle à supprimer")
async def deleterole(interaction: discord.Interaction, role: discord.Role):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    name = role.name
    await role.delete()
    add_log(interaction.guild.id, f"{interaction.user} → deleterole '{name}'")
    await interaction.response.send_message(f"✅ Rôle `{name}` supprimé.")

@tree.command(name="listroles", description="Lister tous les rôles du serveur")
async def listroles(interaction: discord.Interaction):
    roles = [r.mention for r in interaction.guild.roles if r.name != "@everyone"]
    embed = discord.Embed(title=f"🎭 Rôles de {interaction.guild.name}", color=discord.Color.blue())
    embed.description = " ".join(roles) if roles else "Aucun rôle."
    await interaction.response.send_message(embed=embed)

# ──────────────────────────────────────────────
#  SLASH — REACTION ROLES
# ──────────────────────────────────────────────

@tree.command(name="reactionrole_create", description="Créer un panel de reaction roles")
@app_commands.describe(salon="Salon où poster le panel", titre="Titre du message", description="Description du panel")
async def rr_create(interaction: discord.Interaction, salon: discord.TextChannel, titre: str, description: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    embed = discord.Embed(title=titre, description=description, color=discord.Color.purple(), timestamp=datetime.datetime.utcnow())
    embed.set_footer(text="Réagis pour obtenir un rôle | botlilllLLL78")
    msg = await salon.send(embed=embed)
    gid = str(interaction.guild.id)
    if gid not in reaction_roles: reaction_roles[gid] = {}
    reaction_roles[gid][str(msg.id)] = {}
    add_log(interaction.guild.id, f"{interaction.user} → reaction role panel créé dans #{salon.name}")
    await interaction.response.send_message(f"✅ Panel créé dans {salon.mention} !\nID du message : `{msg.id}`\nAjoute des rôles avec `/reactionrole_add`", ephemeral=True)

@tree.command(name="reactionrole_add", description="Ajouter un emoji→rôle à un panel")
@app_commands.describe(message_id="ID du message panel", emoji="L'emoji à utiliser", role="Le rôle à attribuer")
async def rr_add(interaction: discord.Interaction, message_id: str, emoji: str, role: discord.Role):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    if gid not in reaction_roles or message_id not in reaction_roles[gid]:
        await interaction.response.send_message("❌ Message introuvable. Crée d'abord un panel avec `/reactionrole_create`.", ephemeral=True); return
    reaction_roles[gid][message_id][emoji] = role.id
    # Trouver et modifier le message
    for channel in interaction.guild.text_channels:
        try:
            msg = await channel.fetch_message(int(message_id))
            await msg.add_reaction(emoji)
            embed = msg.embeds[0]
            current_desc = embed.description or ""
            embed.description = current_desc + f"\n{emoji} → {role.mention}"
            await msg.edit(embed=embed)
            add_log(interaction.guild.id, f"{interaction.user} → rr_add {emoji} → {role.name}")
            await interaction.response.send_message(f"✅ {emoji} → {role.mention} ajouté !", ephemeral=True)
            return
        except: continue
    await interaction.response.send_message("❌ Message introuvable dans les salons.", ephemeral=True)

@tree.command(name="reactionrole_remove", description="Supprimer un emoji d'un panel reaction role")
@app_commands.describe(message_id="ID du message panel", emoji="L'emoji à supprimer")
async def rr_remove(interaction: discord.Interaction, message_id: str, emoji: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    if gid in reaction_roles and message_id in reaction_roles[gid]:
        reaction_roles[gid][message_id].pop(emoji, None)
        await interaction.response.send_message(f"✅ {emoji} retiré du panel.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ Panel introuvable.", ephemeral=True)

@tree.command(name="reactionrole_list", description="Lister tous les reaction roles configurés")
async def rr_list(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    rr = reaction_roles.get(gid, {})
    if not rr:
        await interaction.response.send_message("❌ Aucun reaction role configuré.", ephemeral=True); return
    embed = discord.Embed(title="🎭 Reaction Roles", color=discord.Color.purple())
    for mid, emojis in rr.items():
        val = "\n".join([f"{e} → <@&{r}>" for e, r in emojis.items()]) or "Aucun emoji"
        embed.add_field(name=f"Message `{mid}`", value=val, inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)

# ──────────────────────────────────────────────
#  SLASH — TICKETS CONFIG
# ──────────────────────────────────────────────

@tree.command(name="ticket_setup", description="Configurer le système de tickets avec panel")
@app_commands.describe(
    panel_salon="Salon où poster le bouton de ticket",
    categorie="Catégorie où créer les tickets",
    log_salon="Salon pour les logs de tickets",
    role_support="Rôle support qui voit les tickets"
)
async def ticket_setup(interaction: discord.Interaction,
                        panel_salon: discord.TextChannel,
                        categorie: discord.CategoryChannel,
                        log_salon: discord.TextChannel,
                        role_support: discord.Role = None):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    ticket_config[gid] = {
        "panel_channel": panel_salon.id,
        "category": categorie.id,
        "log_channel": log_salon.id,
        "support_role": role_support.id if role_support else None
    }
    embed = discord.Embed(
        title="🎫 Support — botlilllLLL78",
        description="Clique sur le bouton ci-dessous pour ouvrir un ticket de support.\n\nNotre équipe te répondra dès que possible. 🙂",
        color=discord.Color.blue(),
        timestamp=datetime.datetime.utcnow()
    )
    embed.set_footer(text="botlilllLLL78 | Système de tickets")
    if interaction.guild.icon:
        embed.set_thumbnail(url=interaction.guild.icon.url)
    await panel_salon.send(embed=embed, view=TicketButton())
    add_log(interaction.guild.id, f"{interaction.user} → ticket_setup configuré")
    await interaction.response.send_message(
        f"✅ Système de tickets configuré !\n"
        f"📌 Panel : {panel_salon.mention}\n"
        f"📁 Catégorie : `{categorie.name}`\n"
        f"📜 Logs : {log_salon.mention}\n"
        f"🛡️ Support : {role_support.mention if role_support else 'Non défini'}",
        ephemeral=True
    )

@tree.command(name="closeticket", description="Fermer le ticket actuel")
async def closeticket(interaction: discord.Interaction):
    if not interaction.channel.name.startswith("ticket-"):
        await interaction.response.send_message("❌ Pas un salon ticket.", ephemeral=True); return
    gid = str(interaction.guild.id)
    cfg = ticket_config.get(gid, {})
    add_log(interaction.guild.id, f"{interaction.user} → ticket fermé {interaction.channel.name}")
    log_ch_id = cfg.get("log_channel")
    await interaction.response.send_message("🔒 Ticket fermé. Génération du transcript...")
    if log_ch_id:
        log_ch = interaction.guild.get_channel(log_ch_id)
        if log_ch:
            await send_transcript(interaction.channel, interaction.user, log_ch)
            await log_ch.send(f"🔒 Ticket `{interaction.channel.name}` fermé par {interaction.user.mention}.")
    if gid in open_tickets:
        to_remove = [uid for uid, cid in open_tickets[gid].items() if cid == interaction.channel.id]
        for uid in to_remove:
            del open_tickets[gid][uid]
    await asyncio.sleep(3)
    await interaction.channel.delete()

# ──────────────────────────────────────────────
#  SLASH — CONFIG SERVEUR
# ──────────────────────────────────────────────

@tree.command(name="antispam", description="Activer/désactiver l'anti-spam")
@app_commands.describe(etat="on ou off")
@app_commands.choices(etat=[app_commands.Choice(name="on", value="on"), app_commands.Choice(name="off", value="off")])
async def antispam(interaction: discord.Interaction, etat: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    antispam_db[gid] = (etat == "on")
    add_log(interaction.guild.id, f"{interaction.user} → anti-spam {'activé' if etat=='on' else 'désactivé'}")
    await interaction.response.send_message(f"✅ Anti-spam **{'activé' if etat=='on' else 'désactivé'}**.")

@tree.command(name="antiraid", description="Activer/désactiver l'anti-raid")
@app_commands.describe(etat="on ou off")
@app_commands.choices(etat=[app_commands.Choice(name="on", value="on"), app_commands.Choice(name="off", value="off")])
async def antiraid(interaction: discord.Interaction, etat: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    antiraid_db[gid] = (etat == "on")
    add_log(interaction.guild.id, f"{interaction.user} → anti-raid {'activé' if etat=='on' else 'désactivé'}")
    await interaction.response.send_message(f"✅ Anti-Raid **{'activé' if etat=='on' else 'désactivé'}**.")

@tree.command(name="setprefix", description="Changer le préfixe du bot")
@app_commands.describe(symbole="Le nouveau préfixe")
async def setprefix(interaction: discord.Interaction, symbole: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    prefixes[str(interaction.guild.id)] = symbole
    add_log(interaction.guild.id, f"{interaction.user} → préfixe changé en '{symbole}'")
    await interaction.response.send_message(f"✅ Préfixe changé en `{symbole}`")

@tree.command(name="slowmode", description="Définir le slowmode du salon")
@app_commands.describe(temps="Temps en secondes (0 pour désactiver)")
async def slowmode(interaction: discord.Interaction, temps: int):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await interaction.channel.edit(slowmode_delay=temps)
    add_log(interaction.guild.id, f"{interaction.user} → slowmode {temps}s dans #{interaction.channel.name}")
    await interaction.response.send_message(f"✅ Slowmode : `{temps}s`." if temps > 0 else "✅ Slowmode désactivé.")

@tree.command(name="lock", description="Verrouiller le salon actuel")
async def lock(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await interaction.channel.set_permissions(interaction.guild.default_role, send_messages=False)
    add_log(interaction.guild.id, f"{interaction.user} → lock #{interaction.channel.name}")
    await interaction.response.send_message(f"🔒 Salon **{interaction.channel.name}** verrouillé.")

@tree.command(name="unlock", description="Déverrouiller le salon actuel")
async def unlock(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await interaction.channel.set_permissions(interaction.guild.default_role, send_messages=True)
    add_log(interaction.guild.id, f"{interaction.user} → unlock #{interaction.channel.name}")
    await interaction.response.send_message(f"🔓 Salon **{interaction.channel.name}** déverrouillé.")

# ──────────────────────────────────────────────
#  SLASH — VÉRIFICATION
# ──────────────────────────────────────────────

@tree.command(name="setupverif", description="Configurer la vérification des membres")
@app_commands.describe(role="Rôle à attribuer après vérification", salon="Salon de vérification")
async def setupverif(interaction: discord.Interaction, role: discord.Role, salon: discord.TextChannel):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    verif_db[gid] = {"channel": salon.id, "role": role.id, "enabled": True}
    add_log(interaction.guild.id, f"{interaction.user} → setupverif role={role.name} salon=#{salon.name}")
    embed = discord.Embed(title="✅ Vérification configurée", color=discord.Color.green())
    embed.add_field(name="Rôle", value=role.mention)
    embed.add_field(name="Salon", value=salon.mention)
    embed.add_field(name="Comment", value="Les membres tapent `/verify` dans le salon.", inline=False)
    await interaction.response.send_message(embed=embed)

@tree.command(name="verify", description="Se vérifier pour accéder au serveur")
async def verify(interaction: discord.Interaction):
    gid = str(interaction.guild.id)
    cfg = verif_db.get(gid, {})
    if not cfg.get("enabled"):
        await interaction.response.send_message("❌ La vérification n'est pas activée.", ephemeral=True); return
    if interaction.channel.id != cfg.get("channel"):
        verif_ch = interaction.guild.get_channel(cfg["channel"])
        await interaction.response.send_message(f"❌ Va dans {verif_ch.mention} pour te vérifier.", ephemeral=True); return
    role = interaction.guild.get_role(cfg["role"])
    if not role:
        await interaction.response.send_message("❌ Rôle introuvable.", ephemeral=True); return
    if role in interaction.user.roles:
        await interaction.response.send_message("✅ Tu es déjà vérifié !", ephemeral=True); return
    await interaction.user.add_roles(role)
    add_log(interaction.guild.id, f"{interaction.user} → vérifié")
    await interaction.response.send_message(f"✅ {interaction.user.mention} vérifié ! Bienvenue 🎉", ephemeral=True)

@tree.command(name="disableverif", description="Désactiver la vérification")
async def disableverif(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    if gid in verif_db: verif_db[gid]["enabled"] = False
    add_log(interaction.guild.id, f"{interaction.user} → vérification désactivée")
    await interaction.response.send_message("✅ Vérification **désactivée**.")

# ──────────────────────────────────────────────
#  SLASH — ADMIN PANEL
# ──────────────────────────────────────────────

@tree.command(name="admin", description="Donner l'accès admin panel à un membre")
@app_commands.describe(membre="Le membre")
async def admin_cmd(interaction: discord.Interaction, membre: discord.Member):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    if gid not in admins_db: admins_db[gid] = []
    if membre.id in admins_db[gid]:
        await interaction.response.send_message(f"⚠️ {membre.mention} a déjà l'accès admin.", ephemeral=True); return
    admins_db[gid].append(membre.id)
    add_log(interaction.guild.id, f"{interaction.user} → accès admin donné à {membre}")
    await interaction.response.send_message(f"✅ {membre.mention} a maintenant l'accès admin panel.")

@tree.command(name="removeadmin", description="Retirer l'accès admin panel à un membre")
@app_commands.describe(membre="Le membre")
async def removeadmin_cmd(interaction: discord.Interaction, membre: discord.Member):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    if gid in admins_db and membre.id in admins_db[gid]:
        admins_db[gid].remove(membre.id)
        add_log(interaction.guild.id, f"{interaction.user} → accès admin retiré à {membre}")
        await interaction.response.send_message(f"✅ Accès admin retiré à {membre.mention}.")
    else:
        await interaction.response.send_message(f"❌ {membre.mention} n'est pas admin panel.", ephemeral=True)

# ──────────────────────────────────────────────
#  SLASH — LOGS
# ──────────────────────────────────────────────

@tree.command(name="logs", description="Voir les 10 dernières actions")
async def logs_cmd(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    entries = logs_db.get(gid, [])[-10:]
    if not entries:
        await interaction.response.send_message("📜 Aucun log.", ephemeral=True); return
    embed = discord.Embed(title="📜 Dernières actions (10)", color=discord.Color.dark_gray(), timestamp=datetime.datetime.utcnow())
    for e in reversed(entries):
        embed.add_field(name=e["date"], value=e["action"], inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)

@tree.command(name="audit", description="Voir l'historique complet (25 dernières actions)")
async def audit_cmd(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    entries = logs_db.get(gid, [])
    if not entries:
        await interaction.response.send_message("📜 Aucun log.", ephemeral=True); return
    embed = discord.Embed(title=f"📜 Historique ({len(entries)} actions)", color=discord.Color.dark_blue(), timestamp=datetime.datetime.utcnow())
    for e in reversed(entries[-25:]):
        embed.add_field(name=e["date"], value=e["action"], inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)

@tree.command(name="help", description="Afficher toutes les commandes disponibles")
async def help_cmd(interaction: discord.Interaction):
    embed = discord.Embed(title="📌 botlilllLLL78 — Toutes les commandes", color=discord.Color.blurple(), timestamp=datetime.datetime.utcnow())
    embed.add_field(name="📊 Panel", value="`/panel`", inline=False)
    embed.add_field(name="🛡️ Modération", value="`/ban` `/unban` `/kick` `/mute` `/unmute` `/warn` `/warnings` `/clear`", inline=False)
    embed.add_field(name="🎭 Rôles", value="`/setrole` `/removerole` `/createrole` `/deleterole` `/listroles`", inline=False)
    embed.add_field(name="🎭 Reaction Roles", value="`/reactionrole_create` `/reactionrole_add` `/reactionrole_remove` `/reactionrole_list`", inline=False)
    embed.add_field(name="🎫 Tickets", value="`/ticket_setup` `/closeticket`", inline=False)
    embed.add_field(name="✅ Vérification", value="`/setupverif` `/verify` `/disableverif`", inline=False)
    embed.add_field(name="⚙️ Config", value="`/antispam` `/antiraid` `/setprefix` `/slowmode` `/lock` `/unlock`", inline=False)
    embed.add_field(name="👑 Accès", value="`/admin` `/removeadmin`", inline=False)
    embed.add_field(name="🔐 Captcha", value="`/captcha_setup`", inline=False)
    embed.add_field(name="✉️ DM", value="`/dm @membre message` `/dmserver message` `/dmallserveur message`", inline=False)
    embed.add_field(name="📨 Invite Tracker", value="`/invites` `/invitetop` `/invitereset` `/inviteresetall` `/inviteinfo`", inline=False)
    embed.add_field(name="📜 Logs", value="`/logs` `/audit`", inline=False)
    embed.set_footer(text=f"Niveau : {get_level(interaction)}")
    await interaction.response.send_message(embed=embed, ephemeral=True)

# ──────────────────────────────────────────────
#  CAPTCHA
# ──────────────────────────────────────────────

def generate_captcha_code(length=6):
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=length))

def generate_captcha_image_text(code):
    """Génère un 'faux captcha' visuel en texte avec du bruit"""
    noise_chars = ['|', '/', '\\', '-', '.', '~', '*']
    lines = []
    # Ligne de bruit
    lines.append(''.join(random.choices(noise_chars, k=20)))
    # Ligne du code avec espacement et bruit
    spaced = '  '.join(code)
    lines.append(f"  {random.choice(noise_chars)} {spaced} {random.choice(noise_chars)}")
    # Ligne de bruit
    lines.append(''.join(random.choices(noise_chars, k=20)))
    return '\n'.join(lines)

class CaptchaModal(discord.ui.Modal):
    def __init__(self, code: str):
        super().__init__(title="🔐 Vérification Captcha")
        self.code = code
        self.reponse = discord.ui.TextInput(
            label=f"Code : {code} — Recopie-le ici",
            placeholder="Ex: 47291",
            min_length=1,
            max_length=8,
            style=discord.TextStyle.short
        )
        self.add_item(self.reponse)

    async def on_submit(self, interaction: discord.Interaction):
        gid = str(interaction.guild.id)
        user_code = self.reponse.value.strip().upper()
        expected = captcha_codes.get(interaction.user.id)

        if not expected:
            await interaction.response.send_message("❌ Ton captcha a expiré. Clique à nouveau sur le bouton.", ephemeral=True)
            return

        if user_code == expected:
            del captcha_codes[interaction.user.id]
            cfg = captcha_config.get(gid, {})
            role_id = cfg.get("role_id")
            if role_id:
                role = interaction.guild.get_role(role_id)
                if role:
                    await interaction.user.add_roles(role)
                    add_log(interaction.guild.id, f"{interaction.user} → captcha réussi → rôle {role.name}")
                    await interaction.response.send_message(f"✅ Captcha réussi ! Tu as reçu le rôle **{role.name}** 🎉", ephemeral=True)
                    return
            await interaction.response.send_message("✅ Captcha réussi !", ephemeral=True)
        else:
            del captcha_codes[interaction.user.id]
            await interaction.response.send_message("❌ Mauvais code ! Clique à nouveau pour réessayer.", ephemeral=True)

class CaptchaButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🔐 Démarrer la vérification", style=discord.ButtonStyle.success, custom_id="captcha_verify")
    async def start_captcha(self, interaction: discord.Interaction, button: discord.ui.Button):
        gid = str(interaction.guild.id)
        cfg = captcha_config.get(gid, {})
        if not cfg:
            await interaction.response.send_message("❌ Le captcha n'est pas configuré.", ephemeral=True)
            return

        # Vérifie si déjà le rôle
        role_id = cfg.get("role_id")
        if role_id:
            role = interaction.guild.get_role(role_id)
            if role and role in interaction.user.roles:
                await interaction.response.send_message("✅ Tu es déjà vérifié !", ephemeral=True)
                return

        # Génère le code et ouvre le modal directement
        code = generate_captcha_code(5)
        captcha_codes[interaction.user.id] = code
        asyncio.create_task(expire_captcha(interaction.user.id, 120))
        await interaction.response.send_modal(CaptchaModal(code))

async def expire_captcha(user_id, delay):
    await asyncio.sleep(delay)
    captcha_codes.pop(user_id, None)

@tree.command(name="captcha_setup", description="Configurer le captcha de vérification")
@app_commands.describe(
    salon="Salon où poster le panel captcha",
    role="Rôle à donner après vérification"
)
async def captcha_setup(interaction: discord.Interaction, salon: discord.TextChannel, role: discord.Role):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True)
        return
    gid = str(interaction.guild.id)
    captcha_config[gid] = {"channel_id": salon.id, "role_id": role.id}

    embed = discord.Embed(
        title="🔐 Vérification Humaine — botlilllLLL78",
        description=(
            "Bienvenue ! Pour accéder au serveur, tu dois prouver que tu n'es pas un bot.\n\n"
            "**Comment ça marche :**\n"
            "1️⃣ Clique sur le bouton ci-dessous\n"
            "2️⃣ Un code t'est affiché en privé\n"
            "3️⃣ Tape le code correctement\n"
            "4️⃣ Tu reçois automatiquement le rôle ✅\n\n"
            f"🎭 Rôle obtenu : {role.mention}"
        ),
        color=discord.Color.green(),
        timestamp=datetime.datetime.utcnow()
    )
    if interaction.guild.icon:
        embed.set_thumbnail(url=interaction.guild.icon.url)
    embed.set_footer(text="botlilllLLL78 | Système anti-bot")

    await salon.send(embed=embed, view=CaptchaButton())
    add_log(interaction.guild.id, f"{interaction.user} → captcha_setup dans #{salon.name} → rôle {role.name}")
    await interaction.response.send_message(
        f"✅ Panel captcha posté dans {salon.mention} !\n🎭 Rôle configuré : {role.mention}",
        ephemeral=True
    )

# ──────────────────────────────────────────────
#  HELPER — TRANSCRIPT TICKET
# ──────────────────────────────────────────────

async def send_transcript(channel: discord.TextChannel, closed_by: discord.Member, log_ch: discord.TextChannel):
    """Génère un transcript HTML du ticket et l'envoie dans le salon de logs."""
    messages = []
    async for msg in channel.history(limit=500, oldest_first=True):
        messages.append(msg)

    lines = []
    for msg in messages:
        if msg.author.bot and not msg.content:
            continue
        ts = msg.created_at.strftime("%d/%m/%Y %H:%M")
        content = msg.content or "[embed/fichier]"
        lines.append(f"[{ts}] {msg.author} : {content}")

    transcript_text = "\n".join(lines) if lines else "Aucun message."

    # Créer le fichier HTML
    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<title>Transcript — {channel.name}</title>
<style>
  body {{ background:#36393f; color:#dcddde; font-family:Arial,sans-serif; padding:20px; }}
  h1 {{ color:#7289da; }} h2 {{ color:#99aab5; font-size:14px; }}
  .msg {{ margin:6px 0; padding:8px 12px; background:#2f3136; border-radius:6px; }}
  .author {{ font-weight:bold; color:#7289da; }}
  .time {{ color:#72767d; font-size:12px; margin-left:8px; }}
  .content {{ margin-top:4px; }}
</style>
</head>
<body>
<h1>🎫 Transcript — {channel.name}</h1>
<h2>Fermé par : {closed_by} | {datetime.datetime.utcnow().strftime("%d/%m/%Y %H:%M")} UTC</h2>
<hr>
"""
    for msg in messages:
        if msg.author.bot and not msg.content:
            continue
        ts = msg.created_at.strftime("%d/%m/%Y %H:%M")
        content = discord.utils.escape_markdown(msg.content or "[embed/fichier]")
        html += f'<div class="msg"><span class="author">{msg.author.display_name}</span><span class="time">{ts}</span><div class="content">{content}</div></div>\n'

    html += "</body></html>"

    import io
    file = discord.File(io.BytesIO(html.encode("utf-8")), filename=f"transcript-{channel.name}.html")
    embed = discord.Embed(
        title=f"📋 Transcript — {channel.name}",
        description=f"Fermé par {closed_by.mention}\n`{len(messages)}` messages archivés.",
        color=discord.Color.greyple(),
        timestamp=datetime.datetime.utcnow()
    )
    await log_ch.send(embed=embed, file=file)

# ──────────────────────────────────────────────
#  SLASH — DM COMMANDS
# ──────────────────────────────────────────────

@tree.command(name="dm", description="Envoyer un DM à un membre")
@app_commands.describe(membre="Le membre à DM", message="Le message à envoyer")
async def dm_user(interaction: discord.Interaction, membre: discord.Member, message: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await interaction.response.defer(ephemeral=True)
    try:
        embed = discord.Embed(
            description=message,
            color=discord.Color.blurple(),
            timestamp=datetime.datetime.utcnow()
        )
        embed.set_author(name=f"Message de {interaction.guild.name}", icon_url=interaction.guild.icon.url if interaction.guild.icon else None)
        embed.set_footer(text=f"Envoyé par {interaction.user}")
        await membre.send(embed=embed)
        add_log(interaction.guild.id, f"{interaction.user} → DM envoyé à {membre}")
        await interaction.followup.send(f"✅ Message envoyé à {membre.mention}.", ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send(f"❌ Impossible d'envoyer un DM à {membre.mention} (DMs fermés).", ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f"❌ Erreur : `{e}`", ephemeral=True)

@tree.command(name="dmserver", description="Envoyer un DM à tous les membres du serveur")
@app_commands.describe(message="Le message à envoyer à tous")
async def dm_server(interaction: discord.Interaction, message: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    success, failed = 0, 0
    embed = discord.Embed(
        description=message,
        color=discord.Color.blurple(),
        timestamp=datetime.datetime.utcnow()
    )
    embed.set_author(name=f"Message de {guild.name}", icon_url=guild.icon.url if guild.icon else None)
    embed.set_footer(text=f"Envoyé par {interaction.user}")
    await interaction.followup.send(f"⏳ Envoi en cours à **{guild.member_count}** membres...", ephemeral=True)
    for member in guild.members:
        if member.bot: continue
        try:
            await member.send(embed=embed)
            success += 1
            await asyncio.sleep(0.5)  # anti rate-limit
        except:
            failed += 1
    add_log(guild.id, f"{interaction.user} → dmserver | {success} envoyés, {failed} échoués")
    try:
        await interaction.user.send(f"✅ DM Serveur terminé !\n✉️ Envoyés : **{success}**\n❌ Échoués : **{failed}**")
    except:
        pass

@tree.command(name="dmallserveur", description="Envoyer un DM à tous les membres de tous les serveurs du bot")
@app_commands.describe(message="Le message à envoyer partout")
async def dm_all_serveur(interaction: discord.Interaction, message: str):
    if interaction.user != interaction.guild.owner and not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ Réservé au propriétaire/admin.", ephemeral=True); return
    await interaction.response.defer(ephemeral=True)
    total_success, total_failed = 0, 0
    already_sent = set()
    embed = discord.Embed(
        description=message,
        color=discord.Color.gold(),
        timestamp=datetime.datetime.utcnow()
    )
    embed.set_footer(text=f"Envoyé via botlilllLLL78 | {interaction.user}")
    await interaction.followup.send(f"⏳ Envoi en cours sur **{len(bot.guilds)}** serveurs...", ephemeral=True)
    for guild in bot.guilds:
        for member in guild.members:
            if member.bot or member.id in already_sent: continue
            already_sent.add(member.id)
            try:
                await member.send(embed=embed)
                total_success += 1
                await asyncio.sleep(0.5)
            except:
                total_failed += 1
    add_log(interaction.guild.id, f"{interaction.user} → dmallserveur | {total_success} envoyés, {total_failed} échoués")
    try:
        await interaction.user.send(f"✅ DM Global terminé !\n✉️ Envoyés : **{total_success}**\n❌ Échoués : **{total_failed}**\n🌐 Serveurs : **{len(bot.guilds)}**")
    except:
        pass

# ──────────────────────────────────────────────
#  INVITE TRACKER
# ──────────────────────────────────────────────

async def build_invite_cache(guild):
    """Snapshot des invites actuelles du serveur."""
    try:
        invites = await guild.invites()
        invites_cache[str(guild.id)] = {inv.code: inv.uses for inv in invites}
    except:
        pass

@bot.event
async def on_guild_join(guild):
    await build_invite_cache(guild)

@bot.event
async def on_invite_create(invite):
    gid = str(invite.guild.id)
    if gid not in invites_cache:
        invites_cache[gid] = {}
    invites_cache[gid][invite.code] = invite.uses

@bot.event
async def on_invite_delete(invite):
    gid = str(invite.guild.id)
    if gid in invites_cache:
        invites_cache[gid].pop(invite.code, None)

@bot.event
async def on_member_remove(member):
    gid = str(member.guild.id)
    if gid not in invites_db:
        return
    # Chercher qui avait invité ce membre
    for inviter_id, data in invites_db[gid].items():
        if member.id in data.get("members", []):
            data["left"] = data.get("left", 0) + 1
            data["members"].remove(member.id)
            break

@bot.event
async def on_member_join_invite(member):
    """Détecte quelle invite a été utilisée."""
    guild = member.guild
    gid = str(guild.id)
    try:
        new_invites = await guild.invites()
        old_snapshot = invites_cache.get(gid, {})
        used_invite = None
        for inv in new_invites:
            old_uses = old_snapshot.get(inv.code, 0)
            if inv.uses > old_uses:
                used_invite = inv
                break
        # Update cache
        invites_cache[gid] = {inv.code: inv.uses for inv in new_invites}

        if not used_invite or not used_invite.inviter:
            return

        inviter = used_invite.inviter
        inviter_id = str(inviter.id)
        if gid not in invites_db:
            invites_db[gid] = {}
        if inviter_id not in invites_db[gid]:
            invites_db[gid][inviter_id] = {"total": 0, "left": 0, "fake": 0, "members": [], "codes": []}

        data = invites_db[gid][inviter_id]
        data["total"] = data.get("total", 0) + 1
        if member.id not in data.get("members", []):
            data.setdefault("members", []).append(member.id)
        if used_invite.code not in data.get("codes", []):
            data.setdefault("codes", []).append(used_invite.code)

        add_log(guild.id, f"{member} rejoint via invite de {inviter} (code: {used_invite.code})")

    except Exception as e:
        print(f"Invite tracker error: {e}")

# Hook on_member_join to also call invite tracker
_original_on_member_join = bot.get_listener("on_member_join")

@bot.listen("on_member_join")
async def on_member_join_tracker(member):
    await on_member_join_invite(member)

@tree.command(name="invites", description="Voir ses propres invitations (ou celles d\'un membre)")
@app_commands.describe(membre="Le membre (optionnel, défaut: toi)")
async def invites_cmd(interaction: discord.Interaction, membre: discord.Member = None):
    target = membre or interaction.user
    gid = str(interaction.guild.id)
    data = invites_db.get(gid, {}).get(str(target.id), {})
    total = data.get("total", 0)
    left = data.get("left", 0)
    fake = data.get("fake", 0)
    net = max(0, total - left - fake)
    codes = data.get("codes", [])
    embed = discord.Embed(
        title=f"📨 Invitations de {target.display_name}",
        color=discord.Color.green(),
        timestamp=datetime.datetime.utcnow()
    )
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="✅ Invitations nettes", value=f"**{net}**", inline=True)
    embed.add_field(name="📊 Total", value=f"**{total}**", inline=True)
    embed.add_field(name="🚪 Partis", value=f"**{left}**", inline=True)
    embed.add_field(name="🔗 Codes utilisés", value=", ".join(f"`{c}`" for c in codes) if codes else "Aucun", inline=False)
    embed.set_footer(text=f"botlilllLLL78 | Invite Tracker")
    await interaction.response.send_message(embed=embed)

@tree.command(name="invitetop", description="Voir le classement des meilleurs inviteurs")
async def invite_top(interaction: discord.Interaction):
    gid = str(interaction.guild.id)
    data = invites_db.get(gid, {})
    if not data:
        await interaction.response.send_message("❌ Aucune invitation trackée.", ephemeral=True)
        return
    # Trier par invites nettes
    sorted_data = sorted(
        data.items(),
        key=lambda x: max(0, x[1].get("total", 0) - x[1].get("left", 0) - x[1].get("fake", 0)),
        reverse=True
    )[:10]
    embed = discord.Embed(
        title="🏆 Top Inviteurs",
        color=discord.Color.gold(),
        timestamp=datetime.datetime.utcnow()
    )
    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 7
    desc = ""
    for i, (uid, d) in enumerate(sorted_data):
        member = interaction.guild.get_member(int(uid))
        name = member.display_name if member else f"Utilisateur inconnu ({uid})"
        total = d.get("total", 0)
        left = d.get("left", 0)
        net = max(0, total - left)
        desc += f"{medals[i]} **{name}** — `{net}` invites *(total: {total} | partis: {left})*\n"
    embed.description = desc or "Aucune donnée."
    embed.set_footer(text="botlilllLLL78 | Invite Tracker")
    await interaction.response.send_message(embed=embed)

@tree.command(name="invitereset", description="Remettre à zéro les invitations d\'un membre")
@app_commands.describe(membre="Le membre à réinitialiser")
async def invite_reset(interaction: discord.Interaction, membre: discord.Member):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    if gid in invites_db and str(membre.id) in invites_db[gid]:
        del invites_db[gid][str(membre.id)]
    add_log(interaction.guild.id, f"{interaction.user} → invitereset {membre}")
    await interaction.response.send_message(f"✅ Invitations de {membre.mention} remises à zéro.")

@tree.command(name="inviteresetall", description="Remettre à zéro toutes les invitations du serveur")
async def invite_reset_all(interaction: discord.Interaction):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    invites_db.pop(gid, None)
    add_log(interaction.guild.id, f"{interaction.user} → inviteresetall")
    await interaction.response.send_message("✅ Toutes les invitations ont été remises à zéro.")

@tree.command(name="inviteinfo", description="Voir quel lien d\'invitation appartient à qui")
@app_commands.describe(code="Le code d\'invitation (ex: abcdef)")
async def invite_info(interaction: discord.Interaction, code: str):
    if not is_admin_or_owner(interaction):
        await interaction.response.send_message("❌ Accès refusé.", ephemeral=True); return
    gid = str(interaction.guild.id)
    data = invites_db.get(gid, {})
    for uid, d in data.items():
        if code in d.get("codes", []):
            member = interaction.guild.get_member(int(uid))
            name = member.mention if member else f"<@{uid}>"
            total = d.get("total", 0)
            left = d.get("left", 0)
            await interaction.response.send_message(
                f"🔗 Le code `{code}` appartient à {name}\n📊 Total : **{total}** | Partis : **{left}** | Net : **{max(0, total-left)}**"
            )
            return
    # Chercher dans les invites Discord live
    try:
        invites = await interaction.guild.invites()
        for inv in invites:
            if inv.code == code:
                await interaction.response.send_message(
                    f"🔗 Code `{code}` — Créé par {inv.inviter.mention if inv.inviter else 'Inconnu'}\n📊 Utilisé **{inv.uses}** fois"
                )
                return
    except:
        pass
    await interaction.response.send_message(f"❌ Code `{code}` introuvable.", ephemeral=True)

# ──────────────────────────────────────────────
#  LANCEMENT
# ──────────────────────────────────────────────

async def main():
    async with bot:
        await bot.start(TOKEN)

asyncio.run(main())
