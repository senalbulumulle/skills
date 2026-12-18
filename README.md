# Hybrid-LLM

Hybrid-LLM pairs local models with Codex through the CLI, MCP and HTTP. From the repository root, build and run the test suites with

```sh
make
make check test
build/hybrid-llms help
```

Run `scripts/install.sh` to install the executable and register it with Codex. See the [codebase guide](PLANS.md) for the source layout, model backends and verification steps.

## Local web UI

After `scripts/install.sh`, run `~/.local/bin/hybrid-ui` from any directory and open [localhost:8000](http://localhost:8000/). Use `hybrid-ui --port 8001` to choose another port if the install directory is on your PATH. The dashboard listens on loopback and collects events from all Hybrid-LLM processes for your user. Only one dashboard can run at a time.

For development, run `make ui` from the repository root. The installed dashboard includes the server, fonts and artwork from `UI/` and runs independently of the checkout.

The dashboard connects to the local collector and waits for requests. The CLI, MCP server and HTTP daemon supply step timings and routing events. For example, use `build/hybrid-llms ask -s draft-review "Explain this project in one sentence"` with your configured model backends. The chart plots the last 15 minutes of measured steps. Settings controls the foreground refresh interval, which defaults to one second. LLMs lists the configured local model, available models, and Codex CLI status. A handoff back to the calling Codex session appears as “Host review requested”. The fault panel shows HTTP status codes and error types from the daemon. A disconnected dashboard clears its readings and reconnects automatically. The dashboard keeps telemetry in memory and receives only runtime metadata.

### Full-screen model library

Open [LLMs](http://localhost:8000/#models) or choose **LLMs** in the overview. The library uses the dashboard's Python server and standard library. Press Escape to dismiss model details or return to the overview.

**Discover** searches public Hugging Face text-generation repositories. Opening Discover sends a catalog request. Only search terms and repository requests go to the Hub. Hardware readings and installed model names stay local. Results require numeric GGUF metadata of at most 4,000,000,000 parameters, a recognized language architecture and a single, named GGUF variant with a known size. Missing, gated, split, conflicting or unsupported entries may be omitted. Categories and short descriptions use repository names and tags. Open a card to see available variants, the published context length, the original README as plain text and the repository link. Check the publisher and license before installing.

Search and sorting use Hub pages. **Load more** extends the list. Filters and file-size sorting use the variants in loaded results. Metadata stays in memory for ten minutes, with up to one additional hour of fallback during Hub errors. You can still manage installed models offline.

Compatibility estimates use 1.15 times the file size plus 1 GiB for a short context. On macOS the available memory estimate includes free, inactive and speculative pages. Longer contexts, concurrent apps, and the installed llama.cpp version affect actual performance and support. The picker prioritizes memory headroom, then Q5_K_M and Q4_K_M when available.

**Downloads** installs into the managed backend's configured `models_dir` (default `~/Documents/Models`). Install `llama-server` to run GGUF files. Ollama and OpenAI-compatible inventories are managed by their own backends, so dashboard installation is disabled there. The queue stores one transfer at a time in a hidden staging file, verifies the length, GGUF header and available SHA-256, and publishes it without overwriting existing files. Pause, resume, retry and cancel work while the dashboard server is running. You can close the library or browser during downloads. Stopping the server ends the queue. Interrupted transfers can leave hidden `.hybrid-*.part` files after a forced shutdown.

**Installed** lists the runtime inventory, supports refresh, and can reveal managed files in Finder on macOS. Only unchanged dashboard downloads can be deleted after confirmation. Switch away from a configured or running model first. Installation receipts live in `~/.local/share/hybrid-llms/library.sqlite`. Uninstalling the dashboard leaves your models and receipts intact.

Run `python3 tests/test_models.py` for offline discovery and transfer checks. The full suite also checks installed dashboard assets and model selection in a temporary environment.

In **Installed**, click **Switch** beside a model to save it as the default in the active Hybrid-LLM configuration. The managed engine waits for any current inference, then loads and checks the model before saving. The engine follows `engine_keep_alive` after the check. Ollama and OpenAI-compatible backends use the selection on the next request. An explicit model on a request takes precedence. If `HYBRID_LLMS_LOCAL_MODEL` pins the default, the dashboard shows the selection as read-only.

For an existing Codex MCP registration pointing at an installed binary, run `make install` with your usual prefix and start a fresh Codex session to load the new executable. After that, running MCP and HTTP servers pick up model changes on their next request.

## Hybrid task screen in Codex

With tmux installed, enable the shell where you type `codex`. Run `scripts/install.sh --codex-shell fish` for Fish or `scripts/install.sh --codex-shell zsh` for zsh. If your login shell starts Fish, choose Fish. Open a fresh terminal, start `codex`, and submit `$hybrid` with your request. Click **More Details** or press Enter to see timestamped routing, model steps, and Codex activity. Esc returns from the logs to the spinner. Esc on the spinner dismisses the view early.

Codex runs in its own terminal inside a private tmux session. The local host observes the submitted skill and matching turn through the Codex app-server protocol. It switches back for approvals and user input and closes the view when the turn completes, fails, or is interrupted. Live logs contain event metadata and use UTC timestamps. Terminal dimensions, font and truecolor support determine the rendered detail.

If a model request is waiting, run `hybrid-llms engine status` in another terminal. A `busy` value of `true` means another operation holds the engine lock. A queued model request waits up to `local_timeout` seconds for the lock.

The installer registers the global MCP server and installs the skill if needed. The shell function routes local interactive sessions through the host. Noninteractive commands, remote connections and explicit `--no-daemon` sessions use the original CLI. Use the installed `hybrid-codex` launcher directly in other shells. `scripts/uninstall.sh` removes the integration.

This particular branch is officially intended and contained
the hybrid llm components. 


Hybrid-LLM is a idea where local language models communicate
with Cloud Language Models for solving problems efficiently
and accurately.






## Implementation languages

- C for the application and model orchestration
- Rust for research tools and the Ratatui/Crossterm terminal interface


## priority




## ideal
- the ability to deep research for better results for deep low level development success 
- deep research CVE issues with MCP


## the obstacles

- failed unit tests for the hybrid-llm 60+
- conflicted file hierachy for the codebase for hybrid-llm
- conflicted design architecture for the codebase for the hybrid-llm
- non-refactored code for the hybrid-llm
- had to completely uninstall the corrupted hybrid-llm install on macOS


## Benefits

Here are the benefits.  


1. if a task hits a guardrail, then the local language models takes over
2. local language models takes over for analyzing low level code
3. saving tokens from cloud models
4. utilzing local language models


## Where is the path the local models are downloaded? 

### on macOS

```
/Users/$USER/Documents/Models
```

## Rust research tools for Codex and hybrid-llms

[Build and use the research MCP server](research/README.md) to search the web, look up defensive CVE information, or delegate a search and first draft to a local model.
