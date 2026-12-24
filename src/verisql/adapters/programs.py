"""Runs other programs so that nothing they started is left behind."""

import os
import signal
import subprocess
from contextlib import suppress


def finish(process: subprocess.Popen[bytes], sent: bytes, seconds: float) -> tuple[int, bytes]:
    """Return the exit status and output. If it does not end by itself, stop all that it started.

    The process must lead its own group.
    """
    with process:
        try:
            output, _ = process.communicate(sent, timeout=seconds)
        except BaseException:  # also when the user stops VeriSQL
            stop_group(process)
            raise
    return process.returncode, output


def stop_group(process: subprocess.Popen[bytes]) -> None:
    # macOS answers "not permitted" if all of the group just ended.
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
