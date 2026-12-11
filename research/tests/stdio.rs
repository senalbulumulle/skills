use serde_json::{Value, json};
use std::io::Write;
use std::process::{Command, Stdio};

#[test]
fn protocol_session_recovers_after_invalid_requests() {
    // Cargo's runtime path follows the binary when a cached target directory moves.
    let binary = std::env::var_os("CARGO_BIN_EXE_hybrid-research")
        .unwrap_or_else(|| env!("CARGO_BIN_EXE_hybrid-research").into());
    let mut child = Command::new(&binary)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap_or_else(|err| panic!("failed to start {binary:?}: {err}"));
    let mut input = child.stdin.take().unwrap();
    writeln!(input, "bad-json").unwrap();
    for (id, method, params) in [
        (
            1,
            "initialize",
            json!({"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"1"}}),
        ),
        (2, "notifications/initialized", json!({})),
        (3, "tools/list", json!({})),
        (
            4,
            "tools/call",
            json!({"name":"cve_lookup","arguments":{"id":"invalid"}}),
        ),
        (
            5,
            "tools/call",
            json!({"name":"web_search","arguments":{"query":"test","limit":0}}),
        ),
        (6, "ping", json!({})),
    ] {
        let mut req = json!({"jsonrpc":"2.0","method":method,"params":params});
        if id != 2 {
            req["id"] = json!(id)
        }
        writeln!(input, "{req}").unwrap();
    }
    drop(input);
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success());
    let replies: Vec<Value> = String::from_utf8(output.stdout)
        .unwrap()
        .lines()
        .map(|s| serde_json::from_str(s).unwrap())
        .collect();
    assert_eq!(replies.len(), 6);
    assert_eq!(replies[0]["error"]["code"], -32700);
    assert_eq!(replies[1]["result"]["protocolVersion"], "2025-06-18");
    let names: Vec<_> = replies[2]["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .map(|t| t["name"].as_str().unwrap())
        .collect();
    assert_eq!(names, ["web_search", "local_research", "cve_lookup"]);
    assert_eq!(replies[3]["result"]["isError"], true);
    assert_eq!(replies[4]["error"]["code"], -32602);
    assert_eq!(replies[5]["result"], json!({}));
}
