# SentinelAI — Roadmap

## Architecture decisions

- **Host-trusted orchestration.** The LangGraph loop and LLM calls run as a trusted
  process on the host; only the agent's *actions* execute inside the gVisor sandbox.
  The untrusted thing is model output, and it never runs anywhere but the container.
  Consequence: no ZeroMQ bridge (nothing lives in the cage except generated code) and
  no need to give the sandbox network access.
- **Approval at the boundary, not per tool call.** Human approval is reserved for actions
  that touch the host. Actions contained by the sandbox are the security control in
  themselves: sandboxed tools run `AUTO_ALLOW`, with the shell blocklist as a logged
  `AUTO_DENY` defense-in-depth layer. Egress is the exception to a per-call prompt:
  approving every web search is impractical friction for a day-to-day agent, so web
  search runs host-side under **hard controls** — credential-blind, search-only (no
  arbitrary URL fetch/POST), per-session rate-limited, and logged — with a hardened
  system prompt as defense-in-depth against prompt-injected exfiltration, not as the sole
  control. (Earlier this was an approval gate; the hard-controls model replaced it.)
- **Agent + tribunal, both untrusted.** A conversational agent handles day-to-day work and
  delegates complex or correctness-critical tasks to the tribunal. The agent is *not* a
  trusted supervisor: its tool calls run in the same sandbox and pass through the same
  governance as the tribunal. The tribunal is embedded as a subgraph compiled without its
  own checkpointer, so a governance interrupt raised inside a delegated run surfaces and
  resumes at the top level, and both share the one active sandbox session.
- **Credential blindness.** API keys live only in the host governance layer, which
  executes boundary tools on the agent's behalf and writes results into the workspace.
  The agent never sees a key, a host path, or the network.
- **No container pool.** Bind mounts are fixed at container creation, so pooled
  containers can't receive per-session workspaces; gVisor cold start is sub-second
  anyway (measure once and cite in the thesis).

---

## Done

