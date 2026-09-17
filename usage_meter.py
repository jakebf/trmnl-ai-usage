#!/usr/bin/env python3
"""Publish Claude Code and Codex subscription meters to a TRMNL webhook.

Reads the credentials created by the official CLIs, fetches only current quota
windows, and posts a small, token-free payload to TRMNL.  No dependencies.
"""

from __future__ import annotations

import argparse
import json
import os
import select
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

HOME = Path.home()
CONFIG_PATH = HOME / ".config" / "trmnl-ai-usage" / "config.json"
STATE_PATH = HOME / ".local" / "state" / "trmnl-ai-usage" / "state.json"
TIMEOUT_SECONDS = 20

CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
CODEX_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"


class MeterError(RuntimeError):
    """An expected provider or configuration failure safe to show as status."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def friendly_reset_time(timestamp: str | None) -> str | None:
    """Return a compact, local-time description of a quota's natural reset."""
    if not isinstance(timestamp, str) or not timestamp:
        return None
    try:
        reset = datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None

    now = datetime.now().astimezone()
    seconds = (reset - now).total_seconds()
    if seconds <= 0:
        return "soon"
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"in {minutes} min"
    hours = round(minutes / 60)
    if hours < 24:
        return f"in {hours}h"
    if reset.date() == now.date() + timedelta(days=1):
        return reset.strftime("tomorrow %-m/%-d · %-I:%M %p")
    if (reset.date() - now.date()).days <= 7:
        return reset.strftime("%a %-m/%-d · %-I:%M %p")
    return reset.strftime("%b %-d · %-I:%M %p")


def compact_reset_time(timestamp: str | None) -> str | None:
    """Return a narrow supporting-label version of a natural reset."""
    if not isinstance(timestamp, str) or not timestamp:
        return None
    try:
        reset = datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None

    now = datetime.now().astimezone()
    if (reset - now).total_seconds() <= 0:
        return "soon"
    return reset.strftime("%a %-m/%-d · %-I:%M %p")


def reset_days_remaining(timestamp: str | None) -> str | None:
    """Return a calendar-day countdown for weekly reset labels."""
    if not isinstance(timestamp, str) or not timestamp:
        return None
    try:
        reset = datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None

    days = (reset.date() - datetime.now().astimezone().date()).days
    if days <= 0:
        return None
    unit = "day" if days == 1 else "days"
    return f"in {days} {unit}"


def add_linear_pace(window: dict[str, Any] | None, duration_minutes: int) -> dict[str, Any] | None:
    """Warn when quota use is ahead of an even burn rate."""
    if not isinstance(window, dict) or duration_minutes <= 0:
        return window
    reset_raw = window.get("resets_at")
    used = window.get("used_percent")
    if not isinstance(reset_raw, str) or not isinstance(used, (int, float)):
        return window
    try:
        reset = datetime.fromisoformat(reset_raw.replace("Z", "+00:00"))
    except ValueError:
        return window

    duration = timedelta(minutes=duration_minutes)
    elapsed = utc_now() - (reset - duration)
    if elapsed.total_seconds() < 0 or elapsed > duration:
        return window

    duration_days = duration.total_seconds() / 86400
    elapsed_days = elapsed.total_seconds() / 86400
    window["elapsed_percent"] = max(
        0,
        min(100, round((elapsed.total_seconds() / duration.total_seconds()) * 100)),
    )
    used_equivalent_days = (used / 100) * duration_days
    pace_days = round(used_equivalent_days - elapsed_days, 1)
    window["pace_days"] = pace_days
    if pace_days >= 0.2:
        window["pace_status"] = "ahead"
        window["pace_label"] = f"{pace_days:g}d ahead of pace"
        window["pace_short"] = f"{pace_days:g}d ahead"
    else:
        window["pace_status"] = "on_or_below_pace"
    return window


def read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError as exc:
        raise MeterError(f"missing required JSON file ({path.name})") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise MeterError(f"cannot read JSON file ({path.name})") from exc
    if not isinstance(value, dict):
        raise MeterError(f"invalid JSON object ({path.name})")
    return value


def atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def request_json(
    url: str,
    *,
    headers: dict[str, str],
    method: str = "GET",
    body: bytes | None = None,
) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read()
    except urllib.error.URLError as exc:
        raise MeterError("network request failed") from exc

    try:
        decoded = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MeterError(f"invalid response from {urllib.parse.urlparse(url).netloc}") from exc
    if not isinstance(decoded, dict):
        raise MeterError(f"invalid response from {urllib.parse.urlparse(url).netloc}")
    return status, decoded


