"""Bounded subprocess execution; model-written code is always Docker-only."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from .sandbox import command_for_tests, cleanup_container

class Cancelled(Exception):
    pass

class BudgetExceeded(Exception):
    pass


def run_tests(workdir: Path, *, docker_image=None, timeout=20, check_cancel=lambda: None):
    command = command_for_tests(workdir, docker_image) if docker_image else [sys.executable, '-B', '-m', 'unittest', 'discover', '-v']
    environment = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONIOENCODING': 'utf-8'}
    if docker_image:
        # Docker client connection settings are never passed into the container.
        for name in ('HOME','DOCKER_HOST','DOCKER_CONTEXT','DOCKER_CONFIG','DOCKER_CERT_PATH','DOCKER_TLS_VERIFY','XDG_RUNTIME_DIR'):
            if name in os.environ:
                environment[name] = os.environ[name]
    process = None
    started = time.monotonic()
    # File-backed stdout avoids an unbounded pipe, but enforces an output cap while polling.
    with tempfile.TemporaryFile() as output:
        try:
            process = subprocess.Popen(command, cwd=workdir, stdout=output, stderr=subprocess.STDOUT,
                                       env=environment, start_new_session=True)
            while process.poll() is None:
                check_cancel()
                if time.monotonic() - started > timeout:
                    raise BudgetExceeded(f'Test execution exceeded {timeout:g} seconds.')
                if os.fstat(output.fileno()).st_size > 128000:
                    raise BudgetExceeded('Test output exceeded 128 KB.')
                time.sleep(0.05)
            check_cancel()
            output.seek(0)
            text = output.read(128000).decode('utf-8', errors='replace')
            return process.returncode, text
        finally:
            if process is not None and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
            cleanup_container(command)
