# Team Work Mode (Cloud)

Start a task in Codex with `$team_work_mode_cloud` followed by your request. The command alone uses your last relevant request. The dashboard runs Codex and Claude together, checks the outcome and returns the result to the original session. The local `$team_work_mode` command is separate.

## Set up unattended runs

1. Install Python 3.9 or later and put both CLIs on the dashboard process's PATH. Sign in with `codex login` and `claude auth login`. Confirm with `codex login status` and `claude auth status`. The dashboard uses [Codex exec](https://developers.openai.com/codex/noninteractive/) and [Claude Code print mode](https://code.claude.com/docs/en/cli-reference).
2. Run `scripts/install.sh`, restart Codex and start the new dashboard with `hybrid-ui` or `make ui`. Upgrading replaces the original unmodified cloud skill. If you customized it, merge the [workspace instructions](../integrations/skills/team_work_mode_cloud/SKILL.md) into your copy.
3. Open **Settings → Features → Team Work Mode (Cloud)**. The switch starts off. Enabling it and saving checks both sign-ins and allows future runs without approval. Older configurations that require approval retain that setting. To opt in, turn the switch off, save, then turn it on and save again. Keep the dashboard running.

**Project access and costs**. Use a trusted project in an isolated environment. Claude Code has full permissions to run commands and edit files accessible to the dashboard account without individual prompts. The working directory does not isolate the host. Both providers can receive requests, project data, agent contributions and subsequent directions. Each call uses the signed-in account and may incur charges. Keep secrets out of shared material. Login checks do not spend generation tokens.

## How the team finishes a project

The skill passes the absolute project directory to the dashboard. Both CLIs start there. The project workflow uses parallel assignments with the default concurrency of two. Claude implements the request and runs relevant checks. Codex independently inspects the project and identifies edge cases. A separate Codex call checks the finished files after both contributions arrive.

**Complete** requires a completion report with check results from Claude, a successful shell command during the final Codex review, and a positive verdict with verification details. These checks rely on model judgment and cannot guarantee correctness. Incomplete reviews go back to the team with feedback within the round, time and spending limits. A blocked verdict, exhausted limit or provider failure ends the run with a warning. Check for partial changes before retrying.

Follow the progress bar and expand **Collaboration activity** to read public contributions. **Technical details** shows the project path. Pause holds future calls while in-flight requests finish. The timeout continues. Stop terminates local CLI process groups. It cannot undo edits or provider charges. Disabling the feature stops an active run and hides the panel.

## Text tasks and API options

Self-contained text requests omit the project directory. The CLIs use temporary working directories with execution tools disabled. The lead combines contributions and reports a structured completion verdict. API clients can choose these strategies for text tasks.

| Strategy | First steps |
| --- | --- |
| Automatic | Start in parallel by default. Select debate, creative exploration or consensus for matching requests. |
| Collaborative | Draft, then build on the draft together. |
| Parallel | Split independent lines or semicolon-separated tasks into two assignments. Without automatic delegation, split solution development and critical evaluation. |
| Lead and Assist | The lead drafts and a specialist solves a difficult subproblem. |
| Debate | Independent proposals and reciprocal challenges. |
| Review and Refine | Draft and focused corrections against examples. |
| Creative Exploration | Independent unconventional and practical ideas. |
| Consensus | Propose acceptance criteria and check agreement against them. |

API clients can include one text file in `references` as a filename, a newline and the contents (16,000 characters total). The coordinator compares proposed replacements with the original snapshot and checks Python compilation or JSON parsing in an isolated interpreter. The file review permits saving a reviewed copy. To edit files in place, supply a project directory.

## Execution and storage

- The dashboard invokes the CLIs directly. Codex uses a read-only sandbox with shell access for projects. Apps, plugins, hooks, multi-agent spawning and web search are disabled. Claude uses `--permission-mode bypassPermissions --tools default` for projects. External MCP servers are disconnected. Managed restrictions and OS permissions still apply. No global configuration changes are made.
- The scheduler checks estimated tokens and dollars before each batch and accounts for reported usage afterward. Claude also receives a per-call dollar limit. The blended rate defaults to USD 15 per million tokens. The dashboard uses Claude's reported USD estimate when available. In-flight, retried, failed or interrupted calls may exceed estimates or incur unreported usage. Use provider-side spending controls for strict limits.
- A single dashboard process owns one conversation per runtime configuration. The private file next to the runtime config defaults to `~/.config/hybrid-llms/config.cloud.json`. It stores settings, workspace path, current run, public messages, shared file text, proposed replacements and recent history in plaintext with mode 0600. The explicit command starts fresh. API calls can include up to three recent prompt and answer excerpts. The transcript excludes CLI reasoning, diagnostics and tool events. After a restart, check for partial changes before choosing Resume. To erase saved cloud state, disable the mode, stop the dashboard and remove the cloud JSON file.
- Codex failures retry with backoff. Failed Claude calls may already have changed files and are never automatically replayed. Optional single-provider fallback applies only to text tasks.

## Integration and tests

The `team_work_mode_cloud` MCP tool connects over a private Unix socket. Pass `action` set to `start` with a `prompt` and the absolute `workspace` for project tasks. Use `wait` or `cancel` with the returned `id`. Only the dashboard can approve a run if the saved `approval` option is true.

The Python dashboard exposes `GET /api/team`, `GET /api/team/providers`, `GET /api/team/events` (SSE), `POST /api/team/settings` and `POST /api/team`. Use the same start fields or the current run ID as `id` with `approve`, `pause`, `resume`, `direct` (with `prompt`) or `stop`.

Run `python3 tests/test_cloud.py` for offline scheduler tests, `node tests/cloud_browser.mjs` for dashboard checks with simulated providers, or `make check test` for the project suite including a temporary project and stub CLIs. The optional `python3 tests/live_cloud.py` and `CLOUD_LIVE=1 node tests/cloud_browser.mjs` use both provider accounts and incur usage. The browser test uses a temporary profile, modern Node with built-in WebSocket and Chrome. Set `CHROME` to the executable outside the default macOS location.