def normalize_window(raw: Any, *, epoch_reset: bool = False) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    utilization = raw.get("utilization", raw.get("used_percent"))
    if not isinstance(utilization, (int, float)):
        return None
    # Both Claude's `utilization` and Codex's `used_percent` are percentage
    # points. In particular, Claude's 1.0 means 1%, not a 0–1 ratio.
    used = utilization
    used = max(0, min(100, round(used)))
    reset = raw.get("resets_at")
    if epoch_reset:
        reset = raw.get("reset_at")
        if isinstance(reset, (int, float)) and reset > 0:
            reset = datetime.fromtimestamp(reset, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        else:
            reset = None
    elif not isinstance(reset, str) or not reset:
        reset = None
    return {
        "used_percent": used,
        "remaining_percent": 100 - used,
        "resets_at": reset,
        "reset_friendly": friendly_reset_time(reset),
        "reset_compact": compact_reset_time(reset),
        "reset_countdown": reset_days_remaining(reset),
    }


def claude_model_limit(usage: dict[str, Any], display_name: str) -> dict[str, Any] | None:
    """Normalize a model-scoped Claude limit from the usage response."""
    limits = usage.get("limits")
    if not isinstance(limits, list):
        return None
    for limit in limits:
        if not isinstance(limit, dict):
            continue
        scope = limit.get("scope")
        model = scope.get("model") if isinstance(scope, dict) else None
        if not isinstance(model, dict) or model.get("display_name") != display_name:
            continue
        return normalize_window(
            {
                "utilization": limit.get("percent"),
                "resets_at": limit.get("resets_at"),
            }
        )
    return None


def claude_usage(access_token: str) -> dict[str, Any]:
    """Fetch one Claude account's current quota windows."""
    status, usage = request_json(
        CLAUDE_USAGE_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "User-Agent": "trmnl-ai-usage/1.0",
            "anthropic-version": "2023-06-01",
            "anthropic-beta": "oauth-2025-04-20",
        },
    )
    if status in (401, 403):
        raise MeterError("Claude credentials are expired or unauthorized")
    if status != 200:
        raise MeterError(f"Claude usage request returned HTTP {status}")
    return usage


def claude_credentials(path: Path) -> dict[str, Any]:
    oauth = read_json(path).get("claudeAiOauth")
    if not isinstance(oauth, dict) or not isinstance(oauth.get("accessToken"), str):
        raise MeterError("Claude Code OAuth login is unavailable")
    return oauth


def claude_meter() -> dict[str, Any]:
    oauth = claude_credentials(HOME / ".claude" / ".credentials.json")
    usage = claude_usage(oauth["accessToken"])
    windows = {
        "five_hour": add_linear_pace(normalize_window(usage.get("five_hour")), 300),
        "weekly": add_linear_pace(normalize_window(usage.get("seven_day")), 10080),
        "fable_weekly": add_linear_pace(claude_model_limit(usage, "Fable"), 10080),
    }
    if not any(windows.values()):
        raise MeterError("Claude did not return usage windows")
    return {
        "status": "ok",
        "plan": oauth.get("subscriptionType") or "Claude",
        "windows": windows,
        "checked_at": iso_now(),
    }


def slim_window(window: dict[str, Any] | None, fields: tuple[str, ...]) -> dict[str, Any] | None:
    """Keep only the fields the compact secondary strip renders."""
    if not isinstance(window, dict):
        return None
    kept = {field: window[field] for field in fields if window.get(field) is not None}
    return kept or None


def secondary_access_token(account: dict[str, Any]) -> str:
    """Resolve a second Claude account's bearer token from configuration."""
    token = account.get("oauth_token")
    if isinstance(token, str) and token.strip():
        return token.strip()
    path = account.get("credentials_path")
    if isinstance(path, str) and path:
        return claude_credentials(Path(path).expanduser())["accessToken"]
    raise MeterError("set oauth_token or credentials_path for the second Claude account")


def claude_secondary_meter(account: dict[str, Any]) -> dict[str, Any]:
    """Collect a second Claude account, trimmed to fit the TRMNL payload cap."""
    usage = claude_usage(secondary_access_token(account))
    windows = {
        "weekly": slim_window(
            add_linear_pace(normalize_window(usage.get("seven_day")), 10080),
            ("used_percent", "elapsed_percent", "reset_compact"),
        ),
        "fable_weekly": slim_window(
            add_linear_pace(claude_model_limit(usage, "Fable"), 10080),
            ("used_percent", "elapsed_percent"),
        ),
        "five_hour": slim_window(normalize_window(usage.get("five_hour")), ("used_percent",)),
    }
    if not any(windows.values()):
        raise MeterError("Claude did not return usage windows")
    label = account.get("label")
    return {
        "status": "ok",
        "label": label if isinstance(label, str) and label else "2ND ACCOUNT",
        "windows": windows,
        "checked_at": iso_now(),
    }


