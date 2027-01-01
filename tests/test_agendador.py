import errno
import json
import logging
import os
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time as time_module
import unittest
import urllib.error
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agenda as ag
import caminhos
import configuracao
import facebook_api as fb
import icone
import midia
import preparo
import processos
import registro
import rodizio
import tema
import transmissao as tx
import transmissor as tm
import trava

logging.getLogger().addHandler(logging.NullHandler())  # sem avisos no terminal dos testes
QUINTA = date(2026, 12, 31)
AGORA = datetime.combine(QUINTA, time(10))
HORARIOS = {"misericordia": time(15), "mariano": time(18)}
INFO = midia.Info("h264", "yuv420p", 1280, 720, 30, 2_000_000, "aac", 44100, 2, 128_000, 0,
                  100.0, 2.0)


class Relogio:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Processo:
    def __init__(self, url, posicao=0.0):
        self.url, self.posicao = url, posicao
        self.segundos, self.fim, self.parado = 0.0, None, False

    def codigo(self):
        return self.fim

    def parar(self):
        self.parado = True


class Api:
    def __init__(self):
        self.criadas, self.encerradas = [], []
        self.falha_criar = self.falha_encerrar = None

    status = None

    def consultar_live(self, live_id, token):
        return {"status": self.status}

    def carregar_config(self):
        return {"pagina_id": "1", "token_pagina": "TOKEN-SECRETO"}

    def criar_live_tolerante(self, *argumentos):
        if self.falha_criar:
            raise self.falha_criar
        self.criadas.append(argumentos)
        return {"id": "99", "secure_stream_url": "rtmps://fb:443/rtmp/CHAVE-FB?s=1"}, ""

    def encerrar_live(self, live_id, token, limite):
        if self.falha_encerrar:
            raise self.falha_encerrar
        self.encerradas.append(live_id)

    separar_url = staticmethod(fb.separar_url)


class Base(unittest.TestCase):
    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.raiz = Path(temporaria.name)
        ambiente = patch.dict(os.environ, {"APPDATA": str(self.raiz / "appdata"),
                                           "LOCALAPPDATA": str(self.raiz / "local")})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        self.videos = self.raiz / "videos"
        self.criar("misericordia", "ana.mp4", "bia.mp4", "caio.mp4")
        for misterio in set(rodizio.MISTERIOS):
            self.criar(f"mariano/{misterio}", "davi.mp4", "eva.mp4")
        self.agenda = ag.Agenda(self.raiz / "agenda.db")
        self.addCleanup(self.agenda.fechar)

    def criar(self, pasta, *nomes):
        (self.videos / pasta).mkdir(parents=True, exist_ok=True)
        for nome in nomes:
            (self.videos / pasta / nome).write_bytes(b"x")

    def historico(self):
        return rodizio.Historico(configuracao.pasta_dados() / "historico.json")

    def gerar(self, de=QUINTA, ate=QUINTA, horarios=HORARIOS, agora=AGORA):
        return ag.gerar(self.agenda, self.videos, self.historico(), de, ate, horarios, agora)

    def gravacoes(self, terco):
        return [i.gravacao for i in self.agenda.listar() if i.terco == terco]


class TesteGeracao(Base):
    def test_simula_o_rodizio_dia_a_dia(self):
        self.gerar(ate=QUINTA + timedelta(days=3))
        self.assertEqual(self.gravacoes("misericordia"),
                         [f"misericordia/{n}.mp4" for n in ("ana", "bia", "caio", "ana")])
        pessoas = [Path(g).stem for g in self.gravacoes("mariano")]
        self.assertEqual(pessoas, ["davi", "eva", "davi", "eva"])
        self.assertTrue(self.gravacoes("mariano")[0].startswith("mariano/luminosos/"))
        self.assertFalse((configuracao.pasta_dados() / "historico.json").exists())

    def test_considera_historico_e_itens_ja_agendados(self):
        video = rodizio.escolher_video(self.videos, "misericordia", QUINTA, self.historico())
        self.historico().registrar(video, AGORA - timedelta(days=1))
        so = {"misericordia": time(15)}
        self.gerar(horarios=so)
        self.gerar(de=QUINTA + timedelta(days=1), ate=QUINTA + timedelta(days=1), horarios=so)
        self.assertEqual(self.gravacoes("misericordia"),
                         ["misericordia/bia.mp4", "misericordia/caio.mp4"])

    def test_nao_duplica_nem_altera_e_recria_o_excluido(self):
        self.assertEqual(self.gerar().criados, 2)
        primeiro = self.agenda.listar()[0]
        self.agenda.trocar(primeiro.id, "misericordia/caio.mp4")
        outra_hora = {"misericordia": time(16), "mariano": time(19)}
        resultado = self.gerar(horarios=outra_hora)
        self.assertEqual((resultado.criados, resultado.existentes), (0, 2))
        self.assertEqual(self.agenda.obter(primeiro.id).hora, time(15))
        self.assertEqual(self.agenda.obter(primeiro.id).gravacao, "misericordia/caio.mp4")
        self.assertEqual(self.agenda.excluir([primeiro.id]), 1)
        self.assertEqual(self.gerar().criados, 1)

    def test_nao_cria_no_passado_e_valida_datas(self):
        resultado = self.gerar(de=QUINTA - timedelta(days=1), agora=AGORA.replace(hour=16))
        self.assertEqual((resultado.criados, resultado.passados), (1, 3))
        for de, ate in ((QUINTA, QUINTA - timedelta(days=1)),
                        (QUINTA - timedelta(days=9), QUINTA - timedelta(days=8)),
                        (QUINTA, QUINTA + timedelta(days=400))):
            with self.assertRaises(ValueError):
                self.gerar(de, ate)
        with self.assertRaises(ValueError):
            self.gerar(horarios={})
        for texto in ("31/02/2027", "2027-01-01", ""):
            with self.assertRaises(ValueError):
                ag.ler_data(texto)

    def test_pasta_sem_videos_cria_item_com_motivo(self):
        for arquivo in (self.videos / "misericordia").iterdir():
            arquivo.unlink()
        resultado = self.gerar()
        self.assertEqual(resultado.criados, 2)
        self.assertEqual(len(resultado.avisos), 1)
        self.assertIn("Nenhum vídeo", self.agenda.listar()[0].motivo)

    def test_exclusao_e_troca_respeitam_a_situacao(self):
        self.gerar()
        um, dois = self.agenda.listar()
        self.assertTrue(self.agenda.reivindicar(um.id))
        self.assertFalse(self.agenda.reivindicar(um.id))
        self.assertFalse(self.agenda.trocar(um.id, "x.mp4"))
        self.assertEqual(self.agenda.excluir([um.id, dois.id]), 1)
        self.assertEqual([i.id for i in self.agenda.listar()], [um.id])

    def test_disparo_e_tolerancia(self):
        self.gerar()
        previsto = datetime.combine(QUINTA, time(15))
        self.assertIsNone(self.agenda.a_disparar(previsto - timedelta(seconds=1)))
        self.assertIsNotNone(self.agenda.a_disparar(previsto))
        self.assertIsNotNone(self.agenda.a_disparar(previsto + timedelta(minutes=10)))
        tarde = previsto + timedelta(minutes=10, seconds=1)
        self.assertIsNone(self.agenda.a_disparar(tarde))
        self.assertEqual(len(self.agenda.marcar_perdidos(tarde, lambda _: "fechado")), 1)
        self.assertEqual(self.agenda.listar()[0].situacao, ag.PERDIDO)


