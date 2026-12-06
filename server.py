"""Servidor MCP de monitorização (só leitura) para o servidor antigo.

Ferramentas:
  estado_contentores  - contentores Docker: estado, saúde, reinícios
  verificar_sites     - cada site responde? código HTTP, tempo, dias até o certificado expirar
  recursos_sistema    - CPU, carga, memória, disco, uptime do anfitrião
  lixo_docker         - quanto espaço ocupam imagens, contentores, volumes e cache de build não usados
  logs_contentor      - últimas linhas do log de um contentor
  resumo_diario       - o texto do resumo diário anónimo (o mesmo que vai para o ntfy)

Resumo diário (opcional): se NTFY_URL estiver definido, todos os dias à hora RESUMO_HORA
(fuso RESUMO_TZ) é enviado para o ntfy um resumo ANÓNIMO: só contagens, sem nomes de
contentores, domínios, IPs nem caminhos. Enviar uma notificação não altera o servidor.

Nada aqui altera o servidor. O acesso ao Docker passa por um docker-socket-proxy
que só deixa passar pedidos GET.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import docker
import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

HOST_ROOT = os.environ.get("HOST_ROOT", "/host")          # disco do anfitrião, montado só leitura
HOST_PROC = os.environ.get("HOST_PROC", "/host/proc")     # /proc do anfitrião, montado só leitura
DOCKER_HOST = os.environ.get("DOCKER_HOST", "tcp://docker-proxy:2375")
SITES = [s.strip() for s in os.environ.get("SITES", "").split(",") if s.strip()]
SECRET = os.environ.get("MCP_SECRET", "")
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
MAX_LOG_LINES = 200
NTFY_URL = os.environ.get("NTFY_URL", "").strip()                   # ex.: https://ntfy.sh/<tópico-aleatório>
if NTFY_URL and "://" not in NTFY_URL:                                # aceita também "ntfy.sh/<tópico>"
    NTFY_URL = "https://" + NTFY_URL
RESUMO_HORA = os.environ.get("RESUMO_HORA", "10:00").strip()
RESUMO_TZ = os.environ.get("RESUMO_TZ", "Europe/Lisbon").strip()


def _security() -> TransportSecuritySettings:
    if ALLOWED_HOSTS:
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=ALLOWED_HOSTS + [f"{h}:*" for h in ALLOWED_HOSTS],
            allowed_origins=[f"https://{h}" for h in ALLOWED_HOSTS],
        )
    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


mcp = FastMCP(
    "lab-monitor",
    instructions=(
        "Monitorização só de leitura do servidor antigo do Oleg (sites em Docker). "
        "Usa estas ferramentas para responder a perguntas sobre o estado dos contentores, "
        "se os sites estão no ar, espaço livre, memória e lixo do Docker."
    ),
    host="0.0.0.0",
    port=int(os.environ.get("PORT", "8765")),
    stateless_http=True,
    json_response=True,
    streamable_http_path=f"/{SECRET}/mcp" if SECRET else "/mcp",
    transport_security=_security(),
)


# ---------- utilitários ----------

def _docker() -> docker.DockerClient:
    return docker.DockerClient(base_url=DOCKER_HOST, timeout=10)


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def parse_meminfo(text: str) -> dict[str, int]:
    """Devolve valores de /proc/meminfo em bytes."""
    out: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            out[key.strip()] = int(parts[0]) * (1024 if len(parts) > 1 and parts[1] == "kB" else 1)
    return out


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _cert_days_left(host: str, port: int = 443) -> int | None:
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=8) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert()
    not_after = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
    return (not_after - datetime.now(timezone.utc)).days


# ---------- ferramentas ----------

@mcp.tool()
def estado_contentores(incluir_parados: bool = True) -> dict:
    """Lista os contentores Docker com estado (running/exited), saúde, número de reinícios e há quanto tempo arrancaram."""
    try:
        client = _docker()
        rows = []
        for c in client.containers.list(all=incluir_parados):
            attrs = c.attrs
            state = attrs.get("State", {})
            rows.append({
                "nome": c.name,
                "imagem": attrs.get("Config", {}).get("Image", ""),
                "estado": state.get("Status"),
                "saude": (state.get("Health") or {}).get("Status", "sem healthcheck"),
                "reinicios": attrs.get("RestartCount", 0),
                "iniciado_em": state.get("StartedAt"),
                "codigo_saida": state.get("ExitCode") if state.get("Status") != "running" else None,
            })
        rows.sort(key=lambda r: (r["estado"] != "running", r["nome"]))
        problemas = [r["nome"] for r in rows
                     if r["estado"] != "running" or r["saude"] == "unhealthy" or r["reinicios"] > 3]
        return {"total": len(rows), "a_correr": sum(r["estado"] == "running" for r in rows),
                "com_problemas": problemas, "contentores": rows}
    except Exception as e:  # noqa: BLE001
        return {"erro": f"não consegui falar com o Docker: {e}"}


async def _check_site(client: httpx.AsyncClient, url: str) -> dict:
    result: dict = {"url": url}
    start = time.monotonic()
    try:
        r = await client.get(url)
        result.update(codigo=r.status_code, ok=r.status_code < 400,
                      tempo_ms=int((time.monotonic() - start) * 1000))
    except Exception as e:  # noqa: BLE001
        result.update(ok=False, erro=type(e).__name__ + ": " + str(e)[:200])
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname:
        try:
            result["certificado_dias"] = await asyncio.to_thread(_cert_days_left, parsed.hostname, parsed.port or 443)
        except Exception as e:  # noqa: BLE001
            result["certificado_erro"] = str(e)[:200]
    return result


@mcp.tool()
async def verificar_sites(urls: list[str] | None = None) -> dict:
    """Verifica se os sites respondem: código HTTP, tempo de resposta e dias até o certificado TLS expirar.
    Sem argumentos, usa a lista SITES configurada no servidor."""
    targets = urls or SITES
    if not targets:
        return {"erro": "nenhum site configurado (variável SITES)"}
    async with httpx.AsyncClient(timeout=10, follow_redirects=True,
                                 headers={"User-Agent": "lab-monitor"}) as client:
        results = await asyncio.gather(*(_check_site(client, u) for u in targets))
    em_baixo = [r["url"] for r in results if not r.get("ok")]
    cert_a_expirar = [r["url"] for r in results
                      if isinstance(r.get("certificado_dias"), int) and r["certificado_dias"] < 14]
    return {"todos_ok": not em_baixo, "em_baixo": em_baixo,
            "certificados_a_expirar_14_dias": cert_a_expirar, "sites": list(results)}


@mcp.tool()
def recursos_sistema() -> dict:
    """CPU (núcleos e carga média), memória, swap, disco e uptime do servidor."""
    out: dict = {"nucleos": os.cpu_count()}
    try:
        l1, l5, l15 = _read(f"{HOST_PROC}/loadavg").split()[:3]
        out["carga_media"] = {"1min": float(l1), "5min": float(l5), "15min": float(l15)}
    except Exception as e:  # noqa: BLE001
        out["carga_erro"] = str(e)
    try:
        m = parse_meminfo(_read(f"{HOST_PROC}/meminfo"))
        total, avail = m["MemTotal"], m.get("MemAvailable", m.get("MemFree", 0))
        out["memoria"] = {"total": _human(total), "disponivel": _human(avail),
                          "usada_pct": round(100 * (total - avail) / total, 1)}
        if m.get("SwapTotal"):
            out["swap"] = {"total": _human(m["SwapTotal"]),
                           "usada": _human(m["SwapTotal"] - m.get("SwapFree", 0))}
    except Exception as e:  # noqa: BLE001
        out["memoria_erro"] = str(e)
    try:
        d = shutil.disk_usage(HOST_ROOT)
        out["disco"] = {"total": _human(d.total), "livre": _human(d.free),
                        "usado_pct": round(100 * d.used / d.total, 1)}
    except Exception as e:  # noqa: BLE001
        out["disco_erro"] = str(e)
    try:
        secs = float(_read(f"{HOST_PROC}/uptime").split()[0])
        out["uptime"] = f"{int(secs // 86400)} dias, {int(secs % 86400 // 3600)} h"
    except Exception as e:  # noqa: BLE001
        out["uptime_erro"] = str(e)
    return out


@mcp.tool()
def lixo_docker() -> dict:
    """Quanto espaço o Docker ocupa e quanto se poderia libertar: imagens sem uso, contentores parados,
    volumes órfãos e cache de build. Só mede, não apaga nada."""
    try:
        df = _docker().df()
    except Exception as e:  # noqa: BLE001
        return {"erro": f"não consegui falar com o Docker: {e}"}

    images = df.get("Images") or []
    containers = df.get("Containers") or []
    volumes = df.get("Volumes") or []
    cache = df.get("BuildCache") or []

    img_unused = [i for i in images if i.get("Containers", 0) == 0]
    dangling = [i for i in images if not i.get("RepoTags") or i["RepoTags"] == ["<none>:<none>"]]
    stopped = [c for c in containers if c.get("State") != "running"]
    orphan_vols = [v for v in volumes if (v.get("UsageData") or {}).get("RefCount", 1) == 0]
    cache_free = [b for b in cache if not b.get("InUse")]

    def size(items, key="Size"):
        return sum(max(i.get(key, 0) or 0, 0) for i in items)

    def vsize(items):
        return sum(max((i.get("UsageData") or {}).get("Size", 0) or 0, 0) for i in items)

    recuperavel = size(img_unused) + size(stopped, "SizeRw") + vsize(orphan_vols) + size(cache_free)
    return {
        "imagens": {"total": len(images), "tamanho": _human(size(images)),
                    "sem_uso": len(img_unused), "recuperavel": _human(size(img_unused)),
                    "dangling": len(dangling)},
        "contentores_parados": {"quantos": len(stopped), "recuperavel": _human(size(stopped, "SizeRw")),
                                "nomes": [(c.get("Names") or ["?"])[0].lstrip("/") for c in stopped]},
        "volumes_orfaos": {"quantos": len(orphan_vols), "recuperavel": _human(vsize(orphan_vols)),
                           "nomes": [v.get("Name") for v in orphan_vols]},
        "cache_build": {"recuperavel": _human(size(cache_free))},
        "total_recuperavel": _human(recuperavel),
        "nota": "só medição; limpar exige ação manual no servidor",
    }


@mcp.tool()
def logs_contentor(nome: str, linhas: int = 50) -> dict:
    """Últimas linhas do log de um contentor (máximo 200)."""
    linhas = max(1, min(int(linhas), MAX_LOG_LINES))
    try:
        c = _docker().containers.get(nome)
        text = c.logs(tail=linhas, timestamps=True).decode("utf-8", errors="replace")
        return {"contentor": nome, "linhas": text.splitlines()[-linhas:]}
    except docker.errors.NotFound:
        return {"erro": f"contentor '{nome}' não existe"}
    except Exception as e:  # noqa: BLE001
        return {"erro": f"não consegui ler os logs: {e}"}


# ---------- resumo diário anónimo ----------

def formatar_resumo(cont: dict, sites: dict, rec: dict) -> tuple[str, bool]:
    """Texto curto e anónimo (só contagens e percentagens) + se há problemas.
    Nunca inclui nomes de contentores, domínios, IPs ou caminhos."""
    linhas, problema = [], False
    if "erro" in cont:
        linhas.append("contentores: sem leitura"); problema = True
    else:
        maus = len(cont.get("com_problemas", []))
        linhas.append(f"contentores: {cont['total'] - maus}/{cont['total']} ok")
        problema |= maus > 0
    if "erro" in sites:
        linhas.append("sites: sem leitura")
    else:
        lst = sites.get("sites", [])
        ok = sum(1 for r in lst if r.get("ok"))
        linhas.append(f"sites: {ok}/{len(lst)} ok")
        problema |= ok < len(lst)
        cert = len(sites.get("certificados_a_expirar_14_dias", []))
        if cert:
            linhas.append(f"certificados a expirar (<14 dias): {cert}"); problema = True
    disco = (rec.get("disco") or {}).get("usado_pct")
    mem = (rec.get("memoria") or {}).get("usada_pct")
    if disco is not None:
        linhas.append(f"disco: {disco:.0f}%"); problema |= disco >= 85
    if mem is not None:
        linhas.append(f"memória: {mem:.0f}%")
    if rec.get("uptime"):
        linhas.append(f"ligado há {rec['uptime'].split(',')[0]}")
    return "\n".join(linhas), problema


def _recolher_resumo() -> tuple[str, bool]:
    sites = asyncio.run(verificar_sites()) if SITES else {"erro": "sem sites"}
    return formatar_resumo(estado_contentores(), sites, recursos_sistema())


@mcp.tool()
def resumo_diario() -> dict:
    """Mostra o resumo diário anónimo (o mesmo texto que é enviado para o ntfy), sem o enviar."""
    texto, problema = _recolher_resumo()
    return {"texto": texto, "tudo_ok": not problema, "envio_ativo": bool(NTFY_URL), "hora": RESUMO_HORA, "fuso": RESUMO_TZ}


def proxima_execucao(agora: datetime, hora: str) -> datetime:
    """Próximo instante hh:mm (no fuso de `agora`) estritamente depois de `agora`."""
    h, m = (int(x) for x in hora.split(":"))
    alvo = agora.replace(hour=h, minute=m, second=0, microsecond=0)
    return alvo if alvo > agora else alvo + timedelta(days=1)


def enviar_resumo() -> None:
    texto, problema = _recolher_resumo()
    httpx.post(NTFY_URL, content=texto.encode("utf-8"), timeout=15, headers={
        "Title": "servidor: atenção" if problema else "servidor: tudo ok",
        "Priority": "high" if problema else "low",
        "Tags": "warning" if problema else "white_check_mark",
    }).raise_for_status()


def _ciclo_resumo() -> None:
    tz = ZoneInfo(RESUMO_TZ)
    while True:
        agora = datetime.now(tz)
        time.sleep(max(1.0, (proxima_execucao(agora, RESUMO_HORA) - agora).total_seconds()))
        try:
            enviar_resumo()
            print("resumo diário enviado", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"resumo diário falhou: {type(e).__name__}", flush=True)


if __name__ == "__main__":
    if NTFY_URL:
        threading.Thread(target=_ciclo_resumo, daemon=True).start()
        print(f"resumo diário ativo: {RESUMO_HORA} ({RESUMO_TZ})", flush=True)
    if not SECRET:
        print("AVISO: MCP_SECRET vazio, o endpoint fica em /mcp sem proteção.", flush=True)
    mcp.run(transport="streamable-http")
