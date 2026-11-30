"""Bounded requests to the local Ollama daemon."""
import json
from http.client import HTTPConnection, HTTPException

import design_reference

DESIGN_MODEL = "interface-study:0.5b"
DESIGN_TASKS = ("direction", "layout", "interaction", "critique")
CODE_MODEL = "qwen2.5-coder:0.5b-instruct"
REFACTOR_INSTRUCTIONS = (
    "Refactor the supplied function in its original language. Return the complete replacement in one fenced code block. "
    "Simplify a concrete smell such as duplicated logic, deep nesting or unclear local names. "
    "Preserve the signature, return values, exceptions, side effects and their order. "
    "Include short comments at the relevant lines explaining distinct edge cases or constraints "
    "from the brief. Do not invent reasons or narrate obvious operations."
)
# A worked edit shows the small model where rationale belongs in the replacement.
REFACTOR_EXAMPLE = """Flatten the nesting. None means unmeasured. Negative readings are sensor errors.
def reading(value):
    if value is not None:
        if value < 0:
            return "error"
        else:
            return str(value)
    else:
        return "unknown"
"""
REFACTOR_REWRITE = """def reading(value):
    # An unmeasured sample has its own display value.
    if value is None:
        return "unknown"
    # Preserve the sensor error marker for negative readings.
    if value < 0:
        return "error"
    return str(value)"""
MODELS = {"text": "smollm2:135m-instruct-q4_K_M", "code": CODE_MODEL, "refactor": CODE_MODEL,
          **dict.fromkeys(DESIGN_TASKS, DESIGN_MODEL)}


def request(path, body=None):
    connection = HTTPConnection("127.0.0.1", 11434, timeout=45)
    try:
        connection.request("GET" if body is None else "POST", path,
                           body=json.dumps(body) if body is not None else None,
                           headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status == 404 and body is not None:
            if body["model"] == DESIGN_MODEL:
                raise RuntimeError("Build interface-study:0.5b using the ollama-local training/README.md recipe.")
            raise RuntimeError(f"Model unavailable. Run ollama pull {body['model']}")
        if response.status != 200:
            raise RuntimeError(f"Ollama HTTP {response.status}: {response.read(512).decode(errors='replace')}")
        return json.load(response)
    except (OSError, HTTPException) as exc:
        raise RuntimeError(f"Ollama request failed at 127.0.0.1:11434. Check ollama serve. {exc}") from exc
    finally:
        connection.close()


def list_models():
    installed = {entry["name"].lower(): entry for entry in request("/api/tags")["models"]}
    return {"models": [{"task": task, "model": model, "installed": model.lower() in installed}
                       for task, model in MODELS.items()]}


def delegate(prompt, task="text", max_tokens=128):
    if task not in MODELS:
        raise ValueError(f"Choose one of {', '.join(MODELS)}.")
    if not prompt.strip() or len(prompt.encode("utf-8")) > 3000:
        raise ValueError("Send a focused prompt of 1 to 3000 UTF-8 bytes.")
    if not 1 <= max_tokens <= 512:
        raise ValueError("Choose max_tokens between 1 and 512.")
    reference = None
    messages = []
    if task == "refactor":
        messages.extend([
            {"role": "system", "content": REFACTOR_INSTRUCTIONS},
            {"role": "user", "content": REFACTOR_EXAMPLE},
            {"role": "assistant", "content": "```python\n" + REFACTOR_REWRITE + "\n```"},
        ])
        prompt += "\nReturn one complete refactored function with comments in a code block."
    if task in DESIGN_TASKS:
        reference = design_reference.select(task, prompt)
        if reference:
            messages.extend([{"role": "user", "content": f"Interface {task}\n{reference['brief']}"},
                             {"role": "assistant", "content": reference["example"]}])
        prompt = f"Interface {task}\n{prompt}"
    messages.append({"role": "user", "content": prompt})
    data = request("/api/chat", {
        "model": MODELS[task], "messages": messages,
        "stream": False, "options": {"temperature": 0.65 if task == "direction" else 0, "num_ctx": 4096, "num_predict": max_tokens},
    })
    content = data.get("message", {}).get("content")
    if data.get("done") is not True or not isinstance(content, str) or not content.strip():
        raise RuntimeError("Ollama returned an incomplete or empty response.")
    result = {"model": data["model"], "answer": content, "done_reason": data.get("done_reason"),
            "prompt_tokens": data.get("prompt_eval_count"), "output_tokens": data.get("eval_count")}
    if reference:
        result["design_reference"] = reference
    return result
