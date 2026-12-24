"""Checks what the container adapter does when Docker cannot be used."""

from pathlib import Path

import pytest

from verisql.adapters.throwaway_container import ContainerError, ThrowawayContainer

SECRET = "secret_name"


def fake_docker(folder: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> Path:
    """Put a script in the place of Docker. It writes down each command."""
    log = folder / "commands"
    script = folder / "docker"
    script.write_text(f'#!/bin/sh\necho "$1" >> "{log}"\n{body}\n')
    script.chmod(0o700)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    return log


@pytest.mark.parametrize("host", ["tcp://10.0.0.1:2375", "ssh://user@server", ""])
def test_refuses_docker_on_another_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    log = fake_docker(tmp_path, monkeypatch, f"echo '{host}'")

    with pytest.raises(ContainerError, match="on this computer"), ThrowawayContainer():
        pytest.fail("It started a container.")

    assert log.read_text() == "context\n"


def test_missing_docker_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(ContainerError, match="Docker"), ThrowawayContainer():
        pytest.fail("It started a container.")


def test_container_that_does_not_start_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = fake_docker(
        tmp_path,
        monkeypatch,
        f'if [ "$1" = context ]; then echo unix:///x; else echo {SECRET} >&2; exit 1; fi',
    )

    with pytest.raises(ContainerError) as raised, ThrowawayContainer():
        pytest.fail("It started a container.")

    assert SECRET not in str(raised.value)
    assert log.read_text() == "context\nrun\nrm\n"


def test_failed_script_is_an_error_without_its_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docker(
        tmp_path,
        monkeypatch,
        f"""case "$1 $4" in
            context*) echo unix:///x ;;
            "exec psql") echo {SECRET}; echo {SECRET} >&2; exit 3 ;;
        esac""",
    )

    with ThrowawayContainer() as container, pytest.raises(ContainerError) as raised:
        container.run_sql(f"SELECT {SECRET}")

    assert SECRET not in str(raised.value)
