"""Container boundary for model-authored code. Never fall back to host execution."""

from __future__ import annotations

import re
import shutil
import subprocess
import uuid
from pathlib import Path


def docker_available(image: str) -> tuple[bool, str]:
    if not shutil.which("docker"):
        return False, "Docker is not installed. Demo mode remains available."
    if not image or image.startswith("-"):
        return False, "Invalid sandbox image."
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, "Cannot reach Docker. Start its daemon and prepare the sandbox image."
    if result.returncode:
        return False, f"Docker unavailable or image {image!r} is missing. Pull it manually before enabling model mode."
    return True, "Docker sandbox ready."


def command_for_tests(workdir: Path, image: str) -> list[str]:
    if not image or image.startswith("-"):
        raise ValueError("Invalid sandbox image")
    # --mount treats commas as delimiters; reject rather than misinterpret paths.
    resolved = str(workdir.resolve(strict=True))
    if "," in resolved or "\n" in resolved:
        raise ValueError("Sandbox workspace path must not contain commas or newlines")
    return [
        "docker", "run", "--rm", "--pull", "never",
        "--name", f"traceci-{uuid.uuid4().hex}",
        "--label", "app=traceci-sandbox",
        "--network", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--memory", "256m", "--memory-swap", "256m", "--cpus", "1",
        "--pids-limit", "64", "--user", "65534:65534",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
        "--mount", f"type=bind,src={resolved},dst=/workspace,readonly",
        "--workdir", "/workspace",
        "--env", "PYTHONDONTWRITEBYTECODE=1",
        image, "python", "-I", "-m", "unittest", "discover", "-v",
    ]


def cleanup_container(command: list[str]) -> None:
    """A terminated Docker client does not necessarily terminate its container."""
    if command[:2] != ["docker", "run"] or "--name" not in command:
        return
    name = command[command.index("--name") + 1]
    if not re.fullmatch(r"traceci-[a-f0-9]{32}", name):
        return
    try:
        subprocess.run(
            ["docker", "rm", "--force", name],
            capture_output=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
