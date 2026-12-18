# TRMNL AI Usage

A small, dependency-free Python publisher that displays Claude Code and
Codex/ChatGPT quota usage on a TRMNL e-ink screen.

![TRMNL AI Usage dashboard on a white TRMNL OG](docs/trmnl-ai-usage-og-white.png)

The dashboard shows:

- Claude Code weekly usage, five-hour usage, and Fable weekly usage.
- Codex weekly usage and available usage-reset credits.
- An optional second Claude account's weekly, Fable, and five-hour usage in a
  compact bottom strip.
- Natural reset dates, days remaining, and an ahead-of-pace warning.
- Progress bars where the fill is percentage used and the vertical marker is
  elapsed time in the quota window.

## Requirements

- Python 3.11 or newer.
- Claude Code installed and authenticated as the same OS user.
- Codex CLI installed and authenticated as the same OS user.
- A TRMNL Private Plugin configured with the **Webhook** strategy.
- Linux with user-level systemd for the included timer, or another scheduler of
  your choice.

The script uses only the Python standard library.

## TRMNL setup

1. Create a TRMNL **Private Plugin**.
2. Select the **Webhook** strategy.
3. Open **Edit Markup**, select the **Full** view, paste the contents of
   `trmnl-markup.html`, and save.
4. Copy the private plugin's webhook URL.
5. Add the plugin to the desired device playlist.

## Install

Install the publisher and systemd units:

```sh
install -d ~/.local/share/trmnl-ai-usage
install -d ~/.config/trmnl-ai-usage
install -d ~/.config/systemd/user

install -m 755 usage_meter.py ~/.local/share/trmnl-ai-usage/
install -m 644 trmnl-markup.html ~/.local/share/trmnl-ai-usage/
install -m 644 systemd/trmnl-ai-usage.service ~/.config/systemd/user/
install -m 644 systemd/trmnl-ai-usage.timer ~/.config/systemd/user/
```

Copy `config.example.json` to
`~/.config/trmnl-ai-usage/config.json`, then replace its placeholder:

```json
{
  "trmnl_webhook_url": "https://trmnl.com/api/custom_plugins/replace-with-your-private-plugin-id"
}
```

Protect it:

```sh
chmod 600 ~/.config/trmnl-ai-usage/config.json
```

## Second Claude account

If you have more than one Claude account, the dashboard can show a second one in
a compact strip below Codex.  The strip is hidden entirely unless the second
account is configured, so the two-row layout is unchanged without it.

> **Do not use `claude setup-token` for this.**  Tokens it prints are scoped for
> inference only, and the usage endpoint rejects them with HTTP 403
> `OAuth token does not meet scope requirement user:profile`.  The strip then
> reports the account as expired or unauthorized even though the token is valid.

Sign the second account in with a full interactive login, in its own
configuration directory so your primary login is not disturbed:

```sh
CLAUDE_CONFIG_DIR=~/.claude-second claude
# then run /login inside Claude Code and choose the second account
```

Point `~/.config/trmnl-ai-usage/config.json` at that directory's credentials
file, which is read on every run:

```json
{
  "trmnl_webhook_url": "https://trmnl.com/api/custom_plugins/replace-with-your-private-plugin-id",
  "claude_second_account": {
    "label": "PERSONAL",
    "credentials_path": "~/.claude-second/.credentials.json"
  }
}
```

`label` is the chip printed at the left of the strip; keep it short.

The access token in that file lasts only about eight hours, and this publisher
does not refresh it.  Claude Code refreshes it whenever it runs with that
`CLAUDE_CONFIG_DIR`, so the strip stays current only while that login is in
regular use.  An `oauth_token` key is also accepted, but it has the same scope
requirement and never refreshes, so it is useful mainly for testing.

Test collection without publishing:

```sh
~/.local/share/trmnl-ai-usage/usage_meter.py --dry-run
```

Publish once:

```sh
~/.local/share/trmnl-ai-usage/usage_meter.py
```

Enable the 15-minute timer:

```sh
systemctl --user daemon-reload
systemctl --user enable --now trmnl-ai-usage.timer
systemctl --user start trmnl-ai-usage.service
```

## Operations

Check the timer and recent runs:

```sh
systemctl --user list-timers trmnl-ai-usage.timer
systemctl --user status trmnl-ai-usage.timer
journalctl --user -u trmnl-ai-usage.service -n 20 --no-pager
```

The default cadence is every 15 minutes. To use another scheduler, run
`usage_meter.py` as the same user that owns the Claude Code and Codex sessions.

TRMNL caps webhook payloads at 2 KB, so the publisher sends only the fields
`trmnl-markup.html` renders; `--dry-run` prints that published payload and
reports its size.  The full collected snapshot, including fields that are not
published, is kept in the state file.

State is stored at:

```text
~/.local/state/trmnl-ai-usage/state.json
```

The last snapshot is retained so the display can preserve recent values when
one provider is temporarily unavailable.

## Docker

The `Dockerfile` packages the publisher for hosts that run their jobs in containers. Run it
as the user whose CLIs are signed in, with that user's paths mounted at the same places and
`HOME` set to match:

```sh
docker build -t trmnl-ai-usage .
docker run --rm --user "$(id -u):$(id -g)" -e HOME="$HOME" \
  -v "$HOME/.claude/.credentials.json:$HOME/.claude/.credentials.json:ro" \
  -v "$HOME/.codex:$HOME/.codex" \
  -v "$HOME/.config/trmnl-ai-usage:$HOME/.config/trmnl-ai-usage:ro" \
  -v "$HOME/.local/state/trmnl-ai-usage:$HOME/.local/state/trmnl-ai-usage" \
  trmnl-ai-usage
```

`~/.codex` is writable because Codex's app server refreshes its login there. Create the state
folder first. A second Claude account read from a credentials file needs that file mounted too.

## Refreshing markup safely

TRMNL renders plugin markup separately from device delivery:

1. Save the **Full** view in the markup editor.
2. Use **Force Refresh** in the plugin settings.
3. Wait for a new **Rendered — manual refresh** entry in the plugin activity
   log.
4. Then press the device button once, or wait for its next natural refresh.

Pressing the device button before rendering finishes may deliver the previous
screen.

## Notes and limitations

- Usage endpoints and response formats are controlled by Anthropic and OpenAI
  and may change.
- Codex reset credits require a Codex CLI version whose app server implements
  `account/rateLimits/read`. Older versions fall back to the web usage endpoint.
- Fable usage appears only when the Claude account returns a model-scoped Fable
  limit.
- Quota values are displayed as percentage **used**, not percentage remaining.
- “Ahead of pace” means the used percentage is ahead of a linear burn rate for
  the elapsed portion of that quota window. No warning is shown when usage is
  on or below pace.

## Package contents

```text
CLAUDE.md
LICENSE
README.md
config.example.json
usage_meter.py
trmnl-markup.html
systemd/
  trmnl-ai-usage.service
  trmnl-ai-usage.timer
Dockerfile
```