class TesteTransmissao(unittest.TestCase):
    def setUp(self):
        self.relogio = Relogio()
        self.processos = {"YouTube": [], "Facebook": []}
        self.t = tx.Transmissao(
            [tx.Destino("YouTube", "rtmp://y/k"), tx.Destino("Facebook", "rtmp://f/k", 150)],
            self.lancar, self.relogio, duracao=100)

    def lancar(self, destino, posicao):
        processo = Processo(destino.url, posicao)
        self.processos[destino.nome].append(processo)
        return processo

    def passo(self, segundos, ativos=("YouTube", "Facebook")):
        for _ in range(segundos):
            self.relogio.t += 1
            for nome in ativos:
                lista = self.processos[nome]
                if lista and lista[-1].fim is None and not lista[-1].parado:
                    lista[-1].segundos += 1
            self.t.tick()

    def terminar(self, nome, codigo=0):
        self.processos[nome][-1].fim = codigo

    def test_tempo_ate_o_fim_do_video(self):
        self.assertEqual(self.t.tempos(), (0, 100))
        self.t.tick()
        self.passo(20)
        decorrido, restante = self.t.tempos()
        self.assertEqual((decorrido, restante), (20, 80))
        self.passo(90)
        self.assertEqual(self.t.tempos()[1], 0)
        self.t.duracao = 2 * tx.DURACAO_MAXIMA  # será cortado no limite
        self.assertEqual(sum(self.t.tempos()), tx.DURACAO_MAXIMA)
        self.t.duracao = None
        self.assertIsNone(self.t.tempos()[1])

    def test_queda_de_um_destino_reconecta_do_ponto_atual(self):
        for nome, outro in (("Facebook", "YouTube"), ("YouTube", "Facebook")):
            with self.subTest(nome):
                self.setUp()
                self.t.tick()
                self.passo(20)
                self.terminar(nome, 1)
                self.passo(10)
                self.assertEqual(len(self.processos[nome]), 2)
                self.assertEqual(len(self.processos[outro]), 1)
                self.assertFalse(self.processos[outro][0].parado)
                self.assertAlmostEqual(self.processos[nome][1].posicao, 22, delta=1)
                self.passo(70)
                self.terminar("YouTube")
                self.terminar("Facebook")
                self.passo(1)
                sucesso, motivo = self.t.resumo()
                self.assertTrue(sucesso and self.t.terminada)
                self.assertIn(f"{nome}: completo, com 1 reconexão", motivo)

    def test_desiste_apos_o_limite_e_o_outro_segue(self):
        self.t.duracao = None
        self.t.tick()
        for _ in range(150):
            if self.processos["Facebook"][-1].fim is None:
                self.terminar("Facebook", 1)
            self.passo(1, ativos=("YouTube",))
        self.assertEqual(len(self.processos["Facebook"]), len(tx.PAUSAS_RECONEXAO) + 1)
        self.terminar("YouTube")
        self.passo(1)
        self.assertEqual(self.t.resumo(), (True, "YouTube: completo; Facebook: não conectou"))

    def test_envio_travado_volta_em_poucos_segundos(self):
        self.t.tick()
        self.passo(10)
        self.passo(tx.SEM_AVANCO_NO_AR, ativos=("YouTube",))
        self.assertFalse(self.processos["Facebook"][0].parado)
        self.passo(2, ativos=("YouTube",))
        self.assertTrue(self.processos["Facebook"][0].parado)
        self.assertEqual(len(self.processos["Facebook"]), 2)
        self.assertEqual(len(self.processos["YouTube"]), 1)
        with self.assertLogs(level="INFO") as log:
            self.passo(4)
        self.assertIn("Facebook voltou ao ar", log.output[0])

    def test_quem_ainda_conecta_tem_mais_tempo(self):
        self.t.tick()
        self.passo(tx.SEM_AVANCO - 1, ativos=("YouTube",))
        self.assertFalse(self.processos["Facebook"][0].parado)
        self.passo(4, ativos=("YouTube",))
        self.assertEqual(len(self.processos["Facebook"]), 2)

    def test_youtube_insiste_ate_o_fim_do_video(self):
        self.t.duracao = 1200
        self.t.tick()
        self.passo(20)
        for _ in range(600):  # dez minutos sem internet
            for nome in self.processos:
                if self.processos[nome][-1].fim is None:
                    self.terminar(nome, 1)
            self.passo(1, ativos=())
        youtube, facebook = self.t.destinos
        self.assertTrue(facebook.desistiu)
        self.assertFalse(youtube.desistiu)
        self.assertGreater(youtube.lancamentos, len(tx.PAUSAS_RECONEXAO) + 1)
        self.passo(60, ativos=("YouTube",))
        self.assertAlmostEqual(self.processos["YouTube"][-1].posicao, 640, delta=45)
        self.terminar("YouTube", 1)
        for _ in range(700):  # não volta mais: termina com o vídeo
            if self.processos["YouTube"][-1].fim is None:
                self.terminar("YouTube", 1)
            self.passo(1, ativos=())
        self.assertTrue(self.t.terminada)

    def test_quedas_espacadas_nao_esgotam_as_tentativas(self):
        self.t.duracao = None
        self.t.tick()
        quedas = len(tx.PAUSAS_RECONEXAO) + 3
        for _ in range(quedas):
            self.passo(tx.ESTAVEL + 5)
            self.terminar("Facebook", 1)
            self.passo(3)
        self.assertEqual(len(self.processos["Facebook"]), quedas + 1)
        self.assertFalse(self.t.destinos[1].desistiu)

    def test_fim_do_video_vale_mesmo_com_erro_ou_travado_no_fechamento(self):
        self.t.tick()
        self.passo(95)
        self.terminar("YouTube", 1)
        self.passo(tx.SEM_AVANCO + 2, ativos=())
        self.assertEqual(self.t.resumo(), (True, ""))
        self.assertTrue(self.processos["Facebook"][0].parado)

    def test_janela_de_150_segundos_do_facebook(self):
        self.t.duracao = None
        self.t.tick()
        self.passo(20)
        self.terminar("Facebook", 1)
        inicio = self.relogio.t
        facebook = self.t.destinos[1]
        while not facebook.desistiu:  # cada tentativa trava até o limite de SEM_AVANCO
            self.passo(1, ativos=("YouTube",))
        self.assertLess(facebook.lancamentos, len(tx.PAUSAS_RECONEXAO) + 1, "foi a janela")
        self.assertTrue(150 < self.relogio.t - inicio < 220)
        self.assertFalse(self.t.destinos[0].encerrado)

    def test_nao_relanca_depois_do_fim_do_video(self):
        self.t.tick()
        self.passo(50)
        self.terminar("Facebook", 1)
        self.passo(60, ativos=("YouTube",))
        self.t.destinos[1].processo = None
        self.t.destinos[1].desistiu = self.t.destinos[1].concluido = False
        self.t.destinos[1].proxima, self.t.destinos[1].caiu_em = 0, None
        antes = len(self.processos["Facebook"])
        self.passo(1, ativos=())
        self.assertEqual(len(self.processos["Facebook"]), antes)
        self.assertTrue(self.t.destinos[1].desistiu)

    def test_corte_aos_60_minutos_nao_e_completo(self):
        self.t.duracao = 4000
        self.t.tick()
        self.passo(20)
        self.terminar("Facebook", 1)
        self.passo(1)
        self.passo(tx.DURACAO_MAXIMA, ativos=("YouTube",))
        sucesso, motivo = self.t.resumo()
        self.assertFalse(sucesso)
        self.assertIn("Cortado no limite", motivo)
        self.assertIn("Facebook: ", motivo)
        self.assertNotIn("completo", motivo)

    def test_saida_zero_antes_do_fim_e_queda(self):
        self.t.tick()
        self.passo(20)
        self.terminar("YouTube", 0)
        self.passo(1)
        self.assertFalse(self.t.destinos[0].concluido)

    def test_limite_de_60_minutos(self):
        self.t.duracao = None
        self.t.tick()
        self.passo(5)
        self.relogio.t += tx.DURACAO_MAXIMA
        self.t.tick()
        self.assertTrue(self.t.terminada)
        self.assertTrue(all(p[0].parado for p in self.processos.values()))


