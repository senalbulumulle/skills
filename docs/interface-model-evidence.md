# What did the interface fine-tune learn?

The clearest measured change was brevity. In a paired run on November 29, 2026, the tuned model finished four of four replies within 128 tokens. The original finished one. Both models saw the same four unseen briefs with temperature 0, seed 11 and retrieval disabled. The result measures the two served model builds on these prompts. Four examples give little basis for predicting visual quality on a new project. [Comparison script and exact prompts](../mcp/local-ai/ollama-local/training/compare.py)

| Brief | Original Qwen response | Fine-tuned response | Consequence for the interface |
| --- | --- | --- | --- |
| Letterpress workshop booking | Began a list and hit the token limit. | Proposed an ink dot as the place name. | The ink mark is a usable motif. A visitor still needs a readable venue name. |
| Departure board at 320 px | Repeated the required fields. | Prioritized a price and treated cancellation as an action. | Both missed the hierarchy. The tuned answer also changed the product requirements. |
| Draggable photo comparison | Started writing HTML and hit the limit. | Suggested dragging and added a zoom button. | Zoom does not operate the divider. The requested keyboard equivalent was missing. |
| Color-coded library seats | Restated the color mapping and hit the limit. | Introduced a calendar and a toggle. | Neither reply supplied a usable non-color cue. |

## Why checkpoint 24 was selected

The training set contains 24 hand-authored exchanges, six per task. Four separate exchanges were used to select the checkpoint. LoRA updated about 2.20 million parameters across 12 layers. Validation loss fell from 5.689 at step 1 to 4.488 at step 24, then rose to 5.690 at step 48 and 5.721 at step 72. That pattern supports stopping at step 24 for this dataset. The training recipe fuses the adapter and quantizes the weights for Ollama. [Training recipe and loss measurements](../mcp/local-ai/ollama-local/training/README.md) · [Training pairs](../mcp/local-ai/ollama-local/training/train.jsonl) · [Validation pairs](../mcp/local-ai/ollama-local/training/valid.jsonl)

## How retrieval changes the interpretation

In a separate run through MCP, the same library-seat brief retrieved a dashboard example about red and green status dots. This time the model recommended visible status words and a grayscale check. It repeated the example verbatim, including the word “dot.” The useful advice was traceable to the retrieved example. Counting that reply as evidence of learned accessibility reasoning would misattribute the improvement. [Reference selector](../mcp/local-ai/ollama-local/design_reference.py) · [Recorded trial](../mcp/local-ai/ollama-local/training/README.md)

For the next dataset, include paired briefs where a small wording change matters. For example, a cancelled sailing needs a visible status, while a cancellable reservation needs a control. Hold out an entire domain during evaluation and record invented fields, omitted constraints and copied details separately. The four published comparison briefs can continue to catch regressions. Use fresh briefs to estimate generalization after making changes based on these results. [Benchmark design](hybrid-interface-benchmark.md)
