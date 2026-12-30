"""Cliente mínimo da Live Video API da Meta, só com a biblioteca padrão."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

URL_BASE = "https://graph.facebook.com/v27.0"
TEMPO_LIMITE = 20


class ErroFacebook(Exception):
    """Falha ao falar com a API. A mensagem nunca contém tokens."""

    def __init__(self, mensagem, codigo=None):
        super().__init__(mensagem)
        self.codigo = codigo


def caminho_config():
    base = os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "pascom-streaming" / "config.json"


def carregar_config():
    try:
        return json.loads(caminho_config().read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroFacebook("Configuração não encontrada. Rode: configurar_facebook.py configurar") from None
    except ValueError:
        raise ErroFacebook(f"Configuração inválida em {caminho_config()}") from None


def salvar_config(config):
    destino = caminho_config()
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(".tmp")
    descritor = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descritor, "w", encoding="utf-8") as arquivo:
        json.dump(config, arquivo, ensure_ascii=False, indent=2)
    os.replace(temporario, destino)
    return destino


def requisitar(metodo, caminho, token=None, **parametros):
    url = f"{URL_BASE}/{caminho}"
    codificados = urllib.parse.urlencode(parametros)
    corpo = None
    if metodo == "POST":
        corpo = codificados.encode()
    elif codificados:
        url += "?" + codificados
    requisicao = urllib.request.Request(url, data=corpo, method=metodo)
    if token:
        requisicao.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(requisicao, timeout=TEMPO_LIMITE) as resposta:
            return json.loads(resposta.read())
    except urllib.error.HTTPError as erro:
        try:
            detalhe = json.loads(erro.read())["error"]
            mensagem, codigo = detalhe.get("message", "sem detalhes"), detalhe.get("code")
        except (ValueError, KeyError, TypeError, AttributeError):
            mensagem, codigo = "resposta sem detalhes", None
        raise ErroFacebook(f"Meta recusou (HTTP {erro.code}, código {codigo}): {mensagem}", codigo) from None
    except OSError as erro:
        raise ErroFacebook(f"Sem conexão com a Meta: {getattr(erro, 'reason', erro)}") from None
    except ValueError:
        raise ErroFacebook("A Meta devolveu uma resposta inválida") from None


def trocar_por_token_longo(app_id, app_secret, token_curto):
    return requisitar("GET", "oauth/access_token", grant_type="fb_exchange_token",
                      client_id=app_id, client_secret=app_secret,
                      fb_exchange_token=token_curto)["access_token"]


def permissoes_concedidas(token):
    dados = requisitar("GET", "me/permissions", token).get("data", [])
    return {p["permission"] for p in dados if p.get("status") == "granted"}


def listar_paginas(token):
    return requisitar("GET", "me/accounts", token, fields="id,name,access_token", limit=100).get("data", [])


def criar_live(pagina_id, token, titulo, descricao, paginas_post_cruzado=()):
    """Cria a live, que entra no ar quando o sinal chegar à URL devolvida.

    As Páginas de post cruzado já precisam ter esse vínculo com a Página principal.
    """
    parametros = {"status": "LIVE_NOW", "title": titulo, "description": descricao}
    if paginas_post_cruzado:
        parametros["crossposting_actions"] = json.dumps(
            [{"page_id": pagina, "action": "enable_crossposting_and_create_post"}
             for pagina in paginas_post_cruzado])
    return requisitar("POST", f"{pagina_id}/live_videos", token, **parametros)


def consultar_live(live_id, token):
    return requisitar("GET", live_id, token, fields="status,permalink_url")


def consultar_post_cruzado(live_id, token):
    """Lista as Páginas em que a live foi repostada, com o status de cada uma."""
    resposta = requisitar("GET", live_id, token, fields="crossposted_broadcasts{status,from{id,name}}")
    return resposta.get("crossposted_broadcasts", {}).get("data", [])


def encerrar_live(live_id, token):
    return requisitar("POST", live_id, token, end_live_video="true")


def apagar_live(live_id, token):
    return requisitar("DELETE", live_id, token)


def separar_url(url):
    """Divide a URL de envio em servidor e chave, como o OBS exige."""
    servidor, separador, chave = url.partition("/rtmp/")
    if not separador or not chave:
        raise ErroFacebook("A Meta devolveu uma URL de envio em formato inesperado")
    return servidor + separador, chave
