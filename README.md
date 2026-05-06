# LinkedIn Job Digest

A local Mac app that monitors LinkedIn job alert emails in Gmail, analyzes them against your career profile using Claude AI, and delivers a scored daily digest via Telegram.
![Screenshot](Screenshot_20260505-210413.png)
## Architecture

```
LinkedIn Job Alerts (email)
  → Gmail API (OAuth2, local credentials)
  → Parse job links + metadata
  → Fetch full job descriptions
  → Claude API analysis + scoring
  → Telegram Bot delivery
```

## Prerequisites

- Python 3.11+
- Google Cloud project with Gmail API enabled
- Anthropic API key
- Telegram Bot token

## Setup

### 1. Python Environment

```bash
cd linkedin-digest
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Gmail API Credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (e.g., "LinkedIn Digest")
3. Enable the **Gmail API**: APIs & Services → Library → search "Gmail API" → Enable
4. Create OAuth 2.0 credentials:
   - APIs & Services → Credentials → Create Credentials → OAuth client ID
   - Application type: **Desktop app**
   - Download the JSON file
5. Rename and place it:
   ```bash
   mv ~/Downloads/client_secret_*.json credentials/gmail_credentials.json
   ```
6. Configure the OAuth consent screen:
   - User type: **External** (then add your own email as a test user)
   - Scopes: `gmail.readonly`

### 3. Anthropic API Key

1. Go to [console.anthropic.com](https://console.anthropic.com/)
2. Create an API key
3. Add to your `.env` file (see below)

### 4. Telegram Bot

1. Message [@BotFather](https://t.me/BotFather) on Telegram
2. Send `/newbot`, follow prompts, get the bot token
3. Message your new bot, then get your chat ID:
   ```bash
   curl https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates
   ```
   Look for `"chat":{"id":YOUR_CHAT_ID}` in the response
4. Add both to your `.env` file

### 5. Environment Variables

```bash
cp .env.example .env
# Edit .env with your actual values
```

### 6. Configuration

```bash
cp config.yaml.example config.yaml
# Edit config.yaml with your career profile, target companies, and scoring preferences
```

### 7. First Run (authenticates Gmail)

```bash
source venv/bin/activate
python src/main.py
```

This will open a browser window for Gmail OAuth on first run. After authenticating, a `credentials/token.json` is saved for future runs.

### 8. Schedule with launchd (Mac)

```bash
# Edit the plist to set your correct paths
cp com.linkedin-digest.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.linkedin-digest.plist
```

To run at different times, edit the `StartCalendarInterval` in the plist file.

To unload:
```bash
launchctl unload ~/Library/LaunchAgents/com.linkedin-digest.plist
```

## Configuration

Edit `config.yaml` to customize:
- Scoring weights
- Target companies (boosted in scoring)
- Alert sender filter
- Max jobs per digest
- LLM model selection

## Manual Run

```bash
source venv/bin/activate
python src/main.py              # Full pipeline
python src/main.py --dry-run    # Analyze but don't send Telegram
python src/main.py --lookback 48 # Check last 48 hours instead of default 24
```
