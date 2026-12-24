"""Decides what happens when someone stops the command."""

import signal
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from types import FrameType
from typing import NoReturn

STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


@contextmanager
def predictable_signals() -> Iterator[None]:
    """End through an exception when stopped, so that the connection and the checker are closed.

    Whoever started VeriSQL may have chosen to ignore SIGCHLD. The exit status of the checker would
    then be lost, and Python would report a success. A stop signal that they ignore stays ignored,
    for example under nohup.
    """
    heeded = [one for one in STOP_SIGNALS if signal.getsignal(one) is not signal.SIG_IGN]
    handlers = {number: signal.signal(number, exit_on_signal) for number in heeded}
    handlers[signal.SIGCHLD] = signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    try:
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)


def exit_on_signal(number: int, _frame: FrameType | None) -> NoReturn:
    for further in STOP_SIGNALS:
        signal.signal(further, signal.SIG_IGN)  # so that the cleanup can finish
    sys.exit(128 + number)
