# When should Codex delegate to Ollama?

A good candidate is a small question whose answer Codex can check cheaply. In a live trial, the coding model answered `len([])` correctly when asked for one integer. A less constrained version used the entire reply budget explaining `len` without giving the result. For this example Python itself provides the cheapest check. A model earns its place when the work calls for a proposal, such as suggesting an edge case or a second visual composition. [Local workflow and model assignments](../mcp/local-ai/ollama-local/README.md)

## What crosses the boundary

Codex calls `ask_local_model` over MCP. The server maps the task to a model and posts messages to Ollama on the loopback interface. A new call starts with the supplied excerpt and, for some design briefs, one retrieved example. The local model has no browser view or conversation history through this tool. Codex receives the answer, selected model, stop reason and token counts. Although inference runs locally, that answer becomes part of the calling agent's context. [Request implementation](../mcp/local-ai/ollama-local/local_models.py) · [Ollama chat API](https://docs.ollama.com/api/chat)

| Work to delegate | Route | Evidence Codex can use |
| --- | --- | --- |
| Label the sentiment of a short comment | `text` → SmolLM2 135M | Compare the label with the wording. This model labeled a positive comment correctly but also missed a ticket-ID extraction in initial trials. |
| Suggest a boundary case for one function | `code` → Qwen2.5-Coder 0.5B | Derive the expected value from the contract and run the test. |
| Suggest a visual direction or content hierarchy | `direction` or `layout` → interface-study 0.5B | Check whether the primary action and required information survive at phone width. |
| Propose control behavior or critique a design | `interaction` or `critique` → interface-study 0.5B | Exercise the named control on the rendered interface and reproduce the claimed issue. |

The server accepts up to 3,000 UTF-8 bytes per prompt and defaults to 128 output tokens. A stop reason of `length` flags an exhausted budget. A normal stop still warrants a content check. The departure-board trial illustrates how confidently a short answer can introduce a field absent from the brief. [Paired evaluation](interface-model-evidence.md)

## What would demonstrate efficiency?

Measure the full path from brief to verified result. A local call adds inference time, tool traffic and an answer for Codex to read. A useful idea can recover that cost by avoiding a revision. Existing smoke tests verify that the tools return output, while an end-to-end comparison can measure that tradeoff. [MCP smoke test](../tools/mcp_smoke.py) · [Proposed benchmark](hybrid-interface-benchmark.md)
