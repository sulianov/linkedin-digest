"""Telegram bot for sending job digest messages."""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger(__name__)

# Telegram message limit is 4096 chars
MAX_MESSAGE_LENGTH = 4000

PERMIT_EMOJI = {
    "HIGH_CONFIDENCE": "🟢",
    "LIKELY_OK": "🔵",
    "UNCERTAIN": "🟡",
    "RISKY": "🔴",
}

VERDICT_EMOJI = {
    "STRONG_MATCH": "🟢",
    "GOOD_FIT": "🔵",
    "WORTH_A_LOOK": "🟡",
    "SKIP": "⚪",
}

ACTION_EMOJI = {
    "APPLY_NOW": "🚀",
    "RESEARCH_MORE": "🔍",
    "PASS": "⏭️",
}


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    text: str,
    parse_mode: str = "HTML",
) -> bool:
    """Send a message via Telegram Bot API."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"

    try:
        resp = httpx.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": parse_mode,
                "disable_web_page_preview": True,
            },
            timeout=30.0,
        )
        resp.raise_for_status()
        result = resp.json()
        if not result.get("ok"):
            logger.error(f"Telegram API error: {result}")
            return False
        return True
    except Exception as e:
        logger.error(f"Failed to send Telegram message: {e}")
        return False


def format_digest(
    analyses: list[dict],
    total_found: int,
    total_parsed: int,
    timezone_str: str = "America/Toronto",
) -> list[str]:
    """
    Format analysis results into Telegram messages.

    Returns list of message strings (may be split if too long).
    """
    tz = ZoneInfo(timezone_str)
    now = datetime.now(tz)
    header = (
        f"<b>📋 LinkedIn Job Digest</b>\n"
        f"<i>{now.strftime('%A, %B %d, %Y • %I:%M %p %Z')}</i>\n"
        f"Found {total_parsed} jobs in {total_found} alert emails\n"
        f"Showing top {len(analyses)} matches\n"
        f"{'─' * 30}"
    )

    if not analyses:
        return [f"{header}\n\n<i>No jobs scored above threshold today. Filters may need tuning.</i>"]

    messages = []
    current_msg = header

    for i, a in enumerate(analyses, 1):
        verdict = a.get("verdict", "SKIP")
        action = a.get("action", "PASS")
        v_emoji = VERDICT_EMOJI.get(verdict, "⚪")
        a_emoji = ACTION_EMOJI.get(action, "")

        score = a.get("score", 0)
        bonus = a.get("company_bonus", 0)
        score_str = f"{score}" if not bonus else f"{score} (+{bonus} co. bonus)"

        job_block = (
            f"\n\n{v_emoji} <b>#{i} — {_escape_html(a.get('job_title', 'Unknown'))}</b>\n"
            f"🏢 {_escape_html(a.get('company', 'Unknown'))}"
        )

        if a.get("location"):
            job_block += f" • 📍 {_escape_html(a['location'])}"

        job_block += (
            f"\n📊 Score: <b>{score_str}</b> | {verdict.replace('_', ' ')}\n"
            f"💬 {_escape_html(a.get('one_liner', ''))}\n"
        )

        if a.get("comp_estimate") and a["comp_estimate"] != "Unknown":
            job_block += f"💰 Est. comp: {_escape_html(a['comp_estimate'])}\n"

        permit_risk = a.get("permit_risk", "")
        if permit_risk:
            p_emoji = PERMIT_EMOJI.get(permit_risk, "⚪")
            permit_note = a.get("permit_note", "")
            job_block += f"{p_emoji} Permit: <b>{permit_risk.replace('_', ' ')}</b>"
            if permit_note:
                job_block += f" — {_escape_html(permit_note)}"
            job_block += "\n"

        strengths = a.get("strengths", [])
        if strengths:
            job_block += f"✅ {_escape_html(' • '.join(strengths[:2]))}\n"

        concerns = a.get("concerns", [])
        if concerns:
            job_block += f"⚠️ {_escape_html(' • '.join(concerns[:2]))}\n"

        job_block += f"{a_emoji} <b>{action.replace('_', ' ')}</b>"

        if a.get("url"):
            job_block += f"\n🔗 <a href=\"{a['url']}\">View on LinkedIn</a>"

        # Check if adding this block exceeds message limit
        if len(current_msg) + len(job_block) > MAX_MESSAGE_LENGTH:
            messages.append(current_msg)
            current_msg = f"<b>📋 Digest (cont.)</b>"

        current_msg += job_block

    # Add footer
    footer = f"\n\n{'─' * 30}\n<i>Scored by Claude AI against your career profile</i>"
    if len(current_msg) + len(footer) > MAX_MESSAGE_LENGTH:
        messages.append(current_msg)
        current_msg = footer
    else:
        current_msg += footer

    messages.append(current_msg)
    return messages


def send_digest(
    analyses: list[dict],
    total_found: int,
    total_parsed: int,
    bot_token: str,
    chat_id: str,
    timezone_str: str = "America/Toronto",
) -> bool:
    """Format and send the full digest via Telegram."""
    messages = format_digest(analyses, total_found, total_parsed, timezone_str)

    success = True
    for msg in messages:
        if not send_telegram_message(bot_token, chat_id, msg):
            success = False

    return success


def send_error_notification(
    bot_token: str,
    chat_id: str,
    error_msg: str,
) -> bool:
    """Send an error notification via Telegram."""
    text = f"⚠️ <b>LinkedIn Digest Error</b>\n\n{_escape_html(error_msg)}"
    return send_telegram_message(bot_token, chat_id, text)


def _escape_html(text: str) -> str:
    """Escape HTML special characters for Telegram."""
    if not text:
        return ""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
