import os
import json
import logging
from dotenv import load_dotenv
import discord
from discord import app_commands
from discord.ext import commands

from bot.db import Database
from bot.parser import parse_submission
from bot.scoring import calculate

load_dotenv()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("event-scoring-bot")

TOKEN = os.getenv("DISCORD_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
DEV_GUILD_IDS = [int(x.strip()) for x in os.getenv("DEV_GUILD_IDS", "").split(",") if x.strip()]

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.messages = True

class ReviewView(discord.ui.View):
    def __init__(self, bot, submission_id: int):
        super().__init__(timeout=7 * 24 * 60 * 60)
        self.bot = bot
        self.submission_id = submission_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "You need the Manage Server permission to review submissions.",
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.success)
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        row = await self.bot.db.submission(self.submission_id)
        if not row or row["status"] != "pending":
            await interaction.response.send_message("This submission has already been reviewed.", ephemeral=True)
            return
        evidence = json.loads(row["evidence"] or "[]")
        if not evidence:
            await interaction.response.send_message(
                "Cannot approve: this submission has no screenshot evidence. Ask the player to repost with at least one image.",
                ephemeral=True
            )
            return
        event = await self.bot.db.event_by_id(row["event_id"])
        categories = json.loads(event["categories"])
        quantities = json.loads(row["quantities"])
        result = calculate(quantities, categories, event["points_per_unit"], event["minimum_per_category"])
        updated = await self.bot.db.review_submission(
            self.submission_id, "approved", interaction.user.id, "Approved",
            result["total_points"], result["eligible"]
        )
        if not updated:
            await interaction.response.send_message("This submission has already been reviewed.", ephemeral=True)
            return
        await interaction.response.edit_message(
            content=f"✅ Submission #{self.submission_id} approved by {interaction.user.mention}. Screenshot evidence was manually reviewed.",
            embed=None, view=None
        )
        await self.bot.publish_leaderboard(event)

    @discord.ui.button(label="Reject", style=discord.ButtonStyle.danger)
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        updated = await self.bot.db.review_submission(
            self.submission_id, "rejected", interaction.user.id, "Rejected after manual review"
        )
        if not updated:
            await interaction.response.send_message("This submission has already been reviewed.", ephemeral=True)
            return
        await interaction.response.edit_message(
            content=f"❌ Submission #{self.submission_id} rejected by {interaction.user.mention}.",
            embed=None, view=None
        )

class EventGroup(app_commands.Group):
    def __init__(self, bot):
        super().__init__(name="event", description="Create and manage scoring events")
        self.bot = bot

    @app_commands.command(name="create", description="Create an event and connect its thread and leaderboard channel")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        name="Event name",
        thread_id="The thread where players will submit scores",
        leaderboard_channel="The channel where the leaderboard will be posted",
        categories="Comma-separated category names",
        points_per_unit="Points awarded per submitted unit",
        minimum_per_category="Minimum units required in EACH category; use 0 for no minimum"
    )
    async def create(self, interaction: discord.Interaction, name: str,
                     thread_id: str, leaderboard_channel: discord.TextChannel,
                     categories: str, points_per_unit: float = 1.0,
                     minimum_per_category: int = 0):
        try:
            thread = await self.bot.fetch_channel(int(thread_id))
        except (ValueError, discord.HTTPException):
            await interaction.response.send_message("I couldn't find that thread. Check its ID and my access.", ephemeral=True)
            return
        if not isinstance(thread, discord.Thread) or thread.guild.id != interaction.guild_id:
            await interaction.response.send_message("The supplied ID must belong to a thread in this server.", ephemeral=True)
            return
        category_list = [x.strip() for x in categories.split(",") if x.strip()]
        if not category_list:
            await interaction.response.send_message("Add at least one category.", ephemeral=True)
            return
        if len(category_list) > 15:
            await interaction.response.send_message("Maximum 15 categories per event.", ephemeral=True)
            return
        if points_per_unit <= 0 or minimum_per_category < 0:
            await interaction.response.send_message("Points per unit must be positive and minimum cannot be negative.", ephemeral=True)
            return
        row = await self.bot.db.create_event(
            name=name, guild_id=interaction.guild_id, thread_id=thread.id,
            leaderboard_channel_id=leaderboard_channel.id, categories=category_list,
            points_per_unit=points_per_unit, minimum_per_category=minimum_per_category
        )
        await interaction.response.send_message(
            f"✅ Created **{name}** (Event #{row['id']}).\n"
            f"Thread: {thread.mention}\nLeaderboard: {leaderboard_channel.mention}\n"
            f"Categories: {', '.join(category_list)}",
            ephemeral=True
        )

    @create.autocomplete("thread_id")
    async def autocomplete_thread(self, interaction: discord.Interaction, current: str):
        """Suggest active threads in this server; selection supplies the thread ID."""
        guild = interaction.guild
        if guild is None:
            return []
        try:
            threads = await guild.active_threads()
        except discord.HTTPException:
            return []

        query = current.casefold().strip()
        matches = [
            thread for thread in threads
            if not query or query in thread.name.casefold()
        ]
        matches.sort(key=lambda thread: thread.name.casefold())

        choices = []
        for thread in matches[:25]:
            parent_name = getattr(thread.parent, "name", "unknown channel")
            choices.append(app_commands.Choice(
                name=f"{thread.name} · #{parent_name}"[:100],
                value=str(thread.id)
            ))
        return choices

    @app_commands.command(name="leaderboard", description="Refresh an event leaderboard")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def leaderboard(self, interaction: discord.Interaction, event_id: int):
        event = await self.bot.db.event_by_id(event_id)
        if not event or event["guild_id"] != interaction.guild_id:
            await interaction.response.send_message("Event not found in this server.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await self.bot.publish_leaderboard(event)
        await interaction.followup.send("Leaderboard refreshed.", ephemeral=True)

class ScoringBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)
        self.db = Database(DATABASE_URL)

    async def setup_hook(self):
        await self.db.connect()
        self.tree.add_command(EventGroup(self))
        if DEV_GUILD_IDS:
            for guild_id in DEV_GUILD_IDS:
                guild = discord.Object(id=guild_id)
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

    async def close(self):
        await self.db.close()
        await super().close()

    async def publish_leaderboard(self, event):
        channel = self.get_channel(event["leaderboard_channel_id"])
        if channel is None:
            try:
                channel = await self.fetch_channel(event["leaderboard_channel_id"])
            except discord.HTTPException:
                log.exception("Unable to fetch leaderboard channel")
                return

        rows = await self.db.leaderboard(event["id"])
        embed = discord.Embed(
            title=f"🏆 {event['name']} — Leaderboard",
            description="Only approved submissions are included.",
            color=discord.Color.gold()
        )
        if not rows:
            embed.add_field(name="No approved submissions yet", value="Awaiting verified scores.", inline=False)
        else:
            lines = []
            for index, row in enumerate(rows[:25], start=1):
                eligibility = "✅ Eligible" if row["eligible"] else "⏳ Not eligible"
                lines.append(
                    f"**{index}.** <@{row['user_id']}> — **{row['points']:,.2f} pts** · {eligibility}"
                )
            embed.description = "\n".join(lines)
        embed.set_footer(text=f"Event ID: {event['id']} · {len(rows)} ranked players")
        message_id = event["leaderboard_message_id"]
        if message_id:
            try:
                message = await channel.fetch_message(message_id)
                await message.edit(embed=embed)
                return
            except discord.NotFound:
                pass
        message = await channel.send(embed=embed)
        await self.db.set_leaderboard_message(event["id"], message.id)

