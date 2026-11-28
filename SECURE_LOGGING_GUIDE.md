# 🔐 Secure Logging & Welcome Diagnostics

This guide explains how POPPY ROSE reduces sensitive information in console logs and how to trace a welcome-message issue without exposing credentials or private message content.

---

## 🛡️ Logging protections

The application applies the following protections to console output and diagnostic summaries:

- Python console records use a redacting formatter, including formatted log arguments and exception tracebacks.
- Successful Telegram API request logs from `httpx` / `httpcore` are reduced to `WARNING`, because request URLs can contain the bot token.
- Common sensitive values are masked before console output, including Telegram bot tokens, MongoDB / PostgreSQL / MySQL connection strings, bearer credentials, common API-key / secret / password fields, GitHub tokens and AWS access-key IDs.
- Error summaries exposed through `/api/status` and `/ping` are sanitized before they are stored or displayed.
- Welcome / goodbye diagnostics record membership transitions, status changes, configuration lookups and send outcomes without logging message contents or credentials.
- Polling does not deliberately discard pending Telegram updates when it starts or restarts.

> **Important:** redaction is defense in depth, not a guarantee that every possible secret format will be recognized. Never log environment variables, request headers, bot objects, raw configuration dictionaries or message contents.

## ⚙️ Render log level

Set this in the Render service's environment settings:

```text
LOG_LEVEL=INFO
```

Use `LOG_LEVEL=DEBUG` only temporarily while diagnosing a specific issue, then return to `INFO`.

## 👋 Trace a welcome-message failure

After deploying, test with a genuinely new account joining the affected group and inspect the Render logs in chronological order:

| Log event | What it tells you |
| --- | --- |
| `HANDLERS_REGISTERED` | Membership and bot-status handlers were registered |
| `Telegram polling started` | This instance became the active poller in high-availability mode |
| `BOT_MEMBERSHIP_STATUS_CHANGED` | Telegram reported a status change for the bot itself; `BOT_NOT_ADMIN` means administrator status needs attention |
| `CHAT_MEMBER_UPDATE_RECEIVED` | Telegram delivered a `chat_member` update to the bot |
| `MEMBER_JOIN_DETECTED` | The received status transition qualifies as a join |
| `WELCOME_LOOKUP_STARTED` | The bot began looking up the saved welcome for this group |
| `WELCOME_SENT` | Telegram accepted the welcome message |

### Common outcomes

| What you see | What to check |
| --- | --- |
| No `CHAT_MEMBER_UPDATE_RECEIVED` | Verify the bot is an administrator in the affected group, the correct instance is polling, and no second independent poller is using the same token |
| `WELCOME_NOT_CONFIGURED` | Run `/setwelcome` in that same group and send the welcome post as the next message |
| `WELCOME_SEND_FAILED` | Check the Telegram error class, the bot's send-message / send-media permission and whether the saved media or message is still valid |
| `BOT_NOT_ADMIN` | Promote the bot to administrator and grant the required permissions |

## 🧰 Welcome check command

Run `/welcomecheck` in the affected group. It checks the bot's current Telegram membership status and the saved welcome configuration.

A service-message fallback is also registered. When Telegram includes the corresponding service update, the application logs `NEW_CHAT_MEMBERS_SERVICE_UPDATE_RECEIVED`. This is a fallback, not a replacement for administrator status: Telegram may omit those service messages in some supergroups, while `chat_member` updates require the bot to be an administrator.

## 🔒 Credential hygiene

- Keep `BOT_TOKEN`, database URIs, dashboard API keys and deployment secrets in private environment settings.
- Do not paste credentials into logs, issue reports, screenshots or support conversations.
- If a credential has appeared in a public file, log or shared archive, treat it as exposed and rotate it.
- Revoke an exposed Telegram token through [@BotFather](https://t.me/BotFather), then update the deployment environment.
- Replace any exposed database password / URI and `DASHBOARD_API_KEY` in the relevant services.

---

<sub>POPPY ROSE · Secure operations and diagnostics</sub>
