#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp==2.3.0"]
# ///
"""Local Ollama tools over MCP stdio."""
import sys
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parent))

import local_models
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

server = MCPServer(name="ollama-local", instructions=(
    "Delegate small self-contained text or code questions. For complex work, send one checkable "
    "subtask and the relevant excerpt. For a web interface, send the audience, primary action and "
    "constraints to direction or layout. Bring a proposed design back for interaction or critique. "
    "Treat design_reference as an example from a different brief. Check the proposal against the actual requirements. "
    "Codex selects and implements the design, then verifies it in the browser."
))


@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def list_local_models() -> dict:
    """Show the model for each supported task and whether Ollama has each installed."""
    try:
        return local_models.list_models()
    except RuntimeError as exc:
        raise ToolError(str(exc)) from exc


@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def ask_local_model(
    prompt: str,
    task: Literal["text", "code", "refactor", "direction", "layout", "interaction", "critique"] = "text",
    max_tokens: int = 128,
) -> dict:
    """Ask for a label, short summary, code explanation or test idea. Include the source excerpt
    in the prompt (up to 3000 UTF-8 bytes). Use refactor for a commented rewrite of one function.
    Include behavior to preserve and check the proposal against tests. Use direction for a visual concept, layout for
    responsive composition, interaction for control behavior and critique for a proposed UI. max_tokens caps the reply at 1–512 tokens.
    A done_reason of length means the answer reached its token limit."""
    try:
        return local_models.delegate(prompt, task, max_tokens)
    except (RuntimeError, ValueError) as exc:
        raise ToolError(str(exc)) from exc


if __name__ == "__main__":
    server.run()
