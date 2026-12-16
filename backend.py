
import ipaddress
import os
import re
import time
import threading
import uuid
from urllib.parse import urlsplit
from pathlib import Path

from flask import Flask, request, jsonify, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

app = Flask(__name__)

# Diretório onde está o index.html
BASE_DIR = Path(__file__).resolve().parent

# Configurações
HEARTBEAT_INTERVAL = 60
TIMEOUT = 150

# Domínios permitidos do Pinggy
PINGGY_DOMAINS = (
    "pinggy.io",
    "pinggy.link",
    "pinggy-free.link",
)

# Armazenamento temporário das partidas
# Uma partida por IP público.
partidas = {}

# Protege o dicionário contra acessos simultâneos.
lock = threading.Lock()

# Render fica atrás de um proxy.
# Considera o primeiro IP encaminhado pelo proxy.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)


def obter_ip():
    """
    Devolve a "chave" do cliente: o IP público de quem enviou a requisição.

    - IPv4-mapeado em IPv6 (::ffff:1.2.3.4) vira IPv4 normal.
    - IPv6 é agrupado pelo prefixo /64: um mesmo computador troca de endereço
      IPv6 dentro do /64 (endereços temporários), o que antes gerava
      partidas duplicadas para a mesma pessoa.
    """
    bruto = request.remote_addr or "unknown"

    try:
        ip = ipaddress.ip_address(bruto)
    except ValueError:
        return bruto

    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))

    return str(ip)


def limpar_expiradas(agora):
    """
    Remove partidas sem heartbeat recente.
    Deve ser chamada com o lock já adquirido.
    """
    expiradas = [
        chave for chave, partida in partidas.items()
        if agora - partida["last_seen"] > TIMEOUT
    ]

    for chave in expiradas:
        del partidas[chave]


def validar_tunel(endereco):
    """
    Aceita somente endereços TCP do Pinggy.
    Exemplos:
    tcp://abc.pinggy-free.link:12345
    abc.pinggy-free.link:12345
    """

    if not isinstance(endereco, str):
        return None

    endereco = endereco.strip()

    # Limita o tamanho da entrada.
    if len(endereco) > 255:
        return None

    # Aceita o prefixo tcp:// opcional.
    if endereco.startswith("tcp://"):
        endereco = endereco[6:]

    # Não aceita outros protocolos.
    if "://" in endereco:
        return None

    try:
        parsed = urlsplit("//" + endereco)

        # Não aceita caminhos, usuários, senhas ou parâmetros.
        if parsed.path or parsed.query or parsed.fragment:
            return None

        if parsed.username or parsed.password:
            return None

        host = (parsed.hostname or "").lower()
        port = parsed.port

        if not host or not port:
            return None

        if not 1 <= port <= 65535:
            return None

        # Verifica se o domínio pertence ao Pinggy.
        dominio_valido = any(
            host.endswith("." + dominio) or host == dominio
            for dominio in PINGGY_DOMAINS
        )

        if not dominio_valido:
            return None

        # Validação adicional dos caracteres do domínio.
        if not re.fullmatch(r"[a-z0-9.-]+", host):
            return None

        return {
            "host": host,
            "port": port,
            "address": f"{host}:{port}"
        }

    except (ValueError, TypeError):
        return None


@app.route("/", methods=["GET"])
def inicio():
    """Entrega a página inicial."""
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/partidas", methods=["GET"])
def listar_partidas():
    """Retorna todas as partidas que ainda estão ativas."""

    agora = time.time()
    resultado = []

    with lock:

        # Remove partidas sem heartbeat recente.
        limpar_expiradas(agora)

        # Prepara os dados públicos.
        for partida in partidas.values():

            heartbeat_age = int(
                agora - partida["last_seen"]
            )

            resultado.append({
                "id": partida["id"],
                "nome": partida["nome"],
                "versao": partida["versao"],
                "tunnel": partida["tunnel"],
                "players_online": partida["players_online"],
                "players_max": partida["players_max"],

                # Tempo desde a criação da partida.
                "online_seconds": int(
                    agora - partida["created_at"]
                ),

                # Tempo desde o último heartbeat.
                "heartbeat_age_seconds": heartbeat_age,

                # Tempo restante até expirar.
                "expires_in_seconds": max(
                    0, TIMEOUT - heartbeat_age
                ),

                # Tempo desde a última mudança do túnel.
                "tunnel_age_seconds": int(
                    agora - partida["tunnel_changed_at"]
                )
            })

    return jsonify({
        "total": len(resultado),
        "partidas": resultado
    })


