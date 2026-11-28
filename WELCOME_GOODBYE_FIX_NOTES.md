# 👋 Welcome & Goodbye — Fix Notes

This guide records the membership-update handling changes and the checks required to validate welcome and goodbye messages after deployment.

---

## ✅ What was corrected

1. Both polling paths explicitly subscribe to Telegram's full update list (`Update.ALL_TYPES`). Telegram does not include `chat_member` in the default update subscription, so the previous configuration could miss group join / leave transitions.
2. The high-availability Render leader-election path and the single-instance polling path both use the corrected update subscription.
3. Pending Telegram updates are not deliberately discarded at each polling start or restart (`drop_pending_updates=False`).
4. Restricted members who are still in the group are handled as joins; restricted members who are no longer in the group are handled as leaves.
5. Telegram send failures are written to Render logs rather than being silently swallowed.

## 🚀 Deploy the update

1. Back up the current repository or create a branch before replacing files.
2. Apply the corrected project files while preserving the existing deployment configuration.
3. Commit and push the update to the branch connected to Render.
4. In Render, open the POPPY ROSE service and choose **Manual Deploy → Deploy latest commit**, or allow the connected Git push to trigger deployment.
5. Wait until the service is Live. Review the logs for startup errors, Telegram `409 Conflict` errors and MongoDB connection failures.
6. For a multi-instance deployment, deploy the same code to every service. All instances must share `BOT_TOKEN`, `MONGO_DB_URI` and `DB_NAME`, while each instance uses a unique `INSTANCE_ID`. Only one instance should report that it is `LEADER` and has started Telegram polling; the others should remain in standby.

> **Polling rule:** Never run two independent `getUpdates()` pollers with the same Telegram bot token. Use the shared MongoDB lease with high-availability mode, or run one polling instance only.

## 🧩 Telegram group checklist

1. Add POPPY ROSE to the target group and promote it to administrator.
2. Grant permission to send messages (and media, if the welcome post contains media).
3. Keep the bot as an administrator so Telegram can deliver the required `chat_member` updates.
4. In the affected group, run `/setwelcome` as an administrator and send the actual welcome post as the next message in that same group.
5. Confirm that the bot reports the welcome post was saved successfully.
6. Test using a different Telegram account that is genuinely joining the group. An existing member sending an ordinary message does not test a new-member join event.
7. To configure the farewell message, use `/setgoodbye` and send the post. Use `/setwelcome off` or `/setgoodbye off` to disable the respective message.

## 🔎 Verification checklist

| Check | Expected result |
| --- | --- |
| `HANDLERS_REGISTERED` | Membership and bot-status handlers are registered |
| `CHAT_MEMBER_UPDATE_RECEIVED` | Telegram delivered a membership update |
| `MEMBER_JOIN_DETECTED` | The incoming transition is classified as a join |
| `WELCOME_LOOKUP_STARTED` | The saved welcome setting is checked for the group |
| `WELCOME_SENT` | Telegram accepted the welcome message |
| `/welcomecheck` | Reports the bot's current membership status and saved welcome configuration |

For more diagnostic detail, follow the [Secure Logging & Welcome Diagnostics guide](SECURE_LOGGING_GUIDE.md).

## ⚠️ Verification limits

Source-level checks can validate syntax and handler registration, but actual message delivery must be tested against the live Telegram bot, Render service, group permissions and MongoDB configuration. A local test alone cannot confirm Telegram delivery.

## 🔐 Security reminder

A previously supplied deployment archive included local environment files (including `.env` variants) and a nested frontend environment file. Any credentials that were present in those files should be treated as exposed: rotate the Telegram bot token through [@BotFather](https://t.me/BotFather), rotate the MongoDB user's password / connection URI, and replace `DASHBOARD_API_KEY` in Render. Do not commit environment files; keep secrets in the deployment platform's environment settings.

---

<sub>POPPY ROSE · Membership event handling</sub>