class TesteTransmissor(Base):
    def setUp(self):
        Base.setUp(self)
        self.ffmpeg = self.raiz / "ffmpeg"
        self.ffmpeg.touch()
        (self.raiz / "ffprobe").touch()
        configuracao.gravar(configuracao.Config(
            pasta_videos=str(self.videos), ffmpeg=str(self.ffmpeg),
            chaves_youtube={t: f"CHAVE-YT-{t}" for t in rodizio.TERCOS}))
        self.gerar()
        self.item = self.agenda.listar()[0]
        self.api = Api()
        self.processos, self.comandos = [], []
        self.relogio = Relogio()
        self.momento = self.item.momento
        self.analise = INFO
        self.obs, self.verificacoes = False, 0
        self.preparador = preparo.Preparador(self.agenda, configuracao.pasta_cache(),
                                             lambda: False, lambda *_: self.analise)
        self.t = self.novo()

    def novo(self, **opcoes):
        return tm.Transmissor(self.agenda, self.preparador, self.api, self.envio,
                              lambda: self.momento, self.relogio, lambda _: None,
                              verificar_obs=self.verificar_obs, **opcoes)

    def verificar_obs(self):
        self.verificacoes += 1
        return self.obs

    def envio(self, comando, nome):
        self.comandos.append(comando)
        self.processos.append(Processo(comando[-1]))
        return self.processos[-1]

    def rodar(self, segundos, envia=True):
        for _ in range(segundos):
            self.relogio.t += 1
            self.momento += timedelta(seconds=1)
            for p in self.processos:
                if envia and p.fim is None and not p.parado:
                    p.segundos += 1
            self.t.tick()

    def concluir_envios(self):
        self.rodar(100)
        for p in self.processos:
            p.fim = 0
        self.rodar(1, envia=False)

    def situacao(self):
        return self.agenda.obter(self.item.id)

    def falhar_envios(self, segundos, somente=""):
        for _ in range(segundos):
            for p in self.processos:
                if somente in p.url:
                    p.fim = 1
            self.rodar(1, envia=not somente == "")

    def esperar_encerramentos(self):
        for thread in list(self.t.encerrando.values()):
            thread.join(5)
        self.rodar(1)

    def usos(self):
        return list(self.historico().usos)

    def test_transmite_anota_e_encerra_a_live(self):
        self.t.tick()
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)
        self.assertEqual([p.url for p in self.processos],
                         ["rtmps://a.rtmps.youtube.com:443/live2/CHAVE-YT-misericordia",
                          "rtmps://fb:443/rtmp/CHAVE-FB?s=1"])
        self.assertEqual(self.usos(), [], "só anota quando vai ao ar")
        self.assertEqual(self.agenda.lives_abertas()[0][0], "99")
        self.concluir_envios()
        self.assertEqual((self.situacao().situacao, self.situacao().motivo), (ag.TRANSMITIDO, ""))
        self.assertEqual(self.usos(), ["misericordia/ana.mp4"])
        self.assertEqual(self.api.encerradas, ["99"])
        self.assertEqual(self.agenda.lives_abertas(), [])

    def test_banco_nao_guarda_segredos(self):
        self.api.falha_criar = fb.ErroFacebook("recusado TOKEN-SECRETO rtmps://fb/rtmp/x")
        self.t.tick()
        self.concluir_envios()
        despejo = "\n".join(self.agenda._banco.iterdump())
        for segredo in ("TOKEN-SECRETO", "CHAVE-YT", "rtmps://fb"):
            self.assertNotIn(segredo, despejo)

    def test_falha_do_facebook_nao_impede_o_youtube(self):
        self.api.falha_criar = fb.ErroFacebook("sem permissão", 200)
        self.t.tick()
        self.assertEqual(len(self.processos), 1)
        self.concluir_envios()
        self.assertEqual(self.situacao().situacao, ag.TRANSMITIDO)
        self.assertIn("não criei a live", self.situacao().motivo)

    def test_sem_chave_do_youtube_segue_no_facebook(self):
        config = configuracao.ler()
        config.chaves_youtube = {}
        configuracao.gravar(config)
        self.t.tick()
        self.assertEqual(len(self.processos), 1)
        self.concluir_envios()
        self.assertIn("falta a chave", self.situacao().motivo)
        self.assertEqual(self.situacao().situacao, ag.TRANSMITIDO)

    def test_nenhum_destino_conecta_falha_sem_anotar_e_encerra(self):
        self.t.tick()
        self.falhar_envios(590)
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO, "insiste na tolerância")
        self.falhar_envios(120)
        self.assertEqual(self.situacao().situacao, ag.FALHOU)
        self.assertEqual(self.usos(), [])
        self.assertEqual(self.api.encerradas, ["99"])

    def test_botao_de_parar(self):
        self.t.tick()
        self.rodar(10)
        self.t.parada.set()
        self.rodar(1)
        self.assertTrue(all(p.parado for p in self.processos))
        self.assertEqual(self.situacao().situacao, ag.FALHOU)
        self.assertIn("Parar transmissão", self.situacao().motivo)
        self.assertEqual(self.api.encerradas, ["99"])
        self.assertFalse(self.t.parada.is_set())

    def test_fechar_o_programa_encerra_ffmpeg_e_live(self):
        self.t.tick()
        self.rodar(10)
        self.t.encerrar()
        self.assertTrue(all(p.parado for p in self.processos))
        self.assertEqual(self.api.encerradas, ["99"])
        self.assertEqual(self.situacao().situacao, ag.FALHOU)

    def test_aberto_com_atraso_so_transmite_com_confirmacao(self):
        self.momento += timedelta(minutes=4)
        confirmados = set()
        self.t = self.novo(confirmados=confirmados)
        self.t.tick()
        self.assertEqual(self.processos, [])
        self.assertEqual(self.situacao().situacao, ag.AGENDADO)
        confirmados.add(self.item.id)
        self.t.tick()
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)

    def test_motivos_de_perdido(self):
        casos = ((timedelta(minutes=30), timedelta(0), tm.PERDIDO_FECHADO),
                 (timedelta(minutes=4), timedelta(minutes=7), tm.PERDIDO_SEM_CONFIRMACAO),
                 (timedelta(minutes=-60), timedelta(minutes=71), tm.PERDIDO_SEM_RESPOSTA))
        for abertura, depois, motivo in casos:
            self.agenda.concluir(self.item.id, ag.AGENDADO)
            self.momento = self.item.momento + abertura
            self.t = self.novo()
            self.momento += depois
            self.t.tick()
            self.assertEqual(self.situacao().motivo, motivo)
        self.assertEqual(self.processos, [])

    def test_recupera_apos_queda_sem_retransmitir(self):
        self.t.tick()
        self.t = self.novo()  # o anterior morreu
        self.t.recuperar()
        self.assertEqual(self.situacao().situacao, ag.FALHOU)
        self.assertIn("não foi retransmitido", self.situacao().motivo)
        self.assertEqual(self.situacao().situacao, ag.FALHOU)
        self.assertEqual(self.api.encerradas, ["99"])
        self.t.tick()
        self.assertEqual(len(self.processos), 2)

    def test_encerramento_da_live_e_repetido_ate_conseguir(self):
        self.api.falha_encerrar = fb.ErroFacebook("sem rede")
        self.t.tick()
        self.concluir_envios()
        self.assertEqual(len(self.agenda.lives_abertas()), 1)
        self.api.falha_encerrar = None
        self.relogio.t += tm.REPETIR_ENCERRAMENTO
        self.t.tick()
        self.assertEqual(self.agenda.lives_abertas(), [])

    def test_arquivo_sumido_e_substituido_pelo_rodizio(self):
        (self.videos / self.item.gravacao).unlink()
        self.t.tick()
        self.assertEqual(self.situacao().gravacao, "misericordia/bia.mp4")
        self.concluir_envios()
        self.assertIn("não foi encontrado", self.situacao().motivo)
        self.assertEqual(self.usos(), ["misericordia/bia.mp4"])

    def test_sem_preparo_envia_original_compativel_com_aviso(self):
        self.analise = midia.Info(**{**INFO.__dict__, "keyframe": 10.0})
        self.t.tick()
        self.assertIn(str(self.videos / self.item.gravacao), self.comandos[0])
        self.concluir_envios()
        self.assertIn("fora do recomendado", self.situacao().motivo)

    def test_sem_preparo_e_incompativel_usa_outra_pronta_ou_falha(self):
        self.analise = midia.Info(**{**INFO.__dict__, "codec_video": "hevc"})
        pronta = "misericordia/caio.mp4"
        self.preparador.cache.mkdir(parents=True, exist_ok=True)
        (self.preparador.cache / "caio.mp4").write_bytes(b"x")
        self.preparador.agenda.definir_preparo(
            pronta, preparo.assinatura(self.videos / pronta), preparo.CONVERTIDO,
            arquivo="caio.mp4", duracao=100.0)
        self.t.tick()
        self.assertEqual(self.situacao().gravacao, pronta)
        self.concluir_envios()
        self.agenda.concluir(self.item.id, ag.AGENDADO)
        self.preparador.agenda.definir_preparo(pronta, "velha", preparo.CONVERTIDO,
                                               arquivo="caio.mp4")
        self.momento = self.item.momento
        self.t.tick()
        self.assertEqual(self.situacao().situacao, ag.FALHOU)
        self.assertIn("não há outra gravação pronta", self.situacao().motivo)

    def test_obs_aberto_espera_e_transmite_se_for_fechado_no_prazo(self):
        self.obs = True
        self.t.tick()
        self.assertEqual(self.processos, [])
        self.assertEqual(self.situacao().motivo, "Aguardando: OBS aberto")
        self.rodar(120)
        self.assertLessEqual(self.verificacoes, 26, "não verifica a cada ciclo")
        self.obs = False
        self.rodar(tm.PAUSA_OBS)
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)
        self.concluir_envios()
        self.assertEqual(self.situacao().motivo, "")

    def test_obs_aberto_ate_o_fim_da_tolerancia_perde(self):
        for resposta, motivo in ((True, "OBS aberto"), (None, tm.OBS_NAO_VERIFICADO)):
            self.agenda.concluir(self.item.id, ag.AGENDADO)
            self.obs, self.momento = resposta, self.item.momento
            self.t = self.novo()
            self.t.tick()
            self.momento += timedelta(minutes=10, seconds=1)
            self.t.tick()
            self.assertEqual((self.situacao().situacao, self.situacao().motivo),
                             (ag.PERDIDO, motivo))
        self.assertEqual(self.processos, [])
        self.assertEqual(self.api.criadas, [])

    def test_obs_aberto_durante_o_terco_nao_interrompe(self):
        self.t.tick()
        self.obs = True
        self.rodar(30)
        self.assertFalse(any(p.parado for p in self.processos))
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)

    def test_opcao_desligada_nao_verifica(self):
        config = configuracao.ler()
        self.assertTrue(config.bloquear_com_obs, "ligada por padrão")
        config.bloquear_com_obs = False
        configuracao.gravar(config)
        self.obs = True
        self.t.tick()
        self.assertEqual((self.verificacoes, self.situacao().situacao), (0, ag.TRANSMITINDO))

    def test_facebook_desistindo_encerra_a_live_sem_parar_o_youtube(self):
        self.analise = midia.Info(**{**INFO.__dict__, "duracao": 2400.0})
        self.t.tick()
        self.rodar(20)
        fora_desde = self.relogio.t
        while self.api.encerradas == []:
            self.falhar_envios(1, somente="fb:")
            self.assertLess(self.relogio.t - fora_desde, 220)
        self.esperar_encerramentos()
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)
        self.assertFalse(self.processos[0].parado)
        self.assertEqual(self.agenda.lives_abertas(), [])
        self.assertEqual(self.api.encerradas, ["99"])

    def test_encerramento_lento_nao_trava_a_supervisao(self):
        liberar = threading.Event()
        original = self.api.encerrar_live
        self.api.encerrar_live = lambda *a: liberar.wait(10) and original(*a)
        self.analise = midia.Info(**{**INFO.__dict__, "duracao": 2400.0})
        self.t.tick()
        self.rodar(20)
        inicio = time_module.monotonic()
        self.falhar_envios(230, somente="fb:")
        self.assertLess(time_module.monotonic() - inicio, 5)
        self.assertEqual(len(self.agenda.lives_abertas()), 1)
        liberar.set()
        self.esperar_encerramentos()
        self.assertEqual(self.agenda.lives_abertas(), [])

    def test_sem_acesso_a_meta_repete_a_criacao_no_ponto_atual(self):
        self.analise = midia.Info(**{**INFO.__dict__, "duracao": 2400.0})
        self.api.falha_criar = fb.ErroFacebook("sem rede", nao_enviado=True)
        self.t.tick()
        self.rodar(60)
        self.assertEqual(len(self.processos), 1)
        self.api.falha_criar = None
        self.rodar(tm.PAUSA_CRIAR_LIVE + 1)
        self.assertEqual(len(self.processos), 2)
        posicao = float(self.comandos[1][self.comandos[1].index("-ss") + 1])
        self.assertGreater(posicao, 55)
        self.assertEqual(self.situacao().motivo, "")

    def test_resposta_perdida_nao_repete_e_manda_conferir(self):
        self.api.falha_criar = fb.ErroFacebook("tempo esgotado", incerto=True)
        self.t.tick()
        self.api.falha_criar = None
        self.rodar(60)
        self.assertEqual(self.api.criadas, [])
        self.concluir_envios()
        self.assertIn("CONFIRA A PÁGINA", self.situacao().motivo)

    def test_so_facebook_sem_rede_espera_dentro_da_tolerancia(self):
        config = configuracao.ler()
        config.youtube_ativo = False
        configuracao.gravar(config)
        self.api.falha_criar = fb.ErroFacebook("sem rede", nao_enviado=True)
        self.t.tick()
        self.rodar(120)
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)
        self.rodar(600)
        self.assertEqual(self.situacao().situacao, ag.FALHOU)
        self.assertIn("não criei a live", self.situacao().motivo)

    def test_live_sem_url_utilizavel_e_encerrada(self):
        self.api.criar_live_tolerante = lambda *a: ({"id": "55", "secure_stream_url": "x"}, "")
        self.t.tick()
        self.esperar_encerramentos()
        self.assertEqual(self.api.encerradas, ["55"])
        self.assertEqual(self.agenda.lives_abertas(), [])
        self.assertEqual(len(self.processos), 1)

    def test_falha_do_banco_nao_deixa_a_live_aberta(self):
        self.t.tick()
        self.rodar(10)
        erro = sqlite3.OperationalError("disco cheio")
        with patch.object(self.agenda, "concluir", side_effect=erro), \
                patch.object(self.agenda, "esquecer_live", side_effect=erro):
            self.t.parada.set()
            self.rodar(1)
        self.assertEqual(self.api.encerradas, ["99"])
        self.assertTrue(all(p.parado for p in self.processos))
        self.rodar(1)  # o banco voltou
        self.assertEqual(self.situacao().situacao, ag.FALHOU)

    def test_erro_inesperado_ao_lancar_um_destino_nao_solta_o_outro(self):
        def envio(comando, nome):
            if nome == "Facebook":
                raise RuntimeError("sem threads")
            return self.envio(comando, nome)

        self.t.envio = envio
        self.t.tick()
        self.rodar(10)
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)
        self.t.parada.set()
        self.rodar(1)
        self.assertTrue(self.processos[0].parado)

    def test_codigo_100_so_vale_se_o_status_confirmar(self):
        self.api.falha_encerrar = fb.ErroFacebook("sem permissão", 100)
        self.agenda.guardar_live("77", self.momento)
        for status, restam in ((None, 1), ("LIVE", 1), ("VOD", 0)):
            self.api.status = status
            self.t.recuperar()
            self.assertEqual(len(self.agenda.lives_abertas()), restam)

    def test_live_antiga_recebe_uma_ultima_tentativa(self):
        for falha in (None, fb.ErroFacebook("x")):
            self.api.encerradas, self.api.falha_encerrar = [], falha
            self.agenda.guardar_live("77", self.momento - timedelta(days=3))
            with patch.object(self.api, "encerrar_live", wraps=self.api.encerrar_live) as tentar:
                self.t.recuperar()
            self.assertTrue(tentar.called)
            self.assertEqual(self.agenda.lives_abertas(), [])

    def test_relogio_atrasado_apos_a_abertura(self):
        self.t = self.novo(aberto_em=self.momento + timedelta(hours=3))
        self.t.tick()
        self.assertEqual(self.situacao().situacao, ag.TRANSMITINDO)

    def test_respeita_troca_feita_antes_de_reivindicar(self):
        def verificar():
            self.agenda.trocar(self.item.id, "misericordia/caio.mp4")
            return False

        self.t.verificar_obs = verificar
        self.t.tick()
        self.assertIn(str(self.videos / "misericordia/caio.mp4"), self.comandos[0])

    def test_perdido_apos_tolerancia(self):
        self.momento += timedelta(minutes=11)
        self.t.tick()
        self.assertEqual(self.situacao().situacao, ag.PERDIDO)
        self.assertEqual(self.processos, [])


