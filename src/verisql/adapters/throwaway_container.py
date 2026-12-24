"""A PostgreSQL server in a container that exists only while it is used.

It has no network and no files from this computer. SQL goes in through standard input, so it never
shows up in a list of running programs.
"""

import os
import shlex
import subprocess
import time
from dataclasses import dataclass
from types import TracebackType
from typing import Self
from uuid import uuid4

from verisql.adapters.programs import finish

IMAGE = "postgres:19.0"
START_SECONDS = 300.0  # the first start also downloads PostgreSQL
READY_SECONDS = 60.0
SCRIPT_SECONDS = 300.0
SHORT_SECONDS = 30.0

RUN_OPTIONS = (
    *("--detach", "--rm", "--network", "none"),
    *("--tmpfs", "/var/lib/postgresql", "--shm-size", "256m"),
    # No password, because nobody can connect from outside the container.
    *("--env", "POSTGRES_HOST_AUTH_METHOD=trust"),
    # Ends the server within 15 minutes, if a crash kept VeriSQL from removing it. On INT, unlike
    # the default TERM, PostgreSQL does not wait for clients to leave.
    *("--entrypoint", "timeout"),
)
SERVER = ("--signal=INT", "--kill-after=30s", "870s", "docker-entrypoint.sh", "postgres")
PSQL = ("psql", "--no-psqlrc", "--quiet", "--no-align", "--tuples-only", "--username=postgres")


NOT_RUNNING = "Docker did not answer. Check that it is running."


class ContainerError(Exception):
    """The container cannot be used. This is a problem with the setup, not the query."""


@dataclass(frozen=True)
class LocalDocker:
    """Docker on this computer. Every command names it, because the default can change."""

    host: str

    def run(self, arguments: tuple[str, ...], seconds: float, sent: str = "") -> tuple[int, str]:
        return run_docker(("--host", self.host, *arguments), seconds, sent)


def find_local_docker() -> LocalDocker:
    command = ("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    status, host = run_docker(command, SHORT_SECONDS)
    if status != 0 or not host.startswith("unix://"):
        raise ContainerError("VeriSQL needs Docker on this computer. It uses no other computer.")
    docker = LocalDocker(host.strip())
    if docker.run(("version",), SHORT_SECONDS)[0] != 0:
        raise ContainerError(NOT_RUNNING)
    return docker


def run_docker(arguments: tuple[str, ...], seconds: float, sent: str = "") -> tuple[int, str]:
    try:
        docker = subprocess.Popen(
            ["docker", *arguments],
            env=environment_for_docker(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # it can repeat SQL
            process_group=0,
        )
        status, output = finish(docker, sent.encode(), seconds)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ContainerError(NOT_RUNNING) from error
    return status, output.decode()


def environment_for_docker() -> dict[str, str]:
    """Leave out the settings for the real server, which can hold a password."""
    return {name: value for name, value in os.environ.items() if not name.startswith("PG")}


class ThrowawayContainer:
    def __init__(self, docker: LocalDocker) -> None:
        self._docker = docker
        self.name = f"verisql_lab_{uuid4().hex}"
        self.stayed_behind = False
        """Whether it may still be there."""
        self._start_has_ended = False

    def __enter__(self) -> Self:
        self.stayed_behind = True  # until its removal worked, because a signal can prevent that
        try:
            self._start()
        except BaseException:
            self._remove()
            raise
        return self

    def __exit__(
        self,
        _type: type[BaseException] | None,
        _error: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self._remove()

    @property
    def removal_command(self) -> str:
        """For a person. It names this Docker, because the default can change."""
        return shlex.join(("docker", "--host", self._docker.host, "rm", "--force", self.name))

    def run_sql(self, script: str) -> str:
        """Run a script in a new session and return what it prints. Stop at the first error."""
        command = ("exec", "--interactive", self.name, *PSQL, "--set=ON_ERROR_STOP=1")
        status, output = self._docker.run(command, SCRIPT_SECONDS, script)
        if status != 0:
            raise ContainerError("PostgreSQL could not finish a script in the container.")
        return output

    def _start(self) -> None:
        command = ("run", "--name", self.name, *RUN_OPTIONS, IMAGE, *SERVER)
        status, _ = self._docker.run(command, START_SECONDS)
        self._start_has_ended = status >= 0  # below 0, something killed the command halfway
        if status != 0:
            raise ContainerError("Docker could not start PostgreSQL.")
        self._wait_until_ready()

    def _wait_until_ready(self) -> None:
        # Over TCP, because PostgreSQL's setup already answers on the local socket.
        command = ("exec", self.name, "pg_isready", "--quiet", "--host=127.0.0.1")
        end = time.monotonic() + READY_SECONDS
        while self._docker.run(command, SHORT_SECONDS)[0] != 0:
            if time.monotonic() > end:
                raise ContainerError("PostgreSQL did not become ready in its container.")
            time.sleep(0.1)

    def _remove(self) -> None:
        try:
            status, removed = self._docker.run(
                ("rm", "--force", "--volumes", self.name), SHORT_SECONDS
            )
        except ContainerError:
            return
        # Docker also reports success if there is no such container. After an interrupted start it
        # can still appear, unless Docker names it as removed.
        is_gone = self._start_has_ended or removed.strip() == self.name
        self.stayed_behind = status != 0 or not is_gone
