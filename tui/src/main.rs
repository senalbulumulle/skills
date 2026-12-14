mod relay;
mod session;
mod view;

use std::io::{Read, Seek, SeekFrom};
use std::os::unix::fs::PermissionsExt;
use std::{
    env, error::Error, ffi::OsString, fs::File, io, path::Path, process::Stdio, time::Duration,
};
use tokio::{
    net::{UnixDatagram, UnixListener},
    process::{Child, Command},
    time,
};

type Result<T> = std::result::Result<T, Box<dyn Error + Send + Sync>>;

fn server_error(status: std::process::ExitStatus, mut diagnostic: &File) -> io::Error {
    let mut tail = Vec::new();
    if let Ok(len) = diagnostic.metadata().map(|m| m.len()) {
        let _ = diagnostic.seek(SeekFrom::Start(len.saturating_sub(2048)));
        let _ = diagnostic.take(2048).read_to_end(&mut tail);
    }
    io::Error::other(format!(
        "Codex app-server exited ({status}) {}",
        String::from_utf8_lossy(&tail).trim()
    ))
}

async fn stop_server(server: &mut Child) -> io::Result<()> {
    if let Some(pid) = server.id() {
        // Codex removes its native Unix socket on SIGTERM.
        unsafe {
            libc::kill(pid as libc::pid_t, libc::SIGTERM);
        }
        match time::timeout(Duration::from_secs(3), server.wait()).await {
            Ok(status) => {
                status?;
            }
            Err(_) => server.kill().await?,
        }
    }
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
    let backend = dir.path().join("server");
    let setting = format!(
        "mcp_servers.hybrid.env.HYBRID_TUI_EVENTS={}",
        serde_json::to_string(&dir.path().join("events"))?
    );
    let diagnostic = tempfile::tempfile()?;
    let mut server = Command::new(&cli)
        .args(&config)
        .arg("-c")
        .arg(setting)
        .args(["app-server", "--listen"])
        .arg(format!("unix://{}", backend.display()))
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(diagnostic.try_clone()?)
        .kill_on_drop(true)
        .spawn()?;

    let result = async {
        tokio::select! {
            status = server.wait() => return Err(server_error(status?, &diagnostic).into()),
            ready = time::timeout(Duration::from_secs(30), async {
                while !backend.exists() { time::sleep(Duration::from_millis(20)).await; }
            }) => ready.map_err(|_| io::Error::new(io::ErrorKind::TimedOut, "Codex app-server did not open its socket"))?,
        }
        let mut tui = Command::new(&cli)
            .arg("--remote")
            .arg(format!("unix://{}", socket.display()))
            .args(&args)
            .kill_on_drop(true)
            .spawn()?;
        tokio::select! {
            status = tui.wait() => Ok(status?.code().unwrap_or(1)),
            status = server.wait() => Err(server_error(status?, &diagnostic).into()),
            result = relay::serve(listener, events, &backend, dir.path()) => result.map(|()| 1),
        }
    }.await;
    stop_server(&mut server).await?;
    result
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let mut args = env::args_os().skip(1);
    match args.next().as_deref().and_then(|x| x.to_str()) {
        Some("host") => {
            let cli = args.next().ok_or("missing Codex executable")?;
            let (code, message) = match host(cli, args.collect()).await {
                Ok(0) => (0, String::new()),
                Ok(code) => (code, format!("Codex exited with status {code}")),
                Err(error) => (1, error.to_string()),
            };
            if let Some(runtime) = env::var_os("HYBRID_CODEX_RUNTIME") {
                let _ = std::fs::write(
                    Path::new(&runtime).join("result"),
                    format!("{code}\n{message}"),
                );
            }
            if code != 0 {
                eprintln!("Hybrid terminal: {message}");
            }
            std::process::exit(code)
        }
        Some("view") => {
            let log = args.next().ok_or("missing live log")?;
            let watch_owner = args.next().is_some_and(|arg| arg == "--watch-owner");
            match view::show(Path::new(&log), watch_owner) {
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                r => r?,
            };
        }
        _ => {
            return Err("usage: hybrid-tui host CODEX [ARGS...] | view LOG [--watch-owner]".into());
        }
    }
    Ok(())
}
