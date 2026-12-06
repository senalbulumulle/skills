# Hybrid server handoff

The project README is user-authored. Leave documentation edits to the user unless requested.

The server pairs Codex with local models over MCP stdio, HTTP or the CLI. Build from this directory with a C11 compiler, POSIX threads and libcurl development headers. Run `make check test` to compile and exercise it with fake backends.

Codex acts as the cloud reviewer inside MCP by default. An explicit `cloud = codex` launches a separate read-only Codex session. Standalone CLI and HTTP requests default to Codex. The installer registers the server with Codex and installs its hybrid skill.

The managed backend discovers GGUF and MLX models. Processes coordinate through a per-port lock under the user's cache directory. Engine state includes the process start time. Before upgrading a running managed engine from the previous server, stop it with the previous binary. The new server can load earlier configuration files.
