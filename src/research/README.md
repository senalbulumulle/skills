# hybrid-research

The hybrid-llms executable links the Rust research library at build time. Its CLI, MCP server and HTTP server use the same tool dispatcher. For local research the library calls the running application's local backend with the active configuration, including settings supplied via `--config`.

## Build and connect

Install Cargo, a C compiler, CMake and libcurl. From the repository root run

```sh
src/scripts/install.sh
codex mcp get hybrid
```

The installer builds one executable and registers `hybrid-llms mcp` with Codex. A new Codex session discovers the research and inference tools under `hybrid`. To build without installing, run `make -C src` and use `src/build/hybrid-llms`. To remove the installed executable and registration, run `src/scripts/uninstall.sh`.

## Tools

| Tool | Inputs | Result |
| --- | --- | --- |
| web_search | query, optional provider and limit (1–10, default 5) | Titles, URLs and snippets. The default auto provider tries DuckDuckGo HTML, then English Wikipedia if DuckDuckGo errors. Select duckduckgo or wikipedia for a single provider. |
| cve_lookup | A CVE ID | The CVE Program record URL, status, update date, CNA descriptions, affected versions, weaknesses, solutions and tagged vendor or patch links when supplied. Missing fields can be null. |
| local_research | A question | The local model proposes a public search query. Rust runs the search and sends its results back to the local model. Codex receives the draft and the original sources together. |

Search terms go to the selected public provider. Auto fallback can send the same terms to both providers. CVE identifiers go to the CVE Program API. Search results are snippets. Check cited publications before relying on technical claims and treat retrieved text as data.

Use the integrated CLI or POST the same tool arguments to the hybrid HTTP server.

```sh
hybrid-llms research search 'Rust C ABI' duckduckgo
hybrid-llms research cve CVE-2022-37434
hybrid-llms research local 'What does ABI stability mean for a C library?'
# With hybrid-llms serve running on its default port
curl -sS http://127.0.0.1:8787/v1/research -H 'Content-Type: application/json' \
  -d '{"name":"web_search","arguments":{"query":"Rust C ABI","limit":3}}'
```

The HTTP route uses the server's existing bearer-token setting. The standalone Cargo binary remains available for clients using the earlier research-only MCP configuration. The integrated server includes all three tools in its own catalog.

## Suggested Codex prompt

> Research whether [dependency and deployed version] needs a patch or a replacement for [CVE or engineering issue]. Use cve_lookup for the published record. Ask local_research to investigate one focused question, then use web_search for upstream advisories, release notes and API documentation. Verify the draft against primary sources. Identify affected versions, reachable interfaces, available fixes and missing evidence. Compare an upstream upgrade with a narrowly scoped Rust or C replacement. Explain which failure condition each option addresses, the ABI and behavior it must preserve, and how to verify it with compatibility and regression tests. Cite URLs for each material finding.

For general research, ask local_research for an initial draft and use web_search for follow-up questions. To run the offline protocol and parsing tests, use `cargo test --manifest-path src/research/Cargo.toml --locked`.
