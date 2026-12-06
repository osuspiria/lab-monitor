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


def test_resumo_anonimo_sem_nomes():
    cont = {"total": 11, "a_correr": 10, "com_problemas": ["incalma-db"], "contentores": []}
    sites = {"sites": [{"url": "https://muro265.pt", "ok": True}, {"url": "https://x.com", "ok": False}],
             "certificados_a_expirar_14_dias": []}
    rec = {"disco": {"usado_pct": 66.4}, "memoria": {"usada_pct": 59.0}, "uptime": "476 dias, 3 h"}
    texto, problema = server.formatar_resumo(cont, sites, rec)
    assert problema
    assert "10/11" in texto and "1/2" in texto and "66%" in texto and "476 dias" in texto
    for segredo in ("incalma", "muro265", "x.com", "https"):
        assert segredo not in texto


def test_resumo_tudo_ok():
    cont = {"total": 3, "com_problemas": []}
    sites = {"sites": [{"ok": True}], "certificados_a_expirar_14_dias": []}
    texto, problema = server.formatar_resumo(cont, sites, {"disco": {"usado_pct": 40}})
    assert not problema and "3/3" in texto


def test_proxima_execucao():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Lisbon")
    antes = datetime(2026, 12, 6, 9, 30, tzinfo=tz)
    depois = datetime(2026, 12, 6, 10, 0, 1, tzinfo=tz)
    assert server.proxima_execucao(antes, "10:00") == datetime(2026, 12, 6, 10, 0, tzinfo=tz)
    assert server.proxima_execucao(depois, "10:00") == datetime(2026, 12, 7, 10, 0, tzinfo=tz)
