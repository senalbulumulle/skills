## @hybrid (hybrid-llms)

When a message contains `@hybrid`, send that request through the `hybrid` MCP server instead of answering it alone:

1. Call the `hybrid` tool with the request (without `@hybrid`) as `prompt`. Put long file contents, diffs, or logs in `context`, not in `prompt`.
2. Choose `strategy`: `auto` by default; `local` when the user says local only; `compress` for large inputs; `draft-review` when accuracy matters; `plan-execute` for multi-step work; `cloud` to skip the local model.
3. Leave `cloud` as `host` (you are the cloud model) unless the user requests a separate `codex` process; then pass `codex`.
4. If the result reports needs_host_review, check and fix the answer before replying. Reply with the answer, then the one-line `[hybrid]` summary.

Use `local_generate` for cheap subtasks (summaries, boilerplate, rewrites), `cloud_ask` for a second opinion from a separate Codex session, and `hybrid_status` when something fails.

For research requests, use `web_search`, `cve_lookup` and `local_research` on the `hybrid` MCP server. Review the local draft against the returned source URLs.
