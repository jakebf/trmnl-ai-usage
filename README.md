# TRMNL AI Usage

A small, dependency-free Python publisher that displays Claude Code and
Codex/ChatGPT quota usage on a TRMNL e-ink screen.

![TRMNL AI Usage dashboard on a white TRMNL OG](docs/trmnl-ai-usage-og-white.png)

The dashboard shows:

- Claude Code weekly usage, five-hour usage, and Fable weekly usage.
- Codex weekly usage and available usage-reset credits.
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

State is stored at:

```text
~/.local/state/trmnl-ai-usage/state.json
```

The last snapshot is retained so the display can preserve recent values when
one provider is temporarily unavailable.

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
```
