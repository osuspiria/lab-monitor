import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ.setdefault("HOST_PROC", "/proc")
os.environ.setdefault("HOST_ROOT", "/")

import server  # noqa: E402


def test_parse_meminfo():
    m = server.parse_meminfo("MemTotal:  2048 kB\nMemAvailable: 1024 kB\nHugePages_Total: 0\n")
    assert m["MemTotal"] == 2048 * 1024
    assert m["MemAvailable"] == 1024 * 1024
    assert m["HugePages_Total"] == 0


def test_human():
    assert server._human(512) == "512 B"
    assert server._human(1536) == "1.5 KB"
    assert server._human(3 * 1024**3) == "3.0 GB"


def test_recursos_sistema_local():
    r = server.recursos_sistema()
    assert r["nucleos"] >= 1
    assert "disco" in r and "memoria" in r


def test_docker_unreachable_is_graceful():
    server.DOCKER_HOST = "tcp://127.0.0.1:1"
    assert "erro" in server.estado_contentores()
    assert "erro" in server.lixo_docker()


def test_sites_without_config():
    server.SITES = []
    assert "erro" in asyncio.run(server.verificar_sites())


def test_logs_lines_are_capped():
    server.DOCKER_HOST = "tcp://127.0.0.1:1"
    assert "erro" in server.logs_contentor("x", linhas=10_000)
