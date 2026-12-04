# When should Codex delegate to Ollama?

- Delegate small tasks where a proposal is useful and the answer is cheap to check, such as suggesting an edge case or a second visual composition. [Local workflow and model assignments](../mcp/local-ai/ollama-local/README.md)
- In one trial, the coding model answered `len([])` correctly when asked for one integer. With a looser prompt, it spent the entire budget explaining `len` and omitted the result. Running Python was the cheapest check.

## A verified edge case for `num_files`

- **Suggestion.** On November 29, 2026, Codex sent the slstatus function to `qwen2.5-coder:0.5b-instruct` through the MCP `code` route. The model suggested an empty directory and predicted zero.
- **Verification.** The function skips `.` and `..` and formats the count as text. Codex compiled the original with `util.c` and a temporary harness. A fresh empty directory returned exactly the string `"0"`. [Tested function](https://github.com/senalbulumulle/dotfiles/blob/89e5578fa075da251c82a863d4f8c767d1df46fc/Ubuntu-Linux/slstatus/components/num_files.c)
- **Limit.** After suggesting the case, the model began an unsolicited rewrite and ran out of tokens. Ollama reported 141 prompt tokens, 120 output tokens and `done_reason: length`. Estimating savings would require a Codex-only comparison.

## Commented refactoring trials

- The `refactor` route gives Qwen 0.5B one worked edit. Supply one function, the code smell to remove and the reasons its edge cases matter. [Ollama chat request and completion fields](https://docs.ollama.com/api/chat)
- Give operations clear names and use comments for rules a reader could miss. Fowler illustrates how a function name can replace a comment that labels a block. PEP 8 recommends accurate comments and sparing use of inline comments. [Extract Function](https://refactoring.com/catalog/extractFunction.html) · [PEP 8 on comments](https://peps.python.org/pep-0008/#comments)
- **Setup.** On November 30, 2026, Codex tried two Python functions through MCP with greedy decoding and a 256-token limit. A generic request for comments led the model to copy sensor terminology into an unrelated display-name function. The next prompts supplied the actual reasons for each branch.
- **Nested checks in `display_name(name, stale)`.** The model used two early returns and explained both rules in 59 output tokens. Missing names use a placeholder. Stale names keep a suffix. The rewrite matched the original for `None`, an empty string and an ordinary name, each with both stale flags.
- **Duplicate formatting in `label(n, legacy)`.** The model explained both rules in 66 output tokens. Zero suppresses the label and legacy clients expect the v1 prefix. It kept both calls to `str(n)`. The rewrite matched the original for −1, 0 and 1 with both legacy settings.
- **Takeaway.** Both rewrites matched all six tested inputs per function. Only the first removed the smell. Check behavior, comment accuracy and the requested edit separately. Larger functions and other languages remain untested in this study.

## What crosses the boundary

- Codex calls `ask_local_model` over MCP. The server sends the excerpt to Ollama on the local loopback interface. Refactoring calls include a worked edit, and matching design briefs include a retrieved example.
- Each call starts fresh. The local model sees only the messages supplied for that call. Codex receives the answer, model name, stop reason and token counts. The answer becomes part of Codex’s context. [Request implementation](../mcp/local-ai/ollama-local/local_models.py) · [Ollama chat API](https://docs.ollama.com/api/chat)
- **Text labels.** With `text`, SmolLM2 135M correctly labeled a positive comment but missed a ticket ID in an extraction task. Check the result against the original wording.
- **Code edge cases.** With `code`, Qwen2.5-Coder 0.5B suggests a test input. Derive the expected result from the function’s contract and run the test.
- **Visual direction and layout.** With `direction` or `layout`, interface-study 0.5B suggests a concept or content order. Check that the primary action and required information remain visible at phone width.
- **Interaction and critique.** With `interaction` or `critique`, the same design model proposes control behavior or identifies a concern. Exercise the control and reproduce the issue in the rendered interface.
- **Limits.** Prompts accept up to 3,000 UTF-8 bytes. Replies default to 128 tokens. A stop reason of `length` means the budget ran out. Check completed replies too. In the departure-board trial, a short answer invented a price. [Paired evaluation](interface-model-evidence.md)

## What would demonstrate efficiency?

- Measure the full path from brief to verified result. Include local inference time, tool traffic and the answer Codex must read. A suggestion might pay for itself by avoiding a revision.
- The smoke tests verify that the tools return output. The proposed end-to-end comparison would measure costs and avoided revisions. [MCP smoke test](https://github.com/senalbulumulle/skills/blob/50d4b91fd55d92a932ad380ef4d7913d31c93bf6/tools/mcp_smoke.py) · [Proposed benchmark](hybrid-interface-benchmark.md)
