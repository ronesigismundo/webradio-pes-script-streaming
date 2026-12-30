import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configurar_facebook as cfg
import facebook_api as fb

CONFIG = {"pagina_id": "1", "pagina_nome": "Teste", "token_pagina": "segredo"}
LIVE = {"id": "9", "secure_stream_url": "rtmps://x:443/rtmp/FB-9?a=1"}


class TesteApi(unittest.TestCase):
    def test_criar_live_envia_status_e_token_no_cabecalho(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"id":"9"}')) as abrir:
            fb.criar_live("1", "segredo", "Terço", "Oração")
        req = abrir.call_args.args[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertIn(b"status=LIVE_NOW", req.data)
        self.assertEqual(req.get_header("Authorization"), "Bearer segredo")
        self.assertNotIn("segredo", req.full_url)

    def test_criar_live_so_pede_post_cruzado_se_houver_paginas(self):
        for paginas in ([], ["2", "3"]):
            with patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"id":"9"}')) as abrir:
                fb.criar_live("1", "segredo", "Terço", "Oração", paginas)
            enviado = urllib.parse.parse_qs(abrir.call_args.args[0].data.decode())
            acoes = json.loads(enviado.get("crossposting_actions", ["[]"])[0])
            self.assertEqual([a["page_id"] for a in acoes], paginas)
            self.assertEqual("crossposting_actions" in enviado, bool(paginas))
            self.assertTrue(all(a["action"] == "enable_crossposting_and_create_post" for a in acoes))

    def test_erro_http_nao_vaza_segredos(self):
        corpo = io.BytesIO(json.dumps({"error": {"message": "expirou", "code": 190}}).encode())
        erro = urllib.error.HTTPError("https://x?client_secret=segredo", 400, "", {}, corpo)
        with patch("urllib.request.urlopen", side_effect=erro), self.assertRaises(fb.ErroFacebook) as ctx:
            fb.trocar_por_token_longo("1", "segredo", "curto")
        self.assertEqual(ctx.exception.codigo, 190)
        self.assertNotIn("segredo", str(ctx.exception))

    def test_erro_da_meta_que_repete_segredos_e_ocultado(self):
        casos = (
            (lambda: fb.requisitar("GET", "debug_token", "TOKEN-APP", input_token="TOKEN-DADO"),
             ("TOKEN-APP", "TOKEN-DADO")),
            (lambda: fb.trocar_por_token_longo("1", "SEGREDO-APP", "TOKEN-CURTO"),
             ("SEGREDO-APP", "TOKEN-CURTO")),
        )
        for chamada, segredos in casos:
            detalhe = {"error": {"message": "invalid " + " ".join(segredos), "code": 190}}
            erro = urllib.error.HTTPError("https://x", 400, "", {},
                                          io.BytesIO(json.dumps(detalhe).encode()))
            with patch("urllib.request.urlopen", side_effect=erro), \
                    self.assertRaises(fb.ErroFacebook) as ctx:
                chamada()
            self.assertEqual(str(ctx.exception).count("***"), 2)
            for segredo in segredos:
                self.assertNotIn(segredo, str(ctx.exception))

    def test_falhas_de_rede(self):
        for falha in (urllib.error.URLError("sem rede"), TimeoutError("tempo")):
            with patch("urllib.request.urlopen", side_effect=falha), self.assertRaises(fb.ErroFacebook):
                fb.listar_paginas("t")

    def test_separar_url(self):
        self.assertEqual(fb.separar_url(LIVE["secure_stream_url"]), ("rtmps://x:443/rtmp/", "FB-9?a=1"))
        with self.assertRaises(fb.ErroFacebook):
            fb.separar_url("rtmps://x/outra")

    def test_config_ida_e_volta(self):
        with tempfile.TemporaryDirectory() as pasta, patch.dict(os.environ, {"APPDATA": pasta}):
            with self.assertRaises(fb.ErroFacebook):
                fb.carregar_config()
            fb.salvar_config(CONFIG)
            self.assertEqual(fb.carregar_config(), CONFIG)


