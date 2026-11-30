# Local Ollama delegation

Codex or Claude Code can send one short prompt to a local model through MCP. The server uses Ollama at `127.0.0.1:11434`. Each call starts a fresh conversation with the supplied prompt. The refactor and design routes can also include worked examples.

| Task | Model | Example assignment |
| --- | --- | --- |
| `text` (default) | `smollm2:135m-instruct-q4_K_M` | Label the sentiment of a short comment |
| `code` | `qwen2.5-coder:0.5b-instruct` | Suggest an edge case for a supplied function |
| `refactor` | `qwen2.5-coder:0.5b-instruct` | Simplify one function and comment on its edge cases |

## Setup

Install Ollama, uv and your agent CLI. Start Ollama with `ollama serve` if the service is stopped. Download both models once.

```sh
ollama pull smollm2:135m-instruct-q4_K_M
ollama pull qwen2.5-coder:0.5b-instruct
```

For Codex, run the installer from the repository root.

```sh
scripts/codex/install-codex-mcp.sh -c local-ai
codex mcp get ollama-local
```

For Claude Code, run this from the repository root.

```sh
claude mcp add --scope user ollama-local -- uv run --quiet --script "$PWD/mcp/local-ai/ollama-local/server.py"
```

## Use

In a fresh agent session, ask “Use ollama-local to classify the sentiment of ‘I loved it!’ and check the answer.” The agent can call `list_local_models` to check availability and `ask_local_model` with the prompt and task type.

For a larger change, ask Codex to send one function to the code model for a proposed test case, then have Codex check the expected result and run the test. Small models can give plausible but incorrect answers. Keep each prompt within 3,000 UTF-8 bytes and choose an output budget from 1 to 512 tokens (default 128). The result includes the model, answer, stop reason and token counts. A stop reason of `length` indicates the reply reached its budget.

## Refactoring one function

Call `ask_local_model` with `task="refactor"`. Paste one complete function, name the smell and supply the reasons its edge cases matter. For example, “Flatten the nested branches in `display_name`. A missing name uses a placeholder. A stale name stays visible with a suffix. Comment on both cases.” A budget of 256 tokens worked for short Python functions in the [refactoring trials](../../../docs/local-model-delegation.md#commented-refactoring-trials).

Review the proposed code before applying it. Check that the smell was removed and each comment explains the supplied function. Compare the original and revised behavior on ordinary and boundary inputs. If the reply ends with `length`, retry with a smaller excerpt or a larger budget before using the replacement.

## Designing an interface with Codex

The four design tasks use the locally fine-tuned `interface-study:0.5b`. On a new machine, build it with the [training recipe](training/README.md).

| Task | What to send | What Codex does with the result |
| --- | --- | --- |
| `direction` | Audience, primary action, one real-world visual cue | Ask for two different approaches, such as a print-led treatment and a documentary photograph. Choose the one that supports the action. |
| `layout` | Actual content, ordering constraints and narrowest viewport | Decide what comes first on mobile. Check long labels, empty states and overflow in the implementation. |
| `interaction` | The control, its states and input methods | Specify the keyboard path, focus destination and reduced-motion behavior. Exercise each path. |
| `critique` | The current design, a specific concern and the user's goal | Reproduce the concern against the rendered interface before changing the design. |

Try asking Codex “Design a letterpress workshop booking page. Ask the local model for one concept inspired by a proof sheet and another inspired by the workshop floor. Choose one, keep session availability and booking visible on mobile, and verify the booking flow by keyboard.”

Each call takes a written brief. Carry the accepted design decision into later calls. For a matching brief, the tool includes an original example in the prompt and returns it as `design_reference` so Codex can distinguish retrieved advice from the generated `answer`. Direction uses a higher sampling temperature for variation. The other tasks use greedy decoding.
