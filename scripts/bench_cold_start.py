# Sandbox cold-start benchmark — the measurement behind the no-container-pool
# decision (see ROADMAP: bind mounts are fixed at creation, so pooled containers
# can't receive per-session workspaces; this shows pooling isn't needed either).
#
# Two numbers per run:
#   container — hardened container created + started + first exec answered
#               (the raw gVisor cold-start figure)
#   session   — full Sandbox.start(): skill envs (cached), container, MCP servers
#               (what a user actually waits for at session start)
#
# Usage: uv run python scripts/bench_cold_start.py [--runs N] [--runtime runsc|runc]

import argparse
import math
import os
import shutil
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import docker

from src.modules.sandbox import HARDENING, NAME_PREFIX, Sandbox


def time_container(client: docker.DockerClient, image: str, runtime: str) -> float:
    """Start a container with the sandbox's hardening flags (no skill mounts),
    wait for a first exec to answer, and return the elapsed seconds."""
    start = time.perf_counter()
    container = client.containers.run(
        image,
        command=["sleep", "infinity"],
        # NAME_PREFIX so a crashed bench run gets swept at next app startup
        name=f"{NAME_PREFIX}bench-{uuid.uuid4().hex[:8]}",
        runtime=runtime,
        **HARDENING,
        detach=True,
    )
    try:
        container.exec_run(["true"])
        return time.perf_counter() - start
    finally:
        container.remove(force=True)


def time_session(workspace_root: Path, runtime: str) -> float:
    """Full Sandbox.start() latency: env prep (cached), container, MCP servers."""
    sandbox = Sandbox(session_id=uuid.uuid4().hex, workspace_root=workspace_root, runtime=runtime)
    start = time.perf_counter()
    sandbox.start()
    elapsed = time.perf_counter() - start
    sandbox.stop(remove_workspace=True)
    return elapsed


_CPU_LOAD = "print(sum(i * i for i in range(3_000_000)))"
_FILE_LOAD = (
    "import os\n"
    "for i in range(500):\n"
    "    with open(f'/workspace/f{i}', 'w') as f: f.write('x' * 4096)\n"
    "for i in range(500):\n"
    "    os.remove(f'/workspace/f{i}')\n"
    "print('ok')"
)


def time_tool_calls(workspace_root: Path, runtime: str, runs: int) -> dict[str, list[float]]:
    """Per-call cost seen by the agent, through the real MCP path: an empty call
    (round trip + interpreter start), a CPU-bound load and a file-heavy load."""
    samples: dict[str, list[float]] = {"tool empty": [], "tool cpu": [], "tool files": []}
    loads = {"tool empty": "print(1)", "tool cpu": _CPU_LOAD, "tool files": _FILE_LOAD}
    with Sandbox(session_id=uuid.uuid4().hex, workspace_root=workspace_root, runtime=runtime) as sandbox:
        for label, code in loads.items():
            for _ in range(runs):
                start = time.perf_counter()
                sandbox.skills.call_tool("run_python", {"code": code})
                samples[label].append(time.perf_counter() - start)
    shutil.rmtree(sandbox.workspace, ignore_errors=True)
    return samples


def summarize(label: str, samples: list[float]) -> None:
    s = sorted(samples)
    p95 = s[max(0, math.ceil(0.95 * len(s)) - 1)]
    print(
        f"{label:>10}  min {s[0]:.3f}s  mean {statistics.mean(s):.3f}s  "
        f"median {statistics.median(s):.3f}s  p95 {p95:.3f}s  max {s[-1]:.3f}s  (n={len(s)})"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure sandbox cold-start latency")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--runtime", default=os.environ.get("SANDBOX_RUNTIME", "runsc"))
    parser.add_argument("--image", default="python:3.13-slim")
    args = parser.parse_args()

    client = docker.from_env()
    workspace_root = Path(tempfile.mkdtemp(prefix="sentinel-bench-"))

    # Warmup, excluded from stats: pulls the image and builds the skill envs so
    # every timed run measures cold start, not one-time setup.
    print(f"runtime={args.runtime} image={args.image} runs={args.runs}")
    print("warmup (image pull + skill env build, not counted)...")
    time_session(workspace_root, args.runtime)

    container_samples = [time_container(client, args.image, args.runtime) for _ in range(args.runs)]
    session_samples = [time_session(workspace_root, args.runtime) for _ in range(args.runs)]

    summarize("container", container_samples)
    summarize("session", session_samples)
    for label, samples in time_tool_calls(workspace_root, args.runtime, args.runs).items():
        summarize(label, samples)

    workspace_root.rmdir()


if __name__ == "__main__":
    main()
