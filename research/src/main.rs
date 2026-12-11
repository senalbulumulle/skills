use hybrid_research::{RpcError, catalog, execute, local_research};
use serde_json::{Value, json};
use std::io::{self, BufRead, Read, Write};
use std::process::{Command, ExitCode, Stdio};

const VERSION: &str = "2025-11-25";
const LIMIT: usize = 128 * 1024;

fn invalid() -> RpcError {
    (-32602, "Invalid parameters".into())
}
fn call(p: &Value) -> Result<Value, RpcError> {
    let result = match execute(p, local) {
        Err(e) if e.0 == -32602 => return Err(e),
        other => other.map_err(|(_, message)| message),
    };
    let failed = result.is_err();
    Ok(
        json!({"content":[{"type":"text","text":result.map(|v|v.to_string()).unwrap_or_else(|e|e)}],"isError":failed}),
    )
}

fn error(id: &Value, code: i32, message: &str) -> Value {
    json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":message}})
}

fn dispatch(line: &[u8], ready: &mut bool) -> Option<Value> {
    let Ok(r) = serde_json::from_slice::<Value>(line) else {
        return Some(error(&Value::Null, -32700, "Parse error"));
    };
    let id = &r["id"];
    if r["jsonrpc"] != "2.0"
        || !r["method"].is_string()
        || (r.get("id").is_some() && !(id.is_string() || id.is_i64() || id.is_u64()))
    {
        return Some(error(&Value::Null, -32600, "Invalid request"));
    }
    r.get("id")?; // Notifications have no response.
    let p = &r["params"];
    let result = match r["method"].as_str().unwrap() {
        "initialize" => match p["protocolVersion"].as_str() {
            Some(v) => {
                *ready = true;
                let negotiated = match v {
                    "2024-11-05" | "2025-03-26" | "2025-06-18" => v,
                    _ => VERSION,
                };
                Ok(
                    json!({"protocolVersion":negotiated,"capabilities":{"tools":{}},"serverInfo":{"name":"hybrid-research","version":env!("CARGO_PKG_VERSION")}}),
                )
            }
            None => Err(invalid()),
        },
        "ping" => Ok(json!({})),
        _ if !*ready => Err((-32002, "Initialize first".into())),
        "tools/list" => Ok(catalog()),
        "tools/call" => call(p),
        _ => Err((-32601, "Method not found".into())),
    };
    Some(match result {
        Ok(v) => json!({"jsonrpc":"2.0","id":id,"result":v}),
        Err((code, msg)) => error(id, code, &msg),
    })
}

fn serve() -> io::Result<()> {
    let mut stdin = io::stdin().lock();
    let mut stdout = io::stdout().lock();
    let mut line = Vec::new();
    let mut ready = false;
    loop {
        line.clear();
        if (&mut stdin)
            .take(LIMIT as u64 + 1)
            .read_until(b'\n', &mut line)?
            == 0
        {
            return Ok(());
        }
        let reply = if line.len() > LIMIT {
            if !line.ends_with(b"\n") {
                stdin.skip_until(b'\n')?;
            }
            Some(error(&Value::Null, -32600, "Message too large"))
        } else {
            dispatch(&line, &mut ready)
        };
        if let Some(v) = reply {
            writeln!(stdout, "{v}")?;
            stdout.flush()?
        }
    }
}

fn local(system: &str, prompt: &str) -> Result<String, String> {
    let bin = std::env::var_os("HYBRID_LLMS_BIN").unwrap_or_else(|| "hybrid-llms".into());
    let mut child = Command::new(bin)
        .args(["local", "--system", system, "-"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| format!("starting hybrid-llms: {e}"))?;
    let written = child.stdin.take().unwrap().write_all(prompt.as_bytes());
    let output = child.wait_with_output().map_err(|e| e.to_string())?;
    if !output.status.success() {
        return Err(format!("hybrid-llms exited with {}", output.status));
    }
    written.map_err(|e| e.to_string())?;
    String::from_utf8(output.stdout).map_err(|e| e.to_string())
}

fn run() -> Result<(), String> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    match args.as_slice() {
        [] => serve().map_err(|e| e.to_string()),
        [cmd, question] if cmd == "local-research" => {
            println!("{}", local_research(question, local)?);
            Ok(())
        }
        _ => Err("usage: hybrid-research [local-research 'question']".into()),
    }
}
fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("{e}");
            ExitCode::FAILURE
        }
    }
}
