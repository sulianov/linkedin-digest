"""Gmail client for fetching and parsing LinkedIn job alert emails."""

import base64
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
CREDENTIALS_DIR = Path(__file__).parent.parent / "credentials"
TOKEN_PATH = CREDENTIALS_DIR / "token.json"
CREDENTIALS_PATH = CREDENTIALS_DIR / "gmail_credentials.json"


def get_gmail_service():
    """Authenticate and return Gmail API service."""
    creds = None

    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_PATH.exists():
                raise FileNotFoundError(
                    f"Gmail credentials not found at {CREDENTIALS_PATH}. "
                    "See README.md for setup instructions."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_PATH), SCOPES
            )
            creds = flow.run_local_server(port=0)

        CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
        TOKEN_PATH.write_text(creds.to_json())

    return build("gmail", "v1", credentials=creds)


def fetch_alert_emails(
    sender_filter: str = "jobs-noreply@linkedin.com",
    lookback_hours: int = 24,
    max_emails: int = 50,
) -> list[dict]:
    """
    Fetch LinkedIn job alert emails from Gmail.

    Returns list of dicts with keys: subject, date, body_html, body_text
    """
    service = get_gmail_service()

    after_ts = int(
        (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).timestamp()
    )
    query = f"from:{sender_filter} after:{after_ts}"

    results = (
        service.users()
        .messages()
        .list(userId="me", q=query, maxResults=max_emails)
        .execute()
    )

    messages = results.get("messages", [])
    if not messages:
        return []

    emails = []
    for msg_ref in messages:
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=msg_ref["id"], format="full")
            .execute()
        )
        emails.append(_parse_email(msg))

    return emails


def _parse_email(msg: dict) -> dict:
    """Extract subject, date, and body from a Gmail message."""
    headers = {h["name"].lower(): h["value"] for h in msg["payload"]["headers"]}

    subject = headers.get("subject", "")
    date_str = headers.get("date", "")

    body_html = ""
    body_text = ""

    payload = msg["payload"]
    parts = payload.get("parts", [])

    if not parts:
        # Single-part message
        body_html, body_text = _extract_body(payload)
    else:
        # Multipart message
        for part in parts:
            mime = part.get("mimeType", "")
            if mime == "text/html":
                body_html = _decode_body(part)
            elif mime == "text/plain":
                body_text = _decode_body(part)
            elif mime.startswith("multipart/"):
                # Nested multipart
                for sub in part.get("parts", []):
                    sub_mime = sub.get("mimeType", "")
                    if sub_mime == "text/html" and not body_html:
                        body_html = _decode_body(sub)
                    elif sub_mime == "text/plain" and not body_text:
                        body_text = _decode_body(sub)

    return {
        "subject": subject,
        "date": date_str,
        "body_html": body_html,
        "body_text": body_text,
    }


def _extract_body(payload: dict) -> tuple[str, str]:
    """Extract HTML and text body from a single payload."""
    mime = payload.get("mimeType", "")
    decoded = _decode_body(payload)
    if mime == "text/html":
        return decoded, ""
    elif mime == "text/plain":
        return "", decoded
    return "", ""


def _decode_body(part: dict) -> str:
    """Decode base64url-encoded body data."""
    data = part.get("body", {}).get("data", "")
    if not data:
        return ""
    return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")


def parse_job_links(emails: list[dict]) -> list[dict]:
    """
    Extract job posting info from LinkedIn alert email HTML.

    Returns list of dicts with: title, company, location, url, email_subject, email_date
    """
    jobs = []
    seen_job_ids = set()

    # Simple pattern: find all LinkedIn job view URLs
    link_pattern = re.compile(
        r'https://www\.linkedin\.com/(?:comm/)?jobs/view/(\d+)',
        re.IGNORECASE,
    )

    for email in emails:
        html = email.get("body_html", "") or email.get("body_text", "")
        if not html:
            continue

        # Unescape HTML entities so &amp; becomes &
        html_unescaped = html.replace("&amp;", "&")

        for match in link_pattern.finditer(html_unescaped):
            job_id = match.group(1)

            if job_id in seen_job_ids:
                continue
            seen_job_ids.add(job_id)

            # Build clean URL without tracking params
            url = f"https://www.linkedin.com/jobs/view/{job_id}"

            # Try to extract title from email subject as fallback
            subject = email.get("subject", "")
            title_hint = ""
            # Subject format: "your job alert for SEARCH_TERM in LOCATION..."
            subject_match = re.search(r'job alert for ["\u201c]?(.+?)["\u201d]?\s+(?:in|has)', subject, re.IGNORECASE)
            if subject_match:
                title_hint = subject_match.group(1).strip()

            jobs.append(
                {
                    "title": title_hint or f"Job {job_id}",
                    "company": "",
                    "location": "",
                    "url": url,
                    "email_subject": subject,
                    "email_date": email.get("date", ""),
                }
            )

    return jobs
