"""Checks that the test server is stopped whatever Docker does, using a stand-in for Docker."""

import subprocess
from pathlib import Path

import disposable_server
import pytest

HANG = "exec sleep 30"


class FakeDocker:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.log = folder / "commands.log"

    def install(self, up: str = "exit 0", down: str = "exit 0") -> None:
        script = self.folder / "docker"
        script.write_text(f"""#!/bin/sh
echo "$*" >> "{self.log}"
case "$*" in
    *" up "*) {up} ;;
    *" port "*) echo 127.0.0.1:5999 ;;
    *" down"*) {down} ;;
esac
""")
        script.chmod(0o755)

    def was_stopped(self) -> bool:
        return " down" in self.log.read_text().splitlines()[-1]


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    monkeypatch.setattr(disposable_server, "START_SECONDS", 0.5)
    monkeypatch.setattr(disposable_server, "STOP_SECONDS", 0.5)
    return FakeDocker(tmp_path)


def test_each_run_gets_its_own_server(docker: FakeDocker) -> None:
    docker.install()

    with disposable_server.running_server() as first, disposable_server.running_server() as second:
        assert first["VERISQL_TEST_PORT"] == "5999"
        assert first["VERISQL_TEST_DATABASE"] != second["VERISQL_TEST_DATABASE"]


def test_server_is_stopped_when_tests_are_interrupted(docker: FakeDocker) -> None:
    docker.install()

    with pytest.raises(KeyboardInterrupt), disposable_server.running_server():
        raise KeyboardInterrupt

    assert docker.was_stopped()


def test_server_is_stopped_when_start_fails(docker: FakeDocker) -> None:
    docker.install(up="exit 1")

    with pytest.raises(subprocess.CalledProcessError), disposable_server.running_server():
        pass

    assert docker.was_stopped()


def test_server_is_stopped_when_start_hangs(docker: FakeDocker) -> None:
    docker.install(up=HANG)

    with pytest.raises(subprocess.TimeoutExpired), disposable_server.running_server():
        pass

    assert docker.was_stopped()


@pytest.mark.parametrize("down", ["exit 1", HANG])
def test_failure_to_stop_is_reported(docker: FakeDocker, down: str) -> None:
    docker.install(down=down)

    with pytest.raises(subprocess.SubprocessError), disposable_server.running_server():
        pass
