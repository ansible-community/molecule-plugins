# Copyright (c) 2015-2018 Cisco Systems, Inc.
# Copyright (c) 2018 Red Hat, Inc.

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.

"""Unit tests."""

from __future__ import annotations

import json
import sys
import types

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from jsonschema import Draft202012Validator, ValidationError, validate

from molecule import api
from molecule_plugins.docker.driver import Docker


def test_docker_driver_is_detected(driver_name: str):
    """Asserts that molecule recognizes the driver."""
    assert driver_name in [str(d) for d in api.drivers()]


def test_docker_driver_provides_schema(driver_name: str):
    """Asserts that the docker driver provides a JSON schema file."""
    driver = api.drivers()[driver_name]
    schema_file = driver.schema_file()

    assert schema_file is not None
    assert Path(schema_file).is_file()
    assert schema_file.endswith(driver_name + "/schema/driver.json")


def test_docker_driver_schema_is_valid(driver_name: str):
    """Asserts that the docker driver schema is a valid JSON Schema."""
    schema_file = api.drivers()[driver_name].schema_file()
    schema = json.loads(Path(schema_file).read_text())
    Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize(
    ("config", "valid"),
    [
        # Minimal valid configuration
        (
            {
                "driver": {"name": "docker"},
                "platforms": [{"name": "instance", "image": "image:tag"}],
            },
            True,
        ),
        # Comprehensive configuration exercising all documented options
        (
            {
                "driver": {"name": "docker"},
                "platforms": [
                    {
                        "name": "instance",
                        "hostname": "instance",
                        "image": "image:tag",
                        "dockerfile": "Dockerfile.j2",
                        "pull": True,
                        "pre_build_image": False,
                        "registry": {
                            "url": "registry.example.com",
                            "credentials": {"username": "u", "password": "p"},
                        },
                        "override_command": True,
                        "command": "sleep infinity",
                        "tty": True,
                        "pid_mode": "host",
                        "privileged": True,
                        "security_opts": ["seccomp=unconfined"],
                        "cgroupns_mode": "host",
                        "shm_size": "64M",
                        "devices": ["/dev/fuse:/dev/fuse:rwm"],
                        "volumes": ["/sys/fs/cgroup:/sys/fs/cgroup:ro"],
                        "keep_volumes": True,
                        "tmpfs": ["/tmp", "/run"],
                        "capabilities": ["SYS_ADMIN"],
                        "sysctls": {"net.core.somaxconn": 1024},
                        "exposed_ports": ["53/udp"],
                        "published_ports": ["0.0.0.0:8053:53/udp"],
                        "ulimits": ["nofile:262144:262144"],
                        "dns_servers": ["8.8.8.8"],
                        "etc_hosts": {"host1.example.com": "10.3.1.5"},
                        "docker_networks": [{"name": "foo"}],
                        "networks": [{"name": "foo"}],
                        "network_mode": "host",
                        "purge_networks": True,
                        "docker_host": "tcp://localhost:12376",
                        "cacert_path": "/foo/bar/ca.pem",
                        "cert_path": "/foo/bar/cert.pem",
                        "key_path": "/foo/bar/key.pem",
                        "tls_verify": True,
                        "env": {"FOO": "bar"},
                        "restart_policy": "unless-stopped",
                        "restart_retries": 1,
                        "buildargs": {"http_proxy": "http://proxy:8080/"},
                        "cache_from": ["registry.example.com/example:main"],
                        "user": "root",
                        "memory": "512m",
                        "platform": "linux/amd64",
                    }
                ],
            },
            True,
        ),
        # Podman-only options must be rejected
        (
            {
                "driver": {"name": "docker"},
                "platforms": [{"name": "instance", "image": "image:tag", "systemd": "true"}],
            },
            False,
        ),
    ],
)
def test_docker_driver_schema_validation(config, valid):
    """Asserts that the docker driver schema accepts/rejects configs correctly."""
    schema_file = api.drivers()["docker"].schema_file()
    schema = json.loads(Path(schema_file).read_text())
    if valid:
        validate(instance=config, schema=schema)
    else:
        with pytest.raises(ValidationError):
            validate(instance=config, schema=schema)


