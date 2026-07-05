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
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import docker

from src.modules.sandbox import _NAME_PREFIX, Sandbox


def time_container(client: docker.DockerClient, image: str, runtime: str) -> float:
    """Start a container with the sandbox's hardening flags (no skill mounts),
    wait for a first exec to answer, and return the elapsed seconds."""
    start = time.perf_counter()
    container = client.containers.run(
        image,
        command=["sleep", "infinity"],
        # _NAME_PREFIX so a crashed bench run gets swept at next app startup
        name=f"{_NAME_PREFIX}bench-{uuid.uuid4().hex[:8]}",
        runtime=runtime,
        network_mode="none",
        mem_limit="512m",
        pids_limit=128,
        nano_cpus=1_000_000_000,
        user=f"{os.getuid()}:{os.getgid()}",
        cap_drop=["ALL"],
        security_opt=["no-new-privileges"],
        read_only=True,
        tmpfs={"/tmp": "size=64m"},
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
    sandbox.stop()
    return elapsed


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

    workspace_root.rmdir()


if __name__ == "__main__":
    main()
