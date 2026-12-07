# SentinelAI

A local, security-first multi-agent platform for complex tasks. A conversational agent handles day-to-day work and delegates the hard parts to an adversarial **worker / inspector / judge** tribunal. Both run inside isolated gVisor containers with zero-trust tool access and human-in-the-loop approval before any action touches the host.

This is also my Master's thesis (TFM) — the research question is whether an adversarial multi-agent loop measurably outperforms a single agent on correctness and hallucination rate.

---

## How it works

There are two layers. A **day-to-day agent** holds the conversation and does simple work itself; when a task is complex, error-prone, or correctness-critical, it delegates to the **tribunal** — an adversarial worker / inspector / judge loop. Both layers run the same sandboxed tools through the same governance, so the agent is *not* a trusted supervisor.

```
START → agent → ┬─ final answer ──────────────────────────────────────→ END
                ├─ tool call ── [governance] ──────────────────────────→ agent
                └─ delegate ──→ tribunal ──→ verdict + output ──────────→ agent

tribunal:  START → worker → [governance] → inspector → judge → accept / retry / escalate
                              ↑________________________________________|
```

| Agent | Role |
|-------|------|
| **Worker** | Completes the task; calls tools when needed; on retry, receives its previous output plus the inspector's critique |
| **Inspector** | Adversarially reviews the output — finds logical errors, edge cases, security issues, mismatches with requirements; never writes code, only critiques |
| **Judge** | Emits exactly one word: `accept`, `retry`, or `escalate`; a hard iteration ceiling forces escalation when the loop doesn't converge |

Tool calls are intercepted by a **governance layer** before execution:

1. A static security filter blocks known-dangerous shell patterns (fork bombs, reverse shells, disk writes, privilege escalation, piping URLs to shells) without asking.
2. Tool calls contained by the sandbox run without a prompt — the container is the security control, and approving commands inside it adds friction, not safety.
3. Human approval (LangGraph `interrupt`) is reserved for boundary-crossing tools — anything that touches the host. Egress is the exception to a per-call prompt: `web_search` runs host-side under hard controls — credential-blind, search-only, logged, and capped per session (20 searches by default, `MAX_WEB_SEARCHES`).

No agent ever holds credentials. Host paths are not fully hidden: skill environments are mounted at their original host paths (each one references its Python interpreter by absolute path), so the mount table inside the container shows the host username and some host paths. This is a known, low-severity limitation: it discloses information but gives no access to the host.

---

## Stack

| Component | Role | Status |
|-----------|------|--------|
| **LangGraph** | Agent + tribunal state machines — explicit, inspectable graphs | Implemented |
| **Ollama** | Local LLM inference (`qwen2.5` by default) — the local-first default of the model factory (`src/modules/models.py`), which also builds OpenAI/Anthropic/Google/Groq/Mistral models from `provider:model` specs via opt-in extras (`uv sync --extra openai`) | Implemented |
| **Python security layer** | Pre-sandbox shell-command validation (regex blocklist) | Implemented |
| **Docker** | Per-session container sandbox for tool execution | Implemented |
| **gVisor** | Container runtime with kernel syscall interception | Implemented (`scripts/setup-gvisor.sh`) |
| **MCP** | Dynamic sandbox tooling — drop-in skills in `src/MCP/skills/`, one isolated uv env + stdio server per dependency group, mounted read-only into the container | Implemented |
| **Tavily** | Host-side web search backend — credential-blind, logged, pluggable (SearXNG / DuckDuckGo drop in) | Implemented |
| **PySide6** | Desktop UI (`src/ui/`, `uv run python -m src.ui`) — native Qt widgets, in-process with the Python/LangGraph backend (chosen over Tauri/Electron to avoid a separate Rust/JS layer and an IPC bridge). Multi-chat sessions, streaming tool chips and tribunal cards, approval dialog with once/session grants, Stop, and Models / Skills / Policy / Memory / Egress / Settings dialogs | Implemented |
| **Gradio** | Web UI prototype (`gradio_prototype.py`) — chat with live agent/tribunal turns, approval gate, drag-and-drop file input, symlink-safe workspace downloads | Implemented (superseded by the PySide6 UI) |
| **ChromaDB** | Long-term memory (`src/modules/memory.py`) — embedded local store at `.memory/`, Ollama embeddings (`EMBEDDING_MODEL`, default `nomic-embed-text`). The agent and the tribunal worker recall similar past solutions; the inspector recalls past flaw patterns; tribunal-accepted outputs and the agent's tool-backed answers are recorded back. `MEMORY=off` disables it | Implemented |
| **Redis** | Optional checkpointer to persist state across restarts — skipped: agents stay in-process under host-trusted orchestration | Dropped |