class TesteMotor(Base):
    def motor_transmitindo(self):
        self.gerar(agora=AGORA)
        processos_, api = [], Api()
        ffmpeg = self.raiz / "ffmpeg"
        ffmpeg.touch()
        configuracao.gravar(configuracao.Config(
            pasta_videos=str(self.videos), ffmpeg=str(ffmpeg), bloquear_com_obs=False,
            chaves_youtube={"misericordia": "CHAVE-YT"}))
        item = self.agenda.listar()[0]

        def envio(comando, nome):
            processos_.append(Processo(comando[-1]))
            return processos_[-1]

        momento = item.momento
        motor = tm.Motor(self.raiz / "agenda.db", api=api, envio=envio, agora=lambda: momento)
        motor.aberto_em = momento
        self.addCleanup(motor.aguardar, 5)
        self.addCleanup(motor.fechar)
        with patch.object(preparo, "analisar", side_effect=midia.ErroMidia("x")):
            motor.iniciar()
            self.esperar(lambda: len(processos_) == 2)
        return motor, processos_, api, item

    def esperar(self, condicao):
        fim = time_module.monotonic() + 10
        while not condicao() and time_module.monotonic() < fim:
            time_module.sleep(0.02)
        self.assertTrue(condicao())

    def test_fechar_o_motor_encerra_os_envios_e_a_live(self):
        motor, envios, api, item = self.motor_transmitindo()
        motor.fechar()
        self.assertTrue(motor.aguardar(20))
        self.assertTrue(all(p.parado for p in envios))
        self.assertEqual(api.encerradas, ["99"])
        self.assertIn(tm.INTERROMPIDO, self.agenda.obter(item.id).motivo)
        self.assertEqual(self.agenda.lives_abertas(), [])

    def test_parar_pelo_motor(self):
        motor, envios, api, item = self.motor_transmitindo()
        motor.parar_transmissao()
        self.esperar(lambda: api.encerradas == ["99"])
        self.esperar(lambda: self.agenda.obter(item.id).situacao == ag.FALHOU)
        self.assertTrue(all(p.parado for p in envios))
        self.assertIn(tm.PARADO_PELO_BOTAO, self.agenda.obter(item.id).motivo)
        self.assertTrue(motor.ativo)

    def test_motor_recupera_transmite_nada_e_encerra(self):
        self.gerar(agora=AGORA)
        item = self.agenda.listar()[0]
        self.agenda.reivindicar(item.id)
        motor = tm.Motor(self.raiz / "agenda.db")
        motor.iniciar()
        motor.fechar()
        self.assertTrue(motor.aguardar(20))
        self.assertEqual(self.agenda.obter(item.id).situacao, ag.FALHOU)


