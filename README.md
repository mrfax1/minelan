# MineLAN Hub

Backend e site do **[MineLAN Hub](https://partidasagora.onrender.com/)**, a lista pública de partidas abertas de **Minecraft Java**. Quem hospeda uma partida roda o [cliente](https://github.com/mrfax1/cli-partidas), que abre um túnel e publica a sala aqui. Quem quer jogar só escolhe uma sala, copia o IP e cola em **Multijogador > Conexão Direta**.

> Este repositório é o **servidor** (API + página). O programa que o anfitrião executa no PC está em **[mrfax1/cli-partidas](https://github.com/mrfax1/cli-partidas)**.

## Como funciona

```
 Anfitrião (PC)                                  Site (este repositório)               Jogadores
┌────────────────────┐   POST /partidas (60 s)  ┌────────────────────────┐  GET /partidas  ┌───────────┐
│ cliente MineLAN    │ ───────────────────────► │ Flask: lista em memória│ ◄────────────── │ navegador │
│ + túnel Pinggy     │   DELETE /partidas       │ + página index.html    │                 └─────┬─────┘
└─────────┬──────────┘                          └────────────────────────┘                       │
          └──────────────────── Minecraft (IP do túnel Pinggy) ◄────────────────────────────────┘
```

- O anfitrião envia um **heartbeat** a cada 60 s. Sem heartbeat por **150 s**, a partida some da lista.
- A página consulta a lista a cada 15 s e mostra nome, versão, jogadores, IP do túnel e o tempo restante do túnel.

## Regras da API

| Regra | Detalhe |
|---|---|
| **Uma partida por IP** | Novos envios do mesmo IP atualizam a partida existente. IPv6 é agrupado pelo prefixo `/64`. |
| **Um túnel por partida** | Um endereço de túnel não pode aparecer em duas partidas. Se outro IP usar um túnel ativo, a API responde `409`. |
| **Só túneis do Pinggy** | Domínios aceitos: `pinggy.io`, `pinggy.link` e `pinggy-free.link`. |
| **Dados validados** | Nome até 60 caracteres, versão `[0-9A-Za-z.+-]` de 1 a 20 caracteres, jogadores entre 0 e 100 (`online ≤ max`). |

## Endpoints

### `GET /partidas`
Lista as partidas ativas.

```json
{
  "total": 1,
  "partidas": [{
    "id": "a1b2c3d4e5f6",
    "nome": "Survival Raiz",
    "versao": "1.21.4",
    "tunnel": "abc.run.pinggy-free.link:41892",
    "players_online": 2,
    "players_max": 8,
    "online_seconds": 340,
    "heartbeat_age_seconds": 12,
    "expires_in_seconds": 138,
    "tunnel_age_seconds": 340
  }]
}
```

### `POST /partidas`
Registra a partida ou renova o heartbeat.

```json
{
  "nome": "Survival Raiz",
  "versao": "1.21.4",
  "tunnel": "tcp://abc.run.pinggy-free.link:41892",
  "players_online": 2,
  "players_max": 8
}
```

Respostas: `200` (`"status": "created"` ou `"updated"`), `400` (dados inválidos) e `409` (túnel já usado por outra partida).

### `DELETE /partidas`
Remove a partida do IP que fez a requisição. Pode ser chamada mais de uma vez: se não houver partida, responde `200` com `"status": "not_found"`.

## Rodar localmente

```bash
git clone https://github.com/mrfax1/minelan.git
cd minelan
pip install -r requirements.txt
python backend.py
```

Abra <http://localhost:5000>. Para testar a API (Linux, macOS ou Git Bash):

```bash
curl -X POST http://localhost:5000/partidas \
  -H "Content-Type: application/json" \
  -d '{"nome":"Teste","versao":"1.21.4","tunnel":"abc.pinggy-free.link:12345","players_online":1,"players_max":8}'

curl http://localhost:5000/partidas
curl -X DELETE http://localhost:5000/partidas
```

## Publicar no Render

1. Envie este repositório para o GitHub.
2. No [Render](https://render.com): **New + > Web Service** e conecte o repositório. O arquivo `render.yaml` já traz a configuração.
3. Confirme:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn backend:app --workers 1 --threads 4 --bind 0.0.0.0:$PORT`

> Use **1 worker**: as partidas ficam na memória do processo, e vários workers teriam listas diferentes.

## Estrutura

| Arquivo | Função |
|---|---|
| `backend.py` | API Flask (listar, registrar e remover partidas) e entrega da página |
| `index.html` | Página que mostra as partidas e atualiza sozinha |
| `requirements.txt` | Dependências (`flask` e `gunicorn`) |
| `render.yaml` | Configuração de deploy no Render |

## Limitações conhecidas e próximos passos

- As partidas ficam **apenas em memória**: se o serviço reiniciar (ou o plano gratuito "dormir"), a lista é refeita em até 1 minuto pelos heartbeats.
- A identificação do anfitrião é feita pelo IP público, sem contas ou login.
- Planejado: limite de requisições por IP e verificação ativa de que o túnel realmente leva a um servidor Minecraft.

## Contribuindo

Encontrou um problema ou tem uma ideia? Abra uma [issue](https://github.com/mrfax1/minelan/issues). Para vulnerabilidades, prefira avisar em particular, usando a aba **Security** do repositório, antes de divulgar.