<div align="center">
  <img src="POPPY-ROSE_BANNER.png" alt="POPPY ROSE — Your Telegram Group Guardian" width="100%" />
  <h1>🌹 POPPY ROSE</h1>
  <p><strong>Your Telegram Group Guardian</strong></p>
  <p>Smart moderation · Group protection · Owner control</p>
  <p>
    <a href="https://github.com/ChatpataAngel/POPPY-ROSE-Bot">Source repository</a>
    · <a href="frontend/README.md">Dashboard guide</a>
    · <a href="SECURE_LOGGING_GUIDE.md">Secure logging</a>
    · <a href="WELCOME_GOODBYE_FIX_NOTES.md">Welcome / goodbye guide</a>
  </p>
</div>

---

## ✨ What is POPPY ROSE?

**POPPY ROSE** is a Telegram group-management bot built with `python-telegram-bot` and MongoDB. It brings everyday moderation, group protection, administration tools, welcome and goodbye messages, and owner-level controls into one bot.

The project also includes an optional multi-instance deployment mode. Multiple service instances can share a MongoDB-backed leader lease so that only one instance polls Telegram at a time, while standby instances remain available for monitoring and planned failover.

## 🌸 Feature overview

| Area | What it provides |
| --- | --- |
| 🛡️ Moderation | Ban, unban, kick, mute, unmute, warnings and warning management |
| 🔐 Group protection | Lock, unlock and purge tools |
| 👋 Member experience | Configurable welcome and goodbye posts, plus welcome diagnostics |
| 🧰 Admin tools | Promote, demote, pin, unpin, member information, rules and saved notes |
| 👑 Owner controls | Owner help, stats, announcements, broadcasts and owner management |
| 🌐 Cluster dashboard | A browser dashboard for monitoring and controlling up to four configured instances |
| ♻️ High availability | MongoDB lease-based leader election and standby failover |
| 🧾 Safer diagnostics | Redaction of common credentials and sensitive connection strings in console logs |

## 🤖 Command groups

| Category | Commands |
| --- | --- |
| **Moderation** | `/ban` · `/unban` · `/kick` · `/mute` · `/unmute` · `/warn` · `/warnings` · `/unwarn` |
| **Protection** | `/lock` · `/unlock` · `/purge` |
| **Group management** | `/promote` · `/demote` · `/pin` · `/unpin` · `/info` · `/setwelcome` · `/welcomecheck` · `/setrules` · `/save` · `/get` · `/delnote` |
| **Global owner** | `/god` · `/ownerhelp` · `/stats` · `/broadcast` · `/announce` · `/addowner` · `/delowner` |

Command availability depends on the caller's permissions and the command's scope. Group-administrator commands and global-owner commands are intentionally separate.

## 🔒 Security and permissions

`OWNER_ID` is mandatory and identifies the primary global owner. Additional global owners can be added only by an already-authorized owner with `/addowner`.

- `/start` **never** grants ownership.
- Legacy or non-explicit owner records are ignored.
- A normal user, group administrator, or group creator cannot run global-owner-only commands unless their personal Telegram ID is explicitly recognized as a global owner.
- Anonymous group administrators can use ordinary group-administrator commands, but cannot be treated as global owners because Telegram does not expose their personal account ID in that message.

### Permission matrix

| Sender | Group-admin commands | Global-owner commands |
| --- | :---: | :---: |
| Normal member | ❌ | ❌ |
| Group administrator | ✅ | ❌ |
| Group creator | ✅ | ❌ |
| Anonymous administrator | ✅ | ❌ |
| Explicit global owner | ✅ | ✅ |

Keep `BOT_TOKEN`, database connection strings and `DASHBOARD_API_KEY` private. Never commit real credentials or paste them into support chats.

## 🚀 Quick start

### 1. Get the project

```bash
git clone https://github.com/ChatpataAngel/POPPY-ROSE-Bot.git
cd POPPY-ROSE-Bot
```

### 2. Create and activate a virtual environment

