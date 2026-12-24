"""Checks what the container adapter does when Docker cannot be used."""

from pathlib import Path

import pytest

from verisql.adapters.throwaway_container import (
    ContainerError,
    ThrowawayContainer,
    find_local_docker,
)

SECRET = "secret_name"
LOCAL = "unix:///local.sock"


def fake_docker(folder: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> Path:
    """Put a script in the place of Docker. It writes down each command."""
    log = folder / "commands"
    script = folder / "docker"
    script.write_text(
        f'#!/bin/sh\necho "$*" >> "{log}"\n'
        f'if [ "$1" = context ]; then echo {LOCAL}; exit; fi\nshift 2\n{body}\n'
    )
    script.chmod(0o700)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    return log


def first_words(log: Path) -> list[str]:
    """The Docker command on each line, after checking that it names the local server."""
    commands = []
    for line in log.read_text().splitlines()[1:]:
        option, host, command, *_ = line.split()
        assert (option, host) == ("--host", LOCAL)
        commands.append(command)
    return commands


@pytest.mark.parametrize("host", ["tcp://10.0.0.1:2375", "ssh://user@server", ""])
def test_refuses_docker_on_another_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    monkeypatch.setattr(f"{__name__}.LOCAL", f"'{host}'")
    log = fake_docker(tmp_path, monkeypatch, "")

    with pytest.raises(ContainerError, match="on this computer"):
        find_local_docker()

    assert len(log.read_text().splitlines()) == 1


def test_missing_docker_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(ContainerError, match="Docker"):
        find_local_docker()


def test_every_command_goes_to_the_docker_that_was_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Someone can switch to a Docker on another computer in the meantime."""
    log = fake_docker(tmp_path, monkeypatch, "")

    with ThrowawayContainer(find_local_docker()) as container:
        container.run_sql("SELECT 1")

    assert first_words(log) == ["run", "exec", "exec", "rm"]
    assert not container.stayed_behind


def test_container_that_does_not_start_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = fake_docker(tmp_path, monkeypatch, f"echo {SECRET} >&2; exit 1")

    with (
        pytest.raises(ContainerError, match="could not start") as raised,
        ThrowawayContainer(find_local_docker()),
    ):
        pytest.fail("It started a container.")

    assert SECRET not in str(raised.value)
    assert first_words(log) == ["run", "rm"]


def test_says_if_the_container_stays_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """This is no error, because an error would replace the result of the experiment."""
    fake_docker(tmp_path, monkeypatch, '[ "$1" != rm ]')

    with ThrowawayContainer(find_local_docker()) as container:
        pass

    assert container.stayed_behind


def test_failed_script_is_an_error_without_its_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing = f'if [ "$4" = psql ]; then echo {SECRET}; echo {SECRET} >&2; exit 3; fi'
    fake_docker(tmp_path, monkeypatch, failing)

    with (
        ThrowawayContainer(find_local_docker()) as container,
        pytest.raises(ContainerError) as raised,
    ):
        container.run_sql(f"SELECT {SECRET}")

    assert SECRET not in str(raised.value)
