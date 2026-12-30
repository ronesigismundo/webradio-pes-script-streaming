"""Cliente mínimo da Live Video API da Meta, só com a biblioteca padrão."""
import errno
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import trava

URL_BASE = "https://graph.facebook.com/v27.0"
TEMPO_LIMITE = 20
# Parâmetro inválido (100) e falta de permissão (200).
CODIGOS_POST_CRUZADO = {100, 200}
# Falhas ao conectar: o pedido certamente não saiu. 10051 e 10065 são do Windows.
REDE_INACESSIVEL = {errno.ENETUNREACH, errno.EHOSTUNREACH, 10051, 10065}
PARAMETROS_SECRETOS = ("client_secret", "fb_exchange_token", "input_token", "access_token")


class ErroFacebook(Exception):
    """Falha ao falar com a API. A mensagem nunca contém tokens.

    `nao_enviado`: o pedido não chegou à Meta, pode ser repetido. `incerto`: não se sabe se a
    Meta o executou (sem resposta ou resposta inútil).
    """

    def __init__(self, mensagem, codigo=None, *, nao_enviado=False, incerto=False):
        super().__init__(mensagem)
        self.codigo = codigo
        self.nao_enviado = nao_enviado
        self.incerto = incerto


def caminho_config():
    base = os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "pascom-streaming" / "config.json"


def _ler_config(arquivo):
    try:
        config = json.loads(trava.ler_texto(arquivo))
        if not isinstance(config, dict):
            raise ValueError
    except ValueError:
        raise ErroFacebook(f"Configuração inválida em {arquivo}") from None
    return config


def carregar_config():
    try:
        return _ler_config(caminho_config())
    except FileNotFoundError:
        raise ErroFacebook("Configuração não encontrada. Rode: configurar_facebook.py configurar") from None


def salvar_config(config):
    """Grava as chaves informadas e preserva as demais, mesmo com vários processos."""
    destino = caminho_config()
    destino.parent.mkdir(parents=True, exist_ok=True)
    with trava.Trava(destino.with_suffix(".lock"), esperar=10):
        try:
            atual = _ler_config(destino)
        except FileNotFoundError:
            atual = {}
        atual.update(config)
        temporario = destino.with_suffix(".tmp")
        descritor = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descritor, "w", encoding="utf-8") as arquivo:
            json.dump(atual, arquivo, ensure_ascii=False, indent=2)
        trava.substituir(temporario, destino)
    return destino


def _ocultar(texto, segredos):
    """A Meta pode repetir na mensagem de erro o que foi enviado."""
    for segredo in segredos:
        if segredo:
            texto = texto.replace(segredo, "***")
    return texto


def _nao_enviado(motivo):
    return (isinstance(motivo, (socket.gaierror, ConnectionRefusedError))
            or getattr(motivo, "errno", None) in REDE_INACESSIVEL)


def requisitar(metodo, caminho, token=None, *, limite=TEMPO_LIMITE, **parametros):
    url = f"{URL_BASE}/{caminho}"
    codificados = urllib.parse.urlencode(parametros)
    corpo = None
    if metodo == "POST":
        corpo = codificados.encode()
    elif codificados:
        url += "?" + codificados
    segredos = [token, *(parametros.get(nome) for nome in PARAMETROS_SECRETOS)]
    requisicao = urllib.request.Request(url, data=corpo, method=metodo)
    if token:
        requisicao.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(requisicao, timeout=limite) as resposta:
            return json.loads(resposta.read())
    except urllib.error.HTTPError as erro:
        try:
            detalhe = json.loads(erro.read())["error"]
            mensagem, codigo = detalhe.get("message", "sem detalhes"), detalhe.get("code")
        except (ValueError, KeyError, TypeError, AttributeError):
            mensagem, codigo = "resposta sem detalhes", None
        mensagem = _ocultar(str(mensagem), segredos)
        raise ErroFacebook(f"Meta recusou (HTTP {erro.code}, código {codigo}): {mensagem}", codigo,
                           incerto=erro.code >= 500) from None
    except OSError as erro:
        causa = getattr(erro, "reason", erro)
        nao_enviado = _nao_enviado(causa)
        raise ErroFacebook(f"Sem conexão com a Meta: {_ocultar(str(causa), segredos)}",
                           nao_enviado=nao_enviado, incerto=not nao_enviado) from None
    except ValueError:
        raise ErroFacebook("A Meta devolveu uma resposta inválida", incerto=True) from None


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


def criar_live_tolerante(pagina_id, token, titulo, descricao, paginas_post_cruzado=()):
    """Cria a live e, se o post cruzado for recusado, tenta sem ele. Devolve (live, aviso).

    Só repete quando a Meta recusou o pedido; após falha de rede a live pode já existir.
    """
    try:
        return criar_live(pagina_id, token, titulo, descricao, paginas_post_cruzado), ""
    except ErroFacebook as erro:
        if not paginas_post_cruzado or erro.codigo not in CODIGOS_POST_CRUZADO:
            raise
        aviso = f"Post cruzado recusado; criando a live só na Página principal. {erro}"
    return criar_live(pagina_id, token, titulo, descricao), aviso


def consultar_pagina(pagina_id, token):
    """Leitura simples, para testar o acesso sem publicar nada."""
    return requisitar("GET", pagina_id, token, fields="id,name")


def consultar_live(live_id, token):
    return requisitar("GET", live_id, token, fields="status,permalink_url")


def consultar_post_cruzado(live_id, token):
    """Lista as Páginas em que a live foi repostada, com o status de cada uma."""
    resposta = requisitar("GET", live_id, token, fields="crossposted_broadcasts{status,from{id,name}}")
    return resposta.get("crossposted_broadcasts", {}).get("data", [])


def encerrar_live(live_id, token, limite=TEMPO_LIMITE):
    return requisitar("POST", live_id, token, limite=limite, end_live_video="true")


def apagar_live(live_id, token):
    return requisitar("DELETE", live_id, token)


def separar_url(url):
    """Divide a URL de envio em servidor e chave, como o OBS exige."""
    servidor, separador, chave = url.partition("/rtmp/")
    if not separador or not chave:
        raise ErroFacebook("A Meta devolveu uma URL de envio em formato inesperado")
    return servidor + separador, chave