```bash
python -m venv .venv

# Windows PowerShell
.venv\Scripts\Activate.ps1

# Linux / macOS
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure the environment

Set these values in your deployment platform's environment settings (or in your private local shell environment):

| Variable | Purpose |
| --- | --- |
| `BOT_TOKEN` | Telegram bot token from [@BotFather](https://t.me/BotFather) |
| `MONGO_DB_URI` | MongoDB connection URI |
| `OWNER_ID` | Numeric Telegram user ID of the primary global owner |

For multi-instance deployments, also configure `DB_NAME`, `DASHBOARD_API_KEY`, `INSTANCE_ID` and `HA_ENABLED` as described below.

### 5. Start the bot

```bash
python -m src
```

## 🧩 Telegram group setup

1. Add the bot to the target group.
2. Promote it to administrator.
3. Grant the permissions required by the commands you plan to use, especially sending messages, deleting messages, restricting or banning members, pinning messages and managing group content.
4. To receive the full `chat_member` updates used by welcome/goodbye handling, the bot must be an administrator.
5. Configure welcome and goodbye posts from the group using `/setwelcome` and `/setgoodbye` as applicable; see the [welcome and goodbye guide](WELCOME_GOODBYE_FIX_NOTES.md).

Anonymous administrators are supported for normal group-admin actions. Authorization verifies Telegram's `GroupAnonymousBot` message identity and checks that the sender-chat is the current group; anonymous administrators are not global owners.

## ♻️ Multi-instance deployment

POPPY ROSE can run across multiple Render services with one bot token when high-availability mode is enabled. Telegram must have only **one active `getUpdates()` poller per bot token**. The MongoDB lease elects one leader; the other instances stay in standby and can serve their health and dashboard endpoints.

### Configure the instances

1. Create up to four Render services from this repository.
2. Set the same `BOT_TOKEN`, `MONGO_DB_URI`, `DB_NAME`, `OWNER_ID` and `DASHBOARD_API_KEY` on every instance.
3. Give each service a different `INSTANCE_ID` (for example, `poppy-1`, `poppy-2`, `poppy-3` and `poppy-4`).
4. Keep `HA_ENABLED=true` on every instance.
5. Deploy the same code to every service.

### How leader election works

| Setting / behavior | Default or result |
| --- | --- |
| `LEASE_POLL_SECONDS` | 5 seconds between lease checks |
| `LEASE_TTL_SECONDS` | 45-second lease lifetime |
| Leader failure | Another instance can take over after the lease expires; the documented recovery window is approximately 50 seconds |
| Standby role | Does not poll Telegram, but continues to expose health and dashboard APIs while the service is running |

The lease is stored in MongoDB and renewed atomically. If MongoDB becomes unavailable, leadership is treated as unknown; instances retain their current role until MongoDB responds again. This avoids deliberately creating two leaders during a database outage.

Set `HA_ENABLED=0` only for a single-instance deployment. In that mode, run exactly one active polling process for the token. Never start independent polling processes with the same token.

## 🖥️ Web dashboard

The `frontend/` directory contains a dependency-free static dashboard for monitoring and controlling configured instances. It can be deployed to Vercel with **Root Directory = `frontend`** and no build step.

The dashboard provides:

- A status card for each configured service, including leader / follower / offline role, uptime, latency, lease details and recent errors.
- A cluster summary and shared user/group statistics when the API key is configured.
- A planned **Force re-sync** action that asks the current leader to release its lease so a standby can take over.
- Configurable auto-refresh, which also pings configured services while the dashboard is open.

Start with the [frontend dashboard guide](frontend/README.md). Treat the dashboard API key as a secret: the frontend stores its configuration in the browser's `localStorage`, so use only a trusted browser profile and device.

## 🔌 REST endpoints

Each running instance exposes the following dashboard API routes:

| Endpoint | Authentication | Purpose |
| --- | --- | --- |
| `GET /api/status` | Public | Role, uptime, errors and lease information |
| `GET /api/health` | Public | Readiness response (`200` / `503`) |
| `GET /api/stats` | `X-API-Key` | Shared user and group counts |
| `POST /api/leadership/release` | `X-API-Key` | Planned leader release / failover |

The Render health endpoint `/health` is served by Waitress.

## 🧯 Telegram rate-limit safety

The bot includes pacing and failure controls for high-volume actions:

- `/broadcast` and `/announce` are paced by `BROADCAST_DELAY` (default: one send per second; configured values are clamped to the supported range of 0.2–30 seconds).
- Telegram flood-control responses (`RetryAfter`) cause the sender to pause before retrying.
- Broadcasts stop after eight consecutive failures, and unavailable groups are deactivated automatically.
- `/purge` deletion work is throttled and also respects Telegram flood control.
- Polling uses `drop_pending_updates=False`, so queued updates are not deliberately discarded during a restart or failover.

Do not use the bot for unsolicited or abusive bulk messaging. Keep the bot token private; revoke and replace it through [@BotFather](https://t.me/BotFather) if it is exposed.

## 🩺 Troubleshooting and diagnostics

- **Welcome message not sent:** run `/welcomecheck` in the affected group and follow the event sequence in [Secure Logging and Welcome Diagnostics](SECURE_LOGGING_GUIDE.md).
- **Bot cannot moderate:** confirm that it is an administrator with the specific permission required by the command.
- **Repeated `409 Conflict` errors:** make sure there is only one active poller, or confirm that every service shares the same MongoDB lease configuration and unique `INSTANCE_ID`.
- **Dashboard statistics or failover controls are unavailable:** check the shared `DASHBOARD_API_KEY` and the `X-API-Key` configuration.
- **MongoDB connection errors:** verify `MONGO_DB_URI`, network access and database permissions in the deployment environment.

## 🧪 Tests

```bash
pip install pytest
pytest tests -v
```

The repository's test suite includes static AST checks, handler-registration checks and in-process HTTP / high-availability smoke tests. It does not contact Telegram or MongoDB.

## 📚 Project guides

| Guide | Contents |
| --- | --- |
| [Secure logging and welcome diagnostics](SECURE_LOGGING_GUIDE.md) | Redaction behavior, Render logging and welcome-event troubleshooting |
| [Welcome / goodbye fix notes](WELCOME_GOODBYE_FIX_NOTES.md) | Join/leave update handling, deployment checklist and verification limits |
| [Frontend dashboard guide](frontend/README.md) | Dashboard configuration and Vercel deployment |

---

<div align="center">
  <strong>Created &amp; developed by <a href="https://github.com/ChatpataAngel">Chatpata Angel</a> 🌹</strong>
  <br />
  <sub>POPPY ROSE · Telegram Group Management</sub>
</div>


## POPPY ROSE V2 — group protection commands

The V2 protection modules are opt-in per group. Add the bot as an administrator
and grant only the permissions needed for enabled features (delete messages,
restrict members, invite users, and pin messages). Balanced protection requires the bot to be able to delete messages and restrict members.

### Protection

- `/protection balanced` — enable the Balanced defaults (6 messages / 8 seconds, anti-raid monitoring, CAPTCHA, conservative URL heuristics). `/protection off` disables those automatic modules.
- `/setflood 6 8` or `/setflood off` — customize message-rate moderation.
- `/antiraid on|off` — detects join bursts and applies CAPTCHA to new members.
- `/captcha on|off` — math-button verification; unverified messages are deleted. CAPTCHA answers are stored in MongoDB so a leader change does not automatically clear pending verification.
- `/antibot on|off` — removes messages posted by non-admin bot accounts.
- `/antiscam on|off` — conservative checks for URL shorteners, punycode hosts and IP-address links. This is a heuristic, not a guarantee that all scams are detected.
- `/blocklist add phrase`, `/blocklist remove phrase`, `/blocklist` — text/phrase filter; exact usernames can be added as `@username`, file extensions as `file:.exe`, and custom emoji IDs as `emoji:ID`.
- `/blockaction delete|warn|mute|kick|ban` — choose the blocklist response; use punitive actions cautiously.
- `/locktypes`, `/lock TYPE`, `/unlock TYPE` — message-type restrictions.
- `/antichannel on|off`, `/antiservice on|off` — channel-sent and service-message cleanup.
- `/approve` or `/unapprove` — reply to a member to manage exemptions.

### Admin tools and community

- `/setlog CHAT_ID` and `/unsetlog` — moderation log destination.
- `/report reason` — reply to a message to report it.
- `/filter trigger reply text` and `/stop trigger` — custom auto-replies.
- `/groupstats` — message, join and deletion counters.
- `/admincache` — fetches the current Telegram admin list.
- `/save name text` or reply to a message with `/save name`; `/get name`, `/getprivate name`, `/delnote name`.
- `/pin loud` — loud pin; `/permapin` to protect a replied-to/current pinned message; `/permapin off` disables it.
- `/newfed name`, `/joinfed ID`, `/leavefed ID`, `/fedban ID USER_ID`, `/fedunban ID USER_ID` — opt-in cross-group moderation. Every group joins a federation explicitly.

### Authorized message relay

Configure `/maingc GROUP_ID` and `/dumpgc GROUP_ID` in a private chat with the bot.
Group administrators must run `/relaynotice on` in BOTH endpoint groups; this
posts a notice that messages may be copied to the configured destination. The
operator must be an administrator in both groups. Then use `/forwarder on`,
`/forwarder off`, or `/forwarder status` in private chat. The relay copies new
messages only; it does not silently export history. Disable the notice in either
group to stop forwarding. Protected content cannot be copied by Telegram.

### Driver update

The database layer uses PyMongo's asynchronous client (`AsyncMongoClient`);
Motor is no longer required. The application now uses PyMongo `AsyncMongoClient` as recommended by MongoDB. Install dependencies with `pip install -r requirements.txt`.
