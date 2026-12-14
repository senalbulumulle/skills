# Hybrid-LLM

Hybrid-LLM pairs local models with Codex through the CLI, MCP and HTTP. From the repository root, build and run the test suites with

```sh
make
make check test
build/hybrid-llms help
```

Run `scripts/install.sh` to install the executable and register it with Codex. See the [codebase guide](PLANS.md) for the source layout, model backends and verification steps.

## Hybrid task screen in Codex

With tmux installed, enable the shell where you type `codex`. Run `scripts/install.sh --codex-shell fish` for Fish or `scripts/install.sh --codex-shell zsh` for zsh. If your login shell starts Fish, choose Fish. Open a fresh terminal, start `codex`, and submit `$hybrid` with your request. The Rust screen uses the [task concept](docs/concepts/hybrid-task.png) for its lettering and silk texture. Click **More Details** or press Enter to see timestamped routing, model steps, and Codex activity. Esc returns from the logs to the spinner. Esc on the spinner dismisses the view early.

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
