# server-monitor-mcp — instruções para o Claude Code

Servidor MCP (Python, SDK `mcp` 1.x, `FastMCP`, transporte streamable HTTP) que monitoriza o servidor antigo do Oleg (sites em Docker). Corre lá via `docker compose`.

## Regra principal: só leitura
- Nenhuma ferramenta pode alterar o servidor: nada de reiniciar, parar, apagar, `prune`, executar comandos ou escrever ficheiros.
- O Docker só é acedido através do `docker-proxy` (`POST: 0`). Nunca montar `/var/run/docker.sock` diretamente no serviço `monitor`.
- Se um pedido exigir uma ação que muda o servidor, não a implementes: explica no PR/issue e propõe a alternativa (ex.: ferramenta que só mostra o comando a correr à mão).

## Ficheiros
- `server.py` — todas as ferramentas (`@mcp.tool()`). Nomes e respostas em português de Portugal.
- `docker-compose.yml` — `docker-proxy` + `monitor`. Manter `read_only`, `no-new-privileges`, utilizador não-root e porta só em `127.0.0.1`.
- `tests/test_server.py` — testes sem Docker nem rede.
- `README.md` — instalação e ligação ao Claude. Atualizar quando mudar ferramentas ou configuração.

## Ao acrescentar uma ferramenta
1. Função com docstring curta em PT (o Claude usa-a para decidir quando chamar).
2. Devolver um `dict` pequeno e legível; erros como `{"erro": "..."}`, nunca exceções.
3. Limitar saídas grandes (logs, listas) com um máximo.
4. Acrescentar teste e a linha na tabela do README.

## Verificar antes do PR
- `pytest -q` passa.
- `python -c "import server"` sem erros.
- Nada de segredos no repositório (`.env` está no `.gitignore`).