def codex_auth_path() -> Path:
    for path in (HOME / ".codex" / "auth.json", HOME / ".config" / "codex" / "auth.json"):
        if path.exists():
            return path
    raise MeterError("Codex login is unavailable")


def codex_usage(auth: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    tokens = auth.get("tokens")
    if not isinstance(tokens, dict) or not isinstance(tokens.get("access_token"), str):
        raise MeterError("Codex access token is unavailable")
    headers = {
        "Authorization": f"Bearer {tokens['access_token']}",
        "Accept": "application/json",
        "User-Agent": "trmnl-ai-usage/1.0",
    }
    if isinstance(tokens.get("account_id"), str) and tokens["account_id"]:
        headers["ChatGPT-Account-Id"] = tokens["account_id"]
    return request_json(CODEX_USAGE_URL, headers=headers)


def codex_rate_limits_from_app_server() -> dict[str, Any]:
    """Read stable Codex rate-limit data, including earned reset credits."""
    try:
        process = subprocess.Popen(
            ["codex", "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        raise MeterError("Codex app server is unavailable") from exc

    def send(message: dict[str, Any]) -> None:
        assert process.stdin is not None
        process.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        process.stdin.flush()

    try:
        send(
            {
                "method": "initialize",
                "id": 1,
                "params": {
                    "clientInfo": {"name": "trmnl-ai-usage", "title": "TRMNL AI Usage", "version": "1.0"},
                    "capabilities": {},
                },
            }
        )
        # Wait for the initialize response before completing the handshake.
        assert process.stdout is not None
        ready, _, _ = select.select([process.stdout], [], [], TIMEOUT_SECONDS)
        if not ready:
            raise MeterError("Codex app server initialization timed out")
        process.stdout.readline()
        send({"method": "initialized", "params": {}})
        send({"method": "account/rateLimits/read", "id": 2, "params": {}})
        deadline = time.monotonic() + TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            ready, _, _ = select.select([process.stdout], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            line = process.stdout.readline()
            if not line:
                break
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if message.get("id") == 2 and isinstance(message.get("result"), dict):
                return message["result"]
        raise MeterError("Codex app server did not return rate limits")
    finally:
        if process.stdin:
            process.stdin.close()
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()


def app_server_window(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    normalized = normalize_window(
        {"used_percent": raw.get("usedPercent"), "reset_at": raw.get("resetsAt")}, epoch_reset=True
    )
    if normalized is None:
        return None
    minutes = raw.get("windowDurationMins")
    if isinstance(minutes, (int, float)) and minutes > 0:
        normalized["duration_minutes"] = int(minutes)
        if minutes == 10080:
            normalized["label"] = "weekly quota"
        elif minutes % 60 == 0:
            normalized["label"] = f"{int(minutes // 60)}-hour quota"
        else:
            normalized["label"] = f"{int(minutes)}-minute quota"
    else:
        normalized["label"] = "current quota"
    return add_linear_pace(normalized, int(minutes)) if isinstance(minutes, (int, float)) and minutes > 0 else normalized


def codex_meter() -> dict[str, Any]:
    try:
        result = codex_rate_limits_from_app_server()
        rate_limits = result.get("rateLimits")
        if not isinstance(rate_limits, dict):
            raise MeterError("Codex app server did not return a quota window")
        windows = {
            "current": app_server_window(rate_limits.get("primary")),
            "additional": app_server_window(rate_limits.get("secondary")),
        }
        if not any(windows.values()):
            raise MeterError("Codex did not return usage windows")
        reset_credits = result.get("rateLimitResetCredits")
        reset_summary: dict[str, Any] | None = None
        if isinstance(reset_credits, dict):
            count = reset_credits.get("availableCount")
            if isinstance(count, int):
                reset_summary = {"available_count": count}
                expiries = [
                    credit.get("expiresAt")
                    for credit in reset_credits.get("credits", [])
                    if isinstance(credit, dict) and isinstance(credit.get("expiresAt"), (int, float))
                ]
                if expiries:
                    reset_summary["next_expires_at"] = (
                        datetime.fromtimestamp(min(expiries), tz=timezone.utc)
                        .replace(microsecond=0)
                        .isoformat()
                        .replace("+00:00", "Z")
                    )
        return {
            "status": "ok",
            "plan": rate_limits.get("planType") or "ChatGPT",
            "windows": windows,
            "usage_resets": reset_summary,
            "checked_at": iso_now(),
        }
    except MeterError:
        # Keep a conservative fallback for older Codex CLIs whose app server
        # does not implement the rate-limit method yet.
        pass

    auth_path = codex_auth_path()
    auth = read_json(auth_path)
    status, usage = codex_usage(auth)
    if status in (401, 403):
        raise MeterError("Codex login has expired; run codex login")
    if status != 200:
        raise MeterError(f"Codex usage request returned HTTP {status}")
    rate_limit = usage.get("rate_limit")
    if not isinstance(rate_limit, dict):
        raise MeterError("Codex did not return usage windows")
    # OpenAI controls the meaning of these windows and has changed them over
    # time. Keep the primary window deliberately neutral rather than promising
    # that it is a five-hour bucket; the template calls it "current quota".
    windows = {
        "current": normalize_window(rate_limit.get("primary_window"), epoch_reset=True),
        "additional": normalize_window(rate_limit.get("secondary_window"), epoch_reset=True),
    }
    if not any(windows.values()):
        raise MeterError("Codex did not return usage windows")
    return {
        "status": "ok",
        "plan": usage.get("plan_type") or "ChatGPT",
        "windows": windows,
        "checked_at": iso_now(),
    }


def unavailable(previous: Any, error: MeterError) -> dict[str, Any]:
    value = previous if isinstance(previous, dict) else {}
    result = {key: value[key] for key in ("plan", "label", "windows", "checked_at") if key in value}
    result["status"] = "unavailable"
    result["message"] = str(error)
    return result


def collect(previous: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
    collectors: list[tuple[str, Any]] = [("claude", claude_meter), ("codex", codex_meter)]
    second = (config or {}).get("claude_second_account")
    if isinstance(second, dict):
        collectors.append(("claude2", lambda: claude_secondary_meter(second)))

    providers: dict[str, Any] = {}
    for key, collector in collectors:
        try:
            providers[key] = collector()
        except MeterError as error:
            providers[key] = unavailable(previous.get(key), error)
    return {
        "generated_at": iso_now(),
        "generated_at_friendly": datetime.now().astimezone().strftime("%b %-d, %-I:%M %p"),
        **providers,
    }


def load_state() -> dict[str, Any]:
    try:
        return read_json(STATE_PATH)
    except MeterError:
        return {}


# TRMNL caps webhook payloads at 2 KB, so publish only what `trmnl-markup.html`
# renders.  `state.json` still keeps every collected field for debugging.
PUBLISHED_PROVIDER_FIELDS = ("status", "plan", "label", "message", "usage_resets")
PUBLISHED_WINDOW_FIELDS = (
    "used_percent",
    "elapsed_percent",
    "reset_friendly",
    "reset_compact",
    "reset_countdown",
    "pace_short",
)


def published_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    published: dict[str, Any] = {}
    for key, value in snapshot.items():
        if not isinstance(value, dict) or "windows" not in value:
            published[key] = value
            continue
        provider = {field: value[field] for field in PUBLISHED_PROVIDER_FIELDS if field in value}
        windows = {}
        for name, window in value["windows"].items():
            if not isinstance(window, dict):
                continue
            kept = {f: window[f] for f in PUBLISHED_WINDOW_FIELDS if window.get(f) is not None}
            if kept:
                windows[name] = kept
        provider["windows"] = windows
        published[key] = provider
    return published


def trmnl_payload(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {"merge_variables": published_snapshot(snapshot)}


def publish(webhook_url: str, snapshot: dict[str, Any]) -> None:
    body = json.dumps(trmnl_payload(snapshot), separators=(",", ":")).encode("utf-8")
    if len(body) > 2048:
        raise MeterError("TRMNL payload exceeds the 2 KB account limit")
    status, _ = request_json(
        webhook_url,
        method="POST",
        body=body,
        headers={"Content-Type": "application/json", "User-Agent": "trmnl-ai-usage/1.0"},
    )
    if status not in (200, 201, 202, 204):
        raise MeterError(f"TRMNL webhook returned HTTP {status}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="fetch meters and print sanitized JSON without publishing")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH, help="path to configuration JSON")
    args = parser.parse_args()

    try:
        config = read_json(args.config)
    except MeterError as error:
        if not args.dry_run:
            print(f"trmnl-ai-usage: {error}", file=sys.stderr)
            return 2
        config = {}

    previous = load_state()
    snapshot = collect(previous, config)
    atomic_write_json(STATE_PATH, snapshot)
    if args.dry_run:
        published = published_snapshot(snapshot)
        print(json.dumps(published, indent=2, sort_keys=True))
        size = len(json.dumps(trmnl_payload(snapshot), separators=(",", ":")).encode("utf-8"))
        print(f"payload: {size} of 2048 bytes", file=sys.stderr)
        return 0

    try:
        webhook_url = config.get("trmnl_webhook_url")
        if not isinstance(webhook_url, str) or not webhook_url.startswith("https://"):
            raise MeterError(f"set trmnl_webhook_url in {args.config}")
        publish(webhook_url, snapshot)
    except MeterError as error:
        print(f"trmnl-ai-usage: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
