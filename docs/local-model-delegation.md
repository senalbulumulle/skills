# When should Codex delegate to Ollama?

A good candidate is a small question whose answer Codex can check cheaply. In a live trial, the coding model answered `len([])` correctly when asked for one integer. A less constrained version used the entire reply budget explaining `len` without giving the result. For this example Python itself provides the cheapest check. A model earns its place when the work calls for a proposal, such as suggesting an edge case or a second visual composition. [Local workflow and model assignments](../mcp/local-ai/ollama-local/README.md)

## A verified edge case for `num_files`

On November 29, 2026, Codex sent the slstatus `num_files` function to `qwen2.5-coder:0.5b-instruct` through the MCP `code` route. The model suggested an empty directory and predicted zero. It then began an unsolicited rewrite and reached its output limit. Ollama reported 141 prompt tokens, 120 output tokens and `done_reason: length`.

Codex checked the return type and counting rule. The function skips `.` and `..` and formats the count as text, so the expected return value was the string `"0"`. Codex compiled the original implementation with `util.c` and a temporary test harness, ran it against a freshly created empty directory, and confirmed that exact value. The trial yielded one usable test case before truncation. It included no Codex-only comparison from which to estimate savings. [Tested function](https://github.com/senalbulumulle/dotfiles/blob/89e5578fa075da251c82a863d4f8c767d1df46fc/Ubuntu-Linux/slstatus/components/num_files.c)

## Commented refactoring trials

The `refactor` route gives the existing Qwen 0.5B coding model one worked edit and asks for a replacement function. The caller supplies the smell and the constraints worth commenting on. Fowler’s Extract Function example illustrates how naming an operation can absorb a comment that merely labels a block. PEP 8 advises keeping comments accurate and using inline comments sparingly. For this route, a useful comment explains a rule a reader could otherwise miss. [Extract Function](https://refactoring.com/catalog/extractFunction.html) · [PEP 8 on comments](https://peps.python.org/pep-0008/#comments) · [Ollama chat request and completion fields](https://docs.ollama.com/api/chat)

On November 30, 2026, two Python functions went through the MCP route with greedy decoding and a 256-token limit. With a generic request for comments, the display-name rewrite copied sensor terminology from the worked example. Giving the model the actual reasons for both branches produced these results.

| Requested edit | Observed result | Behavior check |
| --- | --- | --- |
| Flatten nested checks in `display_name(name, stale)`. Missing names use a placeholder and stale names keep a suffix. | Returned two guard clauses and a relevant comment at each. Finished in 59 output tokens. | Matched the original for `None`, an empty string and an ordinary name, each with both stale flags. |
| Consolidate the two calls to `str(n)` in `label(n, legacy)`. Zero suppresses the label and legacy clients expect the v1 prefix. | Commented both rules accurately but kept both formatting branches. Finished in 66 output tokens. | Matched the original for −1, 0 and 1 with both legacy settings. |

Both candidates passed all six input comparisons for their function. Only the first removed the requested smell. Review the structural edit, the comments and the observed behavior separately. These two Python trials leave performance on other languages and larger functions unmeasured.

## What crosses the boundary

Codex calls `ask_local_model` over MCP. The server maps the task to a model and posts messages to Ollama on the loopback interface. A new call starts with the supplied excerpt and, for refactors, a worked edit, or for matching design briefs, a retrieved example. The local model has no browser view or conversation history through this tool. Codex receives the answer, selected model, stop reason and token counts. Although inference runs locally, that answer becomes part of the calling agent's context. [Request implementation](../mcp/local-ai/ollama-local/local_models.py) · [Ollama chat API](https://docs.ollama.com/api/chat)

| Work to delegate | Route | Evidence Codex can use |
| --- | --- | --- |
| Label the sentiment of a short comment | `text` → SmolLM2 135M | Compare the label with the wording. This model labeled a positive comment correctly but also missed a ticket-ID extraction in initial trials. |
| Suggest a boundary case for one function | `code` → Qwen2.5-Coder 0.5B | Derive the expected value from the contract and run the test. |
| Suggest a visual direction or content hierarchy | `direction` or `layout` → interface-study 0.5B | Check whether the primary action and required information survive at phone width. |
| Propose control behavior or critique a design | `interaction` or `critique` → interface-study 0.5B | Exercise the named control on the rendered interface and reproduce the claimed issue. |

The server accepts up to 3,000 UTF-8 bytes per prompt and defaults to 128 output tokens. A stop reason of `length` flags an exhausted budget. A normal stop still warrants a content check. The departure-board trial illustrates how confidently a short answer can introduce a field absent from the brief. [Paired evaluation](interface-model-evidence.md)

## What would demonstrate efficiency?

Measure the full path from brief to verified result. A local call adds inference time, tool traffic and an answer for Codex to read. A useful idea can recover that cost by avoiding a revision. Existing smoke tests verify that the tools return output, while an end-to-end comparison can measure that tradeoff. [MCP smoke test](../tools/mcp_smoke.py) · [Proposed benchmark](hybrid-interface-benchmark.md)
