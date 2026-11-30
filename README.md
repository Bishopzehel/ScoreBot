# Universal Discord Event Scoring Bot

A multi-event Discord bot that reads player score submissions from configured threads, parses category quantities, queues submissions for admin review, and publishes approved scores to a separate leaderboard channel.

## Current MVP behavior

- Multiple independent events per Discord server.
- Each event has its own submission thread, leaderboard channel, categories, points-per-unit value, and per-category minimum.
- Players submit one category per line, for example:
  ```
  Artifacts: 12000
  Cryocubes: 15000
  Wild Cat Gold: 11000
  ```
- The bot uses the Discord message author as the submitting player. It does not trust a typed player name.
- Recognized submissions are stored as **pending**.
- Image attachments (PNG, JPG, JPEG, WEBP, GIF) on the submission message are recorded as evidence metadata and linked in the admin review card.
- Reviewers can open the original screenshots from the review card and jump to the source Discord message.
- Admins with **Manage Server** permission approve or reject using buttons in the leaderboard channel.
- Manual screenshot review is mandatory: approval is blocked unless at least one image attachment was included with the submission.
- Every approval or rejection is recorded in a `submission_audit` table with reviewer ID, action, note, and timestamp.
- Only approved submissions count toward the leaderboard.
- The leaderboard is edited in place after each approval.

## Requirements

- Python 3.10+
- A Discord application/bot with a token
- A PostgreSQL database (Supabase Postgres works)
- A Discord server where you can invite the bot

## Discord Developer Portal setup

1. Create an application at https://discord.com/developers/applications.
2. Open **Bot** and create the bot user.
3. Enable the **Message Content Intent** under Privileged Gateway Intents.
4. Copy the bot token. Keep it private.
5. Under **OAuth2 → URL Generator**, select scopes `bot` and `applications.commands`.
6. Suggested bot permissions: View Channels, Send Messages, Send Messages in Threads, Read Message History, Embed Links.
7. Invite the bot to your server and ensure it can view the event threads and leaderboard channel.

## Database setup

Create a Supabase project or use an existing PostgreSQL database. Copy its connection string into `DATABASE_URL`. Use the direct/session-pooler connection string appropriate for your hosting environment. The bot creates its two tables on first startup.

## Run locally

```bash
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env
# Edit .env and add your token and database URL
python -m bot.main
```

For Windows PowerShell, use `Copy-Item .env.example .env` instead of `copy` if needed.

Set `DEV_GUILD_IDS` to your test server ID for faster slash-command registration during development. Leave it empty for global command sync (global commands can take longer to appear).

## Create an event

Run this command as a server admin:

`/event create`

Provide:
- `name`: Event name
- `thread_id`: ID of the existing Discord thread used for submissions (enable Developer Mode in Discord, then right-click the thread and choose Copy Channel ID)
- `leaderboard_channel`: Channel where the leaderboard and review cards appear
- `categories`: Comma-separated category names, e.g. `Artifacts, Cryocubes, Wild Cat Gold`
- `points_per_unit`: Score multiplier applied to every submitted unit
- `minimum_per_category`: Minimum quantity required in each category for eligibility; set to `0` to disable the minimum

Then ask players to submit category lines in that event thread.

Refresh any event leaderboard with `/event leaderboard event_id:<id>`.

## Important scoring semantics

This starter uses a simple generic formula:

`total_points = sum(approved category quantities) × points_per_unit`

Eligibility is checked independently:

- Every configured category must meet `minimum_per_category`.
- The sum across categories must be at least `minimum_per_category × number_of_categories`.

This is a baseline scoring rule, not a universal rule for every competition. Category-specific multipliers, weighted formulas, title awards, tie-breakers, evidence attachments, and richer correction commands are planned extensions and should be configured before using the bot for a live competition.

## Security and operational notes

- Never commit `.env` or share your bot token/database password.
- Use a dedicated bot account and grant only the channel permissions it needs.
- Keep the bot running on an always-on host for live thread monitoring.
- Back up the database before event finals.
- The current review buttons are restricted to members with Manage Server permission.
- Screenshot evidence is tracked by attachment ID, filename, content type, size, and Discord attachment URL. Keep the original Discord message; the bot stores references rather than downloading images into permanent object storage.
- The current version does not perform OCR or automatically validate screenshot contents. Players must include category quantities as text in the same message, and admins inspect the linked evidence before approving.

## Next development milestones

1. Category-specific point multipliers and per-event scoring formulas.
2. Admin correction/reopen commands with audit history.
3. Durable screenshot storage (e.g. Supabase Storage), evidence-required event settings, and attachment auditing.
4. Optional OCR/image analysis to extract visible quantities, followed by human approval.
5. Event close/reopen and finalization.
6. Tie-break rules, special titles, and prize configuration.
7. Automated tests and deployment configuration.

<!-- Deployment trigger: slash-command parameter-name fix is in bot/main.py. -->
