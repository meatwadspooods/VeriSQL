"""Checks how the honesty test handles its containers, without Docker."""

import honesty_test
import pytest

from verisql.adapters.throwaway_container import LocalDocker


class DockerThatKeepsContainers(LocalDocker):
    def run(self, arguments: tuple[str, ...], *_: object) -> tuple[int, str]:
        return int(arguments[0] == "rm"), ""


def test_says_when_a_container_stays_behind(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    docker = DockerThatKeepsContainers("unix:///nowhere")
    monkeypatch.setattr(honesty_test, "find_local_docker", lambda: docker)

    with pytest.raises(RuntimeError), honesty_test.open_laboratory():
        raise RuntimeError

    assert "docker --host unix:///nowhere rm --force verisql_lab_" in capsys.readouterr().err