class TestePostCruzado(unittest.TestCase):
    def test_repete_sem_post_cruzado_se_a_meta_recusar(self):
        for codigo in (100, 200):
            respostas = [fb.ErroFacebook("recusado", codigo), LIVE]
            with patch.object(fb, "criar_live", side_effect=respostas) as criar:
                live, aviso = fb.criar_live_tolerante("1", "t", "T", "D", ["2"])
            self.assertEqual(live, LIVE)
            self.assertIn("Post cruzado", aviso)
            self.assertEqual(criar.call_args.args, ("1", "t", "T", "D"))

    def test_nao_repete_apos_falha_de_rede_ou_token(self):
        for codigo in (None, 190):
            with patch.object(fb, "criar_live", side_effect=fb.ErroFacebook("x", codigo)) as criar, \
                    self.assertRaises(fb.ErroFacebook):
                fb.criar_live_tolerante("1", "t", "T", "D", ["2"])
            criar.assert_called_once()


@patch("builtins.print")
@patch.object(fb, "carregar_config", return_value=CONFIG)
class TesteFluxo(unittest.TestCase):
    def test_sem_confirmacao_nao_publica(self, *_):
        with patch("builtins.input", return_value="s"), patch.object(fb, "criar_live") as criar:
            cfg.testar()
        criar.assert_not_called()

    def test_encerra_live_mesmo_se_interrompido(self, *_):
        with patch("builtins.input", side_effect=["PUBLICAR", KeyboardInterrupt]), \
                patch.object(fb, "criar_live", return_value=LIVE), \
                patch.object(fb, "encerrar_live") as encerrar, self.assertRaises(KeyboardInterrupt):
            cfg.testar()
        encerrar.assert_called_once_with("9", "segredo")

    def test_usuario_do_sistema_dispensa_troca_de_token(self, *_):
        pagina = {"id": "1", "name": "Teste", "access_token": "token-pagina"}
        with patch("builtins.input", side_effect=["", "1", "abc", "2, 3"]), \
                patch("getpass.getpass", return_value="EAAsistema"), \
                patch.object(fb, "trocar_por_token_longo") as trocar, \
                patch.object(fb, "permissoes_concedidas", return_value=cfg.PERMISSOES), \
                patch.object(fb, "listar_paginas", return_value=[pagina]) as listar, \
                patch.object(fb, "salvar_config") as salvar:
            cfg.configurar()
        trocar.assert_not_called()
        listar.assert_called_once_with("EAAsistema")
        self.assertEqual(salvar.call_args.args[0]["token_pagina"], "token-pagina")
        self.assertEqual(salvar.call_args.args[0]["paginas_post_cruzado"], ["2", "3"])

    def test_avisa_quando_post_cruzado_falha_em_silencio(self, _config, exibir):
        repostagens = [{"status": "LIVE", "from": {"id": "2", "name": "Paróquia"}}]
        with patch.object(fb, "consultar_post_cruzado", return_value=repostagens):
            cfg.mostrar_post_cruzado("9", "segredo", ["2", "3"])
        saida = str(exibir.call_args_list)
        self.assertIn("Paróquia", saida)
        self.assertIn("NÃO encontrado na Página 3", saida)

    def test_erro_na_consulta_do_post_cruzado_nao_interrompe(self, _config, exibir):
        with patch.object(fb, "consultar_post_cruzado", side_effect=fb.ErroFacebook("negado")):
            cfg.mostrar_post_cruzado("9", "segredo", ["2"])
        self.assertIn("negado", str(exibir.call_args_list))

    def test_token_invalido_e_recusado_sem_ser_exibido(self, _config, exibir):
        for colado in ("", "123456789012345", "EAAabc\x1b[200~", "EAAabcEAAabc"):
            with patch("getpass.getpass", return_value=colado), self.assertRaises(fb.ErroFacebook) as ctx:
                cfg.ler_token("Token: ")
            if colado:
                self.assertNotIn(colado, str(ctx.exception) + str(exibir.call_args_list))

    def test_token_quebrado_em_linhas_e_reunido(self, *_):
        with patch("getpass.getpass", return_value=" EAAabc def\n"):
            self.assertEqual(cfg.ler_token("Token: "), "EAAabcdef")


if __name__ == "__main__":
    unittest.main()
