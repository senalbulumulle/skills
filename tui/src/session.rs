// Observe the interactive client's own turn. Only lifecycle metadata is displayed.
use serde_json::Value;
use std::{
    collections::{HashMap, HashSet},
    io::{self, Write},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::{SystemTime, UNIX_EPOCH},
};
use tempfile::NamedTempFile;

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
    fn open(&self, thread: String, turn: String) -> io::Result<Task> {
        let log = NamedTempFile::new_in(&self.dir)?;
        let output = Command::new("tmux")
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
            .output()?;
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
    fn select(target: &str) {
        if !target.is_empty() {
            let _ = Command::new("tmux")
                .args(["select-window", "-t", target])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
    }
    pub fn client(&mut self, msg: &Value) {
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
                Self::select(&t.window);
            }
        }
    }
    pub fn server(&mut self, msg: &Value) {
        if msg.get("method").is_none() {
            if let Some(thread) = self.pending.remove(&msg["id"].to_string())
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
                    .map_err(|e| eprintln!("Hybrid screen: {e}"))
                    .ok();
            }
            return;
        }
        let Some(t) = &mut self.task else { return };
        let p = &msg["params"];
        if !t.accepts(p) {
            return;
        }
        // Leave the real Codex approval / input flow accessible, including any
        // new server-initiated request type introduced by a later CLI.
        if msg.get("id").is_some() && msg.get("method").is_some() {
            t.waiting.insert(msg["id"].to_string());
            Self::select(&self.codex_pane);
            return;
        }
        match msg["method"].as_str() {
            Some("turn/started") => {
                t.log("Codex started the turn");
            }
            Some("turn/completed" | "thread/closed") => self.task = None,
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

    #[test]
    fn logs_and_completion_belong_to_the_active_task() {
        let dir = tempfile::tempdir().unwrap();
        let file = NamedTempFile::new_in(dir.path()).unwrap();
        let path = file.path().to_owned();
        let mut s = Session::new(dir.path());
        s.task = Some(Task {
            thread: "session".into(),
            turn: "run".into(),
            log: file,
            window: String::new(),
            waiting: HashSet::new(),
        });
        s.codex_pane.clear();
        s.progress(&json!({"threadId":"other","action":"Started","detail":"foreign event"}));
        s.progress(&json!({"threadId":"session","action":"Started","detail":"local draft"}));
        let log = fs::read_to_string(&path).unwrap();
        assert_eq!(log.lines().count(), 1);
        assert!(log.ends_with("  Started local draft\n"));
        for (thread, turn) in [("other", "run"), ("session", "old")] {
            s.server(
                &json!({"method":"turn/completed","params":{"threadId":thread,"turn":{"id":turn}}}),
            );
            assert!(path.exists());
        }
        s.server(&json!({"id":8,"method":"item/tool/requestUserInput","params":{"threadId":"session","turnId":"run"}}));
        assert!(s.task.as_ref().unwrap().waiting.contains("8"));
        s.client(&json!({"id":8,"result":{}}));
        assert!(s.task.as_ref().unwrap().waiting.is_empty());
        s.server(&json!({"method":"turn/completed","params":{"threadId":"session","turn":{"id":"run","status":"failed"}}}));
        assert!(!path.exists());
    }
}
