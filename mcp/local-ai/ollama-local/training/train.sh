#!/bin/bash
# Fine-tune Qwen on Apple silicon and install the fused, quantized model in Ollama.
set -euo pipefail
data=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/interface-study.XXXXXX")
printf 'Training artifacts: %s\n' "$work"
tag=${1:-interface-study:0.5b}
mlx=(uv run --python 3.12 --with mlx-lm==0.32.2)
base=$("${mlx[@]}" python -c 'from huggingface_hub import snapshot_download
print(snapshot_download("Qwen/Qwen2.5-Coder-0.5B-Instruct", revision="ea3f2471cf1b1f0db85067f1ef93848e38e88c25"))')
"${mlx[@]}" mlx_lm.lora --model "$base" --train --mask-prompt --data "$data" \
    --batch-size 2 --iters 24 --num-layers 12 --learning-rate 0.0001 \
    --steps-per-report 12 --steps-per-eval 24 --val-batches -1 --save-every 24 \
    --max-seq-length 256 --seed 11 --adapter-path "$work/adapter"
"${mlx[@]}" mlx_lm.fuse --model "$base" --adapter-path "$work/adapter" --save-path "$work/fused"
curl -fsSL https://codeload.github.com/ggml-org/llama.cpp/tar.gz/refs/tags/v1.1.0 -o "$work/converter.tar.gz"
tar -xzf "$work/converter.tar.gz" -C "$work"
converter="$work/llama.cpp-1.1.0"
uv run --python 3.12 --with torch==2.11.0 --with mlx-lm==0.32.2 --with "$converter/gguf-py" \
    python "$converter/convert_hf_to_gguf.py" "$work/fused" --outfile "$work/f16.gguf" --outtype f16
llama-quantize "$work/f16.gguf" "$work/design.gguf" Q4_K_M
cp "$data/Modelfile" "$work/Modelfile"
ollama create "$tag" -f "$work/Modelfile"
