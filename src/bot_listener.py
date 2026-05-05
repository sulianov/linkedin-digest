"""Telegram bot listener — triggers digest pipeline on command."""

import asyncio
import logging
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.gmail_client import fetch_alert_emails, parse_job_links
from src.job_fetcher import enrich_jobs
from src.analyzer import analyze_batch
from src.telegram_bot import send_digest, send_error_notification

load_dotenv(PROJECT_ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(PROJECT_ROOT / "digest.log"),
    ],
)
logger = logging.getLogger("linkedin-digest-bot")


def load_config() -> dict:
    with open(PROJECT_ROOT / "config.yaml") as f:
        return yaml.safe_load(f)


async def cmd_digest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /digest command. Optional: /digest 48 for custom lookback hours."""
    chat_id = str(update.effective_chat.id)
    allowed_chat_id = os.getenv("TELEGRAM_CHAT_ID")

    # Only respond to the authorized user
    if chat_id != allowed_chat_id:
        await update.message.reply_text("⛔ Unauthorized.")
        return

    # Parse optional lookback hours
    lookback = 24
    if context.args:
        try:
            lookback = int(context.args[0])
        except ValueError:
            await update.message.reply_text("Usage: /digest [hours]\nExample: /digest 48")
            return

    await update.message.reply_text(f"⏳ Scanning last {lookback}h of alerts...")

    try:
        config = load_config()
        api_key = os.getenv("ANTHROPIC_API_KEY")
        bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
        gmail_config = config.get("gmail", {})

        # Step 1: Fetch emails
        emails = fetch_alert_emails(
            sender_filter=gmail_config.get("sender_filter", "jobs-noreply@linkedin.com"),
            lookback_hours=lookback,
            max_emails=gmail_config.get("max_emails", 50),
        )

        if not emails:
            await update.message.reply_text("📭 No alert emails found in that window.")
            return

        # Step 2: Parse job links
        jobs = parse_job_links(emails)
        if not jobs:
            await update.message.reply_text(
                f"Found {len(emails)} emails but no job links parsed."
            )
            return

        await update.message.reply_text(
            f"📨 Found {len(jobs)} jobs in {len(emails)} emails. Analyzing..."
        )

        # Step 3: Enrich
        enriched = enrich_jobs(jobs, delay=2.0)

        # Step 4: Analyze
        analyses = analyze_batch(enriched, config, api_key)

        # Step 5: Send digest
        tz = config.get("telegram", {}).get("timezone", "America/Toronto")
        send_digest(analyses, len(emails), len(jobs), bot_token, chat_id, tz)

    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        await update.message.reply_text(f"❌ Error: {str(e)[:500]}")


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start command."""
    await update.message.reply_text(
        "👋 LinkedIn Job Digest Bot\n\n"
        "Commands:\n"
        "/digest — Run digest (last 24h)\n"
        "/digest 48 — Run digest (last 48h)\n"
        "/digest 720 — Run digest (last 30 days)\n"
        "/status — Check if bot is alive"
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /status command."""
    chat_id = str(update.effective_chat.id)
    allowed_chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if chat_id != allowed_chat_id:
        await update.message.reply_text("⛔ Unauthorized.")
        return

    await update.message.reply_text("✅ Bot is running and listening.")


def main():
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not bot_token:
        logger.error("TELEGRAM_BOT_TOKEN not set in .env")
        sys.exit(1)

    app = Application.builder().token(bot_token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("digest", cmd_digest))
    app.add_handler(CommandHandler("status", cmd_status))

    logger.info("Bot started. Listening for commands...")
    app.run_polling()


if __name__ == "__main__":
    main()
