"""LinkedIn Job Digest — Main Pipeline."""

import argparse
import logging
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.gmail_client import fetch_alert_emails, parse_job_links
from src.job_fetcher import enrich_jobs
from src.analyzer import analyze_batch
from src.telegram_bot import send_digest, send_error_notification

# Load environment
load_dotenv(PROJECT_ROOT / ".env")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(PROJECT_ROOT / "digest.log"),
    ],
)
logger = logging.getLogger("linkedin-digest")


def load_config() -> dict:
    """Load configuration from config.yaml."""
    config_path = PROJECT_ROOT / "config.yaml"
    if not config_path.exists():
        logger.error(f"Config file not found: {config_path}")
        sys.exit(1)

    with open(config_path) as f:
        return yaml.safe_load(f)


def run(dry_run: bool = False, lookback: int = None):
    """Execute the full digest pipeline."""
    config = load_config()

    # Validate env vars
    api_key = os.getenv("ANTHROPIC_API_KEY")
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not api_key:
        logger.error("ANTHROPIC_API_KEY not set in .env")
        sys.exit(1)

    if not dry_run and (not bot_token or not chat_id):
        logger.error("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID required (unless --dry-run)")
        sys.exit(1)

    gmail_config = config.get("gmail", {})
    lookback_hours = lookback or gmail_config.get("lookback_hours", 24)

    try:
        # Step 1: Fetch emails
        logger.info(f"Fetching LinkedIn alert emails (last {lookback_hours}h)...")
        emails = fetch_alert_emails(
            sender_filter=gmail_config.get("sender_filter", "jobs-noreply@linkedin.com"),
            lookback_hours=lookback_hours,
            max_emails=gmail_config.get("max_emails", 50),
        )
        logger.info(f"Found {len(emails)} alert emails")

        if not emails:
            logger.info("No alert emails found. Nothing to do.")
            if not dry_run and config.get("telegram", {}).get("send_empty_digest", True):
                send_digest([], 0, 0, bot_token, chat_id)
            return

        # Step 2: Parse job links from emails
        logger.info("Parsing job links from emails...")
        jobs = parse_job_links(emails)
        logger.info(f"Extracted {len(jobs)} unique job links")

        if not jobs:
            logger.info("No job links found in emails.")
            if not dry_run:
                send_digest([], len(emails), 0, bot_token, chat_id)
            return

        # Step 3: Enrich with full descriptions
        logger.info("Fetching full job descriptions...")
        enriched = enrich_jobs(jobs, delay=2.0)
        with_desc = sum(1 for j in enriched if j.get("description"))
        logger.info(f"Fetched descriptions for {with_desc}/{len(enriched)} jobs")

        # Step 4: Analyze with Claude
        logger.info("Analyzing jobs with Claude...")
        analyses = analyze_batch(enriched, config, api_key)
        logger.info(f"{len(analyses)} jobs passed scoring threshold")

        # Step 5: Send digest
        if dry_run:
            logger.info("=== DRY RUN — Results ===")
            for a in analyses:
                logger.info(
                    f"  [{a.get('score', 0):3d}] {a.get('verdict', '?'):15s} "
                    f"{a.get('job_title', '?')} @ {a.get('company', '?')} "
                    f"— {a.get('one_liner', '')}"
                )
            logger.info("=== DRY RUN — No Telegram sent ===")
        else:
            logger.info("Sending digest via Telegram...")
            tz = config.get("telegram", {}).get("timezone", "America/Toronto")
            success = send_digest(
                analyses, len(emails), len(jobs), bot_token, chat_id, tz
            )
            if success:
                logger.info("Digest sent successfully!")
            else:
                logger.error("Failed to send one or more digest messages")

    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        if not dry_run and bot_token and chat_id:
            send_error_notification(bot_token, chat_id, str(e))
        raise


def main():
    parser = argparse.ArgumentParser(description="LinkedIn Job Digest")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Analyze but don't send Telegram messages",
    )
    parser.add_argument(
        "--lookback",
        type=int,
        default=None,
        help="Hours to look back for emails (overrides config)",
    )
    args = parser.parse_args()

    run(dry_run=args.dry_run, lookback=args.lookback)


if __name__ == "__main__":
    main()
