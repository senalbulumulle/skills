# Hybrid-LLM

Hybrid-LLM routes requests between local language models and Codex through a CLI, an MCP server, or an HTTP API. Local models can analyze code, draft answers for Codex to review, and summarize long inputs to reduce cloud token use.

## Build and install

The build uses a C11 compiler, POSIX threads, libcurl, Rust, Cargo, and CMake. The tests and installer require Python 3.

Run these commands from the repository root.

```sh
make
make check test
build/hybrid-llms help
```

Run `scripts/install.sh` to install `hybrid-llms` in `~/.local/bin`. If the installer finds the Codex CLI or its configuration directory, it registers the MCP server. Restart Codex to load it.

## Run the web UI

From the repository root, run the following command to build Hybrid-LLM if needed and start the local dashboard.

```sh
make ui
```

Open [localhost:8000](http://localhost:8000/) in your browser. Press `Ctrl+C` in the terminal to stop the server.

## Suggest Advanced Prompts

Run `scripts/install.sh` and restart Codex once to load the new skill and MCP tool. If you already have a dashboard running from an earlier build, restart it with `make ui`. Select a local model in **LLMs** or configure an existing local backend.

Open [Settings → Features](http://localhost:8000/#features), turn on **Suggest Advanced Prompts**, and click **Save changes**. The feature starts disabled. Search by feature name or command. **Restore defaults** stages the default switches and **Cancel** discards unsaved changes.

In Codex, supply the request directly.

```text
$suggest_advanced_prompts Create a settings screen for my application.
```

To improve the most recent relevant user request in the current conversation, send just the command.

```text
$suggest_advanced_prompts
```

The [skill](integrations/skills/suggest_advanced_prompts/SKILL.md) asks for a request if none is available. It passes the selected request as `prompt` and only relevant background as optional `context` to the `suggest_advanced_prompts` MCP tool. The tool drafts with the configured local model. The current Codex session reviews the draft and returns one copyable code block. The command does not execute the task, read chat logs, start another Codex session, or fall back to a cloud model on failure. Review the text before pasting it.

### Configuration and troubleshooting

- The dashboard and MCP server must use the same configuration file. The default is `~/.config/hybrid-llms/config`. Use `HYBRID_LLMS_CONFIG` to select a different file. Run `hybrid-llms settings` to inspect the effective flags and configuration path without contacting a model.
- Set `suggest_advanced_prompts = 1` to enable the tool or `0` to disable it. Saved changes apply on the next MCP call. The environment override `HYBRID_LLMS_SUGGEST_ADVANCED_PROMPTS` locks the switch when set. Ensure both processes inherit the same override.
- If the command is missing, check that the installer registered the skill under `$CODEX_HOME/skills` (normally `~/.codex/skills`) and restart Codex. The installer preserves existing skill files. If generation fails, check `hybrid-llms status` and the selected model.
- The local dashboard exposes `GET /api/features` for effective settings and `POST /api/features` for changes. Send a JSON object such as `{"suggest_advanced_prompts":true}` with `Content-Type: application/json`. The dashboard accepts only known feature settings with matching types, validates the staged file with the CLI and replaces the file atomically.

## Team Work Mode (Cloud)

Run `scripts/install.sh` and restart Codex. Sign in with `codex login` and `claude auth login`, start `make ui`, then enable **Settings → Features → Team Work Mode (Cloud)** and save. Keep the dashboard running. Use `$team_work_mode_cloud` alone for your last request or append a task.

Enabling the feature authorizes unattended runs. Both agents can implement tasks in separate project copies. The dashboard merges their changes, coordinates peer review and publishes verified files. Use the cloud panel to choose supervised, semi-autonomous or autonomous operation for future runs. **Claude Code has full host permissions.** Use a trusted, isolated environment. Both providers can receive project data and charge for usage. See the [cloud collaboration guide](docs/cloud-team.md) for permissions, verification limits and recovery.

## Team Work Mode

Run `scripts/install.sh` and restart Codex once to load the [explicit command](integrations/skills/team_work_mode/SKILL.md). Select a working local model in **LLMs**. Open [Settings → Features](http://localhost:8000/#features), enable **Team Work Mode**, choose the round limit and model, then **Save changes**. Use **Show progress** to include collaboration in Runtime Overview.

```text
$team_work_mode Investigate the performance bottleneck in my application and propose a reliable solution.
```

Send `$team_work_mode` alone to work on the last relevant user request in the current conversation. Codex asks for an objective when there is no prior request. Enabling the switch alone does not start a collaboration.

The current Codex session coordinates the work. Each round sends a bounded request to the configured local backend. Codex checks the proposal against evidence, sends focused criticism and open issues when useful, and stops early when further review adds little. It owns the final answer and any authorized changes. The collaborator has no execution tools. Hybrid-LLM never starts a nested Codex process for this feature.

| Setting | Default | Meaning |
| --- | --- | --- |
| `team_work_mode` | 0 | Enable with 1. Checked on every tool call. |
| `team_work_max_rounds` | 3 | One through eight local proposals per session. |
| `team_work_local_model` | Empty | Follow the current model or specify an installed model. |
| `team_work_progress` | 1 | Use 0 to suppress collaboration events. |

Model, display preference and round budget are captured at start. Changes apply to new collaborations without restarting the MCP server. Each connection supports 32 concurrent sessions. Idle sessions expire after ten minutes and are reclaimed on the next exchange. Runtime Overview follows the latest run and shows stage, participant, round times including host review, elapsed time and reported local tokens when available. No prompts, proposals or session keys are sent to the dashboard.

The `team_work_mode` MCP tool accepts `start` with `objective` and optional `context`, then `review` with the latest `session`, `feedback` and optional `issues`. Use `finish` or `cancel` with the latest session key. The key rotates after every proposal. Each exchange is limited to 8192 serialized input bytes and retains only the task and latest proposal. Each generation requests at most 768 output tokens and rejects replies over 8192 bytes. The configured local timeout applies. MCP cancellation interrupts the HTTP transfer. Managed engine startup can still take up to its load timeout.

## Research

The [research tools](research/README.md) support web searches and CVE lookups. The `local_research` tool uses a local model to write a search query and draft an answer from the results. It returns the draft and sources together.

The goal is to help developers trace calls to vulnerable functions in low-level code and compare fixes that preserve API and ABI compatibility.

## List of C Files

| Path from repository root | Purpose |
| --- | --- |
| [`src/cloud.c`](src/cloud.c) | Runs the Codex CLI and reads its response |
| [`src/config.c`](src/config.c) | Loads and validates configuration settings |
| [`src/engine.c`](src/engine.c) | Discovers local models and manages model server processes |
| [`src/http.c`](src/http.c) | Sends and receives HTTP requests and responses |
| [`src/hybrid.c`](src/hybrid.c) | Selects and runs model routing strategies |
| [`src/json.c`](src/json.c) | Parses and serializes JSON |
| [`src/local.c`](src/local.c) | Sends requests to local model backends |
| [`src/main.c`](src/main.c) | Parses command-line arguments and runs commands |
| [`src/mcp.c`](src/mcp.c) | Handles MCP requests over standard input and output |
| [`src/proc.c`](src/proc.c) | Runs subprocesses and enforces timeouts |
| [`src/research.c`](src/research.c) | Connects the C application to the Rust research library |
| [`src/server.c`](src/server.c) | Routes HTTP API requests |
| [`src/ui_events.c`](src/ui_events.c) | Reports routing events, step timings, and HTTP errors |
| [`src/util.c`](src/util.c) | Provides memory, string, and logging utilities |
| [`tests/test_units.c`](tests/test_units.c) | Runs the C unit tests |

## List of Python Files

| Path from repository root | Purpose |
| --- | --- |
| [`UI/downloads.py`](UI/downloads.py) | Queues model downloads and verifies downloaded files |
| [`UI/hardware.py`](UI/hardware.py) | Checks available memory and disk space and estimates model requirements |
| [`UI/hub.py`](UI/hub.py) | Searches Hugging Face and retrieves model metadata |
| [`UI/library.py`](UI/library.py) | Manages local model files and installation records |
| [`UI/serve.py`](UI/serve.py) | Serves the dashboard and collects runtime events |
| [`scripts/codex_shell.py`](scripts/codex_shell.py) | Installs or removes the Codex launcher function for zsh and Fish |
| [`scripts/hybrid_config.py`](scripts/hybrid_config.py) | Adds or removes the Hybrid-LLM MCP server in the Codex configuration |
| [`tests/test_features.py`](tests/test_features.py) | Tests feature settings, skill installation and prompt generation through MCP |
| [`tests/test_models.py`](tests/test_models.py) | Tests model discovery, downloads, and file verification offline |
| [`tests/test_server.py`](tests/test_server.py) | Tests HTTP routes, Codex integration, and model engine locking |
| [`tests/test_tui.py`](tests/test_tui.py) | Tests the terminal interface and shell integration |
