# Repository Instructions

This is a public repository. Protecting user privacy and credentials is a
release-blocking requirement, not a best-effort guideline.

## Non-negotiable privacy rule

Never add personally identifying information or secrets to anything that can
be tracked, pushed, uploaded, logged, or attached to this repository.

This prohibition includes:

- Source, documentation, examples, fixtures, tests, snapshots, screenshots,
  generated artifacts, logs, comments, and commit messages.
- Git objects, branches, tags, pull requests, issues, CI output, release
  archives, and workflow artifacts.
- Real names, email addresses, usernames, hostnames, home-directory paths, IP
  addresses, MAC addresses, precise locations, account IDs, device IDs, and
  plugin IDs.
- API keys, MCP keys, device keys, webhook URLs, access or refresh tokens,
  cookies, authorization headers, OAuth payloads, private URLs, and passwords.
- Real quota snapshots or diagnostic output copied from a user's authenticated
  Claude Code, Codex, ChatGPT, or TRMNL sessions.

Never copy files from these locations into the repository:

- `~/.claude/`
- `~/.codex/`
- `~/.config/trmnl-ai-usage/`
- `~/.local/state/trmnl-ai-usage/`
- Any `.env`, credential, cookie, browser-profile, keychain-export, or log file

Use conspicuous synthetic placeholders such as `replace-with-your-plugin-id`,
`example.invalid`, and `YOUR_API_KEY`. Never use a redacted fragment of a real
value as an example.

## Required workflow before every commit

1. Run `git status --short` and inspect every tracked and untracked path.
2. Review the complete diff. Do not use `git add -A` before this review.
3. Scan all intended files for secrets and PII, including generated files.
4. Stage only explicit, reviewed paths.
5. Review `git diff --cached` and run the scan again against the staged tree.
6. Run the relevant syntax and behavior checks.
7. Commit or push only when the scan is clean.

At minimum, search case-insensitively for:

- Names, emails, usernames, hostnames, `/Users/`, and `/home/<user>/` paths.
- UUIDs, MAC addresses, IP addresses, account IDs, and device IDs.
- `token`, `secret`, `password`, `authorization`, `bearer`, `webhook`,
  `api_key`, `mcp`, and credential-file contents.
- Long high-entropy strings and encoded blobs that do not have a documented,
  public origin.

Public provider endpoints and literal field names used to read a local
credential structure are allowed. Real credential values are never allowed.

## Fail closed

- If a value might be identifying or secret, stop and ask rather than adding
  it.
- Do not temporarily commit a secret with the intention of removing it later;
  Git retains history.
- If sensitive data enters an unpushed commit, stop and remove it from history
  before continuing.
- If sensitive data is pushed, stop immediately, notify the repository owner,
  rotate the credential, and purge the data from Git history. Deleting it in a
  later commit is insufficient.
- Never weaken `.gitignore` protections for runtime configuration, state,
  screenshots, or caches without explicit approval and a privacy review.

## Repository-specific checks

Run these before publishing changes:

```sh
python3 -m py_compile usage_meter.py
git diff --check
git status --short
git diff --cached --check
```

The repository must remain usable with only synthetic configuration examples.
No test or documentation step may require committing a real account response.
