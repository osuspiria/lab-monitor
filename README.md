# lab-monitor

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
| `resumo_diario` | "como vai ser o resumo de hoje?" — o texto anónimo que vai para o ntfy (só mostra, não envia) |

## Instalar no servidor antigo

```bash
git clone https://github.com/osuspiria/lab-monitor.git
cd lab-monitor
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
2. Em `docker-compose.yml` há **duas** alterações, em sítios diferentes (troca `NOME_DA_REDE` pelo nome do passo 1):

   **a)** dentro do serviço `monitor`, mudar a linha `networks` para:
   ```yaml
       networks: [interno, proxy]
   ```
   **b)** no fim do ficheiro, na secção `networks` sem indentação, que passa a ser:
   ```yaml
   networks:
     interno:
     proxy:
       external: true
       name: NOME_DA_REDE
   ```
   `external` e `name` só podem estar nesta secção de baixo; dentro do serviço dão o erro *"additional properties 'external', 'name' not allowed"*. YAML não aceita tabs: só espaços.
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


## Resumo diário no ntfy (opcional)

Todos os dias à hora `RESUMO_HORA` (por omissão 10:00, fuso `Europe/Lisbon`) o monitor envia para o ntfy um resumo **anónimo**: só contagens e percentagens, sem nomes de contentores, domínios, IPs nem caminhos. Exemplo:

```
servidor: tudo ok
contentores: 11/11 ok
sites: 3/3 ok
disco: 66%
memória: 59%
ligado há 476 dias
```

Se algo falha, o título passa a "servidor: atenção" com prioridade alta, e o resumo diz só *quantos* (ex.: `contentores: 10/11 ok`). Os pormenores vêm depois pelo Claude (conector Lab).

No ntfy.sh público qualquer pessoa que saiba o nome do tópico o pode ler, por isso: tópico longo e aleatório, e nada de identificável no texto.

1. Gerar o tópico: `echo "https://ntfy.sh/lab-$(openssl rand -hex 12)"`
2. No `.env`: `NTFY_URL=<esse URL>` (e, se quiseres, `RESUMO_HORA` / `RESUMO_TZ`)
3. `docker compose up -d --build` — no log aparece `resumo diário ativo: 10:00 (Europe/Lisbon)`
4. Na app ntfy do telemóvel: *Subscribe to topic* → o mesmo nome do tópico.

Se o resumo **não chegar** a uma manhã, isso já é um sinal: o servidor (ou o monitor) está em baixo.
