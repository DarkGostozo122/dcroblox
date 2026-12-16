import os
import json
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GUILD_ID = int(os.getenv("GUILD_ID", "0"))
VERIFICATION_CHANNEL_ID = int(os.getenv("VERIFICATION_CHANNEL_ID", "0"))
VERIFIED_ROLE_ID = int(os.getenv("VERIFIED_ROLE_ID", "0"))
ADMIN_ROLE_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_ROLE_IDS", "").split(",")
    if value.strip().isdigit()
}
TIMEZONE_NAME = os.getenv("TIMEZONE", "America/Sao_Paulo")
TZ = ZoneInfo(TIMEZONE_NAME)
DATA_FILE = Path("data.json")

if not TOKEN:
    raise RuntimeError("Configure DISCORD_TOKEN no arquivo .env")
if not all([GUILD_ID, VERIFICATION_CHANNEL_ID, VERIFIED_ROLE_ID]):
    raise RuntimeError("Configure GUILD_ID, VERIFICATION_CHANNEL_ID e VERIFIED_ROLE_ID no .env")

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


def load_data():
    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}
    else:
        data = {}
    data.setdefault("auto_enabled", False)
    data.setdefault("scheduled_at", None)
    data.setdefault("pending", {})
    return data


data = load_data()


def save_data():
    DATA_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def is_admin(member: discord.Member) -> bool:
    if member.guild_permissions.administrator:
        return True
    return any(role.id in ADMIN_ROLE_IDS for role in member.roles)


def is_image_attachment(attachment: discord.Attachment) -> bool:
    if attachment.content_type and attachment.content_type.startswith("image/"):
        return True
    return Path(attachment.filename).suffix.lower() in {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"
    }


def collect_images(message: discord.Message) -> list:
    found = [a for a in message.attachments if is_image_attachment(a)]
    # mensagens encaminhadas guardam os anexos dentro de message_snapshots
    for snapshot in getattr(message, "message_snapshots", None) or []:
        found.extend(a for a in snapshot.attachments if is_image_attachment(a))
    return found


async def get_verified_role(guild: discord.Guild):
    role = guild.get_role(VERIFIED_ROLE_ID)
    if role is None:
        raise RuntimeError("O cargo configurado não foi encontrado no servidor.")
    return role


async def grant_verified(member: discord.Member):
    role = await get_verified_role(member.guild)
    if role not in member.roles:
        await member.add_roles(role, reason="Verificação pelo bot")
    return role


async def update_review_message(guild: discord.Guild, record: dict, text: str):
    channel = guild.get_channel(record.get("review_channel_id"))
    if channel is None:
        return
    try:
        review_message = await channel.fetch_message(record["review_message_id"])
        embed = review_message.embeds[0] if review_message.embeds else discord.Embed(
            title="Verificação"
        )
        embed.color = discord.Color.green() if "aprovad" in text.lower() else discord.Color.red()
        embed.add_field(name="Resultado", value=text, inline=False)
        await review_message.edit(embed=embed, view=None)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, KeyError):
        pass


async def approve_all_pending(guild: discord.Guild):
    pending_items = list(data["pending"].items())
    approved = 0
    failed = 0

    for source_message_id, record in pending_items:
        if record.get("status") != "pending":
            continue
        member = guild.get_member(int(record["user_id"]))
        if member is None:
            try:
                member = await guild.fetch_member(int(record["user_id"]))
            except (discord.NotFound, discord.HTTPException):
                failed += 1
                continue
        try:
            await grant_verified(member)
            record["status"] = "approved"
            record["result"] = "Aprovado por um administrador."
            save_data()
            await update_review_message(
                guild, record, "Aprovado por um administrador."
            )
            try:
                await member.send(
                    f"✅ Sua verificação no servidor **{guild.name}** foi aprovada! "
                    "Você recebeu o cargo Verificado."
                )
            except discord.Forbidden:
                pass
            approved += 1
        except (discord.Forbidden, discord.HTTPException, RuntimeError):
            failed += 1

    return approved, failed


async def activate_auto(guild: discord.Guild, announce_channel=None):
    data["auto_enabled"] = True
    data["scheduled_at"] = None
    save_data()

    approved, failed = await approve_all_pending(guild)

    if announce_channel is not None:
        await announce_channel.send(
            "🟢 **Modo de aprovação automática ativado!**\n"
            f"Solicitações pendentes aprovadas: **{approved}**.\n"
            + (f"Não foi possível concluir: **{failed}**." if failed else "")
        )


