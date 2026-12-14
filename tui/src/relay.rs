// Each frontend connection gets its own connection to the same native app-server.
// Slow writes in one direction and optional display work must not stall the other.
use crate::{Result, session::Session};
use futures_util::{
    SinkExt, StreamExt,
    stream::{SplitSink, SplitStream},
};
use serde_json::Value;
use std::path::Path;
use tokio::{
    net::{UnixDatagram, UnixListener, UnixStream},
    sync::broadcast,
    task::JoinSet,
};
use tokio_tungstenite::{WebSocketStream, accept_async, client_async, tungstenite::Message};

type Socket = WebSocketStream<UnixStream>;

async fn forward(
    from: &mut SplitStream<Socket>,
    to: &mut SplitSink<Socket, Message>,
    client: bool,
    observed: &broadcast::Sender<(bool, Message)>,
) -> Result<()> {
    while let Some(frame) = from.next().await {
        let frame = frame?;
        if frame.is_ping() || frame.is_pong() {
            // Reading the next frame flushes tungstenite's automatic pong.
            continue;
        }
        if frame.is_text() {
            let _ = observed.send((client, frame.clone()));
        }
        let closing = frame.is_close();
        to.send(frame).await?;
        if closing {
            break;
        }
    }
    Ok(())
}

async fn observe(
    mut frames: broadcast::Receiver<(bool, Message)>,
    mut events: broadcast::Receiver<Value>,
    dir: &Path,
) {
    let mut session = Session::new(dir);
    loop {
        tokio::select! {
            frame = frames.recv() => match frame {
                Ok((client, Message::Text(text))) => {
                    if let Ok(msg) = serde_json::from_str(&text) {
                        if client { session.client(&msg).await; } else { session.server(&msg).await; }
                    }
                }
                Ok(_) => {}
                // A completion or approval may have been missed. Drop the display so
                // the user can see the conversation, then watch for the next turn.
                Err(broadcast::error::RecvError::Lagged(_)) => {
                    session = Session::new(dir);
                    frames = frames.resubscribe();
                }
                Err(broadcast::error::RecvError::Closed) => return,
            },
            event = events.recv() => if let Ok(msg) = event { session.progress(&msg); },
        }
    }
}

async fn bridge(
    peer: UnixStream,
    backend: &Path,
    dir: &Path,
    events: broadcast::Receiver<Value>,
) -> Result<()> {
    let frontend = accept_async(peer).await?;
    let (server, _) = client_async("ws://localhost/", UnixStream::connect(backend).await?).await?;
    let (mut client_out, mut client_in) = frontend.split();
    let (mut server_out, mut server_in) = server.split();
    let (observed, frames) = broadcast::channel(64);
    tokio::select! {
        result = forward(&mut client_in, &mut server_out, true, &observed) => {
            result?;
            Ok(client_out.flush().await?)
        }
        result = forward(&mut server_in, &mut client_out, false, &observed) => {
            result?;
            Ok(server_out.flush().await?)
        }
        () = observe(frames, events, dir) => Ok(()),
    }
}

pub async fn serve(
    listener: UnixListener,
    events: UnixDatagram,
    backend: &Path,
    dir: &Path,
) -> Result<()> {
    let mut peers = JoinSet::new();
    let (progress, _) = broadcast::channel(32);
    let mut bytes = [0; 2048];
    let mut progress_open = true;
    loop {
        tokio::select! {
            connection = listener.accept() => {
                let (peer, _) = connection?;
                let backend = backend.to_owned();
                let dir = dir.to_owned();
                let events = progress.subscribe();
                peers.spawn(async move { bridge(peer, &backend, &dir, events).await });
            }
            Some(_) = peers.join_next(), if !peers.is_empty() => {}
            size = events.recv(&mut bytes), if progress_open => match size {
                Ok(n) => if let Ok(msg) = serde_json::from_slice(&bytes[..n]) {
                    let _ = progress.send(msg);
                }
                Err(_) => progress_open = false,
            },
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;
    use tokio::time::timeout;

    async fn connect(path: &Path) -> Socket {
        client_async("ws://localhost/", UnixStream::connect(path).await.unwrap())
            .await
            .unwrap()
            .0
    }

    async fn receive(socket: &mut Socket) -> Message {
        socket.next().await.unwrap().unwrap()
    }

    #[tokio::test]
    async fn clients_can_overlap_disconnect_and_reconnect() {
        let dir = tempfile::tempdir_in("/tmp").unwrap();
        let rpc = dir.path().join("rpc");
        let endpoint = dir.path().join("backend");
        let native = UnixListener::bind(&endpoint).unwrap();
        let listener = UnixListener::bind(&rpc).unwrap();
        let events = UnixDatagram::unbound().unwrap();

        let exercise = async {
            // A client that has not finished its handshake must not delay Codex.
            let _slow = UnixStream::connect(&rpc).await.unwrap();
            let mut first = connect(&rpc).await;
            let mut upstream = accept_async(native.accept().await.unwrap().0)
                .await
                .unwrap();
            let mut second = connect(&rpc).await;
            let mut other = accept_async(native.accept().await.unwrap().0)
                .await
                .unwrap();

            let req = Message::text("{\n\"id\":1,\n\"method\":\"ping\"\n}");
            second.send(req.clone()).await.unwrap();
            assert_eq!(receive(&mut other).await, req);
            drop(first);
            drop(upstream);

            first = connect(&rpc).await;
            upstream = accept_async(native.accept().await.unwrap().0)
                .await
                .unwrap();
            // Fill the downstream socket while the client is not reading. An
            // approval reply still needs to reach the server in the other direction.
            let large = Message::binary(vec![42; 4 * 1024 * 1024]);
            upstream.send(large.clone()).await.unwrap();
            first.send(req.clone()).await.unwrap();
            assert_eq!(receive(&mut upstream).await, req);
            assert_eq!(receive(&mut first).await, large);
            other.send(Message::text("still connected")).await.unwrap();
            assert_eq!(receive(&mut second).await, Message::text("still connected"));
            second
                .send(Message::Ping(b"live".to_vec().into()))
                .await
                .unwrap();
            assert_eq!(
                receive(&mut second).await,
                Message::Pong(b"live".to_vec().into())
            );
            second.send(Message::Close(None)).await.unwrap();
            assert!(receive(&mut second).await.is_close());
        };
        tokio::select! {
            result = serve(listener, events, &endpoint, dir.path()) => panic!("relay exited: {result:?}"),
            result = timeout(Duration::from_secs(5), exercise) => result.unwrap(),
        }
    }
}
