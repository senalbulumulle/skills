mod session;
mod view;

use futures_util::{SinkExt, StreamExt};
use serde_json::Value;
use std::os::unix::fs::PermissionsExt;
use std::{env, error::Error, ffi::OsString, io, path::Path, process::Stdio};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::{UnixDatagram, UnixListener},
    process::Command,
};
use tokio_tungstenite::{accept_async, tungstenite::Message};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

// The terminal stays with the stock Codex frontend. The relay observes the
// client's submitted input and the matching turn's lifecycle on a private UDS.
async fn relay(
    listener: UnixListener,
    events: UnixDatagram,
    dir: &Path,
    cli: &OsString,
    server_args: &[OsString],
) -> Result<()> {
    let (peer, _) = listener.accept().await?;
    let mut ws = accept_async(peer).await?;
    let socket_path = dir.join("events");
    let setting = format!(
        "mcp_servers.hybrid.env.HYBRID_TUI_EVENTS={}",
        serde_json::to_string(&socket_path)?
    );
    let mut server = Command::new(cli)
        .args(server_args)
        .arg("-c")
        .arg(setting)
        .args(["app-server", "--stdio"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .spawn()?;
    let mut input = server.stdin.take().unwrap();
    let mut output = BufReader::new(server.stdout.take().unwrap()).lines();
    let mut session = session::Session::new(dir);
    let mut datagram = [0; 2048];
    loop {
        tokio::select! {
            frame=ws.next()=>match frame.transpose()? {
                Some(Message::Text(line))=>{
                    // Each WebSocket text message becomes one stdio JSON record.
                    let msg:Value=serde_json::from_str(&line)?;
                    session.client(&msg);
                    if line.contains(['\n','\r']) {input.write_all(&serde_json::to_vec(&msg)?).await?;}
                    else {input.write_all(line.as_bytes()).await?;}
                    input.write_all(b"\n").await?;input.flush().await?;
                },Some(Message::Close(_))|None=>break,Some(Message::Ping(_))=>ws.flush().await?,_=>{}
            },
            line=output.next_line()=>match line? {
                Some(line)=>{if let Ok(msg)=serde_json::from_str(&line){session.server(&msg);}
                    ws.send(Message::text(line)).await?;},None=>break
            },
            n=events.recv(&mut datagram)=>{let n=n?;if let Ok(msg)=serde_json::from_slice(&datagram[..n]){session.progress(&msg)}}
        }
    }
    drop(input);
    Ok(())
}

async fn host(cli: OsString, args: Vec<OsString>) -> Result<i32> {
    // mkdtemp's private directory also fits macOS's short Unix socket path limit.
    let dir = tempfile::Builder::new()
        .prefix("hybrid-codex-")
        .permissions(std::fs::Permissions::from_mode(0o700))
        .tempdir_in(env::var_os("HYBRID_CODEX_RUNTIME").unwrap_or_else(|| "/tmp".into()))?;
    let socket = dir.path().join("rpc");
    let listener = UnixListener::bind(&socket)?;
    let events = UnixDatagram::bind(dir.path().join("events"))?;
    let mut config = Vec::new();
    let mut it = args.iter();
    while let Some(arg) = it.next() {
        if [
            "-c",
            "--config",
            "--enable",
            "--disable",
            "-p",
            "--profile",
            "-C",
            "--cd",
        ]
        .iter()
        .any(|s| arg == s)
        {
            config.push(arg.clone());
            if let Some(v) = it.next() {
                config.push(v.clone());
            }
        } else if arg.to_str().is_some_and(|s| {
            [
                "--config=",
                "--enable=",
                "--disable=",
                "--profile=",
                "--cd=",
            ]
            .iter()
            .any(|p| s.starts_with(p))
        }) {
            config.push(arg.clone());
        }
    }
    let mut tui = Command::new(&cli)
        .arg("--remote")
        .arg(format!("unix://{}", socket.display()))
        .args(&args)
        .kill_on_drop(true)
        .spawn()?;
    let code = tokio::select! {
        status=tui.wait()=>status?.code().unwrap_or(1),
        r=relay(listener,events,dir.path(),&cli,&config)=>{
            r?;
            // Closing the transport gives the frontend time to restore its TTY.
            // A client retrying a dead app server cannot reconnect to this relay.
            match tokio::time::timeout(std::time::Duration::from_secs(2), tui.wait()).await {
                Ok(status) => status?.code().unwrap_or(1),
                Err(_) => {tui.kill().await?; 1}
            }

        }
    };
    Ok(code)
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let mut args = env::args_os().skip(1);
    match args.next().as_deref().and_then(|x| x.to_str()) {
        Some("host") => {
            let cli = args.next().ok_or("missing Codex executable")?;
            std::process::exit(host(cli, args.collect()).await?)
        }
        Some("view") => {
            let log = args.next().ok_or("missing live log")?;
            match view::show(Path::new(&log)) {
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                r => r?,
            };
        }
        _ => return Err("usage: hybrid-tui host CODEX [ARGS...] | view LOG".into()),
    }
    Ok(())
}