class TesteTextosDaTela(Base):
    def test_proximo_e_aviso_ao_fechar(self):
        import painel
        self.assertEqual(painel.aviso_ao_fechar([], AGORA), "")
        self.gerar()
        itens = self.agenda.listar()
        titulo, detalhe, contagem = painel.cartao_do_proximo(
            painel.proximo_item(itens, AGORA), AGORA)
        self.assertEqual((titulo, contagem), ("Terço da Misericórdia", "5 h 00 min"))
        self.assertEqual(detalhe, "Hoje às 15:00  ·  ana.mp4")
        self.assertIn("NÃO serão transmitidos", painel.aviso_ao_fechar(itens, AGORA))
        self.agenda.reivindicar(itens[0].id)
        self.assertIn("NO AR", painel.aviso_ao_fechar(self.agenda.listar(), AGORA))

    def test_duracao_na_lista(self):
        import painel
        self.gerar()
        item = self.agenda.listar()[0]

        def coluna():
            return painel.linha_do_item(item, self.agenda.preparos())[4]

        self.assertEqual(coluna(), "")
        self.agenda.definir_preparo(item.gravacao, "", preparo.ERRO, "arquivo não encontrado")
        self.assertEqual(coluna(), "")
        self.agenda.definir_preparo(item.gravacao, "x", preparo.CONVERTIDO, duracao=900.7)
        self.assertEqual(coluna(), "15:00")

    def test_relogio(self):
        import painel
        self.assertEqual(painel.texto_do_relogio(datetime(2026, 2, 10, 14, 59, 7)),
                         ("14:59:07", "terça, 10/02/2026"))


FALSO_FFMPEG = """
import sys, time
print("out_time_us=N/A"); print("out_time_us=1500000"); print("out_time_us=4000000", flush=True)
print("falha em rtmp://h/live/SEGREDO-X", file=sys.stderr, flush=True)
if sys.argv[1] == "esperar":
    time.sleep(60)
sys.exit(int(sys.argv[1]))
"""


class TesteEnvio(unittest.TestCase):
    def rodar(self, argumento):
        envio = processos.Envio([sys.executable, "-c", FALSO_FFMPEG, argumento], "Teste")
        self.addCleanup(envio.parar)
        return envio

    def esperar(self, condicao):
        fim = time_module.monotonic() + 10
        while not condicao() and time_module.monotonic() < fim:
            time_module.sleep(0.02)
        self.assertTrue(condicao())

    def test_le_a_posicao_e_o_codigo_de_saida(self):
        with self.assertLogs(level="WARNING") as log:
            for codigo in (0, 3):
                envio = self.rodar(str(codigo))
                self.esperar(lambda: envio.codigo() is not None)
                self.assertEqual((envio.codigo(), envio.segundos), (codigo, 4.0))
            self.esperar(lambda: len(log.output) >= 2)
        self.assertNotIn("SEGREDO-X", " ".join(log.output))

    def test_parar_mata_o_processo(self):
        with self.assertLogs(level="WARNING"):
            envio = self.rodar("esperar")
            self.esperar(lambda: envio.segundos == 4.0)
            self.assertIsNone(envio.codigo())
            envio.parar()
            self.esperar(lambda: envio.codigo() is not None)

    def test_falha_nas_threads_mata_o_processo(self):
        criados = []
        original = processos.iniciar

        def iniciar(*a, **k):
            criados.append(original(*a, **k))
            return criados[-1]

        with patch.object(processos, "iniciar", iniciar), \
                patch("threading.Thread.start", side_effect=RuntimeError), \
                self.assertRaises(RuntimeError):
            self.rodar("esperar")
        self.assertIsNotNone(criados[0].poll())


class TesteChaveDoFacebook(Base):
    setUp, novo, envio = TesteTransmissor.setUp, TesteTransmissor.novo, TesteTransmissor.envio
    verificar_obs = TesteTransmissor.verificar_obs

    def test_chave_do_facebook_mascarada_no_log(self):
        self.api.criar_live_tolerante = lambda *a: (
            {"id": "9", "secure_stream_url": "rtmps://fb:443/rtmp/FB-123456?s=segredo"}, "")
        self.t.tick()
        for texto in ("chave FB-123456 recusada", "playpath FB-123456?s=segredo"):
            self.assertNotIn("FB-123456", registro.ocultar(texto))


