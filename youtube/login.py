"""Login Google para aplicativo de computador (OAuth com retorno em 127.0.0.1 e PKCE).

Referência: https://developers.google.com/identity/protocols/oauth2/native-app

O cliente OAuth e o refresh token ficam na chave "youtube" do config.json. Nada disso
pode aparecer em log, mensagem ou tela: todo segredo é registrado em `registro.proteger`.
"""
import base64
import hashlib
import http.client
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import facebook_api as fb
import registro
import trava

CHAVE = "youtube"
URL_AUTORIZACAO = "https://accounts.google.com/o/oauth2/v2/auth"
URL_TOKEN = "https://oauth2.googleapis.com/token"
ESCOPO = "https://www.googleapis.com/auth/youtube"
PRAZO_DO_LOGIN = 300
TEMPO_LIMITE = 20
FOLGA_DE_VALIDADE = 60
PAGINA = ("<!doctype html><meta charset=utf-8><title>Agendador de Terços</title>"
          "<body style='font-family:sans-serif;margin:3em'><h2>{}</h2>"
          "<p>Feche esta aba e volte ao programa.</p>")


class ErroLogin(Exception):
    """Falha no login, com mensagem para o usuário e sem segredos."""


class LoginCancelado(ErroLogin):
    pass


class SessaoExpirada(ErroLogin):
    """É preciso entrar de novo com o Google."""


def salvo():
    """Dados do YouTube guardados no config.json; vazio se não houver."""
    if not fb.caminho_config().exists():
        return {}
    dados = fb.carregar_config().get(CHAVE)
    dados = dict(dados) if isinstance(dados, dict) else {}
    registro.proteger(dados.get("client_secret"), dados.get("refresh_token"))
    return dados


def guardar(dados):
    registro.proteger(dados.get("client_secret"), dados.get("refresh_token"))
    fb.salvar_config({CHAVE: dados})


def importar_cliente(caminho):
    """Lê o JSON do cliente "App para computador" baixado do Google Cloud.

    Trocar de cliente descarta o login anterior.
    """
    try:
        conteudo = json.loads(trava.ler_texto(caminho).lstrip("\ufeff"))
    except (OSError, ValueError):
        raise ErroLogin("Não consegui ler o arquivo. Escolha o .json baixado do Google "
                        "Cloud.") from None
    if isinstance(conteudo, dict) and "web" in conteudo:
        raise ErroLogin('Este cliente é do tipo "Aplicativo da Web". Crie outro, do tipo '
                        '"App para computador".')
    cliente = conteudo.get("installed") if isinstance(conteudo, dict) else None
    if not (isinstance(cliente, dict) and isinstance(cliente.get("client_id"), str)
            and isinstance(cliente.get("client_secret"), str)
            and cliente["client_id"] and cliente["client_secret"]):
        raise ErroLogin('Este arquivo não é um cliente OAuth do tipo "App para computador" '
                        "com ID e chave secreta.")
    atual = salvo()
    novos = {"client_id": cliente["client_id"], "client_secret": cliente["client_secret"]}
    if atual.get("client_id") == novos["client_id"] and atual.get("refresh_token"):
        novos["refresh_token"] = atual["refresh_token"]
    guardar(novos)


def novo_verificador():
    """(code_verifier, code_challenge) do PKCE com S256."""
    verificador = secrets.token_urlsafe(64)  # 86 caracteres; o permitido é de 43 a 128
    resumo = hashlib.sha256(verificador.encode("ascii")).digest()
    return verificador, base64.urlsafe_b64encode(resumo).rstrip(b"=").decode("ascii")


def pedir_token(parametros, abrir=None):
    """POST no endpoint de token; devolve o JSON da resposta."""
    requisicao = urllib.request.Request(
        URL_TOKEN, data=urllib.parse.urlencode(parametros).encode(), method="POST")
    try:
        with (abrir or urllib.request.urlopen)(requisicao, timeout=TEMPO_LIMITE) as resposta:
            dados = json.loads(resposta.read())
    except urllib.error.HTTPError as erro:
        try:
            codigo = str(json.loads(erro.read())["error"])
        except (OSError, ValueError, KeyError, TypeError):
            codigo = f"HTTP {erro.code}"
        if codigo == "invalid_grant":
            raise SessaoExpirada("A autorização do Google expirou ou foi revogada. Entre "
                                 "novamente com o Google.") from None
        if codigo in ("invalid_client", "unauthorized_client"):
            raise ErroLogin("O Google recusou o cliente OAuth. Importe de novo o arquivo "
                            ".json do cliente.") from None
        raise ErroLogin(f"O Google recusou o login ({registro.ocultar(codigo)}).") from None
    except (OSError, http.client.HTTPException, ValueError):
        raise ErroLogin("Sem conexão com o Google. Verifique a internet.") from None
    if not isinstance(dados, dict) or not dados.get("access_token"):
        raise ErroLogin("O Google devolveu uma resposta inesperada.")
    registro.proteger(dados["access_token"], dados.get("refresh_token"))
    return dados


class _Retorno(ThreadingHTTPServer):
    """Servidor local que recebe uma única resposta do Google."""

    daemon_threads = True
    block_on_close = False

    def __init__(self, estado):
        super().__init__(("127.0.0.1", 0), _Pedido)
        self.estado = estado
        self.resposta = None
        self.chegou = threading.Event()


