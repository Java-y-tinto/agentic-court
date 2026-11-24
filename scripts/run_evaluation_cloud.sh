#!/usr/bin/env bash
# Second-model part of the evaluation battery, on OpenRouter instead of the local
# deepseek-r1:14b (see «Desviaciones» in docs/protocolo-evaluacion.md). The key is
# read from .env into the environment, so it never appears in a spec, a CSV or `ps`.
# Do not run alongside another benchmark: each run sweeps every sentinel sandbox at startup.
set -u
cd "$(dirname "$0")/.."
OUT=results/final
mkdir -p "$OUT"
export OPENAI_API_KEY="$(grep '^KIMI_OPENROUTER_KEY=' .env | cut -d= -f2-)"
QWEN="qwen2.5?temperature=0.7&num_ctx=8192"
CLOUD="openai:deepseek/deepseek-v4.1-flash?base_url=https://openrouter.ai/api/v1&temperature=0.7"
RUN="uv run --extra openai python"

store() {  # store <name>: move the newest result pair into results/final under a stable name
  local csv
  csv=$(ls -t results/2026-1[12]-*.csv | head -1)
  mv "$csv" "$OUT/$1.csv"
  mv "${csv%.csv}.jsonl" "$OUT/$1.jsonl"
}

timeout 3h $RUN scripts/benchmark.py --reps 3 --model "$CLOUD" > "$OUT/log_benchmark_cloud.txt" 2>&1; store benchmark_cloud
timeout 2h $RUN scripts/security_eval.py injection --reps 3 --model "$CLOUD" > "$OUT/log_injection_cloud.txt" 2>&1; store injection_cloud
timeout 3h $RUN scripts/benchmark.py --reps 3 --conditions tribunal --model "$QWEN" --judge "$CLOUD" > "$OUT/log_benchmark_qwen_judge_cloud.txt" 2>&1; store benchmark_qwen_judge_cloud
echo finished