class TesteObs(unittest.TestCase):
    def test_reconhece_o_processo_e_falhas(self):
        lista = '"System","4"\n"explorer.exe","10"\n'
        for saida, esperado in ((lista, False), (lista + '"obs64.exe","99"\n', True),
                                (lista + '"OBS32.EXE","99"\n', True), ("", None),
                                ("ERRO: acesso negado", None)):
            with patch.object(processos, "capturar", return_value=saida):
                self.assertIs(processos.obs_aberto(), esperado)
        for falha in (OSError(), subprocess.TimeoutExpired("tasklist", 10)):
            with patch.object(processos, "capturar", side_effect=falha):
                self.assertIsNone(processos.obs_aberto())

    def test_aviso_da_tela(self):
        import painel
        self.assertEqual(painel.aviso_do_obs(False, False), "")
        self.assertIn("NÃO serão", painel.aviso_do_obs(True, False))
        self.assertIn("NÃO serão", painel.aviso_do_obs(None, False))
        self.assertIn("durante", painel.aviso_do_obs(True, True))


def ha_tela():
    try:
        import tkinter
        tkinter.Tk().destroy()
    except Exception:
        return False
    return True


class MotorFalso:
    obs, ativo, situacao = False, True, None

    def __init__(self):
        self.confirmados, self.chamadas = set(), []
        self.aberto_em = datetime.now()
        self.ao_parar = lambda: None

    def confirmar(self, item_id):
        self.confirmados.add(item_id)

    def fechar(self):
        self.chamadas.append("fechar")

    def aguardar(self, limite):
        return True

    def parar_transmissao(self, motivo, urgente=False):
        self.chamadas.append("parar")
        self.ao_parar()


@unittest.skipUnless(ha_tela(), "sem tela para o tkinter")
class TestePainel(Base):
    def setUp(self):
        super().setUp()
        import tkinter

        import painel
        self.painel = painel
        self.raiz_tk = tkinter.Tk()
        self.addCleanup(self.destruir)
        self.motor = MotorFalso()
        self.p = painel.Painel(self.raiz_tk, self.agenda, self.motor)
        self.p.perguntando = True  # as perguntas são chamadas direto pelos testes

    def destruir(self):
        try:
            self.raiz_tk.destroy()
        except Exception:
            pass

    def atrasado(self):
        momento = self.motor.aberto_em - timedelta(minutes=3)
        self.agenda.inserir(momento.date(), "misericordia", momento.time())
        return self.agenda.listar()[0]

    def test_relogio_anda_mesmo_com_falha_na_agenda(self):
        with patch.object(self.painel, "datetime", wraps=datetime) as relogio, \
                patch.object(self.p, "_preencher", side_effect=OSError), \
                self.assertLogs(level="ERROR"):
            relogio.now.return_value = datetime(2026, 2, 10, 14, 59, 7)
            self.p._atualizar()
        self.assertEqual(self.p.hora.cget("text"), "14:59:07")
        self.assertEqual(self.p.data.cget("text"), "terça, 10/02/2026")

    def test_confirmacao_do_atrasado(self):
        for resposta in (True, False):
            item = self.atrasado()
            self.motor.confirmados.clear()
            with patch.object(self.painel, "dialogo", return_value=resposta):
                self.p._confirmar_atrasado()
            self.assertEqual(item.id in self.motor.confirmados, resposta)
            esperado = ag.AGENDADO if resposta else ag.PERDIDO
            self.assertEqual(self.agenda.obter(item.id).situacao, esperado)
            self.assertFalse(self.p.perguntando)
            self.agenda.excluir([item.id])

    def test_erro_na_confirmacao_nao_trava_a_proxima(self):
        self.atrasado()
        with patch.object(self.painel, "dialogo", side_effect=RuntimeError), \
                self.assertRaises(RuntimeError):
            self.p._confirmar_atrasado()
        self.assertFalse(self.p.perguntando)

    def test_contagem_regressiva_no_ar(self):
        item = self.atrasado()
        self.agenda.reivindicar(item.id)
        for situacao, esperado in (
                ((False, 0, {}, 890), ("", "")),
                ((True, 60, {}, 830.4), ("termina em", "13:50")),
                ((True, 890, {}, 0), ("", "encerrando")),
                ((True, 60, {}, None), ("", ""))):
            self.motor.situacao = situacao
            self.p._mostrar_destaque(self.agenda.listar(), datetime.now())
            self.assertEqual((self.p.no_ar_rotulo.cget("text"),
                              self.p.no_ar_contagem.cget("text")), esperado)

    def textos_do_cartao(self, agora):
        self.p._mostrar_destaque(self.agenda.listar(), agora)
        if self.p.cartao_proximo.winfo_manager():
            return "próximo"
        return self.p.no_ar_selo.cget("text"), self.p.no_ar_contagem.cget("text")

    def test_contagem_antes_de_comecar(self):
        momento = datetime(2030, 1, 7, 15)
        self.agenda.inserir(momento.date(), "misericordia", momento.time())
        self.agenda.inserir(momento.date(), "mariano", datetime(2030, 1, 7, 18).time())
        for antes, esperado in ((6, "próximo"), (4.99, "5"), (3.99, "4"), (0.99, "1"),
                                (0, "iniciando"), (-3, "iniciando"), (-6, "próximo")):
            visto = self.textos_do_cartao(momento - timedelta(seconds=antes))
            self.assertEqual(visto if visto == "próximo" else visto[1], esperado, antes)
        self.assertFalse(self.p.parar.winfo_manager())
        for obs, ativo in ((True, True), (None, True), (False, False)):
            self.motor.obs, self.motor.ativo = obs, ativo
            self.assertEqual(self.textos_do_cartao(momento - timedelta(seconds=3)), "próximo")

    def test_resultado_fica_5_segundos(self):
        agora = datetime.now()
        for situacao, selo in ((ag.TRANSMITIDO, "✔ TRANSMISSÃO FINALIZADA"),
                               (ag.FALHOU, "✖ TRANSMISSÃO INTERROMPIDA")):
            item = self.atrasado()
            self.agenda.reivindicar(item.id)
            self.motor.situacao = (True, 60, {}, 1)
            self.assertEqual(self.textos_do_cartao(agora)[0], "● NO AR")
            self.assertTrue(self.p.parar.winfo_manager())
            self.agenda.concluir(item.id, situacao, "motivo")
            for depois in (0, 4):
                self.assertEqual(self.textos_do_cartao(agora + timedelta(seconds=depois)),
                                 (selo, ""))
            self.assertFalse(self.p.parar.winfo_manager())
            for depois in (5, 6):
                self.assertEqual(self.textos_do_cartao(agora + timedelta(seconds=depois)),
                                 "próximo")
            self.agenda.excluir([item.id])

    def test_fechar_no_ar_pede_confirmacao(self):
        self.agenda.reivindicar(self.atrasado().id)
        with patch.object(self.painel, "dialogo", return_value=False) as perguntar:
            self.p._fechar()
        self.assertIn("NO AR", perguntar.call_args.args[2])
        self.assertEqual(self.motor.chamadas, [])
        with patch.object(self.painel, "dialogo", return_value=True):
            self.p._fechar()
        self.assertEqual(self.motor.chamadas, ["fechar"])

    def test_fim_de_sessao_espera_a_live_encerrar(self):
        item = self.atrasado()
        self.agenda.reivindicar(item.id)
        self.agenda.guardar_live("9", datetime.now())
        self.encerrada_em = None

        def encerrar():
            def trabalho():
                outra = ag.Agenda(self.raiz / "agenda.db")
                outra.concluir(item.id, ag.FALHOU)
                time_module.sleep(0.6)
                self.encerrada_em = time_module.monotonic()
                outra.esquecer_live("9")
                outra.fechar()

            threading.Thread(target=trabalho).start()

        self.motor.ao_parar = encerrar
        self.p._fim_de_sessao()
        self.assertIsNotNone(self.encerrada_em)
        self.assertEqual(self.agenda.lives_abertas(), [])