@app.route("/partidas", methods=["POST"])
def registrar_partida():
    """Registra uma partida ou renova seu heartbeat."""

    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "error": "JSON inválido."
        }), 400

    # Dados obrigatórios.
    nome = dados.get("nome")
    tunnel = dados.get("tunnel")
    players_online = dados.get("players_online")
    players_max = dados.get("players_max")
    versao = dados.get("versao")

    # Validação do nome.
    if not isinstance(nome, str) or not nome.strip():
        return jsonify({
            "error": "Nome do mundo inválido."
        }), 400

    nome = nome.strip()

    if len(nome) > 60:
        return jsonify({
            "error": "Nome muito grande. Máximo: 60 caracteres."
        }), 400

    # Validação da versão do Minecraft (ex.: 1.21.4).
    if not isinstance(versao, str):
        return jsonify({
            "error": "Versão do Minecraft inválida."
        }), 400

    versao = versao.strip()

    if not re.fullmatch(r"[0-9A-Za-z.+\-]{1,20}", versao):
        return jsonify({
            "error": "Versão inválida. Exemplo: 1.21.4"
        }), 400

    # Validação do túnel.
    tunel_validado = validar_tunel(tunnel)

    if not tunel_validado:
        return jsonify({
            "error": "Endereço de túnel inválido. Utilize um endereço Pinggy TCP."
        }), 400

    # Booleanos não devem ser aceitos como números.
    if (
        type(players_online) is not int
        or type(players_max) is not int
    ):
        return jsonify({
            "error": "Quantidade de jogadores inválida."
        }), 400

    if not (0 <= players_online <= 100):
        return jsonify({
            "error": "Jogadores online deve estar entre 0 e 100."
        }), 400

    if not (1 <= players_max <= 100):
        return jsonify({
            "error": "Limite de jogadores deve estar entre 1 e 100."
        }), 400

    if players_online > players_max:
        return jsonify({
            "error": "Jogadores online não pode superar o limite máximo."
        }), 400

    ip = obter_ip()
    agora = time.time()
    endereco = tunel_validado["address"]

    with lock:

        # Descarta as expiradas antes de comparar, para que uma partida
        # morta não bloqueie ninguém.
        limpar_expiradas(agora)

        # REGRA: um link de túnel só pode pertencer a UMA partida.
        # Se outro IP já está usando este mesmo túnel, recusa.
        # (A checagem fica dentro do lock, junto com a gravação, para
        # duas requisições simultâneas não passarem juntas.)
        for outro_ip, outra in partidas.items():
            if outro_ip != ip and outra["tunnel"] == endereco:
                return jsonify({
                    "error": "Este túnel já está sendo usado por outra partida.",
                    "code": "tunnel_in_use"
                }), 409

        # REGRA: um IP só pode ter UMA partida (o dicionário é indexado pelo IP).
        partida = partidas.get(ip)

        if partida is None:

            # Cria uma nova partida.
            partidas[ip] = {
                "id": uuid.uuid4().hex[:12],
                "nome": nome,
                "versao": versao,
                "tunnel": endereco,
                "players_online": players_online,
                "players_max": players_max,
                "created_at": agora,
                "last_seen": agora,
                "tunnel_changed_at": agora
            }

            status = "created"

        else:

            # Se o túnel mudou, atualiza seu horário.
            if partida["tunnel"] != endereco:
                partida["tunnel_changed_at"] = agora

            # Atualiza a partida existente (mesma partida, dados novos).
            partida["nome"] = nome
            partida["versao"] = versao
            partida["tunnel"] = endereco
            partida["players_online"] = players_online
            partida["players_max"] = players_max
            partida["last_seen"] = agora

            status = "updated"

    return jsonify({
        "success": True,
        "status": status,
        "message": "Partida registrada com sucesso."
    })


@app.route("/partidas", methods=["DELETE"])
def remover_partida():
    """
    Remove a partida de quem enviou a requisição (identificada pelo IP,
    igual ao POST). O script do host chama isto quando o Minecraft fecha.
    Pode ser chamada mais de uma vez sem problema.
    """

    ip = obter_ip()

    with lock:
        partida = partidas.pop(ip, None)

    if partida is None:
        return jsonify({
            "success": True,
            "status": "not_found",
            "message": "Nenhuma partida ativa para este IP."
        })

    return jsonify({
        "success": True,
        "status": "deleted",
        "message": "Partida removida com sucesso."
    })


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000))
    )
