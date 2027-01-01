"""Aba "Programar transmissão": lógica, API e login simulados, publicação e telas.

Nenhum teste acessa o Google: o HTTP é falso, e o login usa só o servidor em 127.0.0.1.
"""
import http.client
import io
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import caminhos
import configuracao
import facebook_api as fb
import registro
from youtube import login, miniatura, publicacao, regras
from youtube.api import ClienteYouTube, ErroYouTube

logging.getLogger().addHandler(logging.NullHandler())
CLIENTE = {"client_id": "123.apps.googleusercontent.com",
           "client_secret": "GOCSPX-segredo-do-cliente"}
REFRESH = "1//0refresh-secreto-abcdefgh"
ACESSO = "ya29.acesso-secreto-abcdefgh"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000005000000 02d0".replace(" ", ""))


def modelo(**campos):
    return regras.validar_modelo(
        {"versao": 1, "nome": "TERÇO", "tituloTemplate": "{NOME} - {DATA} - {HORA}",
         **campos})[0]


class Pasta(unittest.TestCase):
    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.raiz = Path(temporaria.name)
        ambiente = patch.dict(os.environ, {"APPDATA": str(self.raiz / "appdata"),
                                           "LOCALAPPDATA": str(self.raiz / "local")})
        ambiente.start()
        self.addCleanup(ambiente.stop)


# ---------------------------------------------------------------- lógica (core.test.js)

