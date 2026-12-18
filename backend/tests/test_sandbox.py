"""Tests for the execution boundary; no Docker daemon is required."""

import subprocess
from unittest.mock import Mock

import pytest

from backend.app import sandbox


def option(command, name):
    return command[command.index(name) + 1]


def test_model_test_command_enforces_container_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-enter-the-container")
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-enter-the-container-either")
    command = sandbox.command_for_tests(tmp_path, "python:3.12-slim")

    assert command[:2] == ["docker", "run"]
    assert option(command, "--network") == "none"
    assert "--read-only" in command
    assert option(command, "--mount") == f"type=bind,src={tmp_path.resolve()},dst=/workspace,readonly"
    assert option(command, "--cap-drop") == "ALL"
    assert option(command, "--security-opt") == "no-new-privileges"
    assert option(command, "--user") == "65534:65534"
    assert option(command, "--memory") == "256m"
    assert option(command, "--memory-swap") == "256m"
    assert option(command, "--cpus") == "1"
    assert option(command, "--pids-limit") == "64"
    assert option(command, "--pull") == "never"
    assert "noexec" in option(command, "--tmpfs")
    assert command.count("--env") == 1
    assert option(command, "--env") == "PYTHONDONTWRITEBYTECODE=1"
    assert not any("must-not-enter" in arg for arg in command)
    assert not any(arg in command for arg in ("--privileged", "--env-file", "--volume"))
    assert command[-6:] == ["python", "-I", "-m", "unittest", "discover", "-v"]


def test_missing_docker_does_not_inspect_or_fall_back_to_host(monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: None)
    run = Mock()
    monkeypatch.setattr(sandbox.subprocess, "run", run)
    available, reason = sandbox.docker_available("python:3.12-slim")
    assert available is False
    assert "Docker" in reason
    run.assert_not_called()


@pytest.mark.parametrize("result", [1, 125])
def test_missing_image_or_daemon_disables_execution(monkeypatch, result):
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/docker")
    run = Mock(return_value=subprocess.CompletedProcess([], result))
    monkeypatch.setattr(sandbox.subprocess, "run", run)
    available, _ = sandbox.docker_available("python:3.12-slim")
    assert not available
    assert run.call_args.args[0] == ["docker", "image", "inspect", "python:3.12-slim"]


def test_probe_timeout_disables_execution(monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(sandbox.subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("docker", 5)))
    assert sandbox.docker_available("python:3.12-slim")[0] is False


@pytest.mark.parametrize("image", ["", "--privileged"])
def test_image_cannot_be_empty_or_inject_options(tmp_path, image):
    with pytest.raises(ValueError):
        sandbox.command_for_tests(tmp_path, image)


def test_mount_path_delimiter_is_rejected(tmp_path):
    workdir = tmp_path / "comma,in-path"
    workdir.mkdir()
    with pytest.raises(ValueError):
        sandbox.command_for_tests(workdir, "python:3.12-slim")


def test_cleanup_removes_only_the_container_created_for_this_execution(tmp_path, monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(sandbox.subprocess, "run", run)
    first = sandbox.command_for_tests(tmp_path, "python:3.12-slim")
    second = sandbox.command_for_tests(tmp_path, "python:3.12-slim")
    assert option(first, "--name") != option(second, "--name")
    sandbox.cleanup_container(first)
    assert run.call_args.args[0] == ["docker", "rm", "--force", option(first, "--name")]


@pytest.mark.parametrize("command", [
    ["python", "-m", "unittest"],
    ["docker", "run", "--name", "another-project"],
    ["docker", "run", "--name", "traceci-$(echo injected)"],
])
def test_cleanup_does_not_touch_unrelated_processes_or_containers(command, monkeypatch):
    run = Mock()
    monkeypatch.setattr(sandbox.subprocess, "run", run)
    sandbox.cleanup_container(command)
    run.assert_not_called()