def contraste(a, b):
    """Razão de contraste do WCAG; AA pede 4,5 para texto normal."""
    def luminancia(cor):
        canais = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, bl = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in canais)
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl

    claro, escuro = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (claro + 0.05) / (escuro + 0.05)


class TesteVisual(Base):
    def test_contraste_aa(self):
        pares = [(cor, fundo) for _, cor, fundo in tema.SITUACOES.values()]
        pares += [(tema.BRANCO, tema.VINHO), (tema.BRANCO, tema.VINHO_ESCURO),
                  (tema.AMARELO, tema.MARINHO), (tema.BRANCO, tema.MARINHO),
                  (tema.VINHO, tema.BRANCO), (tema.SUAVE, tema.BRANCO), (tema.SUAVE, tema.FUNDO),
                  (tema.TEXTO, tema.SELECAO), (tema.AVISO_TEXTO, tema.AVISO_FUNDO),
                  ("#9b1c00", tema.BRANCO)]
        for cor, fundo in pares:
            self.assertGreaterEqual(contraste(cor, fundo), 4.5, (cor, fundo))

    def test_cada_situacao_tem_texto_proprio(self):
        situacoes = {ag.AGENDADO, ag.TRANSMITINDO, ag.TRANSMITIDO, ag.FALHOU, ag.PERDIDO}
        self.assertEqual(set(tema.SITUACOES), situacoes)
        self.assertEqual(len({texto for texto, _, _ in tema.SITUACOES.values()}), 5)

    def test_atalhos_de_periodo(self):
        import painel
        quinta = date(2026, 12, 31)
        self.assertEqual(painel.periodo("Esta semana", quinta), (quinta, date(2027, 1, 3)))
        self.assertEqual(painel.periodo("Este mês", quinta), (quinta, quinta))
        self.assertEqual(painel.periodo("Próximo mês", quinta),
                         (date(2027, 1, 1), date(2027, 1, 31)))

    def test_colunas_cabem_na_largura(self):
        import painel
        colunas = [(100, 80), (200, 100), (50, 50)]
        self.assertEqual(painel.ajustar_larguras(400, colunas), [100, 200, 100])
        self.assertEqual(sum(painel.ajustar_larguras(300, colunas)), 300)
        self.assertEqual(painel.ajustar_larguras(10, colunas), [80, 100, 50])

    def test_ico_embute_o_png(self):
        destino = icone.png_para_ico(caminhos.ICONE, self.raiz / "a.ico")
        dados = destino.read_bytes()
        self.assertEqual(struct.unpack("<HHH", dados[:6]), (0, 1, 1))
        largura, altura, _, _, planos, bits, tamanho, inicio = struct.unpack(
            "<BBBBHHII", dados[6:22])
        self.assertEqual((largura, altura, planos, bits, inicio), (192, 192, 1, 32, 22))
        self.assertEqual(dados[inicio:], caminhos.ICONE.read_bytes())
        self.assertEqual(tamanho, len(dados) - inicio)
        (self.raiz / "x.png").write_bytes(b"nada")
        with self.assertRaises(ValueError):
            icone.png_para_ico(self.raiz / "x.png", self.raiz / "b.ico")

    @unittest.skipUnless(ha_tela(), "sem tela para o tkinter")
    def test_abre_sem_os_recursos(self):
        import tkinter

        import painel
        raiz = tkinter.Tk()
        self.addCleanup(raiz.destroy)
        falta = self.raiz / "nao-existe.png"
        with patch.object(caminhos, "LOGO", falta), patch.object(caminhos, "ICONE", falta):
            p = painel.Painel(raiz, self.agenda, MotorFalso())
        self.assertIsNone(p.logo)
        self.assertIsNone(p.icone)


class TesteMidia(unittest.TestCase):
    def test_envio_nao_usa_dispositivo_nem_recodifica(self):
        comando = midia.comando_envio("ffmpeg", "C:/v/ana.mp4", "rtmps://x/k", 12.34)
        entradas = [comando[i + 1] for i, p in enumerate(comando) if p == "-i"]
        self.assertEqual(entradas, ["C:/v/ana.mp4"])
        for proibido in ("-f dshow", "wasapi", "gdigrab", "-f lavfi", "audio="):
            self.assertNotIn(proibido, " ".join(comando))
        self.assertEqual(comando.count("-f"), 1)
        self.assertEqual(comando[comando.index("-f") + 1], "flv")
        self.assertEqual(comando[comando.index("-c") + 1], "copy")
        self.assertEqual(comando[comando.index("-ss") + 1], "12.3")
        for esperado in ("-re", "-nostdin"):
            self.assertIn(esperado, comando)
        self.assertNotIn("-readrate_catchup", comando)
        rapido = midia.comando_envio("ffmpeg", "a.mp4", "rtmps://x/k", recuperar=True)
        self.assertLess(rapido.index("-readrate_catchup"), rapido.index("-i"))
        conversao = midia.comando_conversao("ffmpeg", "a.mp4", "b.parcial", INFO)
        self.assertEqual(conversao.count("-i"), 1)
        for opcao in ("-b:v", "-minrate", "-maxrate"):
            self.assertEqual(conversao[conversao.index(opcao) + 1], "4000k")
        self.assertNotIn("-crf", conversao)

    def test_consulta_as_opcoes_do_ffmpeg_sem_falhar(self):
        with tempfile.TemporaryDirectory() as pasta:
            ffmpeg = Path(pasta) / "ffmpeg"
            self.assertFalse(processos.ffmpeg_aceita(ffmpeg, "readrate_catchup"))
            ffmpeg.touch()
            with patch.object(processos, "capturar", side_effect=OSError):
                self.assertFalse(processos.ffmpeg_aceita(ffmpeg, "readrate_catchup"))
            ajuda = "-readrate <speed>  x\n-readrate_catchup <speed>  y\n"
            with patch.object(processos, "capturar", return_value=ajuda) as consulta:
                self.assertTrue(processos.ffmpeg_aceita(ffmpeg, "readrate_catchup"))
                self.assertFalse(processos.ffmpeg_aceita(ffmpeg, "outra"))
            self.assertEqual(consulta.call_count, 1)

    def test_criterios(self):
        self.assertEqual(midia.problemas(INFO), [])
        ruim = midia.Info("h264", "yuv420p", 3840, 2160, 30, 20_000_000, "aac", 48000, 2,
                          128_000, 0, 10.0, 8.0)
        self.assertEqual(len(midia.problemas(ruim)), 3)
        self.assertTrue(midia.pode_enviar_original(ruim))

    def test_intervalo_de_keyframes_inclui_o_final(self):
        saida = "0.000,0.000,K__\n1.000,1.000,__\n2.000,2.000,K__\n9.000,9.000,__\n"
        self.assertEqual(midia.maior_intervalo(saida), 7.0)
        self.assertFalse(midia.sem_tempo(saida))

    def test_avi_sem_pts_usa_dts_e_exige_conversao(self):
        saida = "N/A,0.000,K__\nN/A,1.000,___\nN/A,2.000,K__\n0.066,3.000,___\n"
        self.assertEqual(midia.maior_intervalo(saida), 2.0)
        self.assertTrue(midia.sem_tempo(saida))
        info = midia.Info(**{**INFO.__dict__, "sem_tempo": True})
        self.assertFalse(midia.pode_enviar_original(info))
        self.assertIn("marca de tempo", " ".join(midia.problemas(info)))
        self.assertEqual(midia.maior_intervalo("N/A,0.0,K__\nN/A,2.0,___\nN/A,4.0,K__\n"), 4.0)

    def test_avisos_de_duracao(self):
        self.assertEqual(midia.avisos(INFO), [])
        longo = midia.Info(**{**INFO.__dict__, "duracao": 3700.0, "diferenca_av": 8.0})
        self.assertEqual(len(midia.avisos(longo)), 2)
        video = {"codec_type": "video", "codec_name": "h264", "tags": {"DURATION": "00:01:00.000"}}
        audio = {"codec_type": "audio", "codec_name": "aac", "duration": "52.0"}
        info = midia.interpretar(json.dumps({"streams": [video, audio]}))
        self.assertEqual(info.diferenca_av, 8.0)

    def test_interpretar(self):
        video = {"codec_type": "video", "codec_name": "h264", "pix_fmt": "yuv420p",
                 "width": 1920, "height": 1080, "avg_frame_rate": "30000/1001",
                 "side_data_list": [{"rotation": -90}]}
        audio = {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000",
                 "channels": 2, "bit_rate": "128000"}
        info = midia.interpretar(json.dumps(
            {"streams": [video, audio], "format": {"bit_rate": "3128000", "duration": "60.5"}}))
        self.assertEqual((info.bps_video, info.rotacao, info.duracao), (3_000_000, -90, 60.5))
        with self.assertRaises(midia.ErroMidia):
            midia.interpretar(json.dumps({"streams": [video]}))


