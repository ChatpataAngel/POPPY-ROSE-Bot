# POPPY ROSE V2.0.1 — /help command hotfix

## Symptom

Sending `/help` could produce no response. The application error was a Telegram
`BadRequest: Can't parse entities` failure.

## Cause

The help message used Telegram's legacy Markdown parse mode while including
command argument placeholders such as `GROUP_ID` and `USER_ID`. Telegram
interpreted the underscore characters as Markdown formatting delimiters and
rejected the message.

## Fix

- The `/help` message now uses Telegram HTML parse mode.
- Section headings use supported `<b>` tags; the inline `loud` example uses
  `<code>`.
- Configurable bot/group/support names are escaped with `html.escape()` before
  being inserted into the HTML message.
- A regression test checks that the help handler uses HTML and escapes dynamic
  configuration values.

## Apply the hotfix

Replace the deployed source with the contents of this ZIP, commit and push the
change, then redeploy the existing Render service. Keep the existing bot token,
MongoDB URI, owner ID, database name, and other environment variables.

After the service restarts, send `/help` in a private chat and in a test group.
The previous error may remain visible in `/ping`'s in-memory error counter until
the bot process restarts; a fresh process resets that counter.
