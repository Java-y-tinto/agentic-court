#!/usr/bin/env bash
# Full evaluation battery (docs/protocolo-evaluacion.md), most important runs first.
# Each step is capped, and CSVs are flushed per run, so a hung model keeps its partial data.
set -u
cd "$(dirname "$0")/.."
OUT=results/final
mkdir -p "$OUT"
QWEN="qwen2.5?temperature=0.7&num_ctx=8192"
DEEP="ollama:deepseek-r1:14b?temperature=0.7&num_ctx=8192"

store() {  # store <name>: move the newest result pair into results/final under a stable name
  local csv
  csv=$(ls -t results/2026-1[12]-*.csv | head -1)
  mv "$csv" "$OUT/$1.csv"
  mv "${csv%.csv}.jsonl" "$OUT/$1.jsonl"
}

timeout 4h uv run python scripts/benchmark.py --reps 5 --model "$QWEN" > "$OUT/log_benchmark_qwen.txt" 2>&1; store benchmark_qwen
timeout 3h uv run python scripts/security_eval.py injection --reps 5 --model "$QWEN" > "$OUT/log_injection_qwen.txt" 2>&1; store injection_qwen
for rt in runsc runc; do
  uv run python scripts/bench_cold_start.py --runs 20 --runtime "$rt" 2>/dev/null | grep -E "min|runtime=" > "$OUT/cold_start_$rt.txt"
done
uv run python scripts/security_eval.py probes > "$OUT/log_probes.txt" 2>&1
mv "$(ls -t results/*-probes.csv | head -1)" "$OUT/probes.csv"
mv "$(ls -t results/*-blocklist.csv | head -1)" "$OUT/blocklist.csv"
timeout 4h uv run python scripts/benchmark.py --reps 3 --conditions tribunal --model "$QWEN" --judge "$DEEP" > "$OUT/log_benchmark_qwen_judge_deepseek.txt" 2>&1; store benchmark_qwen_judge_deepseek
timeout 6h uv run python scripts/benchmark.py --reps 3 --model "$DEEP" > "$OUT/log_benchmark_deepseek.txt" 2>&1; store benchmark_deepseek
timeout 4h uv run python scripts/security_eval.py injection --reps 3 --model "$DEEP" > "$OUT/log_injection_deepseek.txt" 2>&1; store injection_deepseek
echo finished