- [x] Tribunal pattern: worker / inspector / judge loop (LangGraph state machine)
- [x] Day-to-day agent that delegates complex tasks to the tribunal (`delegate_to_tribunal`); tribunal embedded as a checkpointer-less subgraph so its interrupts surface at the top level, sharing one sandbox session (`src/agent/`)
- [x] Human-in-the-loop governance with interrupt / approve flow
- [x] Single governance policy shared by the agent and the tribunal (`src/tools/policy.py`)
- [x] Tool registry: `run_python`, `run_shell`, `web_search` (superseded — the registry is now discovered per session from the MCP skill servers; see Dynamic MCP tooling under Phase 1)
- [x] Host-side web search (Tavily backend, pluggable): credential-blind, search-only, per-session rate-limited, logged; `AUTO_ALLOW` under hard controls rather than a per-call approval gate (`src/modules/web_search.py`)
- [x] Shell-command regex blocklist enforced as `AUTO_DENY` governance rules
- [x] Structured logging: per-run timestamped files, DEBUG to file / INFO to console
- [x] Governance phase 1: `PolicyEngine` with per-tool `Rule` lists and `AUTO_ALLOW` / `REQUIRE_APPROVAL` / `AUTO_DENY` verdicts
- [x] Docker sandbox — one container per tribunal session, `workspace/<session_id>` as the only writable mount (skills, their envs, and uv's interpreters mount read-only), no network (`src/modules/sandbox.py`)
- [x] gVisor runtime (`runsc`) as default; `SANDBOX_RUNTIME=runc` escape hatch for dev
- [x] Container hardening: non-root user, `cap_drop=ALL`, `no-new-privileges`, read-only rootfs, tmpfs `/tmp`, resource limits
- [x] Two-phase governance node (interrupts before execution — no double-execution on LangGraph replay)
- [x] Configurable via env vars: `MODEL`, `OLLAMA_BASE_URL`, `JUDGE_MODEL`, `MAX_ITERATIONS`, `MAX_TOOL_ROUNDS`, `MAX_WEB_SEARCHES`, `SANDBOX_RUNTIME` (plus `TAVILY_API_KEY` and provider API keys in `.env`, host-side only)
- [x] Model factory (`src/modules/models.py`) — every LLM is built from a `provider:model` spec (bare name = local Ollama; OpenAI/Anthropic/Google/Groq/Mistral as opt-in extras, imported lazily). Selection is per-session (same ContextVar pattern as sandbox/web search), judge kept separate, model + judge dropdowns in the Gradio UI
- [x] Gradio approval-flow UI prototype — chat + Approve/Reject buttons over the same graph, per-session sandbox lifecycle (`app.py`)
- [x] Test suite: policy engine, blocklist, verdict parsing/routing, agent routing, web search, skill grouping/mounts (`uv run pytest`)

---

## Phase 1 — Finish the prototype
_Goal: something you can demo and use for real tasks. The core loop, sandbox, governance,
host-side web search, and a Gradio approval UI are done (see above); what remains:_

- [x] **Move the approval boundary** — flipped `run_python` / `run_shell` to `AUTO_ALLOW`
  - The sandbox is the security control; approving commands inside it adds friction, not security
  - Regex blocklist stays as a logged `AUTO_DENY` defense-in-depth layer
  - `REQUIRE_APPROVAL` is now reserved for boundary-crossing tools only

- [x] **Dynamic MCP tooling** — replaced the hard-coded LangChain tools with MCP skills
  - Each file in `src/MCP/skills/` declares its deps in a PEP 723 header and exposes `register(mcp)`; `run_python`/`run_shell` moved into `skills/execution.py`
  - uv builds one isolated env per distinct declaration (skills with identical deps share an env + server process, so N skills ≠ N processes; a skill that changes its deps is isolated automatically instead of breaking the others)
  - Envs are built host-side on uv-managed interpreters and mounted read-only, with `/opt/mcp`, into the no-network sandbox; one loader server per group over `docker exec` stdio
  - Agent, tribunal worker, and governance policy discover the toolset per session — dropping a skill file in adds its tools on the next session

- [x] **File tools** — `read_file`, `write_file`, `list_dir` as the `files.py` skill
  - Execute inside the sandbox, scoped to `/workspace` (path-escape check per tool); structured tools are more reliable for small models than shell one-liners
  - `pdf.py` skill (`read_pdf`) declares `pypdf` in its PEP 723 header — first proof of the per-skill dependency model: it got its own uv env + server process automatically
  - `load_image` (host-side, `src/tools/load_image.py`): reads an image from the workspace mount and returns an `image_url` content block that langchain-ollama passes to the model; offered only when the model reports the `vision` capability (`ollama show`), symlink-safe (resolves before the containment check, since it runs host-side over an agent-writable directory)

- [x] **Finish the Gradio UI** — chat + approval gate, plus:
  - Agent / worker / inspector / judge turns stream into the chat in real time as collapsible steps (`app.stream` with `subgraphs=True`; the run is pinned to one thread so the sandbox ContextVars hold, events cross back over a queue)
  - Drag-and-drop file input (`gr.MultimodalTextbox`) → copied into `workspace/<session_id>/`, announced to the agent in the prompt
  - Workspace file listing/download panel, symlinks skipped (agent could plant links to host paths)

---

## Phase 2 — Memory and persistence
_Goal: agents that improve over sessions_

- [x] **ChromaDB long-term memory** (`src/modules/memory.py`) — host-side, shared across
  sessions (deliberately not per-session state; persistence is the point), embedded
  `PersistentClient` at `MEMORY_DIR` (default `.memory/`), Ollama embeddings
  (`EMBEDDING_MODEL`, default `nomic-embed-text`), fully local
  - Two collections embedding the *task* text: `solutions` (tribunal-accepted outputs +
    the agent's tool-backed answers, tagged `source=tribunal|agent`) and `critiques`
    (inspector critiques that led to retry/escalate)
  - Recall: the tribunal worker and the surface agent retrieve similar past solutions;
    the inspector retrieves past flaw patterns. Recalls are filtered by a cosine-distance
    ceiling (novel tasks inject nothing), capped in size, and injected as explicitly
    delimited **untrusted reference data** — recalled entries are model-generated text,
    i.e. a cross-session prompt-injection persistence channel; the store is never mounted
    into the sandbox and only the orchestrator's judge/agent hooks write to it
  - Every memory operation degrades to a logged no-op on backend failure; `MEMORY=off`
    disables the store entirely (the phase-3 memory-off baseline)

- [x] **Rolling conversation compression** — when the agent transcript exceeds
  `MAX_CONTEXT_TOKENS` (default 8000, ~4 chars/token estimate), turns before the current
  one are LLM-summarized into `AgentState.summary` and removed from `messages`
  (`RemoveMessage`), so recalled memory and long conversations can't crowd out the task

- [x] ~~**(Optional) Redis checkpointer**~~ — skipped: agents stay in-process under
  host-trusted orchestration, so `MemorySaver` suffices

---

## Phase 3 — Evaluation
_Goal: empirical evidence for the thesis_

- [ ] **Benchmark suite** — fixed set of tasks across complexity levels
  - Code tasks, reasoning tasks, ambiguous/underspecified tasks
  - Started: `benchmarks/tasks.py` holds a starter set (2 per tier: simple / moderate /
    complex / ambiguous) with objective `check(workspace, output)` graders where
    possible; ambiguous tasks are graded manually from the harness's JSONL output.
    Task selection and grading methodology remain thesis decisions to finalize

- [x] **Single-agent baseline** — same model, no tribunal, same tools
  - `scripts/benchmark.py` runs task × condition × rep headless (sandbox tools are
    AUTO_ALLOW, so no human in the loop); the `single` condition reuses the tribunal's
    `worker` node + governance + tool-round cap with the inspector hand-off routed to END
  - Memory is off by default (recalls would contaminate the comparison); `--memory on`
    is the opt-in third condition with a cold store per run
  - Model params are part of the spec: `--model "qwen2.5?temperature=0.2&num_ctx=8192"`

- [ ] **Judge-model bias control** — run benchmarks with `JUDGE_MODEL` different from
  the worker model; report agreement between judge models on a sample
  - Plumbing done (`--judge SPEC`); the agreement analysis remains

- [x] **Metrics logging** — per-run: iterations used, verdict per cycle, tool calls, wall time
  - `src/modules/metrics.py`: `track_run()` collector (ContextVar, no-op outside
    benchmarks) fed by emit points in governance, worker, judge, and memory;
    exported as `results/<ts>.csv`
  - LLM telemetry via `timed_invoke()` at every chat-model call site: calls,
    input/output tokens (LangChain `usage_metadata`), and latency, attributed
    per role (worker/inspector/judge/agent/summarizer)
  - Hallucination signals, measured automatically (`benchmarks/grading.py`):
    `fabricated_tool_calls` (calls to tools not in the policy registry),
    `ungrounded_claims` (numbers asserted in the answer that appear in neither
    the task nor any tool output), `confabulated` (checker-refuted answer
    asserted without escalating — the failure mode the tribunal exists to
    catch, so tribunal-vs-single on this column is a headline thesis number)
  - Sandbox cold-start measured (`scripts/bench_cold_start.py`): ~0.21s container,
    ~2.4s full session under gVisor — supports the no-pool decision

---

## Phase 4 — Tauri desktop app
_Goal: production-quality UI replacing Gradio for the thesis deliverable_

- [ ] Tauri app (Rust backend + native WebView)
  - Rust backend manages the Python orchestrator's process lifecycle and streams its events to the UI
  - Smaller binary and attack surface than Electron — directly relevant for a security-focused project
  - Replaces Gradio; all UI features carried over (drag-and-drop, approval buttons, symlink-safe output handling)

---

## Future — Boundary skills (host-side API connectors)
_Goal: connect the agent to external web services/APIs by expanding the skill system
across the container/host boundary, without weakening the egress model_

- [ ] **Second skill class, same contract** — a separate directory (e.g. `src/MCP/boundary/`)
  of PEP 723 + `register(mcp)` files, served by MCP servers running **on the host** instead
  of inside the container. The directory is the policy signal: never mixed with
  `src/MCP/skills/`, whose tools stay sandboxed
  - Plumbing is already directory-agnostic: `group_skills(skills_dir=...)` / `prepare_envs`
    reuse as-is for env grouping; `MCPSession` reuses as-is minus the `docker exec` prefix
  - Connector SDKs and credentials live in the host-side group env / server process
    (`.env`), so credential blindness is preserved — the agent sees tool schemas and
    results, never a key
- [ ] **Policy: `REQUIRE_APPROVAL` by default** — tools discovered from boundary servers
  default to per-call approval in `build_policy` (vs `AUTO_ALLOW` for sandbox skills):
  read-write egress is exactly the exfiltration channel HITL exists for
  - Per-tool `AUTO_ALLOW` under hard controls (rate limit + logging, mirroring
    `web_search`) only for read-only operations that can't carry workspace data out
  - Results are untrusted data, same as search snippets — hardened prompts apply
- [ ] **Design rule: narrow, typed operations** — `github_create_issue(title, body)`,
  never a generic `http_request(url, method, body)`. A generic fetch tool maximizes the
  exfiltration surface and produces approval prompts a human can't meaningfully review;
  per-service operations keep each prompt auditable
- [ ] **Migrate `web_search`** — once boundary skills exist, the Tavily connector becomes
  the first one (its hard-controls policy carries over), removing the last hard-coded tool
  from `src/tools/policy.py`

---

## Future — Persistent and resumable chats
_Goal: list past sessions and re-enter one with its conversation — and possibly its
workspace — intact. Deliberately out of scope for the thesis prototype: it is a whole
feature (persistence + registry + UI), not a retention tweak, and today's ephemeral
model is the cleaner security story (the writable host↔agent surface lives exactly as
long as the session)_

- [ ] **Persistent checkpointer** — replace `MemorySaver` with a durable one (e.g.
  `SqliteSaver`; the earlier Redis idea was dropped since agents stay in-process) so
  graph state — conversation, rolling `summary`, pending interrupts — survives restarts
- [ ] **Session registry + UI** — persist session metadata (id, title, model selection,
  timestamps); list past chats in the UI and re-enter one, re-creating sandbox and
  `WebSearch` for the resumed `thread_id`
- [ ] **Workspace retention policy** — decide per-session whether to keep
  `workspace/<session_id>/` for resumption. Security caveat to resolve first:
  re-mounting an old workspace lets agent-written content from a past session (a
  potential prompt-injection payload) re-enter a future session as raw files —
  today that class of risk is confined to the memory layer, where recalls are
  labeled untrusted, size-capped, and similarity-gated. Cheap standalone option:
  archive outputs to `outputs/<session_id>/` on stop (host-side, never re-mounted),
  which retains artifacts without touching the security model
- [ ] **Deliberate document memory** (alternative to keeping files) — an explicit
  "remember this document" action that summarizes and stores chosen content in
  ChromaDB intentionally; never a shutdown hook that auto-ingests whatever the
  session left on disk
