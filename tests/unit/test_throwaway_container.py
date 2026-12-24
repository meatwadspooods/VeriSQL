"""Checks what the container adapter does when Docker cannot be used."""

from pathlib import Path

import pytest

from verisql.adapters.postgres_catalog import SUPPORTED_VERSION
from verisql.adapters.throwaway_container import (
    IMAGE,
    ContainerError,
    LocalDocker,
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

    assert first_words(log) == ["version", "run", "exec", "exec", "rm"]
    assert not container.stayed_behind


def test_container_that_does_not_start_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = fake_docker(tmp_path, monkeypatch, f'[ "$1" != run ] || {{ echo {SECRET} >&2; exit 1; }}')

    container = ThrowawayContainer(find_local_docker())
    with pytest.raises(ContainerError, match="could not start") as raised, container:
        pytest.fail("It started a container.")

    assert SECRET not in str(raised.value)
    assert container.stayed_behind  # no exit status proves that Docker has stopped working on it
    assert first_words(log) == ["version", "run", "rm"]


def test_docker_that_does_not_run_is_found_before_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = fake_docker(tmp_path, monkeypatch, "exit 1")

    with pytest.raises(ContainerError, match="Check that it is running"):
        find_local_docker()

    assert first_words(log) == ["version"]


@pytest.mark.parametrize("printed", ["", "another"])
def test_interrupted_start_without_a_named_removal_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, printed: str
) -> None:
    """Docker also reports success for a container that it has not made yet."""
    fake_docker(tmp_path, monkeypatch, f"{SLOW_START}; echo {printed}")

    assert interrupt_start(monkeypatch).stayed_behind


def test_interrupted_start_with_a_named_removal_does_not_warn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docker(tmp_path, monkeypatch, f'{SLOW_START}; echo "$4"')

    assert not interrupt_start(monkeypatch).stayed_behind


@pytest.mark.parametrize("end", ["kill -9 $$", "exit 143"])
def test_stopped_start_without_a_named_removal_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    """Something else can stop the Docker command while Docker still makes the container."""
    fake_docker(tmp_path, monkeypatch, f'if [ "$1" = run ]; then {end}; fi')

    assert interrupt_start(monkeypatch).stayed_behind


def test_earlier_start_says_nothing_about_the_next_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docker(tmp_path, monkeypatch, "")
    container = ThrowawayContainer(LocalDocker(LOCAL))
    with container:
        pass
    fake_docker(tmp_path, monkeypatch, '[ "$1" != run ]')

    with pytest.raises(ContainerError), container:
        pytest.fail("It started.")

    assert container.stayed_behind


SLOW_START = 'if [ "$1" = run ]; then sleep 5; fi'


def interrupt_start(monkeypatch: pytest.MonkeyPatch) -> ThrowawayContainer:
    monkeypatch.setattr("verisql.adapters.throwaway_container.START_SECONDS", 0.2)
    container = ThrowawayContainer(LocalDocker(LOCAL))
    with pytest.raises(ContainerError), container:
        pytest.fail("It started.")
    return container


def test_removal_command_names_the_same_docker_in_a_form_for_the_shell() -> None:
    container = ThrowawayContainer(LocalDocker("unix:///my folder/docker.sock"))

    assert container.removal_command == (
        f"docker --host 'unix:///my folder/docker.sock' rm --force {container.name}"
    )


def test_docker_gets_no_settings_of_postgresql(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGPASSWORD", SECRET)
    monkeypatch.setenv("DOCKER_CONFIG", "kept")
    fake_docker(tmp_path, monkeypatch, 'echo "$PGPASSWORD$DOCKER_CONFIG"')

    assert LocalDocker(LOCAL).run(("version",), seconds=5) == (0, "kept\n")


def test_measures_with_the_version_that_the_proof_is_for() -> None:
    assert f"postgres:{SUPPORTED_VERSION}" == IMAGE


def test_says_if_the_container_stays_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """This is no error, because an error would replace the result of the experiment."""
    fake_docker(tmp_path, monkeypatch, '[ "$1" != rm ]')

    with ThrowawayContainer(find_local_docker()) as container:
        pass

    assert container.stayed_behind


def test_failing_removal_does_not_replace_the_result() -> None:
    class HangingDocker(LocalDocker):
        def run(self, arguments: tuple[str, ...], *_: object) -> tuple[int, str]:
            if arguments[0] == "rm":
                raise ContainerError("It hangs.")
            return 0, ""

    with ThrowawayContainer(HangingDocker(LOCAL)) as container:
        pass

    assert container.stayed_behind


def test_waits_only_for_some_time_until_postgresql_is_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docker(tmp_path, monkeypatch, '[ "$1" != exec ]')
    monkeypatch.setattr("verisql.adapters.throwaway_container.READY_SECONDS", 0)

    with (
        pytest.raises(ContainerError, match="did not become ready"),
        ThrowawayContainer(find_local_docker()),
    ):
        pytest.fail("It became ready.")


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
