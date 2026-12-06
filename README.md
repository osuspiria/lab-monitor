# server-monitor-mcp

Servidor MCP para perguntar ao Claude, por voz ou texto, como está o **servidor antigo**: contentores, sites, espaço, memória e lixo do Docker.

**Só leitura.** Não reinicia, não apaga, não executa comandos. O acesso ao Docker passa por um [docker-socket-proxy](https://github.com/Tecnativa/docker-socket-proxy) que bloqueia tudo o que não seja `GET`.

## Ferramentas

| Ferramenta | Responde a |
|---|---|
| `estado_contentores` | "os contentores estão todos a correr?" — estado, saúde, reinícios |
| `verificar_sites` | "os sites estão vivos?" — código HTTP, tempo de resposta, dias até o certificado expirar |
| `recursos_sistema` | "quanto espaço livre?" — núcleos, carga, memória, swap, disco, uptime |
| `lixo_docker` | "há lixo?" — imagens sem uso, contentores parados, volumes órfãos, cache de build |
| `logs_contentor` | "o que diz o log do X?" — últimas linhas (máx. 200) |

## Instalar no servidor antigo

```bash
git clone https://github.com/osuspiria/server-monitor-mcp.git
cd server-monitor-mcp
cp .env.example .env
openssl rand -hex 24          # cola o resultado em MCP_SECRET no .env
nano .env                     # ALLOWED_HOSTS e SITES
docker compose up -d --build
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8765/   # 404 = está a correr
```

O serviço fica só em `127.0.0.1:8765`. Para o Claude lhe chegar é preciso HTTPS num subdomínio, através do reverse proxy que já serve os outros sites.

### Nginx Proxy Manager (o que corre no lab-nbg1, contentor `npm`)

O NPM corre em Docker, por isso chega ao monitor pela rede Docker e não por `127.0.0.1`.

1. Ver o nome da rede do NPM: `docker inspect npm --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}'`
2. Em `docker-compose.yml`, no serviço `monitor`, acrescentar essa rede e declará-la como externa (troca `NOME_DA_REDE`):
   ```yaml
   services:
     monitor:
       networks: [interno, proxy]
   networks:
     interno:
     proxy:
       external: true
       name: NOME_DA_REDE
   ```
   A secção `ports` do `monitor` pode sair.
3. `docker compose up -d`
4. No NPM: *Hosts → Proxy Hosts → Add Proxy Host*
   - Domain: `monitor.exemplo.pt` (registo DNS `A` a apontar para o servidor)
   - Scheme `http`, Forward Hostname `monitor`, Port `8765`
   - Separador *SSL*: pedir certificado Let's Encrypt, ativar *Force SSL*

### Caddy (alternativa)
```
monitor.exemplo.pt {
    reverse_proxy 127.0.0.1:8765
}
```
Se o Caddy correr em Docker, usar `reverse_proxy monitor:8765` e ligar o monitor à rede do Caddy como acima.

## Ligar ao Claude

Claude → Definições → Conectores → **Adicionar conector personalizado**:

- Nome: `Servidor antigo`
- URL: `https://monitor.exemplo.pt/<MCP_SECRET>/mcp`

Depois, por voz: *"os sites estão todos vivos?"*, *"quanto espaço livre tem o servidor antigo?"*, *"há lixo no Docker?"*.

## Segurança

- **O URL é a palavra-passe.** Quem tiver o URL completo consegue ler o estado do servidor (não alterá-lo). Não o publiques; se vazar, muda o `MCP_SECRET` e o URL do conector.
- Docker só por `GET`, através do proxy (`POST: 0`).
- O contentor corre como utilizador sem privilégios, com sistema de ficheiros só leitura e `no-new-privileges`.
- O disco do anfitrião é montado só leitura em `/host` para medir espaço; ficheiros só legíveis por root (ex.: `/etc/shadow`) continuam inacessíveis.

## Desenvolvimento

```bash
pip install -r requirements.txt pytest
pytest -q
```