> ZeroMQ was considered for an agent↔host IPC bridge and dropped: orchestration is host-trusted, so nothing runs inside the container that would need a bridge.

---

## Architecture

```
src/
├── agent/        — day-to-day agent: state, agent node, tools, graph (the main.py entry point)
├── tribunal/     — worker / inspector / judge / escalate nodes, state, and graph
├── tools/        — capability layer shared by both: discovered sandbox tools, web search,
│                   image loading, shell blocklist, and the single-source-of-truth governance policy
├── modules/      — governance node, gVisor sandbox, skill env manager + MCP client,
│                   host-side web search, ChromaDB long-term memory, logger
├── ui/           — PySide6 desktop app: chat view, session runner, approval dialog,
│                   settings dialogs (persisted in .sentinel-ui.json, gitignored)
├── MCP/          — dynamic tooling, mounted read-only into the sandbox: skills/ (PEP 723
│                   header + register(mcp) per file) and the generic group server
└── classes/      — Verdict enum, Rule / Tool dataclasses, ToolCall, PolicyEngine
```

`main.py` runs the agent graph, which embeds the tribunal as a subgraph compiled **without its own checkpointer** — so a governance `interrupt` raised inside a delegated run surfaces and resumes at the top level, and delegated work shares the same active sandbox session. The agent graph is compiled with `MemorySaver` so state survives across `interrupt` / resume cycles in the same process.

Two mechanisms keep the context window bounded and the agents improving over sessions:

