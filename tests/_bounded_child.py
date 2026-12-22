"""Bound one eosa command in an owned child, without interpreter start-up and shutdown."""

from __future__ import annotations

import os
import select
import subprocess
import sys
from collections.abc import Sequence

import pytest

COMMAND_SECONDS = 2
STARTUP_SECONDS = 60
_PROGRAM = """
import os, sys
from eosa.cli.main import main
ready, *values = sys.argv[1:]
sys.argv = ['eosa', *values]
{prelude}
os.write(int(ready), b'1')
os.close(int(ready))
status = main()
sys.stdout.flush()
sys.stderr.flush()
os._exit(status)
"""


def run_bounded(
    arguments: Sequence[str], *, prelude: str = ""
) -> subprocess.CompletedProcess[str]:
    """Start the deadline when the child has imported the command and can open its input.

    The child exits as soon as it has written the output of the command. A busy
    machine can spend most of a short deadline on interpreter start-up and shutdown.
    That time says nothing about a command that waits for a FIFO writer.
    """
    reader, writer = os.pipe()
    command = [sys.executable, "-c", _PROGRAM.format(prelude=prelude), str(writer), *arguments]
    try:
        child = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, pass_fds=(writer,)
        )
    finally:
        os.close(writer)
    try:
        started = bool(select.select([reader], [], [], STARTUP_SECONDS)[0])
        stdout, stderr = child.communicate(timeout=COMMAND_SECONDS if started else 0)
    except subprocess.TimeoutExpired:
        child.kill()
        stdout, stderr = child.communicate()
        pytest.fail(f"owned child {child.pid} exceeded deadline; killed/reaped: {stderr!r}")
    finally:
        os.close(reader)
    return subprocess.CompletedProcess(command, child.returncode, stdout, stderr)