def _make_fake_docker(
    from_env_callable: object,
) -> tuple[types.ModuleType, type[Exception]]:
    """Build a minimal fake docker module for sanity_checks unit tests.

    Args:
        from_env_callable: Callable replacing docker.from_env.

    Returns:
        A tuple of (fake_docker_module, fake_docker_exception_class).
    """

    class FakeDockerException(Exception):
        """Stand-in for docker.errors.DockerException."""

    fake_docker = types.ModuleType("docker")
    fake_docker.errors = types.SimpleNamespace(DockerException=FakeDockerException)  # type: ignore[attr-defined]
    fake_docker.from_env = from_env_callable  # type: ignore[attr-defined]
    return fake_docker, FakeDockerException


def test_docker_sanity_checks_includes_ping_exception_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Asserts that sanity_checks propagates the DockerException message from ping().

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    driver = Docker()
    mock_client = MagicMock()
    from_env_mock = MagicMock(return_value=mock_client)
    fake_docker, docker_exc = _make_fake_docker(from_env_mock)
    mock_client.ping.side_effect = docker_exc(
        "Error while fetching server API version: connection refused",
    )
    monkeypatch.setitem(sys.modules, "docker", fake_docker)

    captured: list[str] = []

    def fake_sysexit(msg: str) -> None:
        captured.append(msg)
        raise SystemExit(1)

    monkeypatch.setattr("molecule_plugins.docker.driver.sysexit_with_message", fake_sysexit)

    with pytest.raises(SystemExit) as exc_info:
        driver.sanity_checks()

    assert exc_info.value.code == 1
    assert captured == [
        "Unable to contact the Docker daemon: "
        "Error while fetching server API version: connection refused\n"
        "Please refer to https://docs.docker.com/config/daemon/ "
        "for managing the daemon",
    ]
    # Failed sanity checks must not be cached as passed
    with pytest.raises(SystemExit):
        driver.sanity_checks()
    assert from_env_mock.call_count == 2


def test_docker_sanity_checks_includes_from_env_exception_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Asserts that sanity_checks propagates the DockerException message from from_env().

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    driver = Docker()
    from_env_mock = MagicMock()
    fake_docker, docker_exc = _make_fake_docker(from_env_mock)
    from_env_mock.side_effect = docker_exc("No such file or directory: /var/run/docker.sock")
    monkeypatch.setitem(sys.modules, "docker", fake_docker)

    captured: list[str] = []

    def fake_sysexit(msg: str) -> None:
        captured.append(msg)
        raise SystemExit(1)

    monkeypatch.setattr("molecule_plugins.docker.driver.sysexit_with_message", fake_sysexit)

    with pytest.raises(SystemExit) as exc_info:
        driver.sanity_checks()

    assert exc_info.value.code == 1
    assert captured == [
        "Unable to contact the Docker daemon: "
        "No such file or directory: /var/run/docker.sock\n"
        "Please refer to https://docs.docker.com/config/daemon/ "
        "for managing the daemon",
    ]


@pytest.mark.parametrize("raw_message", ["", "   "])
def test_docker_sanity_checks_handles_empty_exception_message(
    monkeypatch: pytest.MonkeyPatch,
    raw_message: str,
) -> None:
    """Asserts that sanity_checks formats cleanly when DockerException has no message.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        raw_message: Empty or whitespace-only exception message to test.
    """
    driver = Docker()
    mock_client = MagicMock()
    fake_docker, docker_exc = _make_fake_docker(lambda: mock_client)
    mock_client.ping.side_effect = docker_exc(raw_message)
    monkeypatch.setitem(sys.modules, "docker", fake_docker)

    captured: list[str] = []

    def fake_sysexit(msg: str) -> None:
        captured.append(msg)
        raise SystemExit(1)

    monkeypatch.setattr("molecule_plugins.docker.driver.sysexit_with_message", fake_sysexit)

    with pytest.raises(SystemExit):
        driver.sanity_checks()

    assert captured == [
        "Unable to contact the Docker daemon. "
        "Please refer to https://docs.docker.com/config/daemon/ "
        "for managing the daemon",
    ]


def test_docker_sanity_checks_passes_and_caches_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Asserts that sanity_checks marks passed on success and skips repeated checks.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    driver = Docker()
    mock_client = MagicMock()
    from_env_mock = MagicMock(return_value=mock_client)
    fake_docker, _ = _make_fake_docker(from_env_mock)
    monkeypatch.setitem(sys.modules, "docker", fake_docker)

    driver.sanity_checks()
    assert from_env_mock.call_count == 1
    mock_client.ping.assert_called_once_with()

    driver.sanity_checks()
    assert from_env_mock.call_count == 1