class TesteRegras(unittest.TestCase):
    def test_hora_no_titulo(self):
        for hora, texto in (("15:00", "15H"), ("15:30", "15H30"), ("08:05", "8H05"),
                            ("25:00", "")):
            self.assertEqual(regras.formatar_hora_titulo(hora), texto)

    def test_placeholders(self):
        self.assertEqual(
            regras.resolver_placeholders(
                "{NOME} - {DATA} - {HORA} - PARÓQUIA ESPÍRITO SANTO", "TERÇO DA MISERICÓRDIA",
                "2026-11-16", "15:00"),
            "TERÇO DA MISERICÓRDIA - 16/11/2026 - 15H - PARÓQUIA ESPÍRITO SANTO")
        self.assertEqual(regras.resolver_placeholders("{nome} {Hora}", r"A$&\1",
                                                      "2026-01-01", "18:30"), r"A$&\1 18H30")

    def test_grade(self):
        grade = regras.gerar_grade("2026-11-16", "2026-11-22", [1, 3, 0], "15:00")
        self.assertEqual([d for d, _ in grade], ["2026-11-16", "2026-11-18", "2026-11-22"])
        virada = regras.gerar_grade("2026-12-30", "2027-01-02", range(7), "08:00")
        self.assertEqual([d for d, _ in virada],
                         ["2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02"])
        self.assertEqual(regras.gerar_grade("2026-11-20", "2026-11-10", [1], "10:00"), [])
        self.assertEqual(regras.gerar_grade("2026-11-10", "2026-11-20", [], "10:00"), [])
        self.assertEqual(len(regras.validar_periodo("", "", [], "")), 4)
        self.assertIsNone(regras.ler_data("2026-02-30"))
        self.assertIsNotNone(regras.ler_data("2028-02-29"))

    def test_titulo_e_descricao(self):
        self.assertEqual(regras.validar_titulo("Ok"), [])
        self.assertEqual(len(regras.validar_titulo("   ")), 1)
        self.assertEqual(regras.validar_titulo("a" * 100), [])
        self.assertEqual(len(regras.validar_titulo("a" * 101)), 1)
        self.assertEqual(len(regras.validar_titulo("a <b> c")), 1)
        self.assertEqual(len(regras.validar_titulo("🙏" * 51)), 1)  # conta 2, como o navegador
        self.assertEqual(regras.tamanho_bytes("ç"), 2)
        for texto, erros in (("a" * 5000, 0), ("a" * 5001, 1), ("ç" * 2501, 1),
                             ("ç" * 2500, 0), ("x > y", 1)):
            self.assertEqual(len(regras.validar_descricao(texto)), erros, texto[:10])

    @unittest.skipUnless(hasattr(time, "tzset"), "sem tzset")
    def test_utc_e_futuro(self):
        anterior = os.environ.get("TZ")
        os.environ["TZ"] = "America/Sao_Paulo"
        time.tzset()

        def restaurar():
            os.environ.pop("TZ") if anterior is None else os.environ.update(TZ=anterior)
            time.tzset()

        self.addCleanup(restaurar)
        self.assertEqual(regras.para_utc_iso("2026-11-16", "15:00"),
                         "2026-11-16T18:00:00.000Z")
        self.assertEqual(regras.para_utc_iso("2026-11-16", "22:30"),
                         "2026-11-17T01:30:00.000Z")
        self.assertIsNone(regras.para_utc_iso("2026-11-16", "99:00"))
        agora = datetime(2026, 11, 16, 12, tzinfo=timezone.utc)
        self.assertEqual(regras.validar_live("Teste", "2026-11-16", "15:00", "d", agora), [])
        self.assertEqual(len(regras.validar_live("Teste", "2026-11-16", "08:00", "d", agora)), 1)

    def test_chave_da_live(self):
        self.assertEqual(regras.chave_live(" A ", "2026-11-16T18:00:00Z"),
                         regras.chave_live("A", "2026-11-16T18:00:00.000Z"))

    def test_modelo_padroes_e_erros(self):
        minimo = modelo()
        self.assertEqual((minimo["categoriaId"], minimo["privacidade"], minimo["miniatura"],
                          minimo["nomeStream"], minimo["playlists"],
                          minimo["playlistsCronologicas"]), ("29", "public", None, "", [], []))
        self.assertEqual([minimo[c] for c in regras.PADROES_TRANSMISSAO],
                         [True, True, True, False])
        nada, erros = regras.validar_modelo({"versao": 2, "nome": "", "privacidade": "x",
                                             "horarioSugerido": "7h", "categoriaId": "abc"})
        self.assertIsNone(nada)
        for campo in ("versao", "nome", "tituloTemplate", "privacidade", "horarioSugerido",
                      "categoriaId"):
            self.assertTrue(any(campo in e for e in erros), campo)
        self.assertIsNone(regras.validar_modelo([])[0])
        for invalido in ({"playlists": "A"}, {"playlists": ["A", 3]}, {"playlists": ["  "]},
                         {"nomeStream": 5}, {"versao": True}, {"descricao": None},
                         *({c: "false"} for c in regras.PADROES_TRANSMISSAO)):
            self.assertIsNone(modelo(**invalido), invalido)
        invertido = {"inicioAutomatico": False, "interrupcaoAutomatica": False, "dvr": False,
                     "video360": True}
        self.assertEqual({c: modelo(**invertido)[c] for c in invertido}, invertido)
        self.assertEqual(modelo(nomeStream=" Chave ")["nomeStream"], "Chave")
        self.assertEqual(modelo(playlists=["A", "B"])["playlists"], ["A", "B"])

    def test_modelo_miniatura(self):
        def com(tipo, dados):
            return modelo(miniatura={"mimeType": tipo, "dadosBase64": dados})

        self.assertIsNotNone(com("image/png", "iVBORw0KGgo="))
        self.assertIsNone(com("image/gif", "AAAA"))
        self.assertIsNone(com("image/png", "@@@"))
        grande = "A" * (regras.LIMITE_MINIATURA_BYTES * 4 // 3 + 8)
        self.assertIsNone(com("image/png", grande))
        self.assertEqual(regras.tamanho_bytes_base64("TWFu"), 3)
        self.assertEqual(regras.tamanho_bytes_base64("TWE="), 2)

    def test_playlists_e_streams(self):
        self.assertEqual(regras.normalizar_nome("  Terço   da  Misericórdia"),
                         "terco da misericordia")
        canal = [{"id": "1", "snippet": {"title": "Webrádio"}},
                 {"id": "2", "snippet": {"title": "Terço da Misericórdia "}}]
        self.assertEqual(regras.encontrar_playlist("WEBRÁDIO", canal)["id"], "1")
        self.assertEqual(regras.encontrar_playlist("terco  da misericordia", canal)["id"], "2")
        self.assertIsNone(regras.encontrar_playlist("Outra", canal))
        self.assertEqual(regras.analisar_lista_playlists("WEBRÁDIO, Terço\n\n webradio ,  "),
                         ["WEBRÁDIO", "Terço"])
        self.assertEqual(regras.analisar_lista_playlists(""), [])
        streams = [{"id": str(n), "snippet": {"title": t}} for n, t in enumerate(
            ("Terço da Misericórdia", "Webrádio", "WEBRÁDIO", "Dupla", "Dupla"), 1)]

        def achar(nome):
            stream, ambiguo = regras.encontrar_stream(nome, streams)
            return stream and stream["id"], ambiguo

        self.assertEqual(achar("TERCO DA  MISERICORDIA"), ("1", False))
        self.assertEqual(achar("WEBRÁDIO"), ("3", False))
        self.assertEqual(achar("webradio"), (None, True))
        self.assertEqual(achar("Dupla"), (None, True))
        self.assertEqual(achar("Outra"), (None, False))
        self.assertEqual(achar(""), (None, False))

    def test_cronologicas(self):
        base = {"playlists": ["WEBRÁDIO", "Site"]}
        self.assertEqual(modelo(**base)["playlistsCronologicas"], ["Site"])
        self.assertEqual(modelo(**base, playlistsCronologicas=[])["playlistsCronologicas"], [])
        self.assertEqual(modelo(**base, playlistsCronologicas=["webradio"])
                         ["playlistsCronologicas"], ["WEBRÁDIO"])
        self.assertIsNone(modelo(playlistsCronologicas=["SITE"]))
        self.assertIsNone(modelo(playlists=["SITE"], playlistsCronologicas="SITE"))
        self.assertIsNone(modelo(playlists=5, playlistsCronologicas=["SITE"]))

    def test_posicao_cronologica(self):
        itens = [{"inicioISO": i} for i in
                 ("2026-12-28T18:00:00Z", None, "2026-12-29T18:00:00Z")]
        for inicio, posicao in (("2026-12-28T10:00:00Z", 0), ("2026-12-28T21:00:00.000Z", 2),
                                ("2026-12-29T18:00:00Z", 3)):
            self.assertEqual(regras.posicao_cronologica(itens, inicio), posicao)
        self.assertEqual(regras.posicao_cronologica([], "2026-12-29T18:00:00Z"), 0)

    def test_planejar_ordem(self):
        def item(nome, hora):
            return {"id": nome, "inicioISO": None if hora is None else
                    f"2026-01-01T{hora:02d}:00:00Z"}

        def ids(lista):
            return "".join(i["id"] for i in lista)

        def aplicar(itens, movimentos):
            lista = list(itens)
            for movido, posicao in movimentos:
                lista.remove(movido)
                lista.insert(posicao, movido)
            return lista

        for ordem in permutations([item(n, h) for h, n in enumerate("abcde", 1)]):
            ordenados, movimentos = regras.planejar_ordem_cronologica(ordem)
            self.assertEqual(ids(ordenados), "abcde")
            self.assertEqual(ids(aplicar(ordem, movimentos)), "abcde")
        casos = [item("e", 5), item("a", 1), item("b", 2), item("c", 3)]
        self.assertEqual(len(regras.planejar_ordem_cronologica(casos)[1]), 1)
        self.assertEqual(regras.planejar_ordem_cronologica(
            [item("a", 1), item("x", None), item("b", 1)])[1], [])
        self.assertEqual(ids(regras.planejar_ordem_cronologica(
            [item("b", 2), item("x", None), item("a", 1)])[0]), "abx")
        self.assertEqual(regras.planejar_ordem_cronologica([]), ([], []))

    def test_nome_de_arquivo_e_bom(self):
        self.assertEqual(regras.nome_de_arquivo("TERÇO DA MISERICÓRDIA"),
                         "terco-da-misericordia.json")
        self.assertEqual(regras.nome_de_arquivo("!!!"), "template.json")


# ---------------------------------------------------------------------------- HTTP

class Resposta(io.BytesIO):
    pass


def erro_http(codigo, motivo="", mensagem="detalhe", corpo=None):
    corpo = corpo if corpo is not None else {
        "error": {"message": mensagem, "errors": [{"reason": motivo}]}}
    return urllib.error.HTTPError("https://x", codigo, "erro", {},
                                  io.BytesIO(json.dumps(corpo).encode()))


class Rede:
    """urlopen falso: devolve as respostas na ordem e guarda os pedidos."""

    def __init__(self, *respostas):
        self.respostas, self.pedidos = list(respostas), []

    def __call__(self, requisicao, timeout):
        self.pedidos.append(requisicao)
        resposta = self.respostas.pop(0)
        if isinstance(resposta, BaseException):
            raise resposta
        return Resposta(json.dumps(resposta).encode())


class SessaoFalsa:
    def __init__(self):
        self.numero, self.invalidacoes = 1, 0

    def token(self):
        return f"token-{self.numero}"

    def invalidar(self):
        self.numero += 1
        self.invalidacoes += 1


class TesteCliente(unittest.TestCase):
    def cliente(self, *respostas):
        self.rede, self.sessao = Rede(*respostas), SessaoFalsa()
        return ClienteYouTube(self.sessao, self.rede)

    def consulta(self, numero):
        url = self.rede.pedidos[numero].full_url
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))

    def test_paginacao(self):
        cliente = self.cliente({"items": [1], "nextPageToken": "p2"}, {"items": [2]})
        self.assertEqual(cliente.listar_broadcasts_agendados(), [1, 2])
        self.assertEqual(self.consulta(0), {"part": "id,snippet", "maxResults": "50",
                                            "broadcastStatus": "upcoming"})
        self.assertEqual(self.consulta(1)["pageToken"], "p2")

    def test_401_renova_e_repete_uma_vez(self):
        cliente = self.cliente(erro_http(401), {"items": []})
        cliente.listar_playlists()
        self.assertEqual(self.sessao.invalidacoes, 1)
        self.assertEqual(self.rede.pedidos[1].get_header("Authorization"), "Bearer token-2")
        cliente = self.cliente(erro_http(401), erro_http(401))
        with self.assertRaises(login.SessaoExpirada):
            cliente.listar_playlists()

    def test_erros_amigaveis(self):
        with self.assertRaises(ErroYouTube) as contexto:
            self.cliente(erro_http(403, "quotaExceeded")).listar_playlists()
        self.assertEqual(contexto.exception.motivo, "quotaExceeded")
        self.assertIn("Cota diária", str(contexto.exception))
        with self.assertRaises(ErroYouTube) as contexto:
            self.cliente(erro_http(400, "outro", f"token {ACESSO}")).listar_playlists()
        self.assertNotIn("acesso-secreto", str(contexto.exception))
        with self.assertRaises(ErroYouTube) as contexto:
            self.cliente(urllib.error.URLError("x")).listar_playlists()
        self.assertEqual(contexto.exception.motivo, "rede")

    def test_inserir_e_streams_sem_o_codigo_secreto(self):
        cliente = self.cliente({"id": "B1"})
        cliente.inserir_broadcast("T", "2027-01-01T18:00:00.000Z", modelo(video360=True))
        corpo = json.loads(self.rede.pedidos[0].data)
        self.assertEqual(corpo["snippet"]["scheduledStartTime"], "2027-01-01T18:00:00.000Z")
        self.assertEqual(corpo["status"], {"privacyStatus": "public",
                                           "selfDeclaredMadeForKids": False})
        self.assertEqual(corpo["contentDetails"], {
            "enableAutoStart": True, "enableAutoStop": True, "enableDvr": True,
            "projection": "360"})
        cliente = self.cliente({"items": [{"id": "s1", "snippet": {"title": "Chave"}, "cdn": {
            "resolution": "1080p", "ingestionInfo": {"streamName": "abcd-wxyz-secreta"}}}]})
        streams = cliente.listar_streams()
        self.assertNotIn("secreta", json.dumps(streams))
        self.assertNotIn("secreta", registro.ocultar("chave abcd-wxyz-secreta"))

    def test_itens_com_horario_em_lotes_de_50(self):
        itens = [{"id": f"i{n}", "snippet": {"title": "t", "resourceId": {"videoId": f"v{n}"}}}
                 for n in range(51)]
        cliente = self.cliente(
            {"items": itens},
            {"items": [{"id": "v0", "liveStreamingDetails": {"scheduledStartTime": "X"}}]},
            {"items": [{"id": "v50"}]})
        lidos = cliente.listar_itens_com_horario("PL")
        self.assertEqual(len(self.consulta(1)["id"].split(",")), 50)
        self.assertEqual([lidos[0]["inicioISO"], lidos[50]["inicioISO"]], ["X", None])


