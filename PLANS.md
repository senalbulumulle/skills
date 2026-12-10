# Hybrid-LLM codebase and development plan

## Scope

This guide describes the integrated working tree of the `hybrid-llm` branch. The application is `hybrid-llms`. It coordinates local inference with Codex and exposes web and CVE research through a CLI, an MCP server and an HTTP API. The C application links the Rust research library into one executable. Paths and commands below are relative to the repository root.

For a fresh checkout, run `git ls-files src/research/Cargo.toml src/src/research.c`. Both paths are present in a revision containing the Rust integration. If they are missing, the research sections describe the integration to bring into that checkout.

## Find the code for a task

| Task | Start here | What it owns |
| --- | --- | --- |
| Build or package the application | `src/Makefile`, `src/research/Cargo.toml`, `src/research/Cargo.lock` | C compilation, locked Rust static library build, final link, test and install targets |
| Add or change a CLI command | `src/src/main.c` | Argument parsing, stdin handling, model and engine commands, output and exit status |
| Change routing or host review | `src/src/hybrid.c`, `src/src/hybrid.h` | Strategy selection, fallbacks, run trace, estimated token counts and review handoff |
| Change a model backend | `src/src/local.c`, `src/src/engine.c`, `src/src/cloud.c` | Local API requests, managed GGUF/MLX discovery and process ownership, separate Codex CLI calls |
| Change a setting | `src/src/config.c`, `src/src/config.h`, `src/config.example` | Defaults, file loading, environment overrides, validation and sample configuration |
| Change a client interface | `src/src/mcp.c`, `src/src/server.c` | MCP discovery, prompts and concurrent calls, HTTP routing, authentication and response formats |
| Change a research tool | `src/research/src/lib.rs`, `src/research/src/research.rs` | Shared tool catalog and dispatcher, local research workflow, provider requests and result parsing |
| Change the language boundary | `src/src/research.c`, `src/src/research.h`, `src/research/src/ffi.rs` | C calls into Rust and the callback from Rust to the configured local model |
| Change standalone research behavior | `src/research/src/main.rs` | Research-only stdio MCP server and CLI for earlier standalone clients |
| Change shared infrastructure | `src/src/json.c`, `src/src/http.c`, `src/src/proc.c`, `src/src/util.c` | JSON ownership and serialization, HTTP I/O, process execution and bounded capture, string buffers and logging |
| Change installation or Codex instructions | `src/scripts/`, `src/integrations/` | Install/uninstall scripts, configuration edits, the hybrid skill and instructions copied into Codex |
| Find usage and project context | `README.md`, `src/README.md`, `src/PROMPT.md`, `src/research/README.md` | Branch goals, application overview, maintainer handoff and research examples |

## Trace a request

### Inference

1. For a normal CLI inference request, `hybrid-llms ask` builds a `hybrid_req`. The MCP `hybrid` tool and HTTP `POST /v1/hybrid` also pass requests to `hybrid_run`. OpenAI-compatible clients use `POST /v1/chat/completions`.
2. With `auto`, the combined prompt and context length determines whether the engine uses `cascade` or `compress`. Other explicit strategies are `local`, `cloud`, `draft-review` and `plan-execute`.
3. The local backend can use a managed engine, Ollama or an OpenAI-compatible endpoint. For a managed model, the engine coordinates requests through a per-port lock.
4. Inside MCP, the default cloud reviewer is the calling Codex session. A result marked `needs_host_review` requires the caller to finish the review. An explicit `codex` cloud backend runs the configured Codex command. Standalone inference defaults to that backend.

### Research

| Operation | CLI after `hybrid-llms research` | MCP tool | Evidence returned |
| --- | --- | --- | --- |
| Search | `search 'query' [provider]` | `web_search` | Provider, query, titles, URLs and snippets. Auto tries DuckDuckGo and falls back to English Wikipedia on a provider error. |
| Advisory lookup | `cve CVE-ID` | `cve_lookup` | CVE Program record, publication state, affected entries, solutions and tagged vendor or patch references where supplied |
| Local synthesis | `local 'question'` | `local_research` | A local draft together with the original search results |

The three integrated entry points share the Rust dispatcher. HTTP accepts `{"name":"web_search","arguments":{"query":"Rust C ABI","limit":3}}` at `POST /v1/research` and uses the existing bearer-token setting. For local synthesis, Rust asks the C backend to generate a query, searches once, then calls the backend again with the evidence. Model selection and engine settings come from the active hybrid configuration.

For dependency research, identify the deployed version and reachable API first. Use the advisory and upstream release or patch to establish the affected condition. Compare the upstream fix with a scoped Rust or C replacement against the same API, ABI and behavioral requirements. Label unknowns explicitly. A search snippet or a local draft alone cannot establish that a deployed binary is affected.

## Build and verify

Run the following from the repository root. The integrated build needs a C11 compiler, POSIX threads, libcurl, Cargo and the native build tools for the locked Rust dependencies. Python 3 runs the HTTP integration tests.

```sh
make -C src
src/build/hybrid-llms help
make -C src check test
```

| Change under review | Verification |
| --- | --- |
| Core C behavior | `src/tests/test_units.c` exercises the C implementation. `make -C src check` also compiles the C sources with warnings treated as errors. |
| MCP names, schemas or error handling | `src/tests/test_mcp.sh` drives the integrated executable over stdio. `src/research/tests/stdio.rs` exercises the standalone Rust server. Keep stdout reserved for protocol messages. |
| HTTP or engine lifecycle | `src/tests/test_server.py` drives HTTP routes, Codex subprocess handoff and concurrent managed-engine requests with test backends. |
| Research providers or FFI | Run the Rust tests through `make -C src test`. Check a provider fixture and the integrated entry point affected by the change. Release Rust-owned output through `hybrid_research_free`. |
| Install behavior | `make -C src install` installs the binary. `src/scripts/install.sh` also registers the server and installs Codex instructions. Exercise installation and removal in an isolated user configuration. |

## Proposed next work

These are candidate tasks for future changes. Each has a concrete completion check.

1. **Test provider failures offline.** Add fixtures for a rejected CVE, an advisory with missing affected-version data, and a DuckDuckGo challenge followed by a Wikipedia response. Verify the reported state, fallback provider and source links without contacting public services.
2. **Test the local research handoff end to end.** Use a deterministic model and search response. Verify the second model call receives the original question and sources and that the client receives the draft and those same URLs. Exercise a backend failure after the search.
3. **Verify a dependency decision on a real consumer.** Select a named dependency and deployed version. Record the reachable interface, upstream fix, compatibility obligations and regression tests before proposing a rewrite. Finish with evidence for the smallest change that resolves the confirmed issue.
