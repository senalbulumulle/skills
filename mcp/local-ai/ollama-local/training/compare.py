"""Print paired local outputs on briefs excluded from training and checkpoint selection."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from local_models import DESIGN_MODEL, MODELS, request


BRIEFS = {
    "direction": "A letterpress workshop lets visitors book a place at the press. Suggest one visual motif.",
    "layout": "A departure board must show pier, time and cancellation on a 320px phone. What goes first?",
    "interaction": "Visitors compare two night-sky photos with a draggable divider. Include a keyboard equivalent.",
    "critique": "A library seat finder shows availability only as green or red squares. Give one fix and a test.",
}


if __name__ == "__main__":
    for task, brief in BRIEFS.items():
        for model in (MODELS["code"], DESIGN_MODEL):
            result = request("/api/chat", {
                "model": model, "stream": False,
                "messages": [{"role": "user", "content": f"Interface {task}\n{brief}"}],
                "options": {"temperature": 0, "seed": 11, "num_ctx": 4096, "num_predict": 128},
            })
            print(json.dumps({"task": task, "model": model, "answer": result["message"]["content"],
                              "done_reason": result["done_reason"]}), flush=True)