# --------------------------------------------------------------------------- login

def visitar(url, **trocas):
    """Faz o papel do navegador: volta ao 127.0.0.1 com a resposta do Google."""
    pedido = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    parametros = {"state": pedido["state"], "code": "codigo-de-autorizacao", **trocas}
    porta = urllib.parse.urlsplit(pedido["redirect_uri"]).port
    conexao = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
    conexao.request("GET", "/?" + urllib.parse.urlencode(
        {k: v for k, v in parametros.items() if v is not None}))
    status = conexao.getresponse().status
    conexao.close()
    return status


TOKENS = {"access_token": ACESSO, "refresh_token": REFRESH, "expires_in": 3600,
          "scope": login.ESCOPO}


class TesteLogin(Pasta):
    def test_fluxo_completo_com_pkce_e_state(self):
        rede, vistos = Rede(TOKENS), {}

        def navegador(url):
            vistos.update(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            self.assertEqual(visitar(url, state="errado"), 400)  # ignorado
            self.assertEqual(visitar(url, state=None), 400)
            self.assertEqual(visitar(url), 200)
            return True

        login.guardar(CLIENTE)
        sessao = login.Sessao(rede)
        sessao.entrar(threading.Event(), navegador=navegador)
        self.assertEqual(vistos["scope"], "https://www.googleapis.com/auth/youtube")
        self.assertEqual(vistos["code_challenge_method"], "S256")
        self.assertTrue(vistos["redirect_uri"].startswith("http://127.0.0.1:"))
        self.assertEqual(len(rede.pedidos), 1)
        enviado = dict(urllib.parse.parse_qsl(rede.pedidos[0].data.decode()))
        self.assertEqual(enviado["grant_type"], "authorization_code")
        self.assertEqual(enviado["redirect_uri"], vistos["redirect_uri"])
        import base64
        import hashlib
        resumo = hashlib.sha256(enviado["code_verifier"].encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(resumo).rstrip(b"=").decode(),
                         vistos["code_challenge"])
        self.assertEqual(sessao.token(), ACESSO)
        self.assertEqual(fb.carregar_config()["youtube"]["refresh_token"], REFRESH)

    def test_state_errado_nunca_troca_o_codigo(self):
        rede = Rede()

        def navegador(url):
            self.assertEqual(visitar(url, state="errado"), 400)
            return True

        with self.assertRaisesRegex(login.ErroLogin, "demorou"):
            login.autorizar(CLIENTE, threading.Event(), navegador=navegador, prazo=0.3,
                            abrir=rede)
        self.assertEqual(rede.pedidos, [])

    def test_cancelamento_recusa_e_navegador(self):
        cancelar = threading.Event()
        threading.Timer(0.3, cancelar.set).start()
        inicio = time.monotonic()
        with self.assertRaises(login.LoginCancelado):
            login.autorizar(CLIENTE, cancelar, navegador=lambda _: True)
        self.assertLess(time.monotonic() - inicio, 3)
        with self.assertRaisesRegex(login.ErroLogin, "não autorizou"):
            login.autorizar(CLIENTE, threading.Event(), abrir=Rede(), navegador=lambda url:
                            visitar(url, code=None, error="access_denied") == 200)
        with self.assertRaisesRegex(login.ErroLogin, "navegador"):
            login.autorizar(CLIENTE, threading.Event(), navegador=lambda _: False)
        with self.assertRaisesRegex(login.ErroLogin, "permissão"):
            login.autorizar(CLIENTE, threading.Event(), navegador=visitar,
                            abrir=Rede({**TOKENS, "scope": "email"}))

    def test_renovacao_e_invalid_grant(self):
        agora = [0.0]
        rede = Rede({"access_token": "a1", "expires_in": 3600},
                    {"access_token": "a2", "expires_in": 3600},
                    erro_http(400, corpo={"error": "invalid_grant"}))
        login.guardar({**CLIENTE, "refresh_token": REFRESH})
        sessao = login.Sessao(rede, lambda: agora[0])
        self.assertEqual([sessao.token(), sessao.token()], ["a1", "a1"])
        agora[0] = 3600
        self.assertEqual(sessao.token(), "a2")
        sessao.invalidar()
        with self.assertRaises(login.SessaoExpirada):
            sessao.token()
        self.assertFalse(sessao.conectada())
        self.assertTrue(sessao.tem_cliente())
        with self.assertRaises(login.SessaoExpirada):
            sessao.token()
        self.assertEqual(len(rede.pedidos), 3)

    def test_sem_rede_nao_apaga_o_login(self):
        login.guardar({**CLIENTE, "refresh_token": REFRESH})
        with self.assertRaises(login.ErroLogin) as contexto:
            login.Sessao(Rede(urllib.error.URLError("x"))).token()
        self.assertNotIsInstance(contexto.exception, login.SessaoExpirada)
        self.assertTrue(login.Sessao().conectada())

    def test_importar_cliente_e_preservar_config(self):
        fb.salvar_config({"pagina_id": "1", "token_pagina": "t"})
        configuracao.gravar(configuracao.Config(pasta_videos="v"))
        arquivo = self.raiz / "client_secret.json"
        arquivo.write_text(json.dumps({"installed": CLIENTE}), encoding="utf-8")
        login.importar_cliente(arquivo)
        login.guardar({**login.salvo(), "refresh_token": REFRESH})
        configuracao.gravar(configuracao.Config(pasta_videos="w"))  # "Salvar" da tela
        salvo = fb.carregar_config()
        self.assertEqual((salvo["pagina_id"], salvo["agendador"]["pasta_videos"],
                          salvo["youtube"]["refresh_token"]), ("1", "w", REFRESH))
        login.importar_cliente(arquivo)  # o mesmo cliente mantém o login
        self.assertEqual(login.salvo()["refresh_token"], REFRESH)
        arquivo.write_text(json.dumps({"installed": {**CLIENTE, "client_id": "outro"}}))
        login.importar_cliente(arquivo)
        self.assertNotIn("refresh_token", login.salvo())
        for conteudo in ('{"web": {}}', "[]", "{ruim", '{"installed": {"client_id": "x"}}'):
            arquivo.write_text(conteudo)
            with self.assertRaises(login.ErroLogin):
                login.importar_cliente(arquivo)

    def test_segredos_fora_do_log_e_das_mensagens(self):
        login.guardar({**CLIENTE, "refresh_token": REFRESH})
        linha = registro.ocultar(
            f"erro {CLIENTE['client_secret']} {REFRESH} {ACESSO} Bearer abcdefghijkl "
            "code=4/0Abc&code_verifier=zzz refresh_token=1//xyz "
            '{"access_token": "solto", "client_secret": "outro"} ya29.novo-token GOCSPX-novo')
        for segredo in ("segredo-do-cliente", "refresh-secreto", "acesso-secreto",
                        "abcdefghijkl", "4/0Abc", "zzz", "xyz", "solto", "outro", "novo"):
            self.assertNotIn(segredo, linha)
        with self.assertRaises(login.ErroLogin) as contexto:
            login.pedir_token({}, Rede(erro_http(400, corpo={"error": CLIENTE[
                "client_secret"]})))
        self.assertNotIn("segredo-do-cliente", str(contexto.exception))


# ---------------------------------------------------------------------- publicação

class Canal:
    """ClienteYouTube falso, com playlists em memória."""

    def __init__(self):
        self.chamadas, self.falhas, self.agendadas = [], {}, []
        self.playlists = {"PL1": ("SITE", []), "PL2": ("WEBRÁDIO", [])}
        self.horarios, self.criadas = {}, 0
        self.streams = [{"id": "s1", "snippet": {"title": "Chave"}, "cdn": {}, "status": {}}]
        self.categorias = [{"id": "29", "snippet": {"title": "ONGs", "assignable": True}}]

    def _chamar(self, nome, *argumentos):
        self.chamadas.append((nome, *argumentos))
        fila = self.falhas.get(nome)
        if fila:
            falha = fila.pop(0)
            if falha:
                raise falha

    def nomes(self, nome):
        return [c for c in self.chamadas if c[0] == nome]

    def listar_streams(self):
        self._chamar("streams")
        return self.streams

    def listar_broadcasts_agendados(self):
        self._chamar("agendadas")
        return self.agendadas

    def listar_playlists(self):
        self._chamar("playlists")
        return [{"id": i, "snippet": {"title": t}} for i, (t, _) in self.playlists.items()]

    def listar_categorias(self, regiao):
        self._chamar("categorias")
        return self.categorias

    def inserir_broadcast(self, titulo, inicio, dados):
        self._chamar("inserir", titulo, inicio)
        self.criadas += 1
        self.horarios[f"B{self.criadas}"] = inicio
        return {"id": f"B{self.criadas}"}

    def vincular_stream(self, live, stream):
        self._chamar("vincular", live, stream)

    def definir_miniatura(self, live, conteudo, tipo):
        self._chamar("miniatura", live, tipo)

    def adicionar_a_playlist(self, lista, video, posicao=None):
        self._chamar("adicionar", lista, video, posicao)
        itens = self.playlists[lista][1]
        itens.append(video)  # como o YouTube, às vezes ignora a posição pedida

    def mover_item_da_playlist(self, item, lista, video, posicao):
        self._chamar("mover", lista, video, posicao)
        itens = self.playlists[lista][1]
        itens.remove(video)
        itens.insert(posicao, video)

    def listar_itens_com_horario(self, lista):
        self._chamar("itens", lista)
        return [{"id": f"item-{v}", "videoId": v, "titulo": v, "inicioISO": self.horarios.get(v)}
                for v in self.playlists[lista][1]]


class EventosFalsos:
    def __init__(self):
        self.linhas, self.perguntas, self.logins, self.resposta = [], [], 0, True
        self.cancelar_apos = None

    def log(self, texto, tipo="info"):
        self.linhas.append(texto)

    def mudou(self, live):
        pass

    def progresso(self, feitos, total):
        self.ultimo = (feitos, total)

    def confirmar(self, pergunta):
        self.perguntas.append(pergunta)
        return self.resposta

    def aguardar_login(self):
        self.logins += 1

    def pausa(self, segundos):
        pass


AMANHA = (datetime.now() + timedelta(days=1)).date().isoformat()


def programa(horario="15:00", **campos):
    p = publicacao.Programa("m.json", modelo(**campos), AMANHA, AMANHA, set(range(7)), horario)
    p.stream_id = "s1"
    return p


class TestePublicacao(unittest.TestCase):
    def setUp(self):
        self.canal, self.eventos = Canal(), EventosFalsos()
        self.publicador = publicacao.Publicador(self.canal, self.eventos)

    def publicar(self, lives, filtro=publicacao.pendentes_selecionadas, etapa=""):
        return self.publicador.executar(lives, [i for i in lives if filtro(i)], etapa)

    def lives(self, *programas):
        lives, problemas = publicacao.gerar_lives(programas)
        self.assertEqual(problemas, [])
        return lives

    def test_fluxo_completo_e_ordem_cronologica(self):
        self.canal.horarios["velho"] = "2099-01-01T00:00:00Z"
        self.canal.playlists["PL1"][1].append("velho")
        lives = self.lives(programa(playlists=["SITE", "WEBRÁDIO"], miniatura={
            "mimeType": "image/png", "dadosBase64": "iVBORw0KGgo="}), programa("18:00"))
        texto, tipo = self.publicar(lives)
        self.assertEqual(tipo, "ok", self.eventos.linhas)
        self.assertEqual([i.status for i in lives], ["ok", "ok"])
        self.assertIn("2 criada(s)", texto)
        self.assertEqual(self.canal.playlists["PL1"][1], ["B1", "velho"])  # movida
        self.assertEqual(self.canal.playlists["PL2"][1], ["B1"])
        self.assertEqual(self.eventos.ultimo, (2, 2))

    def test_duplicada(self):
        lives = self.lives(programa())
        self.canal.agendadas = [{"snippet": {
            "title": lives[0].titulo,
            "scheduledStartTime": regras.para_utc_iso(AMANHA, "15:00").replace(".000", "")}}]
        self.publicar(lives)
        self.assertEqual(lives[0].status, publicacao.JA_EXISTE)
        self.assertEqual(self.canal.nomes("inserir"), [])

    def test_falha_parcial_e_retomada_sem_recriar(self):
        lives = self.lives(programa(), programa("18:00"))
        self.canal.falhas["vincular"] = [ErroYouTube(403, "forbidden")]
        _, tipo = self.publicar(lives)
        self.assertEqual(tipo, "aviso")
        self.assertEqual([i.status for i in lives], ["falhou", "ok"])
        self.assertEqual(lives[0].broadcast_id, "B1")
        self.publicar(lives, lambda i: i.status in publicacao.FALHAS)
        self.assertEqual(lives[0].status, "ok")
        self.assertEqual(len(self.canal.nomes("inserir")), 2)  # nenhuma live recriada

    def test_repetir_so_miniatura_e_so_playlists(self):
        lives = self.lives(programa(playlists=["WEBRÁDIO"], miniatura={
            "mimeType": "image/png", "dadosBase64": "iVBORw0KGgo="}))
        self.canal.falhas = {"miniatura": [ErroYouTube(400, "invalidImage")],
                             "adicionar": [ErroYouTube(403, "forbidden")]}
        self.publicar(lives)
        self.assertEqual(lives[0].status, publicacao.MINIATURA_FALHOU)
        self.assertIn("WEBRÁDIO", lives[0].mensagem)
        self.publicar(lives, lambda i: i.status == publicacao.MINIATURA_FALHOU, "miniatura")
        self.assertEqual(lives[0].status, publicacao.PLAYLIST_FALHOU)
        self.publicar(lives, publicacao.com_playlist_pendente, "playlists")
        self.assertEqual(lives[0].status, publicacao.OK)
        self.assertEqual([len(self.canal.nomes(n)) for n in
                          ("inserir", "vincular", "miniatura", "adicionar")], [1, 1, 2, 2])

    def test_sessao_expirada_espera_login_e_continua(self):
        lives = self.lives(programa())
        self.canal.falhas["vincular"] = [login.SessaoExpirada("x")]
        self.publicar(lives)
        self.assertEqual((lives[0].status, self.eventos.logins), ("ok", 1))
        self.assertEqual(len(self.canal.nomes("inserir")), 1)
        self.assertEqual(len(self.canal.nomes("vincular")), 2)

    def test_playlist_ausente_e_categoria_pedem_confirmacao(self):
        lives = self.lives(programa(playlists=["Inexistente"], categoriaId="1"))
        self.eventos.resposta = False
        _, tipo = self.publicar(lives)
        self.assertEqual((tipo, self.canal.nomes("inserir")), ("aviso", []))
        self.eventos.resposta = True
        self.publicar(lives)
        self.assertEqual(lives[0].status, publicacao.PLAYLIST_FALHOU)
        self.assertEqual(len(self.eventos.perguntas), 3)  # playlists; playlists e categoria

    def test_sem_ordem_manual_e_posicao_nao_confirmada(self):
        lives = self.lives(programa(playlists=["SITE"]), programa("18:00", playlists=["SITE"]))
        self.canal.falhas["adicionar"] = [ErroYouTube(400, "manualSortRequired")]
        self.publicar(lives)
        self.assertEqual(self.canal.playlists["PL1"][1], ["B1", "B2"])
        self.assertIsNone(self.canal.nomes("adicionar")[-1][3])
        self.setUp()
        lives = self.lives(programa(playlists=["SITE"]))
        self.canal.falhas["itens"] = [None] + [ErroYouTube(500, "x")]
        self.publicar(lives)
        self.assertEqual(lives[0].status, publicacao.OK)
        self.assertEqual(len(self.canal.nomes("adicionar")), 1)

    def test_erro_geral_interrompe(self):
        lives = self.lives(programa())
        self.canal.falhas["agendadas"] = [ErroYouTube(403, "quotaExceeded")]
        texto, tipo = self.publicar(lives)
        self.assertEqual(tipo, "erro")
        self.assertIn("Cota", texto)
        self.assertEqual(self.canal.nomes("inserir"), [])

    def test_cancelamento_para_antes_da_proxima_chamada(self):
        lives = self.lives(programa())

        def pausa(_):
            if self.canal.nomes("inserir"):
                raise publicacao.Cancelado

        self.eventos.pausa = pausa
        with self.assertRaises(publicacao.Cancelado):
            self.publicar(lives)
        self.assertEqual(self.canal.nomes("vincular"), [])

    def test_validar_antes_e_edicao(self):
        p = programa()
        p.stream_id = ""
        live = self.lives(p)[0]
        self.assertIn("chave", publicacao.validar_antes([live])[0])
        self.assertIn("Nenhuma", publicacao.validar_antes([])[0])
        live.mudar_hora("16:30")
        self.assertIn("16H30", live.titulo)
        live.titulo, live.titulo_editado = "Meu título", True
        live.mudar_hora("17:00")
        self.assertEqual(live.titulo, "Meu título")
        publicacao.associar_streams([p], [{"id": "z", "snippet": {"title": "Outra"}}])
        self.assertEqual(p.stream_id, "")
        self.assertIn("não define", publicacao.aviso_do_stream(p, []))

    def test_organizar(self):
        self.canal.horarios = {"a": "2027-01-01T10:00:00Z", "b": "2027-01-02T10:00:00Z"}
        self.canal.playlists["PL1"][1].extend(["b", "a"])
        organizador = publicacao.Organizador(self.canal, self.eventos)
        analise = organizador.analisar("PL1")
        self.assertEqual(len(analise.movimentos), 1)
        final, texto, tipo = organizador.aplicar(analise, lambda _: None)
        self.assertEqual((tipo, self.canal.playlists["PL1"][1]), ("ok", ["a", "b"]))
        self.canal.playlists["PL1"][1].reverse()
        nova, texto, tipo = organizador.aplicar(final, lambda _: None)
        self.assertIn("mudou", texto)
        self.canal.falhas["mover"] = [ErroYouTube(400, "manualSortRequired")]
        nada, texto, tipo = organizador.aplicar(nova, lambda _: None)
        self.assertEqual((nada, tipo), (None, "erro"))


# ------------------------------------------------------------------------ miniatura

class TesteMiniatura(Pasta):
    def gravar(self, nome, conteudo):
        (self.raiz / nome).write_bytes(conteudo)
        return self.raiz / nome

    def test_pequena_vai_como_esta_sem_ffmpeg(self):
        dados, avisos = miniatura.preparar(self.gravar("a.png", PNG), "")
        self.assertEqual((dados["mimeType"], avisos), ("image/png", []))
        _, avisos = miniatura.preparar(
            self.gravar("b.png", PNG[:16] + b"\0\0\x02\x80\0\0\x02\x80"), "")
        self.assertEqual(len(avisos), 2)

    def test_recusa_sem_ffmpeg(self):
        for nome, conteudo in (("g.png", PNG + bytes(regras.LIMITE_MINIATURA_BYTES)),
                               ("w.webp", b"RIFFxxxxWEBP")):
            with self.assertRaisesRegex(miniatura.ErroImagem, "ffmpeg"):
                miniatura.preparar(self.gravar(nome, conteudo), "")

    def test_ffmpeg_real_reduz_imagem_grande(self):
        ffmpeg = os.environ.get("FFMPEG_DE_TESTE") or configuracao.localizar_ffmpeg(
            configuracao.Config())
        if not ffmpeg:
            self.skipTest("sem ffmpeg")
        import processos
        origem = self.raiz / "ruido.png"
        processos.capturar([ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                            "nullsrc=s=2400x1350,geq=random(1)*255:128:128",
                            "-frames:v", "1", str(origem)], 60)
        self.assertGreater(origem.stat().st_size, regras.LIMITE_MINIATURA_BYTES)
        dados, avisos = miniatura.preparar(origem, ffmpeg)
        self.assertEqual(dados["mimeType"], "image/jpeg")
        self.assertIsNotNone(modelo(miniatura=dados))
        import base64
        _, largura, altura = miniatura.dimensoes(base64.b64decode(dados["dadosBase64"]))
        self.assertLessEqual(largura, 1920)
        self.assertAlmostEqual(largura / altura, 16 / 9, places=1)
        self.assertIn("redimensionada", avisos[-1])
        self.assertTrue(miniatura.previa(dados, ffmpeg, 240).startswith(b"\x89PNG"))


# ----------------------------------------------------------------------------- telas

def ha_tela():
    try:
        import tkinter
        tkinter.Tk().destroy()
    except Exception:
        return False
    return True


@unittest.skipUnless(ha_tela(), "sem tela para o tkinter")
class TesteTelas(Pasta):
    def setUp(self):
        super().setUp()
        import tkinter

        import agenda
        import painel
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_agendador import MotorFalso
        self.painel = painel
        self.agenda = agenda.Agenda(self.raiz / "agenda.db")
        self.addCleanup(self.agenda.fechar)
        configuracao.gravar(configuracao.Config(pasta_videos=str(self.raiz)))
        login.guardar({**CLIENTE, "refresh_token": REFRESH})
        self.raiz_tk = tkinter.Tk()
        self.addCleanup(self.raiz_tk.destroy)
        self.motor = MotorFalso()
        self.p = painel.Painel(self.raiz_tk, self.agenda, self.motor)
        self.p.perguntando = True
        self.aba = self.p.aba_youtube
        self.canal = Canal()
        self.aba.cliente = self.canal
        self.addCleanup(self.aba.encerrar)

    def esperar(self, condicao, segundos=5):
        limite = time.monotonic() + segundos
        while time.monotonic() < limite:
            self.raiz_tk.update()
            self.aba.tarefas.processar()
            if condicao():
                return
            time.sleep(0.02)
        self.fail("condição não atingida")

    def arquivo_de_modelo(self, **campos):
        caminho = self.raiz / "terco.json"
        caminho.write_text(json.dumps({"versao": 1, "nome": "TERÇO", "tituloTemplate":
                                       "{NOME} {DATA}", "horarioSugerido": "15:00",
                                       "nomeStream": "chave", **campos}), encoding="utf-8-sig")
        return str(caminho)

    def preparar_grade(self):
        self.aba.modelos.carregar([self.arquivo_de_modelo()])
        self.esperar(lambda: self.aba.streams)
        programa_ = self.aba.programas[0]
        self.assertEqual(programa_.stream_id, "s1")
        programa_.data_inicial = programa_.data_final = AMANHA
        programa_.dias = set(range(7))
        self.aba.modelos.gerar()

    def test_abas_textos_e_destaque(self):
        abas = self.p.abas
        self.assertEqual([abas.tab(i, "text").strip() for i in abas.tabs()],
                         ["Programação", "Programar transmissão", "Logs"])
        self.assertTrue(abas.tab(1, "image"))
        self.raiz_tk.update()
        self.assertTrue(self.p.destaque.winfo_manager())
        for aba in abas.tabs():  # o cartão fica fixo, acima das abas
            abas.select(aba)
            self.raiz_tk.update()
            self.assertTrue(self.p.cartao_proximo.winfo_ismapped())
            self.assertLess(self.p.destaque.winfo_rooty(), abas.winfo_rooty())
        self.agenda.inserir(datetime.now().date(), "misericordia", datetime.now().time())
        self.agenda.reivindicar(self.agenda.listar()[0].id)
        self.p._mostrar_destaque(self.agenda.listar(), datetime.now())
        for aba in abas.tabs():
            abas.select(aba)
            self.raiz_tk.update()
            self.assertTrue(self.p.parar.winfo_ismapped())

    def test_subabas_rolam_na_janela_minima(self):
        falhas = []
        self.raiz_tk.report_callback_exception = lambda *erro: falhas.append(erro[1])
        self.raiz_tk.geometry("1000x600")
        self.preparar_grade()
        self.p.abas.select(self.aba)
        for pagina in (self.aba.modelos, self.aba.publicar, self.aba.agendadas,
                       self.aba.editor, self.aba.organizar):
            self.aba.subabas.select(pagina)
            for _ in range(5):
                self.raiz_tk.update()
                time.sleep(0.02)
            sobra = pagina.corpo.winfo_reqheight() > pagina.tela.winfo_height()
            self.assertEqual(bool(pagina.barra.winfo_manager()), sobra, pagina)
        self.assertTrue(self.aba.editor.barra.winfo_manager())
        self.assertEqual(falhas, [])

    def test_abre_sem_o_icone(self):
        import tkinter
        raiz = tkinter.Tk()
        self.addCleanup(raiz.destroy)
        falta = self.raiz / "nao.png"
        with patch.object(caminhos, "ICONE_YOUTUBE", falta), \
                patch.object(caminhos, "ICONE_YOUTUBE_GRANDE", falta):
            p = self.painel.Painel(raiz, self.agenda, self.motor)
        self.assertIsNone(p.icone_youtube)

    def test_publicar_pela_tela_sem_tocar_na_agenda(self):
        self.preparar_grade()
        pagina = self.aba.publicar
        self.assertEqual(len(pagina.lista.get_children()), 1)
        pagina.hora.set("16:00")
        pagina.titulo.set("Título novo")
        pagina.publicar()
        self.esperar(lambda: not self.aba.ocupado and self.canal.criadas)
        self.assertEqual(self.aba.lives[0].status, publicacao.OK)
        self.assertEqual(self.canal.nomes("inserir")[0][1], "Título novo")
        self.assertIn("Criada", pagina.lista.item("0", "values")[5])
        self.assertIn("1 criada", pagina.mensagem.cget("text"))
        self.assertEqual(self.agenda.listar(), [])

    def test_desmarcar_e_erros_antes_de_publicar(self):
        self.preparar_grade()
        pagina = self.aba.publicar
        pagina.alternar()
        pagina.publicar()
        self.assertIn("Nenhuma live selecionada", pagina.mensagem.cget("text"))
        self.assertEqual(self.canal.nomes("inserir"), [])

    def test_confirmacao_e_login_no_meio_da_publicacao(self):
        self.preparar_grade()
        self.canal.categorias = []
        self.canal.falhas["vincular"] = [login.SessaoExpirada("x")]
        with patch.object(self.aba, "dialogo", return_value=True) as dialogo:
            self.aba.publicar.publicar()
            self.esperar(lambda: self.aba.faixa.winfo_manager())
            self.assertEqual(self.aba.ocupado, "publicando")
            self.assertIn("publicação".upper(), self.aba.aviso_ao_fechar().upper())
            with patch.object(self.aba.sessao, "entrar"):
                self.aba.entrar()
                self.esperar(lambda: not self.aba.ocupado)
        self.assertIn("categoria", dialogo.call_args.args[2])
        self.assertEqual(self.aba.lives[0].status, publicacao.OK)
        self.assertFalse(self.aba.faixa.winfo_manager())

    def test_fechar_durante_publicacao_avisa_e_nao_trava(self):
        self.preparar_grade()
        self.canal.falhas["vincular"] = [login.SessaoExpirada("x")]
        self.aba.publicar.publicar()
        self.esperar(lambda: self.aba.faixa.winfo_manager())
        with patch.object(self.painel, "dialogo", return_value=False) as perguntar:
            self.p._fechar()
        self.assertIn("PUBLICAÇÃO", perguntar.call_args.args[2])
        self.assertFalse(self.aba.tarefas.cancelar.is_set())
        with patch.object(self.painel, "dialogo", return_value=True), \
                patch.object(self.p.raiz, "destroy") as destruir:
            self.p._fechar()
            self.esperar(lambda: destruir.called)
        self.assertTrue(self.aba.parado())

    def test_publicar_enquanto_as_chaves_carregam(self):
        self.preparar_grade()
        self.aba.streams = []
        liberar = threading.Event()
        original = self.canal.listar_streams
        self.canal.listar_streams = lambda: (liberar.wait(5), original())[1]
        self.aba.modelos.buscar_streams()
        self.aba.publicar.publicar()
        self.aba.publicar.publicar()
        liberar.set()
        self.esperar(lambda: self.canal.criadas and not self.aba.ocupado)
        self.assertEqual(len(self.canal.nomes("inserir")), 1)

    def test_etapa_1_travada_durante_a_publicacao(self):
        self.preparar_grade()

        def estados():
            cartao = self.aba.modelos.cartoes.winfo_children()[0]
            return {w.instate(["disabled"]) for linha in cartao.winfo_children()
                    for w in linha.winfo_children() if w.winfo_class() in (
                        "TButton", "TEntry", "TCombobox", "TCheckbutton")}

        self.aba.ocupar("publicando")
        self.assertEqual(estados(), {True})
        self.aba.liberar()
        self.assertEqual(estados(), {False})

    def test_lives_programadas_em_horario_local(self):
        self.canal.agendadas = [
            {"snippet": {"title": "Missa", "scheduledStartTime": "2027-01-02T12:00:00Z"}},
            {"snippet": {"title": "TERÇO", "scheduledStartTime": "2027-01-01T18:00:00Z"}}]
        self.p.abas.select(self.aba)
        self.aba.subabas.select(self.aba.agendadas)
        pagina = self.aba.agendadas
        self.esperar(lambda: pagina.lista.get_children())
        local = regras.instante("2027-01-01T18:00:00Z").astimezone()
        primeira = pagina.lista.item(pagina.lista.get_children()[0], "values")
        self.assertEqual(primeira[1:], (f"{local:%H:%M}", "TERÇO"))
        pagina.so_tercos.set(True)
        pagina.preencher()
        self.assertEqual(len(pagina.lista.get_children()), 1)

    def test_organizar_pela_tela(self):
        self.canal.horarios = {"a": "2027-01-01T10:00:00Z", "b": "2027-01-02T10:00:00Z"}
        self.canal.playlists["PL1"][1].extend(["b", "a"])
        pagina = self.aba.organizar
        pagina.carregar()
        self.esperar(lambda: not self.aba.ocupado and pagina.playlists)
        pagina.combo.current(0)
        pagina.analisar()
        self.esperar(lambda: not self.aba.ocupado and pagina.analise)
        pagina.aplicar()
        self.esperar(lambda: not self.aba.ocupado)
        self.assertEqual(self.canal.playlists["PL1"][1], ["a", "b"])

    def test_editor_salva_e_reabre(self):
        editor = self.aba.editor
        editor.nome.set("Terço da Manhã")
        editor.horario.set("8:00")
        editor._definir_texto(editor.nomes, "SITE\nWEBRÁDIO")
        editor.renderizar_playlists()
        editor.privacidade.set("Não listada")
        destino = self.raiz / "novo.json"
        with patch("youtube.tela_modelo.filedialog.asksaveasfilename",
                   return_value=str(destino)) as pedir:
            editor.salvar()
        self.assertIsNotNone(pedir.call_args, editor.mensagem.cget("text"))
        self.assertEqual(pedir.call_args.kwargs["initialfile"], "terco-da-manha.json")
        salvo, erros = regras.ler_modelo(destino)
        self.assertEqual(erros, [])
        self.assertEqual((salvo["horarioSugerido"], salvo["privacidade"],
                          salvo["playlistsCronologicas"]), ("08:00", "unlisted", ["SITE"]))
        editor.limpar()
        editor.carregar_arquivo(destino)
        self.assertEqual(editor.ler_formulario(), salvo)

    def test_segredos_nao_aparecem_na_tela_nem_no_log(self):
        registros = []

        class Guarda(logging.Handler):
            def emit(self, record):
                registros.append(self.format(record))

        guarda = Guarda()
        guarda.setFormatter(registro.Formatador("%(message)s"))
        logging.getLogger().addHandler(guarda)
        self.addCleanup(logging.getLogger().removeHandler, guarda)
        self.preparar_grade()
        self.canal.falhas["vincular"] = [ErroYouTube(400, "x", f"{REFRESH} {ACESSO}")]
        self.aba.publicar.publicar()
        self.esperar(lambda: not self.aba.ocupado and self.canal.criadas)

        def textos(widget):
            if "text" in widget.keys():
                yield str(widget.cget("text"))
            for filho in widget.winfo_children():
                yield from textos(filho)

        tudo = "\n".join([*textos(self.aba), *registros,
                          self.aba.publicar.log.get("1.0", "end")])
        for segredo in ("refresh-secreto", "acesso-secreto", "segredo-do-cliente"):
            self.assertNotIn(segredo, tudo)


if __name__ == "__main__":
    unittest.main()
