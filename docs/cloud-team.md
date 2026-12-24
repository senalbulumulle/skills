# Team Work Mode (Cloud)

Start a task in Codex with `$team_work_mode_cloud` followed by your request. The command alone uses your last relevant request. The dashboard runs Codex and Claude together, checks the outcome and returns the result to the original session. The local `$team_work_mode` command is separate.

## Set up unattended runs

1. Install Python 3.9 or later and put both CLIs on the dashboard process's PATH. Sign in with `codex login` and `claude auth login`. Confirm with `codex login status` and `claude auth status`. The dashboard uses [Codex exec](https://developers.openai.com/codex/noninteractive/) and [Claude Code print mode](https://code.claude.com/docs/en/cli-reference).
2. Run `scripts/install.sh`, restart Codex and start the new dashboard with `hybrid-ui` or `make ui`. Upgrading replaces the original unmodified cloud skill. If you customized it, merge the [workspace instructions](../integrations/skills/team_work_mode_cloud/SKILL.md) into your copy.
3. Open **Settings → Features → Team Work Mode (Cloud)**. The switch starts off. Enabling it and saving checks both sign-ins and allows future runs without approval. Existing approval settings are respected. Choose the mode for future runs in the cloud panel. Keep the dashboard process running. Closing the browser or chat leaves the coordinator running.

**Project access and costs**. Use a trusted project in an isolated environment. Claude Code has full permissions to run commands and edit files accessible to the dashboard account without individual prompts. The working directory does not isolate the host. Both providers can receive requests, project data, agent contributions and subsequent directions. Each call uses the signed-in account and may incur charges. Keep secrets out of shared material. Login checks do not spend generation tokens.

## How the team finishes a project

The skill passes the absolute project directory to the local dashboard. Cloud refers to model inference. The CLIs, working files and scheduler run on the dashboard host. You can start independent projects concurrently. Paths that overlap an active project are rejected. Each project has its own budget and run ID.

1. The initial lead inspects a copy of the project. It can nominate the lead and propose up to six assignments. An explicit lead takes priority. If no usable plan arrives, the coordinator assigns implementation and regression testing.
2. Each pair starts from the same checkpoint. Both agents can write. Later pairs depend on earlier pairs. A single remaining assignment can go to the agent with fewer reported tokens. Agents exchange public reports between calls and can request help, challenge decisions and direct repairs.
3. The coordinator combines independent edits. Git's three-way file merge handles compatible edits to the same file. Overlapping edits trigger sequential reconciliation with the competing diff. The team can change leads during repairs. Repeated feedback without visible progress, depleted budgets and exhausted rounds end the run.
4. Claude reviews the integrated copy. Codex independently checks it in a fresh read-only session. Completion requires writer reports with checks, a peer review with checks, a successful recognized verification command and a positive final verdict. Recognized commands include direct invocations of pytest, Python unittest and py_compile, make test, npm test, cargo test, go test and node --check. Shell chains and unknown tools may require a different check. A successful command cannot prove test coverage or correctness.
5. The coordinator rechecks the staged fingerprint and the source snapshot. If someone edited the project, publication stops. The coordinator replaces individual files and attempts to restore earlier writes on errors. This is not a filesystem transaction. Inspect the source and retained original snapshot after an interrupted publication. External side effects and charges cannot be rolled back.

### Controls

| Mode | Before work | Before publishing verified files |
| --- | --- | --- |
| Supervised | Approve | Publish changes |
| Semi-autonomous | Automatic | Publish changes |
| Autonomous | Automatic | Automatic |

A saved legacy approval flag can still require start approval. The mode button cycles through settings with confirmation. Changes apply to future runs. Stop cancels local CLI process groups. Pause holds future steps while the timeout continues. If a provider raises a permission question or a final review identifies an external blocker with rounds remaining, send a direction and resume. Mention an agent with `@codex` or `@claude`. Review the project, pending stages, public contributions, bounded diff preview and check reports in the cloud panel. Remaining time is an estimate from completed steps. Browser notifications require permission and an open dashboard tab.

### Workspace boundaries

The snapshot includes regular files, including uncommitted edits. It skips symbolic links, VCS metadata, .env and .env.* files, node_modules, .venv and selected caches. It does not apply all ignore rules. Check for other secrets first. Copies require local disk space and may lack dependencies or Git history. Generated files in included paths can be published. Symlink changes and empty directories are unsupported. Use a separate host or VM when host isolation is needed. Claude's permissions extend beyond its working directory.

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

- Codex uses workspace-write for implementation and read-only for planning and verification. Apps, plugins, hooks, nested agents and web search are disabled. Project calls use Claude's bypassPermissions mode with default tools. External MCP servers are disconnected.
- The dashboard checks estimated tokens and cost before batches and stops on reported overruns. It divides remaining dollars across anticipated calls for Claude's per-call limit. The default estimate is USD 15 per million tokens. Concurrent, interrupted, failed or retried calls may exceed estimates. Configure provider-side limits for a strict billing cap.
- State defaults to `~/.config/hybrid-llms/config.cloud.json`. Additional projects use the sibling `.projects` directory. Each state file has a corresponding `.work` directory for snapshots during runs. State files are plaintext with mode 0600. They include prompts, paths, public reports, usage, bounded diffs, assignments and results. The last five decisions or brief results can inform future runs in the same project. The explicit command resets chat history but retains project memory. To erase this data, disable the feature, stop the dashboard and remove these cloud files and directories after checking for any needed backups.
- On dashboard startup, active autonomous projects resume from the saved queue. In-flight calls can be repeated in fresh copies and incur additional charges. Paused and supervised runs require manual resumption. Interrupted publication requires inspection. Text tasks retain manual restart recovery. Projects retry unavailable providers with backoff up to three attempts and require both providers. Optional single-provider fallback applies to text tasks only.

## Integration and tests

The `team_work_mode_cloud` MCP tool connects over a private Unix socket. Pass `action` set to `start` with a `prompt` and the absolute `workspace` for project tasks. Use `wait` or `cancel` with the returned `id`. Only the dashboard can approve a run if the saved `approval` option is true.

The Python dashboard exposes `GET /api/team`, `GET /api/team/providers`, `GET /api/team/events` (SSE), `POST /api/team/settings` and `POST /api/team`. Use the same start fields or the current run ID as `id` with `approve`, `pause`, `resume`, `direct` (with `prompt`) or `stop`.

Run `python3 tests/test_cloud.py` and `python3 tests/test_cloud_projects.py` for offline scheduler tests, `node tests/cloud_browser.mjs` for dashboard checks with simulated providers, or `make check test` for the project suite including a temporary project and stub CLIs. The optional `python3 tests/live_cloud.py` and `CLOUD_LIVE=1 node tests/cloud_browser.mjs` use both provider accounts and incur usage. The browser test uses a temporary profile, modern Node with built-in WebSocket and Chrome. Set `CHROME` to the executable outside the default macOS location.
