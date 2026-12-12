# POPPY ROSE V2 release notes

## Added

- Balanced, strict, and off protection presets.
- Per-group anti-flood, anti-raid, CAPTCHA, conservative suspicious-URL checks, anti-bot, anti-channel, and anti-service controls.
- Message-type locks including forwards, stickers, media, voice, video notes, polls, contacts, locations, animations, channels, and service messages.
- Blocklist support for text phrases, exact usernames (`@username`), file extensions (`file:.exe`), and custom emoji IDs (`emoji:ID`).
- Configurable blocklist actions: delete, warn, mute, kick, or ban.
- Member approvals, custom filters, moderation log routing, message reports, and group activity counters.
- Notes can store text or a reference to a source message; `/getprivate` sends notes in a private chat.
- Opt-in federations with cross-group ban/unban operations.
- Loud pins and a configurable persistent pin.
- Per-operator group relay using `/maingc`, `/dumpgc`, and `/forwarder`. The relay requires group administrators in both groups and an explicit visible `/relaynotice on` in both endpoints. It copies new messages only.
- More granular Telegram administrator permission checks and safer promotion defaults.
- Unmute no longer blindly grants every permission.
- Motor replaced with PyMongo's async client (`AsyncMongoClient`).
- High-availability lease release now records local withdrawal to prevent the same instance immediately reclaiming a manually released lease.

## Important limitations

- The anti-scam check is heuristic (known URL shorteners, punycode hostnames, and IP-address URLs). It is not a live threat-intelligence or reputation service and cannot identify every scam.
- CAPTCHA is a lightweight group-message math challenge. Telegram bots generally cannot initiate private messages to users who have not started the bot, so the challenge is posted in the group. Unverified messages are deleted while the challenge is pending.
- Anti-raid uses a per-process in-memory join window; pending CAPTCHA records persist in MongoDB.
- Group counters begin accumulating after this version is deployed; they do not reconstruct historic activity.
- Federations only apply to groups that explicitly join the same federation. Bot permissions in each group are still required for actions there.
- Relay is transparent, administrator-authorized copying of new messages only. It does not export chat history, bypass protected content, or relay forwarded/channel-sent content.
- Telegram permissions, bot privacy settings, group configuration, MongoDB connectivity, and actual deployment behavior must be verified in your environment.

## Verification performed in this build environment

- Python compilation: passed.
- Static/security test subset: 26 passed, 1 skipped (when all selected static suites are included).
- Full runtime/integration tests could not be completed in the build environment because optional runtime dependencies were unavailable and package installation had no network access.

## V2.0.2 — Rose-style anonymous administrator verification

- Anonymous-admin commands that require a specific Telegram right now show a one-time **Verify admin & run** button.
- The person who presses the button is looked up live with Telegram `getChatMember`; the required right is checked on that real account.
- If the person is not an administrator or lacks the required right, the command is not run.
- If verification succeeds, the original command is executed once using the verified clicker's identity and the original command arguments/reply target.
- Verification requests expire after three minutes, are single-use, and are not treated as permanent permission grants or cached admin status.
- Named administrators receive a clear permission-specific message when a required Telegram right is missing.