class ReviewView(discord.ui.View):
    def __init__(self, source_message_id: int, user_id: int):
        super().__init__(timeout=None)
        self.source_message_id = source_message_id
        self.user_id = user_id

        approve = discord.ui.Button(
            label="Aprovar",
            emoji="✅",
            style=discord.ButtonStyle.success,
            custom_id=f"verify:approve:{source_message_id}:{user_id}"
        )
        reject = discord.ui.Button(
            label="Recusar",
            emoji="❌",
            style=discord.ButtonStyle.danger,
            custom_id=f"verify:reject:{source_message_id}:{user_id}"
        )
        approve.callback = self.approve_callback
        reject.callback = self.reject_callback
        self.add_item(approve)
        self.add_item(reject)

    async def check_admin(self, interaction: discord.Interaction):
        if not isinstance(interaction.user, discord.Member) or not is_admin(interaction.user):
            await interaction.response.send_message(
                "⛔ Somente administradores autorizados podem decidir verificações.",
                ephemeral=True
            )
            return False
        return True

    async def approve_callback(self, interaction: discord.Interaction):
        if not await self.check_admin(interaction):
            return
        record = data["pending"].get(str(self.source_message_id))
        if not record or record.get("status") != "pending":
            await interaction.response.send_message(
                "Esta solicitação já foi resolvida.", ephemeral=True
            )
            return
        guild = interaction.guild
        member = guild.get_member(self.user_id) if guild else None
        if guild is None or member is None:
            await interaction.response.send_message(
                "Não encontrei o usuário no servidor.", ephemeral=True
            )
            return
        try:
            await grant_verified(member)
        except (discord.Forbidden, discord.HTTPException, RuntimeError) as exc:
            await interaction.response.send_message(
                f"Não consegui entregar o cargo. Confira as permissões e a hierarquia do bot. ({exc})",
                ephemeral=True
            )
            return

        record["status"] = "approved"
        record["result"] = f"Aprovado por {interaction.user}"
        save_data()
        await interaction.response.edit_message(
            content=f"✅ **Verificação aprovada** — {member.mention} recebeu o cargo.",
            embed=None,
            view=None
        )
        try:
            await member.send(
                f"✅ Sua verificação no servidor **{guild.name}** foi aprovada! "
                "Você recebeu o cargo Verificado."
            )
        except discord.Forbidden:
            pass

    async def reject_callback(self, interaction: discord.Interaction):
        if not await self.check_admin(interaction):
            return
        record = data["pending"].get(str(self.source_message_id))
        if not record or record.get("status") != "pending":
            await interaction.response.send_message(
                "Esta solicitação já foi resolvida.", ephemeral=True
            )
            return
        guild = interaction.guild
        member = guild.get_member(self.user_id) if guild else None
        record["status"] = "rejected"
        record["result"] = f"Recusado por {interaction.user}"
        save_data()
        await interaction.response.edit_message(
            content=f"❌ **Verificação recusada** — {member.mention if member else f'<@{self.user_id}>'}.",
            embed=None,
            view=None
        )
        if member:
            try:
                await member.send(
                    f"❌ Sua verificação no servidor **{guild.name}** foi recusada. "
                    "Confira as instruções e fale com a equipe se precisar."
                )
            except discord.Forbidden:
                pass


@bot.event
async def on_ready():
    guild_obj = discord.Object(id=GUILD_ID)
    try:
        await bot.tree.sync(guild=guild_obj)
    except discord.HTTPException as exc:
        print(f"Falha ao sincronizar comandos: {exc}")

    for source_id, record in data["pending"].items():
        if record.get("status") == "pending":
            bot.add_view(ReviewView(int(source_id), int(record["user_id"])))

    if not scheduled_activation.is_running():
        scheduled_activation.start()

    print(f"Bot conectado como {bot.user}")


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or message.guild is None:
        return
    if message.channel.id != VERIFICATION_CHANNEL_ID:
        return

    images = collect_images(message)
    if not images:
        await message.reply(
            "📸 Envie sua comprovação como imagem anexada neste canal. "
            "Depois ela será analisada pela equipe.",
            mention_author=False
        )
        return

    member = message.author
    if data["auto_enabled"]:
        try:
            await grant_verified(member)
            await message.reply(
                f"✅ {member.mention}, sua imagem foi recebida e sua verificação "
                "foi aprovada por um administrador! Você recebeu o cargo **Verificado**.",
                mention_author=False
            )
        except (discord.Forbidden, discord.HTTPException, RuntimeError):
            await message.reply(
                "⚠️ Recebi sua imagem, mas não consegui entregar o cargo. "
                "Avise um administrador.",
                mention_author=False
            )
        return

    embed = discord.Embed(
        title="📋 Nova solicitação de verificação",
        description=(
            f"**Usuário:** {member.mention}\n"
            f"**ID:** `{member.id}`\n"
            "**Status:** 🟡 Aguardando análise de um administrador."
        ),
        color=discord.Color.gold()
    )
    embed.set_image(url=images[0].url)
    if len(images) > 1:
        embed.add_field(
            name="Outras imagens",
            value="\n".join(a.url for a in images[1:5]),
            inline=False
        )

    review_message = await message.channel.send(
        content="🔎 **Análise de verificação**",
        embed=embed,
        view=ReviewView(message.id, member.id)
    )
    data["pending"][str(message.id)] = {
        "user_id": member.id,
        "review_channel_id": message.channel.id,
        "review_message_id": review_message.id,
        "status": "pending",
        "submitted_at": datetime.now(TZ).isoformat()
    }
    save_data()

    await message.reply(
        "⏳ **Sua print foi recebida!**\n"
        "Ela está em análise e aguardando um administrador aceitar ou recusar "
        "sua verificação. Você será avisado quando houver uma decisão.",
        mention_author=False
    )


