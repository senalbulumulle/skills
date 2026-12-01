# What did the interface fine-tune learn?

- **Clearest result.** The tuned model finished all four replies within 128 tokens. The original Qwen model finished one. Four examples give little basis for predicting visual quality on a new project.
- **Comparison setup.** On November 29, 2026, both served models received the same four unseen briefs with temperature 0, seed 11 and retrieval disabled. [Comparison script and exact prompts](../mcp/local-ai/ollama-local/training/compare.py)
- **Letterpress booking.** Original Qwen began a list and hit the limit. The tuned model proposed an ink dot as the place name. The mark could work as a motif, but visitors still need a readable venue name.
- **Departure board at 320 px.** Original Qwen repeated the required fields. The tuned model prioritized a price and treated cancellation as an action. Both missed which information should come first, and the tuned reply introduced new requirements.
- **Draggable photo comparison.** Original Qwen began writing HTML and hit the limit. The tuned model suggested dragging and added zoom. A keyboard user still needed a way to move the divider.
- **Color-coded library seats.** Original Qwen repeated the color mapping and hit the limit. The tuned model added a calendar and toggle. Both left visitors without a usable cue for seat status beyond color.

## Why checkpoint 24 was selected

- Training used 24 hand-authored exchanges, six per task. Four separate exchanges guided checkpoint selection. LoRA updated about 2.20 million parameters across 12 layers. [Training pairs](../mcp/local-ai/ollama-local/training/train.jsonl) · [Validation pairs](../mcp/local-ai/ollama-local/training/valid.jsonl)
- Validation loss fell from 5.689 at step 1 to 4.488 at step 24, then rose to 5.690 at step 48 and 5.721 at step 72. Step 24 had the lowest measured loss for this dataset.
- The recipe merges the trained adapter into the model and quantizes the weights for serving through Ollama. [Training recipe and loss measurements](../mcp/local-ai/ollama-local/training/README.md)

## How retrieval changes the interpretation

- In a separate MCP trial, the library-seat brief retrieved a dashboard example about red and green status dots. The model suggested visible status words and a grayscale check.
- The reply copied the example verbatim, including “dot.” The example supplied the accessibility advice, so this trial cannot establish that the model learned that reasoning during training. [Reference selector](../mcp/local-ai/ollama-local/design_reference.py) · [Recorded trial](../mcp/local-ai/ollama-local/training/README.md)
- **Next dataset.** Pair briefs where a small wording change alters the task. A cancelled sailing needs a status label. A cancellable reservation needs a control.
- **Next evaluation.** Hold out an entire domain and score invented fields, omitted constraints and copied details separately. Keep the four published briefs for regression checks and use fresh briefs to test how well changes carry over. [Benchmark design](hybrid-interface-benchmark.md)