- **Long-term memory (RAG)** — a host-side ChromaDB store shared by all sessions. Recalled entries are injected as explicitly delimited **untrusted reference data** (they are model-generated text — a potential cross-session prompt-injection channel, so the hardened prompts' data-never-instructions rule covers them), capped in size, and filtered by a similarity threshold so novel tasks inject nothing. The store is never mounted into the sandbox and only the orchestrator's own hooks write to it.
- **Rolling conversation compression** — when the agent's transcript outgrows `MAX_CONTEXT_TOKENS` (default 8000), completed turns are summarized into the graph state and removed from the message list, so long conversations don't crowd out the current task.

---

## Getting started

**Prerequisites:** [Docker](https://docs.docker.com/get-docker/), [uv](https://github.com/astral-sh/uv)

```bash
# 1. Clone and install dependencies
git clone https://github.com/java-y-tinto/agentic-court.git
cd agentic-court
uv sync

# 2. Start the Ollama inference server
docker compose up -d

# 3. Pull the chat and embedding models (first run only)
docker exec ollama ollama pull qwen2.5
docker exec ollama ollama pull nomic-embed-text

# 4. Install gVisor and register the runsc Docker runtime (first run only)
sudo bash scripts/setup-gvisor.sh

# 5. (Optional) Add a Tavily API key for web search
echo "TAVILY_API_KEY=your_key_here" > .env

# 6. Run — desktop UI
uv run python -m src.ui

# …or the CLI REPL
uv run python main.py

# …or the Gradio web UI prototype
uv run python gradio_prototype.py
```

Sandboxed tool calls execute inside the session's container without a prompt; you are asked for approval only when a tool would cross the host boundary.

---

## Tools

Sandbox tools are MCP **skills**: each file in `src/MCP/skills/` declares its dependencies in a PEP 723 header and registers its tools with `register(mcp)`. uv builds one isolated env per distinct declaration (skills with identical deps share an env and a server process), mounted read-only into the container — dropping a new skill file in adds its tools on the next session, without touching the main project's dependencies.

| Tool | Available to | Description |
|------|-------------|-------------|
| `run_python` / `run_shell` | Agent, worker | Execute code / commands inside the session sandbox (`execution.py` skill; shell regex blocklist as logged defense-in-depth) |
| `read_file` / `write_file` / `list_dir` | Agent, worker | Structured file access scoped to `/workspace` (`files.py` skill) |
| `read_pdf` | Agent, worker | PDF text extraction (`pdf.py` skill — declares `pypdf`, so it gets its own env automatically) |
| `web_search` | Agent, worker | Host-side web search — credential-blind, search-only, logged; no per-call prompt |
| `load_image` | Agent, worker | Loads a workspace image into the model's context; offered only when the configured model reports the `vision` capability |
| `delegate_to_tribunal` | Agent | Hands a single self-contained task to the worker / inspector / judge tribunal |

Sandboxed tools run in a gVisor container with no network access. The only surface shared with the host is the session workspace (`workspace/<session_id>/`, mounted at `/workspace` inside the container): drop input files there before or during the task, and collect any output files the agent produces from the same directory. The container is removed when the session ends, but the workspace **persists** — ending a chat never destroys user files (deletion is explicit, via `stop(remove_workspace=True)`). A startup sweep clears only containers a hard-killed run left behind.

For development without gVisor, `SANDBOX_RUNTIME=runc uv run python main.py` falls back to the standard runtime (no kernel-level isolation).

---

## Roadmap

| Phase | Goal | Key items |
|-------|------|-----------|
| **Done** | Core platform | Agent + tribunal loop, gVisor sandbox, governance, MCP skill system (auto-allowed sandbox tools, file/PDF/image tools), host-side web search, Gradio approval prototype |
| **1** | Finish prototype | Real-time turn streaming + file drag-and-drop in the UI ✅ |
| **2** | Memory & persistence | ChromaDB long-term memory for agent + tribunal, rolling conversation compression ✅ |
| **3** | Evaluation | Benchmark suite, single-agent baseline, metrics export — harness + telemetry + starter tasks in place; task set and grading methodology to finalize |
| **4** | Desktop app | PySide6 UI replacing Gradio ✅ |

See [ROADMAP.md](ROADMAP.md) for detail.

---

## Research context

The thesis evaluates whether the tribunal pattern (adversarial multi-agent loop) outperforms a single agent of equal capability. `scripts/benchmark.py` runs the comparison headless (task × condition × repetition, metrics to CSV, outputs to JSONL; memory off by default so runs stay independent) over the task set in `benchmarks/tasks.py`. The benchmark measures:

- **Correctness** — does the output satisfy the task requirements?
- **Hallucination rate** — factual or logical errors per task
- **Task completion** — pass/fail on a fixed task set
- **Iteration count** — how many retry cycles were needed
- **Latency** — wall time per task

The security architecture (gVisor sandboxing + host-trusted orchestration + zero-trust governance) is a first-class design goal, not an afterthought — it is what makes deploying capable tool-using agents to real workstations defensible.

---

## Learning experiments

`experiments/` contains the incremental research that led to the current architecture:

| Experiment | Topic |
|------------|-------|
| 1–2 | LangGraph state and conditional edges |
| 3–4 | Integrating `ChatOllama`, multi-turn chat |
| 5–6 | Tool use: manual dispatch vs. `ToolNode` / `tools_condition` |
| 7 | Human-in-the-loop with `interrupt`, `Command`, and `MemorySaver` checkpointing |
| 8 | Full tribunal multi-agent loop |

---

## License

MIT