class TestePreparo(Base):
    def setUp(self):
        super().setUp()
        self.origem = self.videos / "misericordia/ana.mp4"
        self.analises, self.conversoes = 0, 0
        self.info = midia.Info(**{**INFO.__dict__, "codec_video": "hevc"})
        self.p = preparo.Preparador(self.agenda, self.raiz / "cache", lambda: False, self.analisar)
        self.p._executar = self.converter

    def analisar(self, *_):
        self.analises += 1
        return self.info

    def converter(self, comando):
        self.conversoes += 1
        Path(comando[-1]).write_bytes(b"convertido")
        return True

    def preparar(self):
        return self.p.preparar("misericordia/ana.mp4", self.origem, "ffmpeg", "ffprobe")

    def test_converte_uma_unica_vez_e_renomeia(self):
        self.assertTrue(self.preparar())
        self.assertFalse(self.preparar())
        self.assertEqual((self.analises, self.conversoes), (1, 1))
        arquivo, _ = self.p.pronto("misericordia/ana.mp4", self.origem)
        self.assertEqual(arquivo.read_bytes(), b"convertido")
        self.assertEqual(list((self.raiz / "cache").iterdir()), [arquivo])
        self.origem.write_bytes(b"novo conteudo")
        self.assertTrue(self.preparar())
        self.assertEqual(self.conversoes, 2)
        self.assertEqual(len(list((self.raiz / "cache").iterdir())), 1)

    def test_adia_durante_transmissao(self):
        self.p.ocupado = lambda: True
        self.assertFalse(self.preparar())
        self.assertEqual(self.analises, 0)

    def test_perto_do_horario_analisa_mas_nao_converte(self):
        self.p.adiar = lambda: True
        self.assertTrue(self.preparar())
        self.assertFalse(self.preparar(), "não reanalisa a cada ciclo")
        self.assertEqual((self.analises, self.conversoes), (1, 0))
        self.assertEqual(self.agenda.preparos()["misericordia/ana.mp4"].situacao, preparo.PENDENTE)
        self.p.adiar = lambda: False
        self.preparar()
        self.assertEqual(self.conversoes, 1)

    def test_aviso_aparece_antes_da_conversao(self):
        self.p.adiar = lambda: True
        self.info = midia.Info(**{**INFO.__dict__, "diferenca_av": 9.0})
        self.preparar()
        feito = self.agenda.preparos()["misericordia/ana.mp4"]
        self.assertEqual(feito.situacao, preparo.PENDENTE)
        self.assertIn("diferem", feito.aviso)

    def test_arquivo_sumido_aparece_no_preparo(self):
        self.origem.unlink()
        self.assertTrue(self.preparar())
        self.assertFalse(self.preparar())
        self.assertIn("não encontrado",
                      self.agenda.preparos()["misericordia/ana.mp4"].motivo)

    def test_compativel_tambem_ganha_os_segundos_extras(self):
        self.info = INFO
        self.preparar()
        self.assertEqual(self.conversoes, 1)
        arquivo, duracao = self.p.pronto("misericordia/ana.mp4", self.origem)
        self.assertNotEqual(arquivo, self.origem)
        self.assertEqual(duracao, INFO.duracao + midia.SEGUNDOS_EXTRAS)

    def test_mudar_os_segundos_extras_ou_a_taxa_refaz_a_copia(self):
        self.preparar()
        for total, nome in enumerate(("SEGUNDOS_INICIAIS", "SEGUNDOS_FINAIS", "VIDEO_KBPS"), 2):
            with self.subTest(nome), patch.object(midia, nome, 25):
                self.assertIsNone(self.p.pronto("misericordia/ana.mp4", self.origem))
                self.assertTrue(self.preparar())
                self.assertEqual(self.conversoes, total)
                self.assertEqual(len(list((self.raiz / "cache").iterdir())), 1)


class TesteSegredosEConfig(Base):
    def test_log_filtra_url_chave_token_e_excecao(self):
        registro.proteger("abcd-efgh-chave")
        formatador = registro.Formatador("%(message)s")
        try:
            raise RuntimeError("falhou em rtmps://h/rtmp/FB-1?s=2 access_token=EAAxyz")
        except RuntimeError:
            excecao = sys.exc_info()
        linha = formatador.format(logging.LogRecord(
            "t", logging.ERROR, "", 0, "chave %s token EAAabcdefghij123",
            ("abcd-efgh-chave",), excecao))
        for segredo in ("abcd-efgh", "FB-1", "EAAabc", "EAAxyz"):
            self.assertNotIn(segredo, linha)
        self.assertNotIn("CHAVE", repr(tx.Destino("YouTube", "rtmp://CHAVE")))

    def test_distingue_pedido_nao_enviado_de_resposta_perdida(self):
        for causa, enviado in ((socket.gaierror(-2, "dns"), False),
                               (ConnectionRefusedError(), False),
                               (OSError(errno.ENETUNREACH, "sem rota"), False),
                               (TimeoutError("tempo"), True), (ConnectionResetError(), True)):
            falha = urllib.error.URLError(causa)
            with patch("urllib.request.urlopen", side_effect=falha), \
                    self.assertRaises(fb.ErroFacebook) as ctx:
                fb.encerrar_live("1", "t")
            self.assertEqual((ctx.exception.nao_enviado, ctx.exception.incerto),
                             (not enviado, enviado))

    def test_gravar_preserva_as_outras_chaves(self):
        fb.salvar_config({"pagina_id": "1", "token_pagina": "t", "extra": [1]})
        configuracao.gravar(configuracao.Config(pasta_videos="v"))
        fb.salvar_config({"pagina_id": "2", "token_pagina": "u"})  # como o configurar_facebook
        salvo = fb.carregar_config()
        self.assertEqual((salvo["pagina_id"], salvo["extra"]), ("2", [1]))
        self.assertEqual(configuracao.ler().pasta_videos, "v")

    def test_config_corrompido_nao_e_sobrescrito(self):
        arquivo = fb.caminho_config()
        arquivo.parent.mkdir(parents=True)
        arquivo.write_text("{ruim", encoding="utf-8")
        with self.assertRaises(fb.ErroFacebook):
            configuracao.gravar(configuracao.Config())
        self.assertEqual(arquivo.read_text(encoding="utf-8"), "{ruim")

    def test_instancia_unica(self):
        primeira, segunda = trava.Trava(self.raiz / "x.lock"), trava.Trava(self.raiz / "x.lock")
        self.assertTrue(primeira.adquirir())
        self.assertFalse(segunda.adquirir())
        primeira.liberar()
        self.assertTrue(segunda.adquirir())
        segunda.liberar()


if __name__ == "__main__":
    unittest.main()