bot = ScoringBot()

@bot.event
async def on_ready():
    log.info("Logged in as %s (%s)", bot.user, bot.user.id)

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not isinstance(message.channel, discord.Thread):
        return
    event = await bot.db.event_for_thread(message.channel.id)
    if not event:
        return
    categories = json.loads(event["categories"])
    try:
        quantities = parse_submission(message.content, categories)
    except ValueError as exc:
        await message.reply(
            f"⚠️ {exc} Attach screenshots to the same message as your typed category quantities. "
            "Image-only OCR is not enabled in this version.",
            mention_author=False
        )
        return

    # Track image evidence attached to the same Discord message.
    # URLs are retained as evidence references; Discord-hosted attachments remain
    # viewable from the source message and are linked in the review card.
    evidence = [
        {
            "attachment_id": str(attachment.id),
            "filename": attachment.filename,
            "content_type": attachment.content_type or "",
            "url": attachment.url,
            "size": attachment.size,
        }
        for attachment in message.attachments
        if (attachment.content_type or "").startswith("image/")
        or attachment.filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))
    ]

    row = await bot.db.add_submission(
        event_id=event["id"], message_id=message.id, user_id=message.author.id,
        username=str(message.author), quantities=quantities, evidence=evidence
    )
    if not row:
        return

    quantity_lines = "\n".join(f"• **{k}:** {v:,}" for k, v in quantities.items())
    embed = discord.Embed(
        title=f"Submission #{row['id']} — Pending review",
        description=f"Player: {message.author.mention}\n{quantity_lines}",
        color=discord.Color.orange()
    )
    embed.add_field(name="Event", value=event["name"], inline=False)
    embed.add_field(name="Screenshot evidence", value=str(len(evidence)), inline=True)
    evidence_links = [
        f"[{item['filename']}]({item['url']})"
        for item in evidence[:8]
    ]
    if evidence_links:
        embed.add_field(name="Attached screenshots", value="\\n".join(evidence_links), inline=False)
        embed.add_field(
            name="Manual review checklist",
            value="1. Open each screenshot link.\\n2. Confirm player/game context and category quantities.\\n3. Compare evidence with the typed submission.\\n4. Approve only if the evidence supports the claim.",
            inline=False
        )
    else:
        embed.add_field(
            name="Attached screenshots",
            value="⚠️ No image attachments detected. This submission cannot be approved until the player reposts with screenshot evidence.",
            inline=False
        )
    embed.add_field(name="Source", value=f"[Jump to submission]({message.jump_url})", inline=False)
    review_channel = message.guild.get_channel(event["leaderboard_channel_id"])
    if review_channel is None:
        review_channel = await bot.fetch_channel(event["leaderboard_channel_id"])
    await review_channel.send(embed=embed, view=ReviewView(bot, row["id"]))
    evidence_notice = (
        f"📷 {len(evidence)} screenshot(s) attached."
        if evidence else
        "⚠️ No screenshot detected. Please repost with at least one screenshot; submissions without image evidence cannot be approved."
    )
    await message.reply(
        f"📥 Submission received as **#{row['id']}** and sent for admin verification. "
        f"{evidence_notice} It will count only after admin approval.",
        mention_author=False
    )

@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        message = "You need the **Manage Server** permission to use this command."
    else:
        log.exception("Application command error", exc_info=error)
        message = "Something went wrong while running that command."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)

if not TOKEN or not DATABASE_URL:
    raise RuntimeError("Set DISCORD_TOKEN and DATABASE_URL in your .env file.")

bot.run(TOKEN)
