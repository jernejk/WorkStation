"""The desktop launcher's choice of a port for its Postgres, which Windows may have reserved (#185)."""
import os
import socket
import sys
from pathlib import Path

import pytest

pytest.importorskip("winreg")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "desktop"))
_home = os.environ.get("SAW_HOME")
os.environ["SAW_HOME"] = str(Path(__file__).parent / "_unused_home")  # so importing it doesn't move real data
import launcher  # noqa: E402

if _home is None:
    del os.environ["SAW_HOME"]
else:
    os.environ["SAW_HOME"] = _home


@pytest.fixture
def ports(tmp_path, monkeypatch):
    """Ports 15440 on, with the ones in the returned set treated as reserved or in use."""
    busy: set[int] = set()
    monkeypatch.delenv("SAW_PG_PORT", raising=False)
    monkeypatch.setattr(launcher, "PG_PORT", 15440)
    monkeypatch.setattr(launcher, "PG_PORT_FILE", tmp_path / "pg.port")
    monkeypatch.setattr(launcher, "port_free", lambda port: port not in busy)
    return busy


def test_default_is_below_windows_dynamic_range():
    assert launcher.PG_PORT_DEFAULT + launcher.PG_PORT_TRIES <= 49152


def test_uses_the_default_when_free(ports):
    assert launcher.choose_pg_port() == 15440


def test_skips_a_reserved_port(ports):
    ports.update({15440, 15441})
    assert launcher.choose_pg_port() == 15442


def test_prefers_the_port_that_last_worked(ports):
    launcher.PG_PORT_FILE.write_text("15447")
    assert launcher.choose_pg_port() == 15447


def test_falls_back_when_the_last_port_is_taken(ports):
    launcher.PG_PORT_FILE.write_text("15447")
    ports.add(15447)
    assert launcher.choose_pg_port() == 15440


def test_ignores_a_damaged_port_file(ports):
    launcher.PG_PORT_FILE.write_text("not a port")
    assert launcher.choose_pg_port() == 15440


def test_says_so_when_nothing_is_free(ports):
    ports.update(range(15440, 15440 + launcher.PG_PORT_TRIES))
    with pytest.raises(SystemExit, match="SAW_PG_PORT"):
        launcher.choose_pg_port()


def test_an_explicit_port_is_not_swapped(ports, monkeypatch):
    monkeypatch.setenv("SAW_PG_PORT", "15450")
    monkeypatch.setattr(launcher, "PG_PORT", 15450)
    assert launcher.choose_pg_port() == 15450
    ports.add(15450)
    with pytest.raises(SystemExit, match="set by SAW_PG_PORT"):
        launcher.choose_pg_port()


def test_port_free_sees_a_listener():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert not launcher.port_free(port)
    assert launcher.port_free(port)
