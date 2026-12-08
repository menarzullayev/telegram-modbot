# telegram-modbot

Telegram userbot for group moderation: NSFW images and videos (NudeNet), scam text and links,
admin commands, and metadata-only group statistics (`/stats`).

> ⚠️ The session string (`MODBOT_SESSION_STRING`) is a login. Keep it in `.env` or a sops file,
> never in the repository.

## Local run

```bash
uv sync --frozen                 # and install ffmpeg (video frames)
cp .env.example .env             # fill MODBOT_API_ID, MODBOT_API_HASH, MODBOT_SESSION_STRING
uv run python main.py --check    # connect, print status, exit
uv run python main.py            # run the bot
```

Tests: `uv run pytest`. Checks as in CI: `ruff format --check`, `ruff check`, `mypy`.

## Settings

| Variable | Meaning | Default |
|---|---|---|
| `MODBOT_API_ID`, `MODBOT_API_HASH`, `MODBOT_SESSION_STRING` | Telegram account (required) | — |
| `TARGET_CHAT_ID` | first moderated group, used once on an empty database | — |
| `LOG_CHANNEL_ID` | channel for moderation logs | — |
| `MOD_DB` | SQLite file (settings, bans, statistics) | `moderation.db` |
| `TMP_DIR`, `FFMPEG_BIN`, `MODELS_DIR` | temp files, ffmpeg binary, NudeNet model folder | `/tmp`, `ffmpeg`, `models` |
| `EXPLICIT_LABELS_JSON` | JSON list of NudeNet labels that count as explicit | built-in list |
| `HC_PING_KEY` | Healthchecks.io ping key; heartbeat off when empty | off |
| `SENTRY_DSN`, `ENVIRONMENT` | error reporting; off when DSN is empty | off, `dev` |

## Admin commands (in a moderated group, admins only)

```
/modhelp              help
/threshold 0.45       NSFW threshold (0-1)
/suspicious_low 0.30  lower bound of the suspicious band
/frames 15            video frames checked
/video on|off         video check
/warn_limit 3         warnings before an automatic ban
/whitelist <id>       protect a user from moderation
/modstats             moderation statistics
/groups               moderated groups
/delhere              remove this group from moderation
/addhere              (any admin in the group) add this group
```

Reply to a user's message, or pass a user id, for: `/ban`, `/unban`, `/kick`, `/mute [duration]`,
`/unmute`, `/warn`.

## Statistics (`/stats`, open to everyone)

Each message is stored as metadata only: user, time, group, message type and length. Message text
is not stored. Raw events are kept for 90 days; daily totals stay.

The report shows messages (today, 7 and 30 days, total), active members (DAU, WAU, MAU), joins and
leaves, the top 10 members and the media mix, and a chart of the last 30 days and 7 days by hour.

## Deployment

- **Procfile / nixpacks.toml**: `python main.py`; nixpacks adds ffmpeg.
- **Docker**: `docker build -t modbot . && docker run -d --restart unless-stopped --env-file .env
  -e MOD_DB=/data/moderation.db -v $PWD/data:/data modbot`.
  The image runs `main.py` with `src/` on the path, as uid 10001: on a Linux host run
  `sudo chown -R 10001:10001 data` once.
- **systemd**: `modbot.service` (paths there are the owner's server).

Notes:
- NudeNet and onnxruntime need about 400-600 MB RAM; 1 GB is safer.
- Keep `MOD_DB` on a persistent volume; otherwise a restart resets the settings and statistics.
- The userbot logs in with the session string, so it runs on ephemeral platforms too.

## Monitoring

With `HC_PING_KEY`, the process pings Healthchecks.io (`telegram-modbot-bot`) at start and every
minute: plain while Telegram and the database answer, `/fail` otherwise. With `SENTRY_DSN`, error
records go to Sentry with tokens redacted and no message text or user ids.
