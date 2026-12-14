// Observe the interactive client's own turn. Only lifecycle metadata is displayed.
use serde_json::Value;
use std::{
    collections::{HashMap, HashSet},
    io::{self, Write},
    path::{Path, PathBuf},
    process::Stdio,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tempfile::NamedTempFile;
use tokio::{process::Command, time::timeout};

fn mentions_skill(input: &Value) -> bool {
    // The composer sends the selected $skill as a typed input. Background
    // title-generation turns can quote the exact prompt as plain text.
    input
        .as_array()
        .into_iter()
        .flatten()
        .any(|item| item["type"] == "skill" && item["name"] == "hybrid")
}

struct Task {
    thread: String,
    turn: String,
    log: NamedTempFile,
    window: String,
    waiting: HashSet<String>,
}
impl Task {
    fn log(&mut self, msg: &str) {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs()
            % 86400;
        // Only single-line, terminal-safe metadata belongs in the public log.
        let text: String = msg.chars().filter(|c| !c.is_control()).take(240).collect();
        let line = format!(
            "{:02}:{:02}:{:02}  {}\n",
            secs / 3600,
            secs / 60 % 60,
            secs % 60,
            text
        );
        let _ = self.log.write_all(line.as_bytes());
    }
    fn accepts(&self, p: &Value) -> bool {
        self.thread == p["threadId"]
            && p["turnId"]
                .as_str()
                .or(p["turn"]["id"].as_str())
                .is_none_or(|id| id == self.turn)
    }
}
pub struct Session {
    dir: PathBuf,
    codex_pane: String,
    pending: HashMap<String, String>,
    task: Option<Task>,
}
impl Session {
    pub fn new(dir: &Path) -> Self {
        Self {
            dir: dir.into(),
            codex_pane: std::env::var("TMUX_PANE").unwrap_or_default(),
            pending: HashMap::new(),
            task: None,
        }
    }
    async fn open(&self, thread: String, turn: String) -> io::Result<Task> {
        let log = NamedTempFile::new_in(&self.dir)?;
        // The kernel releases this lock even if the host dies before unlinking the log.
        log.as_file().lock()?;
        let output = timeout(
            Duration::from_secs(2),
            Command::new("tmux")
                .args([
                    "new-window",
                    "-P",
                    "-F",
                    "#{window_id}",
                    "-n",
                    "HYBRID",
                    "--",
                ])
                .arg(std::env::current_exe()?)
                .arg("view")
                .arg(log.path())
                .arg("--watch-owner")
                .kill_on_drop(true)
                .output(),
        )
        .await??;
        if !output.status.success() {
            return Err(io::Error::other("tmux could not open the Hybrid window"));
        }
        let mut task = Task {
            thread,
            turn,
            log,
            window: String::from_utf8_lossy(&output.stdout).trim().into(),
            waiting: HashSet::new(),
        };
        task.log("Received $hybrid request");
        Ok(task)
    }
    async fn select(target: &str) {
        if !target.is_empty() {
            let _ = timeout(
                Duration::from_secs(2),
                Command::new("tmux")
                    .args(["select-window", "-t", target])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .kill_on_drop(true)
                    .status(),
            )
            .await;
        }
    }
    pub async fn client(&mut self, msg: &Value) {
        let p = &msg["params"];
        if matches!(msg["method"].as_str(), Some("turn/start" | "turn/steer"))
            && mentions_skill(&p["input"])
        {
            if let Some(thread) = p["threadId"].as_str() {
                self.pending
                    .insert(msg["id"].to_string(), thread.to_owned());
            }
        } else if let Some(t) = &mut self.task {
            if msg["method"] == "turn/interrupt" && t.accepts(p) {
                self.task = None;
                return;
            }
            if msg.get("method").is_none()
                && t.waiting.remove(&msg["id"].to_string())
                && t.waiting.is_empty()
            {
                Self::select(&t.window).await;
            }
        }
    }
    pub async fn server(&mut self, msg: &Value) {
        if msg.get("method").is_none() {
            if let Some(thread) = self.pending.remove(&msg["id"].to_string())
                && !matches!(
                    msg["result"]["turn"]["status"].as_str(),
                    Some("completed" | "interrupted" | "failed")
                )
                && let Some(turn) = msg["result"]["turn"]["id"]
                    .as_str()
                    .or(msg["result"]["turnId"].as_str())
                && self
                    .task
                    .as_ref()
                    .is_none_or(|t| t.thread != thread || t.turn != turn)
            {
                self.task = self
                    .open(thread, turn.into())
                    .await
                    .map_err(|e| eprintln!("Hybrid screen: {e}"))
                    .ok();
            }
            return;
        }
        let Some(t) = &mut self.task else { return };
        let p = &msg["params"];
        // Account-wide requests can require the user's attention without a thread ID.
        if let Some(id) = msg.get("id") {
            if p["threadId"].is_null() || t.accepts(p) {
                t.waiting.insert(id.to_string());
                Self::select(&self.codex_pane).await;
            }
            return;
        }
        if !t.accepts(p) {
            return;
        }
        match msg["method"].as_str() {
            Some("turn/started") => {
                t.log("Codex started the turn");
            }
            Some("turn/completed" | "thread/closed") => self.task = None,
            Some("error") if p["willRetry"] == false => self.task = None,
            Some("thread/status/changed") => match p["status"]["type"].as_str() {
                Some("notLoaded" | "idle" | "systemError") => self.task = None,
                Some("active")
                    if p["status"]["activeFlags"].as_array().is_some_and(|flags| {
                        flags
                            .iter()
                            .any(|flag| flag == "waitingOnApproval" || flag == "waitingOnUserInput")
                    }) =>
                {
                    Self::select(&self.codex_pane).await;
                }
                _ => {}
            },
            Some("item/started" | "item/completed") => {
                let item = &p["item"];
                let started = msg["method"] == "item/started";
                match item["type"].as_str() {
                    Some("mcpToolCall") if item["server"] == "hybrid" => {
                        let tool = item["tool"].as_str().unwrap_or("tool");
                        t.log(&format!(
                            "{} hybrid / {tool}",
                            if started { "Calling" } else { "Returned from" }
                        ));
                    }
                    Some("agentMessage") if started => t.log("Codex is preparing its response"),
                    _ => {}
                }
            }
            _ => {}
        }
    }
    pub fn progress(&mut self, msg: &Value) {
        if let Some(t) = &mut self.task
            && t.thread == msg["threadId"]
            && let Some(action) = msg["action"].as_str()
            && let Some(detail) = msg["detail"].as_str()
        {
            t.log(&format!("{action} {detail}"));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn explicit_invocations_only() {
        for text in [
            "$hybrid solve this",
            "Generate a title for: $hybrid solve this",
            "@hybrid task",
            "explain `$hybrid`",
            "$hybridize",
            "hybrid",
        ] {
            assert!(!mentions_skill(&json!([{"type":"text","text":text}])));
        }
        assert!(mentions_skill(
            &json!([{"type":"skill","name":"hybrid","path":"/skills/hybrid/SKILL.md"}])
        ));
    }
}

#[cfg(test)]
mod lifecycle_tests {
    use super::*;
    use serde_json::json;
    use std::fs;

    fn active_session(dir: &Path) -> (Session, PathBuf) {
        let file = NamedTempFile::new_in(dir).unwrap();
        let path = file.path().to_owned();
        let mut s = Session::new(dir);
        s.task = Some(Task {
            thread: "session".into(),
            turn: "run".into(),
            log: file,
            window: String::new(),
            waiting: HashSet::new(),
        });
        s.codex_pane.clear();
        (s, path)
    }

    #[tokio::test]
    async fn terminal_notifications_dismiss_the_display() {
        let dir = tempfile::tempdir().unwrap();
        for event in [
            json!({"method":"error","params":{"threadId":"session","turnId":"run","willRetry":false}}),
            json!({"method":"thread/status/changed","params":{"threadId":"session","status":{"type":"systemError"}}}),
            json!({"method":"thread/status/changed","params":{"threadId":"session","status":{"type":"idle"}}}),
        ] {
            let (mut s, path) = active_session(dir.path());
            s.server(&json!({"method":"error","params":{"threadId":"session","turnId":"run","willRetry":true}})).await;
            assert!(path.exists());
            s.server(&event).await;
            assert!(!path.exists());
        }
    }

    #[tokio::test]
    async fn logs_and_completion_belong_to_the_active_task() {
        let dir = tempfile::tempdir().unwrap();
        let (mut s, path) = active_session(dir.path());
        s.progress(&json!({"threadId":"other","action":"Started","detail":"foreign event"}));
        s.progress(&json!({"threadId":"session","action":"Started","detail":"local draft"}));
        let log = fs::read_to_string(&path).unwrap();
        assert_eq!(log.lines().count(), 1);
        assert!(log.ends_with("  Started local draft\n"));
        for (thread, turn) in [("other", "run"), ("session", "old")] {
            s.server(
                &json!({"method":"turn/completed","params":{"threadId":thread,"turn":{"id":turn}}}),
            )
            .await;
            assert!(path.exists());
        }
        s.server(&json!({"id":8,"method":"item/tool/requestUserInput","params":{"threadId":"session","turnId":"run"}})).await;
        assert!(s.task.as_ref().unwrap().waiting.contains("8"));
        s.client(&json!({"id":8,"result":{}})).await;
        assert!(s.task.as_ref().unwrap().waiting.is_empty());
        s.server(&json!({"method":"turn/completed","params":{"threadId":"session","turn":{"id":"run","status":"failed"}}})).await;
        assert!(!path.exists());
    }
}