@bot.tree.command(
    name="autoaprovar",
    description="Agenda a ativação da aprovação automática contínua."
)
@app_commands.guilds(discord.Object(id=GUILD_ID))
@app_commands.describe(horario="Horário no formato 22:00 (fuso configurado no bot)")
async def autoaprovar(interaction: discord.Interaction, horario: str):
    if not isinstance(interaction.user, discord.Member) or not is_admin(interaction.user):
        await interaction.response.send_message("⛔ Apenas administradores.", ephemeral=True)
        return

    try:
        hour, minute = map(int, horario.split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except ValueError:
        await interaction.response.send_message(
            "Use o formato HH:MM, por exemplo: `22:00`.", ephemeral=True
        )
        return

    now = datetime.now(TZ)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)

    data["scheduled_at"] = target.isoformat()
    save_data()
    await interaction.response.send_message(
        f"⏰ Aprovação automática agendada para **{target:%d/%m/%Y às %H:%M}** "
        f"(fuso {TIMEZONE_NAME}). Quando ativar, o bot também aprovará as solicitações pendentes.",
        ephemeral=True
    )


@bot.tree.command(
    name="desativar_auto",
    description="Desativa a aprovação automática e volta para análise manual."
)
@app_commands.guilds(discord.Object(id=GUILD_ID))
async def desativar_auto(interaction: discord.Interaction):
    if not isinstance(interaction.user, discord.Member) or not is_admin(interaction.user):
        await interaction.response.send_message("⛔ Apenas administradores.", ephemeral=True)
        return
    data["auto_enabled"] = False
    data["scheduled_at"] = None
    save_data()
    await interaction.response.send_message(
        "🔴 Modo automático desativado. Novas verificações voltarão para análise manual.",
        ephemeral=True
    )


@bot.tree.command(
    name="status_verificacao",
    description="Mostra o status atual do sistema de verificação."
)
@app_commands.guilds(discord.Object(id=GUILD_ID))
async def status_verificacao(interaction: discord.Interaction):
    if not isinstance(interaction.user, discord.Member) or not is_admin(interaction.user):
        await interaction.response.send_message("⛔ Apenas administradores.", ephemeral=True)
        return

    pending_count = sum(
        1 for item in data["pending"].values() if item.get("status") == "pending"
    )
    if data["auto_enabled"]:
        status = "🟢 Aprovação automática contínua ATIVADA"
    elif data["scheduled_at"]:
        scheduled = datetime.fromisoformat(data["scheduled_at"])
        status = f"⏰ Ativação agendada para {scheduled:%d/%m/%Y às %H:%M}"
    else:
        status = "🟡 Aprovação manual"
    await interaction.response.send_message(
        f"**Status:** {status}\n**Solicitações pendentes:** {pending_count}\n"
        f"**Fuso horário:** {TIMEZONE_NAME}",
        ephemeral=True
    )


@tasks.loop(seconds=15)
async def scheduled_activation():
    scheduled = data.get("scheduled_at")
    if not scheduled:
        return
    try:
        target = datetime.fromisoformat(scheduled)
    except ValueError:
        data["scheduled_at"] = None
        save_data()
        return
    if datetime.now(TZ) >= target:
        guild = bot.get_guild(GUILD_ID)
        if guild is not None:
            channel = guild.get_channel(VERIFICATION_CHANNEL_ID)
            await activate_auto(guild, channel)


@scheduled_activation.before_loop
async def before_scheduled_activation():
    await bot.wait_until_ready()


if __name__ == "__main__":
    bot.run(TOKEN)
