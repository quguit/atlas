# ATLAS Mensagens

Módulo de mensagens do ATLAS, construído como um **sistema de mensageria distribuído semelhante ao WhatsApp**. É o projeto semestral da disciplina de Sistemas Distribuídos (UFRB/CETEC) e o protótipo do módulo "Mensagens" previsto no ATLAS.

Esta pasta é independente do restante do repositório: tem o próprio Docker Compose e não usa o backend nem o banco do ATLAS.

```
mensagens/
├── prototipo/          o sistema: sobe com um único docker compose
│   ├── docker-compose.yml
│   ├── servicos/
│   │   ├── auth/       autenticação (JWT RS256)
│   │   └── gateway/    gateway de chat (FastAPI + WebSocket)
│   ├── cassandra/      esquema do banco (CQL)
│   └── cliente/        biblioteca cliente e chat de terminal
├── experimentos/       experimentos E1 a E6 do artigo
└── artigo/             artigo em LaTeX (modelo SBC)
```

## Arquitetura

```
Cliente Python ──WebSocket──► Traefik ──► Gateway 1 │ Gateway 2 │ Gateway 3   (sem estado)
(cifra com libsodium)            │            │ grava              │ publica / assina user.<id>
                                 ▼            ▼                    ▼
                           Autenticação   Cassandra ×3          NATS ×3
                           (JWT RS256)    (RF=3, QUORUM)        (Raft + presença)
```

| Componente | Tecnologia | Instâncias |
|---|---|---|
| Balanceador | Traefik 3.6 | 1 |
| Autenticação | FastAPI + SQLite, JWT RS256 com JWKS | 1 |
| Gateway de chat | FastAPI, `cassandra-driver`, `nats-py` | 3 (escalável) |
| Broker | NATS 2.10 com JetStream | 3 |
| Banco de mensagens | Apache Cassandra 4.1 | 3 |
| Cliente | Python: `websockets`, `httpx`, PyNaCl | — |

Algoritmos (descritos no artigo):

1. **Gravar antes de entregar, com reenvio idempotente:** deduplicação por escrita condicional (LWT/Paxos) e gravação em QUORUM antes da confirmação. Arquivo: `servicos/gateway/app/main.py`, função `handle_send`.
2. **Roteamento por publish/subscribe:** cada gateway assina `user.<id>` dos usuários conectados a ele (`ws_endpoint`).
3. **Sincronização por cursor:** `handle_sync` no gateway e `AtlasClient.sync` no cliente.
4. **Reconexão com espera exponencial e full jitter:** `AtlasClient._run`.
5. **Criptografia de ponta a ponta:** `crypto_box` nas conversas 1:1 e `crypto_secretbox` com chave de grupo cifrada para cada membro.

## Requisitos

- Docker Desktop (no Windows, com WSL2) com pelo menos **6 GB** de memória para o Docker
- Python 3.10 ou mais novo (para o cliente e os experimentos)

## 1. Subir o protótipo

```bash
cd mensagens/prototipo
docker compose up -d --build
```

Na primeira vez, o download das imagens e a subida dos 3 nós do Cassandra levam de **5 a 10 minutos**: os nós sobem um de cada vez e, no fim, o contêiner `schema` cria as tabelas. Para acompanhar:

```bash
docker compose ps
docker compose logs -f schema gateway
```

Está pronto quando http://localhost:8080/api/health responder `"status":"ok"`. O painel do Traefik fica em http://localhost:8081.

Para conferir os 3 nós do Cassandra:

```bash
docker compose exec cassandra1 nodetool status     # três linhas começando com UN
```

## 2. Testar com o chat de terminal

Em dois terminais, a partir de `mensagens/prototipo/cliente`:

```bash
pip install -r requirements.txt
python chat_cli.py --user alice --password 123 --to bob     # terminal 1
python chat_cli.py --user bob   --password 123 --to alice   # terminal 2
```

Grupo: `python chat_cli.py --user alice --password 123 --group bob,carol --title NOFIM`. Os outros membros entram com o `--join <id>` que aparece na tela.

Demonstração de tolerância a falhas, com o chat aberto (a partir de `mensagens/prototipo`):

```bash
docker kill atlas-mensagens-gateway-1   # o cliente reconecta em outro gateway e sincroniza
docker compose stop cassandra3          # o chat continua (QUORUM = 2 de 3 réplicas)
docker compose start cassandra3
docker start atlas-mensagens-gateway-1
```

## 3. Rodar os experimentos do artigo

Com o protótipo no ar, a partir de `mensagens/`:

```bash
pip install -r experimentos/requirements.txt
python experimentos/run_all.py --profile mini      # cerca de 30 minutos
```

O perfil `quick` (padrão, sem `--profile`) leva cerca de 1 hora; o `full`, mais. Para rodar só parte: `--only E1,E3`.

| Id | O que mede | Como |
|---|---|---|
| E1 | Latência ponta a ponta sob carga | 10, 50, 100 e 200 usuários, 1 msg/s cada |
| E2 | Escalabilidade horizontal | Vazão em laço fechado com 1, 2 e 3 gateways |
| E3 | Queda de gateway | `docker kill` de um gateway no meio da carga |
| E4 | Queda de nós do banco | 0, 1 e 2 nós do Cassandra parados |
| E5 | Custo da consistência | Níveis ONE, QUORUM e ALL |
| E6 | Custo da criptografia | Microbenchmark da libsodium no cliente |

Tudo é salvo em `experimentos/resultados/<data-hora>/` (pasta ignorada pelo git):

- `summary.md`: resumo com todos os números
- `figuras/*.pdf` e `tabelas/*.tex`: prontos para o artigo
- `environment.json`: versões e recursos da máquina
- `raw/`: dados brutos (CSV) de cada execução

Para refazer só a análise: `python experimentos/analyze.py experimentos/resultados/<pasta>`.

## 4. Artigo

Ver [`artigo/README.md`](artigo/README.md).

## Problemas comuns

- **`schema` não termina ou os gateways não sobem:** o Cassandra ainda está subindo. Espere e confira com `docker compose ps`.
- **Cassandra reiniciando sem parar (falta de memória):** aumente a memória do WSL2 criando `%UserProfile%\.wslconfig` com `[wsl2]` e `memory=10GB`, e rode `wsl --shutdown`.
- **Porta 8080 ocupada:** troque `"8080:80"` no `docker-compose.yml` e use `--url http://localhost:<porta>` no chat e nos experimentos.
- **Recomeçar do zero:** `docker compose down -v` (apaga dados e volumes).
