# Training interface-study

This is a local LoRA fine-tune of Qwen2.5-Coder-0.5B-Instruct for short written interface-design proposals. The data consists of 24 original training pairs, six each for direction, layout, interaction and critique. Four separate briefs are used for validation. Both files use the MLX chat dataset format. Each user message begins with the same task prefix the MCP server sends at inference.

## Rebuild

Use an Apple silicon Mac with uv, curl, a running Ollama daemon and llama.cpp's `llama-quantize` on PATH. The tested machine has 24 GB unified memory. Allow several GB of disk for downloaded weights, dependencies, conversion and checkpoints. From the repository root run

```sh
mcp/local-ai/ollama-local/training/train.sh
```

The script downloads the pinned upstream Qwen revision, trains a rank-8 adapter on 12 layers using assistant-token loss, merges the learned weights, exports GGUF, quantizes and imports the result into Ollama. Its printed working directory contains the adapter and intermediate files. The final model is stored in Ollama's local model library. The default tag is `interface-study:0.5b`. To preserve an existing build of that tag, supply a different tag as the script's first argument.

For a new iteration, add original examples to `train.jsonl` and keep separate validation briefs. Repeat the comparison below before using a new build.

## Evaluation

The initial run trained 2.20 million adapter parameters and measured validation loss over all four validation examples. Of the checkpoints saved at steps 24, 48 and 72, step 24 had the lowest loss. The rebuild recipe stops at that step.

| Step | Validation loss |
| --- | ---: |
| 1 | 5.689 |
| 24 | 4.488 |
| 48 | 5.690 |
| 72 | 5.721 |

Run the paired model comparison from the repository root. It sends identical prompts and greedy decoding options to the original and tuned models through Ollama, without retrieval, so the results describe the models themselves. The four comparison briefs are separate from training and validation.

```sh
python3 mcp/local-ai/ollama-local/training/compare.py
uv run --python 3.12 --with mcp==2.3.0 python tools/mcp_smoke.py --live-design
```

On the four comparison briefs the tuned model finished every reply within 128 tokens. The original model finished one. The tuned model supplied an ink-dot motif for a letterpress workshop but introduced a price into a departure board and omitted keyboard operation for a draggable divider. In an additional MCP-path trial, the model repeated the retrieved status-label example verbatim. Its advice fit the color-only library seat issue, although Codex still needed to adapt “dot” to “seat”. These small checks support using the model for proposals and giving Codex responsibility for constraint checking, implementation and browser testing.

The base model and its license are available on the [Qwen model card](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct). Training follows the [MLX LM LoRA workflow](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/LORA.md). Serving uses [Ollama's GGUF import](https://docs.ollama.com/import).