class _Pedido(BaseHTTPRequestHandler):
    timeout = 10  # conexões abertas pelo navegador e não usadas

    def do_GET(self):
        consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        estado = consulta.get("state", [""])[0]
        # Sem o mesmo "state", o pedido não veio deste login e é ignorado.
        if not secrets.compare_digest(estado.encode(), self.server.estado.encode()):
            self.send_error(400)
            return
        codigo = consulta.get("code", [""])[0]
        erro = consulta.get("error", [""])[0]
        if not (codigo or erro):
            self.send_error(400)
            return
        registro.proteger(codigo)
        texto = "Autorização recebida." if codigo else "A autorização não foi concluída."
        corpo = PAGINA.format(texto).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)
        self.server.resposta = (codigo, erro)
        self.server.chegou.set()

    def log_message(self, formato, *argumentos):
        """O padrão escreveria o endereço, com o código de autorização, no terminal."""


def autorizar(cliente, cancelar, *, navegador=webbrowser.open, prazo=PRAZO_DO_LOGIN,
              abrir=None):
    """Login no navegador do sistema; devolve a resposta do endpoint de token.

    Roda fora da thread da tela; `cancelar` é um `threading.Event`.
    """
    estado = secrets.token_urlsafe(32)
    verificador, desafio = novo_verificador()
    registro.proteger(verificador)
    with _Retorno(estado) as servidor:
        retorno = f"http://127.0.0.1:{servidor.server_address[1]}"
        url = URL_AUTORIZACAO + "?" + urllib.parse.urlencode({
            "client_id": cliente["client_id"], "redirect_uri": retorno,
            "response_type": "code", "scope": ESCOPO, "code_challenge": desafio,
            "code_challenge_method": "S256", "state": estado,
            "access_type": "offline", "prompt": "consent select_account"})
        escuta = threading.Thread(target=servidor.serve_forever, args=(0.1,), daemon=True)
        escuta.start()
        try:
            if not navegador(url):
                raise ErroLogin("Não consegui abrir o navegador deste computador.")
            limite = time.monotonic() + prazo
            while not servidor.chegou.wait(0.1):
                if cancelar.is_set():
                    raise LoginCancelado("Login cancelado.")
                if time.monotonic() > limite:
                    raise ErroLogin("O login demorou demais. Clique em \"Entrar com Google\" "
                                    "para tentar de novo.")
        finally:
            servidor.shutdown()
        codigo, erro = servidor.resposta
    if erro:
        if erro == "access_denied":
            raise ErroLogin("Você não autorizou o acesso no navegador.")
        raise ErroLogin(f"O Google recusou o login ({registro.ocultar(erro)[:80]}).")
    if cancelar.is_set():
        raise LoginCancelado("Login cancelado.")
    dados = pedir_token({
        "client_id": cliente["client_id"], "client_secret": cliente["client_secret"],
        "code": codigo, "code_verifier": verificador, "grant_type": "authorization_code",
        "redirect_uri": retorno}, abrir)
    if ESCOPO not in str(dados.get("scope", ESCOPO)).split():
        raise ErroLogin("Faltou marcar a permissão do YouTube na tela do Google. Entre de "
                        "novo e marque a caixa.")
    if not dados.get("refresh_token"):
        raise ErroLogin("O Google não devolveu a autorização permanente. Tente de novo.")
    return dados


class Sessao:
    """Token de acesso em memória, renovado pelo refresh token. Pode ser usada em threads."""

    def __init__(self, abrir=None, relogio=time.monotonic):
        self._abrir = abrir
        self._relogio = relogio
        self._trava = threading.Lock()
        self._token = ""
        self._validade = 0.0

    def tem_cliente(self):
        return bool(salvo().get("client_id"))

    def conectada(self):
        return bool(salvo().get("refresh_token"))

    def invalidar(self):
        """O token de acesso foi recusado; o próximo uso pede outro."""
        with self._trava:
            self._token, self._validade = "", 0.0

    def entrar(self, cancelar, **opcoes):
        """Login pelo navegador; bloqueia até terminar, falhar ou ser cancelado."""
        cliente = salvo()
        if not cliente.get("client_id"):
            raise ErroLogin("Primeiro importe o arquivo do cliente OAuth.")
        dados = autorizar(cliente, cancelar, abrir=self._abrir, **opcoes)
        with self._trava:
            guardar({**salvo(), "refresh_token": dados["refresh_token"]})
            self._definir(dados)

    def _definir(self, dados):
        self._token = dados["access_token"]
        validade = float(dados.get("expires_in") or 3600)
        self._validade = self._relogio() + validade - FOLGA_DE_VALIDADE

    def token(self):
        """Token de acesso válido; levanta `SessaoExpirada` se for preciso novo login."""
        with self._trava:
            if self._token and self._relogio() < self._validade:
                return self._token
            dados = salvo()
            if not dados.get("refresh_token"):
                raise SessaoExpirada("Entre com o Google para continuar.")
            try:
                resposta = pedir_token({
                    "client_id": dados["client_id"], "client_secret": dados["client_secret"],
                    "refresh_token": dados["refresh_token"], "grant_type": "refresh_token"},
                    self._abrir)
            except SessaoExpirada:
                guardar({k: v for k, v in dados.items() if k != "refresh_token"})
                raise
            self._definir(resposta)
            return self._token
