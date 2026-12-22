"""Runs pytest against a PostgreSQL server that exists only for that run."""

import os
import signal
import subprocess
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import NoReturn
from uuid import uuid4

COMPOSE_FILE = Path(__file__).parents[1] / "compose.test.yaml"

START_SECONDS = 300.0  # the first run also downloads PostgreSQL
STOP_SECONDS = 60.0
TEST_SECONDS = 600.0


def main() -> int:
    for signal_number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signal_number, exit_on_signal)
    try:
        with running_server() as environment:
            return run_pytest(environment)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"The test run did not finish cleanly: {error}", file=sys.stderr)
        return 1


def exit_on_signal(signal_number: int, _frame: FrameType | None) -> NoReturn:
    # Unlike the default reaction, exiting this way still stops the server.
    sys.exit(128 + signal_number)


@contextmanager
def running_server() -> Iterator[Mapping[str, str]]:
    """Yield the environment variables that lead tests to a new server."""
    # Tests connect to a database with this random name, so no other server can accept them.
    name = f"verisql_test_{uuid4().hex}"
    environment = {**os.environ, "VERISQL_TEST_DATABASE": name}
    compose = ("docker", "compose", "--project-name", name, "--file", str(COMPOSE_FILE))
    try:
        subprocess.run(
            [*compose, "up", "--detach", "--wait"],
            env=environment,
            timeout=START_SECONDS,
            check=True,
        )
        yield {**environment, "VERISQL_TEST_PORT": find_port(compose, environment)}
    finally:
        subprocess.run([*compose, "down"], env=environment, timeout=STOP_SECONDS, check=True)


def find_port(compose: tuple[str, ...], environment: Mapping[str, str]) -> str:
    address = subprocess.run(
        [*compose, "port", "postgres", "5432"],
        env=environment,
        timeout=START_SECONDS,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout
    return address.strip().rpartition(":")[2]


def run_pytest(environment: Mapping[str, str]) -> int:
    command = [sys.executable, "-m", "pytest", *sys.argv[1:]]
    return subprocess.run(command, env=environment, timeout=TEST_SECONDS).returncode


if __name__ == "__main__":
    sys.exit(main())
