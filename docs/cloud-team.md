# Team Work Mode (Cloud)

Start the dashboard with `make ui`. Open **Settings → Features → Team Work Mode (Cloud)**. The switch starts off. This is separate from the local `$team_work_mode` MCP command.

## Connect both accounts

Use Python 3.9 or later. Put both CLIs on the dashboard process's PATH and sign in with `codex login` and `claude auth login`. Confirm with `codex login status` and `claude auth status`. Turn on the cloud switch, click **Save changes** and close Settings. Both sign-ins are checked when enabling the switch. The chat appears above Request handoff.

The dashboard uses [Codex exec](https://developers.openai.com/codex/noninteractive/) and [Claude Code print mode](https://code.claude.com/docs/en/cli-reference). Tested with Codex CLI 0.177.3 and Claude Code 2.1.332. Older versions may lack the required isolation switches. Upgrade the CLI if a signed-in provider fails. The model menus show Codex's default and locally cached visible IDs, plus Claude's Sonnet, Opus and Haiku aliases. Login checks do not spend generation tokens. Model entitlement, account quotas and connectivity are confirmed only by an actual request. A working local model is unnecessary.

**Sharing and cost**. The request, up to three recent prompt and answer excerpts, selected text file, agent contributions and subsequent instructions can go to both cloud providers. Each call uses the signed-in account and may incur charges. Review the file, conversation and prompt before approving. A credential pattern check is only a precaution. Keep secrets out of chat. Choose **New conversation** to omit history. Mentions assign work within shared context and are visible to the team.

## Codex command

Run `scripts/install.sh` and restart Codex to load the explicit skill. Keep `hybrid-ui` running. After enabling the feature, enter `$team_work_mode_cloud` to use your last relevant request, or append a task on the same line. The dashboard chat accepts the same command with its own last request. Codex starts a fresh run without unrelated dashboard history.

The `team_work_mode_cloud` MCP tool connects to the dashboard over a private Unix socket. It accepts `start` with a prompt and `wait` or `cancel` with a run ID. Review pending requests in the dashboard. Only the dashboard can approve a run. Chat mentions and slash controls are specific to dashboard chat.

## Work with the team

Choose a strategy, lead and response format in chat to override the defaults. Send a prompt such as `@claude Review the attached function and ask Codex to check edge cases.` **Direct agents** adds instructions during a run. New instructions reach subsequent requests. Redirecting during synthesis can require another paid call. Pause holds future calls while in-flight requests finish. Timeout continues during pause. Stop terminates the local CLI process groups. A provider may still bill work in progress.

| Strategy | First steps |
| --- | --- |
| Automatic | Match task words and structure to a strategy. Prefer Codex for implementation and Claude for writing unless overridden. |
| Collaborative | Draft, then build on the draft together. |
| Parallel | Split independent lines or semicolon-separated tasks into two assignments. Without automatic delegation, split solution development and critical evaluation. |
| Lead and Assist | The lead drafts and a specialist solves a difficult subproblem. |
| Debate | Independent proposals and reciprocal challenges. |
| Review and Refine | Draft and focused corrections against examples. |
| Creative Exploration | Independent unconventional and practical ideas. |
| Consensus | Propose acceptance criteria and check agreement against them. |

Parallel proposals use the same initial context even with concurrency set to one. Dependent reviews wait for earlier results. The lead synthesizes the answer. Questions, disagreements, review requests, delegated subtasks and explicit requests for another round can extend the exchange up to the configured limit. Each round can include multiple calls. An unresolved disagreement should be explained in the final response. Review the activity record for the original contributions.

Use `/team status`, `/team budget`, `/team pause`, `/team resume`, `/team stop`, `/team review`, `/team debate`, `/team parallel` or `/team consensus` in chat. `/team off` disables the team and hides chat. Use Settings to enable it again. Response choices are unified, unified with summary, the last public contribution per agent, or the public transcript with synthesis. The transcript excludes CLI reasoning, diagnostics and tool events.

## Execution and storage

- Each CLI works in a separate temporary directory. Codex uses read-only mode with shell, apps, plugins, hooks, multi-agent spawning and web search disabled. Claude runs with `--permission-mode bypassPermissions --tools default --strict-mcp-config`. This applies only to Claude Code in cloud team runs. It enables built-in tools while keeping external MCP servers disconnected. [Claude Code permission rules](https://code.claude.com/docs/en/permission-modes), managed restrictions and OS permissions still apply. No global configuration is changed. The dashboard invokes the CLIs directly to preserve these flags and obtain structured usage events. Custom single-model `codex_cmd` wrappers are not used.
- **Claude Code has full permissions.** Claude can run shell commands and modify files accessible to the dashboard account without individual prompts. A temporary working directory does not isolate your host. Use a disposable, isolated environment with only the resources you intend to share. The approval switch covers the entire run, including redirects. Stopping cannot undo prior actions. Check for changes before resuming interrupted work.
- Share one text file up to 15.5 KB. A proposed replacement is compared with the original snapshot. The coordinator checks Python compilation or JSON parsing in an isolated interpreter. Expand the file review in activity to inspect the difference and save a reviewed text copy. The review workflow itself never applies the proposed copy. Claude can separately use its tools for requested tasks. Syntax checks do not prove correctness.
- The scheduler checks estimated tokens and dollars before each batch and accounts for reported usage afterward. Claude also receives a per-call dollar limit. The configurable blended rate defaults to USD 15 per million tokens as a planning assumption. Adjust it for your models. The dashboard uses Claude's reported USD estimate when available. These are estimates, not billing guarantees. Codex CLI has no per-request hard token or dollar cap. In-flight, retried, failed or interrupted calls may exceed estimates or incur unreported usage. Use provider-side spending controls for strict limits.
- A single dashboard process owns one conversation per runtime configuration. The private file next to the runtime config defaults to `~/.config/hybrid-llms/config.cloud.json`. It stores settings, the current run, messages, shared file text, proposed replacements and recent history in plaintext with mode 0600. CLI credentials remain managed by the CLIs. Keep the local dashboard on a trusted single-user machine. After a restart, choose Resume to retry unfinished work. Completed calls are checkpointed. Disable the mode and remove the cloud JSON file while the dashboard is stopped to erase saved cloud state.
- Codex failures retry with backoff. The scheduler avoids automatically replaying failed Claude calls because they may already have modified files. Fallback must be explicitly enabled. It can reassign unfinished tasks to the surviving agent. Both logins are required to enable the feature even when fallback is on.

## Integration and tests

The Python HTTP backend in `UI/serve.py` hosts this feature. The C inference server, CLI single-model routes and local MCP workflow are unchanged. The loopback dashboard exposes `GET /api/team`, `GET /api/team/providers`, `GET /api/team/events` (SSE), `POST /api/team/settings` and `POST /api/team`. Use JSON with `action` set to `start` and a `prompt`, or the current run ID as `id` with `approve`, `pause`, `resume`, `direct` (with `prompt`) or `stop`.

Run `python3 tests/test_cloud.py` for offline tests or `make check test` for the project suite. The optional `python3 tests/live_cloud.py` and `CLOUD_LIVE=1 node tests/cloud_browser.mjs` use both provider accounts and incur usage. The browser test uses a temporary profile, a synthetic file, modern Node with built-in WebSocket, and Chrome. Set `CHROME` to the executable outside the default macOS location.
