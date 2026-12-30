import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from obs_falso import ObsFalso

obs = ObsFalso()
sys.modules["obspython"] = obs

import facebook_api as fb
import live_facebook
import tercos_obs as t

CONFIG_FB = {"pagina_id": "1", "pagina_nome": "Teste", "token_pagina": "SEGREDO"}
LIVE = {"id": "9", "secure_stream_url": "rtmps://x:443/rtmp/CHAVE-DA-LIVE"}
CHAVES = {"misericordia": "YT-MISERICORDIA", "mariano": "YT-MARIANO"}


class Base(unittest.TestCase):
    def setUp(self):
        obs.reiniciar()
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.pasta = Path(temporaria.name)
        for pasta in ("misericordia", "mariano/dolorosos"):
            (self.pasta / pasta).mkdir(parents=True)
            (self.pasta / pasta / "ana.mp4").touch()
        self.agora = datetime(2026, 12, 29, 15, 0)
        self.segundos = 0.0
        self.encerradas = []
        for alvo, opcoes in (
                ("carregar_config", {"return_value": CONFIG_FB}),
                ("criar_live", {"return_value": LIVE}),
                ("encerrar_live", {"side_effect": lambda i, *_: self.encerradas.append(i)})):
            simulado = patch.object(fb, alvo, **opcoes)
            setattr(self, alvo, simulado.start())
            self.addCleanup(simulado.stop)
        pausa = patch.object(live_facebook, "PAUSA_ENCERRAR", 0)
        pausa.start()
        self.addCleanup(pausa.stop)
        ambiente = patch.dict(os.environ, {"APPDATA": temporaria.name})
        ambiente.start()
        self.addCleanup(ambiente.stop)

        self.c = t.Controlador(agora=lambda: self.agora, relogio=lambda: self.segundos)
        self.c.config = t.Config(
            agendador_ativo=True, pasta_videos=str(self.pasta), cena="Terço", fonte="Vídeo",
            chaves_youtube=dict(CHAVES), titulo_manual="Missa {data}", descricao_manual="Ao vivo")

        obs.obs_frontend_add_event_callback(self.c.evento)

    def tearDown(self):
        self.assertEqual(obs.violacoes, [])

    def tick(self, avancar=0.5, aguardar=True):
        obs.concluir_paradas()
        obs.entregar_eventos()
        self.segundos += avancar
        obs.em_timer = True
        self.c.tick()
        obs.em_timer = False
        obs.entregar_eventos()
        if aguardar:
            for live in self.c.lives:
                live.aguardar(2)

    def descarregar(self):
        obs.callbacks.clear()
        obs.descarregando = True
        self.c.descarregar()

    def conferir_restaurado(self):
        for _ in range(5):
            self.tick()
        self.assertEqual(self.c.estado, t.OCIOSO)
        self.assertIs(obs.servico, obs.original)
        self.assertEqual(obs.vazamentos(), [])
        self.assertNotIn("Falha interna", obs.texto_log())
        for segredo in (*CHAVES.values(), "CHAVE-DA-LIVE", "SEGREDO", "CHAVE-FIXA-FB"):
            self.assertNotIn(segredo, obs.texto_log())


class TesteTerco(Base):
    def ate_tocar(self):
        self.tick()  # agenda dispara
        self.tick()  # para a fonte
        obs.conectar()
        self.tick()  # cria a live
        self.tick()  # inicia a saída
        obs.conectar_facebook()
        self.tick()  # toca
        obs.midia_tempo = 1000
        self.tick()

    def test_fluxo_completo(self):
        self.ate_tocar()
        self.assertEqual(obs.inicios, [("rtmp_common", {
            **t.SERVICO_YOUTUBE, "key": "YT-MISERICORDIA"})])
        self.assertEqual(obs.saidas_iniciadas[0]["key"], "CHAVE-DA-LIVE")
        self.assertIs(obs.cena_atual, obs.cenas["Terço"])
        self.assertEqual(obs.acoes_midia, ["parar", "reiniciar"])
        self.assertIn("misericordia/ana.mp4", self.c.historico.usos)
        obs.midia_estado = obs.OBS_MEDIA_STATE_ENDED
        self.tick()
        self.conferir_restaurado()
        self.assertEqual(obs.paradas, 1)
        self.assertEqual(self.encerradas, ["9"])
        self.assertIs(obs.cena_atual, obs.cenas["Missa"])

    def test_cada_terco_usa_a_sua_chave(self):
        self.agora = datetime(2026, 12, 29, 18, 0)
        self.c.config.horarios = {"mariano": time(18)}
        self.tick()
        self.assertEqual(obs.inicios[0][1]["key"], "YT-MARIANO")

    def test_sem_chave_nao_transmite(self):
        del self.c.config.chaves_youtube["misericordia"]
        self.tick()
        self.assertEqual(obs.inicios, [])
        self.assertIn("falta a chave", obs.texto_log())
        self.conferir_restaurado()

    def test_pasta_vazia_nao_transmite(self):
        (self.pasta / "misericordia" / "ana.mp4").unlink()
        self.tick()
        self.assertEqual(obs.inicios, [])
        self.assertIn("Nenhum vídeo", obs.texto_log())

    def test_nao_interrompe_transmissao_no_ar(self):
        obs.conectar()
        self.tick()
        self.assertEqual((obs.inicios, obs.paradas), ([], 0))
        self.assertIn("pulado", obs.texto_log())
        self.assertIs(obs.servico, obs.original)

    def test_inicio_que_falha_restaura(self):
        self.tick()
        self.tick(t.ESPERA_INICIO + 1)
        self.conferir_restaurado()
        self.assertEqual(obs.paradas, 1)
        self.assertEqual(self.c.historico.usos, {})
        self.criar_live.assert_not_called()

    def test_video_que_nao_abre_encerra_tudo(self):
        self.tick()
        self.tick()
        obs.conectar()
        self.tick()
        self.tick(t.ESPERA_FACEBOOK)
        self.tick(t.ESPERA_VIDEO + 1)
        self.tick(t.ESPERA_SAIDA)  # a saída nunca conectou: espera o prazo para liberar
        self.conferir_restaurado()
        self.assertEqual(self.c.historico.usos, {})
        self.assertEqual(self.encerradas, ["9"])

    def test_operador_para_no_meio(self):
        self.ate_tocar()
        obs.desconectar()
        self.tick()
        self.conferir_restaurado()
        self.assertEqual(obs.paradas, 0)
        self.assertEqual(self.encerradas, ["9"])

    def test_limite_de_duracao(self):
        self.ate_tocar()
        self.tick(t.DURACAO_MAXIMA + 1)
        self.conferir_restaurado()
        self.assertEqual(obs.paradas, 1)

    def test_falha_do_facebook_nao_para_o_youtube(self):
        self.criar_live.side_effect = fb.ErroFacebook("token expirado", 190)
        self.tick()
        obs.conectar()
        self.tick()
        self.tick()
        self.assertEqual(self.c.estado, t.TOCANDO)
        self.assertEqual(obs.paradas, 0)
        self.assertIn("token expirado", obs.texto_log())

    def test_queda_da_saida_encerra_so_o_facebook(self):
        self.ate_tocar()
        obs.saidas()[-1].ativa = False
        self.tick()
        self.assertEqual(self.encerradas, ["9"])
        self.assertEqual((self.c.estado, obs.paradas), (t.TOCANDO, 0))

    def test_encerrar_facebook_mantem_o_youtube(self):
        self.ate_tocar()
        self.c.comandos.put("encerrar_facebook")
        self.tick()
        self.assertEqual(self.encerradas, ["9"])
        self.assertEqual((self.c.estado, obs.paradas), (t.TOCANDO, 0))

    def test_parada_enquanto_a_live_e_criada(self):
        liberar = threading.Event()
        self.criar_live.side_effect = lambda *a: liberar.wait(5) and LIVE
        self.tick(aguardar=False)
        obs.conectar()
        self.tick(aguardar=False)
        live = self.c.live
        obs.desconectar()
        self.tick(aguardar=False)
        liberar.set()
        live.aguardar(2)
        self.assertEqual(self.encerradas, ["9"])
        self.assertEqual(obs.saidas(), [])
        self.conferir_restaurado()

    def test_descarregar_no_meio_restaura(self):
        self.ate_tocar()
        self.descarregar()
        self.assertEqual(obs.paradas, 1)
        self.assertEqual(self.encerradas, ["9"])
        self.assertIs(obs.servico, obs.original)
        self.assertEqual(obs.vazamentos(), [])

    def test_troca_de_perfil_nao_recebe_o_servico_antigo(self):
        self.tick()
        outro = obs.obs_service_create("rtmp_custom", "de outro perfil", obs.obs_data_create(), None)
        obs.obs_frontend_set_streaming_service(outro)
        self.c.troca.restaurar()
        self.assertIs(obs.servico, outro)


class TesteManual(Base):
    def setUp(self):
        super().setUp()
        self.c.config.agendador_ativo = False

    def pedir(self):
        self.c.comandos.put("manual")
        self.tick()

    def test_fluxo_completo(self):
        self.pedir()
        self.assertEqual(obs.inicios, [])
        self.tick()
        self.assertEqual(obs.inicios, [("rtmp_custom", {
            "server": "rtmps://x:443/rtmp/", "key": "CHAVE-DA-LIVE", "use_auth": False})])
        self.assertEqual(self.criar_live.call_args.args[2:4], ("Missa 29/12/2026", "Ao vivo"))
        obs.conectar()
        self.tick()
        self.assertEqual(obs.saidas(), [])
        obs.desconectar()
        self.tick()
        self.conferir_restaurado()
        self.assertEqual(self.encerradas, ["9"])
        self.assertIs(obs.cena_atual, obs.cenas["Missa"])

    def test_falha_da_api_nao_inicia_nada(self):
        self.criar_live.side_effect = fb.ErroFacebook("recusado", 190)
        self.pedir()
        self.tick()
        self.assertEqual(obs.inicios, [])
        self.assertIn("Iniciar transmissão", obs.texto_log())
        self.conferir_restaurado()

    def test_transmissao_que_nao_inicia(self):
        self.pedir()
        self.tick()
        self.tick(t.ESPERA_INICIO + 1)
        self.conferir_restaurado()
        self.assertEqual(self.encerradas, ["9"])

    def test_ignora_pedido_com_transmissao_ou_preparacao(self):
        obs.conectar()
        self.pedir()
        self.criar_live.assert_not_called()
        obs.desconectar()
        self.c.comandos.put("manual")
        self.pedir()
        self.assertEqual(self.criar_live.call_count, 1)
        self.assertIn("Pedido ignorado", obs.texto_log())

    def test_transmissao_iniciada_por_outro_meio_na_preparacao(self):
        self.pedir()
        obs.conectar()
        self.tick()
        self.assertEqual((obs.inicios, obs.paradas), ([], 0))
        self.assertEqual(self.encerradas, ["9"])
        self.assertIs(obs.servico, obs.original)

    def test_terco_vence_durante_a_preparacao(self):
        liberar = threading.Event()
        self.criar_live.side_effect = lambda *a: liberar.wait(5) and LIVE
        self.c.comandos.put("manual")
        self.tick(aguardar=False)
        self.c.config.agendador_ativo = True
        self.tick(aguardar=False)
        self.assertEqual(obs.inicios, [])
        self.assertIn("pulado", obs.texto_log())
        liberar.set()

    def test_iniciar_normal_do_obs_nao_e_alterado(self):
        obs.conectar()
        self.tick()
        obs.desconectar()
        self.tick()
        self.criar_live.assert_not_called()
        self.assertEqual((obs.inicios, obs.paradas, obs.saidas()), ([], 0, []))
        self.assertIs(obs.servico, obs.original)

    def test_encerrar_facebook_para_a_live_manual(self):
        self.pedir()
        self.tick()
        obs.conectar()
        self.tick()
        self.c.comandos.put("encerrar_facebook")
        self.tick()
        self.conferir_restaurado()
        self.assertEqual((obs.paradas, self.encerradas), (1, ["9"]))

    def test_descarregar_durante_a_preparacao(self):
        self.c.comandos.put("manual")
        self.tick(aguardar=False)
        self.descarregar()
        self.assertEqual(self.encerradas, ["9"])
        self.assertEqual(obs.inicios, [])


class TesteRevisao(Base):
    ate_tocar = TesteTerco.ate_tocar

    def pedir(self):
        self.c.config.agendador_ativo = False
        self.c.comandos.put("manual")
        self.tick()

    def test_cena_vai_e_volta_so_pelos_eventos(self):
        self.ate_tocar()
        self.assertIs(obs.cena_atual, obs.cenas["Terço"])
        obs.midia_estado = obs.OBS_MEDIA_STATE_ENDED
        self.tick()
        self.assertIs(obs.cena_atual, obs.cenas["Terço"])  # ainda parando
        self.conferir_restaurado()
        self.assertIs(obs.cena_atual, obs.cenas["Missa"])

    def test_respeita_a_cena_escolhida_pelo_operador(self):
        self.ate_tocar()
        obs.cena_atual = obs.cenas["Aviso"]
        obs.desconectar()
        self.conferir_restaurado()
        self.assertIs(obs.cena_atual, obs.cenas["Aviso"])

    def test_transmissao_ainda_conectando_conta_como_ocupado(self):
        obs.iniciar_por_fora()
        self.tick()
        self.assertEqual(obs.inicios, [])
        self.assertIn("pulado", obs.texto_log())
        self.pedir()
        self.criar_live.assert_not_called()
        self.assertIs(obs.servico, obs.original)

    def test_inicio_sem_evento_de_parada_expira(self):
        obs.iniciar_por_fora()
        obs.principal.conectando = False
        self.c.config.agendador_ativo = False
        self.tick()
        self.tick(t.ESPERA_INICIO)
        self.pedir()
        self.criar_live.assert_called_once()

    def test_operador_inicia_enquanto_a_live_manual_e_criada(self):
        liberar = threading.Event()
        self.criar_live.side_effect = lambda *a: liberar.wait(5) and LIVE
        self.c.config.agendador_ativo = False
        self.c.comandos.put("manual")
        self.tick(aguardar=False)
        obs.iniciar_por_fora()
        live = self.c.live
        self.tick(aguardar=False)
        liberar.set()
        live.aguardar(2)
        self.tick()
        self.assertEqual((obs.inicios, obs.paradas, obs.forcadas), ([], 0, []))
        self.assertEqual(self.encerradas, ["9"])
        self.assertIs(obs.servico, obs.original)

    def test_falha_rapida_no_terco_restaura_sem_esperar(self):
        self.tick()
        obs.desconectar()
        self.conferir_restaurado()
        self.assertLess(self.segundos, 10)
        self.assertIn("conexão com o YouTube falhou", obs.texto_log())
        self.assertIs(obs.cena_atual, obs.cenas["Missa"])

    def test_falha_rapida_na_live_manual_restaura_sem_esperar(self):
        self.pedir()
        self.tick()
        obs.desconectar()
        self.conferir_restaurado()
        self.assertLess(self.segundos, 10)
        self.assertIn("Iniciar transmissão", obs.texto_log())
        self.assertEqual(self.encerradas, ["9"])

    def test_abortar_forca_a_parada_da_principal_conectando(self):
        self.tick()
        self.tick(t.ESPERA_INICIO + 1)
        self.assertEqual(obs.forcadas, ["principal"])
        self.assertFalse(obs.principal.conectando)
        self.conferir_restaurado()
        self.assertIs(obs.cena_atual, obs.cenas["Missa"])

    def test_nao_restaura_enquanto_a_saida_principal_termina(self):
        self.ate_tocar()
        obs.parada_travada = True
        obs.midia_estado = obs.OBS_MEDIA_STATE_ENDED
        self.tick()
        self.tick()
        self.assertFalse(obs.obs_frontend_streaming_active())
        self.assertEqual(self.c.estado, t.ENCERRANDO)
        self.assertIsNot(obs.servico, obs.original)

    def test_repete_a_parada_a_cada_30_segundos(self):
        self.ate_tocar()
        obs.parada_travada = True
        obs.midia_estado = obs.OBS_MEDIA_STATE_ENDED
        self.tick()
        for esperado in (2, 3, 4):
            self.tick(t.ESPERA_PARADA - 1)
            self.assertEqual(obs.paradas, esperado - 1)
            self.tick(1)
            self.assertEqual(obs.paradas, esperado)
        self.assertIn((obs.LOG_ERROR, "A transmissão não parou; tentando de novo"), obs.logs)

    def test_nao_para_transmissao_nova_do_operador_ao_encerrar(self):
        self.ate_tocar()
        obs.desconectar()
        obs.iniciar_por_fora()
        self.tick()
        obs.conectar()
        self.tick(t.ESPERA_PARADA + 1)
        self.tick(t.ESPERA_PARADA + 1)
        self.assertEqual(obs.paradas, 0)
        self.assertNotIn("principal", obs.forcadas)

    def test_encerrar_facebook_com_a_manual_conectando(self):
        self.pedir()
        self.tick()
        self.c.comandos.put("encerrar_facebook")
        self.tick()
        self.assertEqual((self.encerradas, obs.forcadas), (["9"], []))
        obs.conectar()
        self.conferir_restaurado()
        self.assertEqual(obs.paradas, 1)

    def test_live_manual_que_a_meta_nao_responde(self):
        liberar = threading.Event()
        self.criar_live.side_effect = lambda *a: liberar.wait(5) and LIVE
        self.c.config.agendador_ativo = False
        self.c.comandos.put("manual")
        self.tick(aguardar=False)
        live = self.c.live
        self.tick(t.ESPERA_LIVE_MANUAL + 1, aguardar=False)
        self.assertEqual(self.c.estado, t.OCIOSO)
        liberar.set()
        live.aguardar(2)
        self.assertEqual((obs.inicios, self.encerradas), ([], ["9"]))

    # -- saída extra do Facebook -------------------------------------------------

    def test_saida_usa_os_encoders_da_principal(self):
        self.ate_tocar()
        saida = obs.saidas()[0]
        self.assertEqual((saida.video, saida.audio), ("video", "audio"))

    def terco_sem_conectar_o_facebook(self):
        self.tick()
        self.tick()
        obs.conectar()
        self.tick()
        self.tick()

    def test_saida_conectando_so_e_liberada_depois_do_prazo(self):
        self.terco_sem_conectar_o_facebook()
        saida = obs.saidas()[0]
        self.c.comandos.put("encerrar_facebook")
        self.tick()
        self.tick()
        self.assertEqual((obs.forcadas, saida.refs), ([], 1))
        self.tick(t.ESPERA_SAIDA)
        self.assertEqual(saida.refs, 0)

    def test_saida_que_conecta_depois_e_parada_e_liberada(self):
        self.terco_sem_conectar_o_facebook()
        saida = obs.saidas()[0]
        self.c.comandos.put("encerrar_facebook")
        self.tick()
        obs.conectar_facebook()
        self.tick()
        self.assertEqual((obs.forcadas, saida.refs), (["tercos_facebook"], 1))
        for _ in range(3):
            self.tick()
        self.assertEqual(saida.refs, 0)

    def test_saida_reconectando_espera_antes_de_forcar(self):
        self.ate_tocar()
        obs.saidas()[0].reconectando = True
        self.c.comandos.put("encerrar_facebook")
        self.tick()
        self.tick()
        self.assertEqual(obs.forcadas, [])
        self.tick(t.ESPERA_SAIDA)
        self.assertEqual(obs.forcadas, ["tercos_facebook"])

    def test_saida_que_nao_conecta_encerra_a_live(self):
        self.terco_sem_conectar_o_facebook()
        self.tick(t.ESPERA_SAIDA + 1)
        self.tick()
        self.assertIn("a saída não conectou", obs.texto_log())
        self.assertEqual(self.encerradas, ["9"])
        self.assertEqual(obs.saidas()[0].refs, 0)

    def test_saida_que_nao_inicia_encerra_a_live(self):
        obs.iniciar_saida_extra = False
        self.terco_sem_conectar_o_facebook()
        self.tick()
        self.assertIn("não iniciou a saída", obs.texto_log())
        self.assertEqual(self.encerradas, ["9"])
        self.assertEqual(obs.saidas()[0].refs, 0)

    def test_descarregar_libera_saida_ainda_conectando(self):
        self.terco_sem_conectar_o_facebook()
        self.descarregar()
        self.assertEqual(obs.saidas()[0].refs, 0)
        self.assertIs(obs.servico, obs.original)

    # -- vídeo e mensagens -------------------------------------------------------

    def test_fonte_recebe_o_video_sem_repetir(self):
        self.tick()
        self.assertEqual(obs.fonte.dados, {
            "is_local_file": True, "local_file": str(self.pasta / "misericordia" / "ana.mp4"),
            "looping": False, "restart_on_activate": False, "close_when_inactive": False,
            "clear_on_media_end": True, "speed_percent": 100})

    def test_tempo_parado_indica_video_que_nao_abriu(self):
        obs.midia_tempo = 500
        self.tick()
        self.tick()
        obs.conectar()
        self.tick()
        self.tick(t.ESPERA_FACEBOOK)
        self.tick(t.ESPERA_VIDEO + 1)
        self.assertIn("não tocou", obs.texto_log())
        self.assertEqual(self.c.historico.usos, {})

    def test_erro_inesperado_nao_expoe_o_texto(self):
        self.criar_live.side_effect = RuntimeError("SEGREDO")
        self.pedir()
        self.conferir_restaurado()
        self.assertIn("RuntimeError", obs.texto_log())

    def test_encerrar_a_live_tenta_tres_vezes(self):
        self.ate_tocar()
        self.encerrar_live.side_effect = [fb.ErroFacebook("fora do ar"), None]
        self.c.comandos.put("encerrar_facebook")
        self.tick()
        self.tick()
        self.assertEqual(self.encerrar_live.call_count, 2)
        self.assertIn("live encerrada", obs.texto_log())
        self.encerrar_live.reset_mock()
        self.encerrar_live.side_effect = fb.ErroFacebook("fora do ar")
        live = t.LiveFacebook("T", "D", self.c.avisos)
        live.criar()
        live.aguardar(2)
        live.cancelar()
        live.aguardar(2)
        self.tick()
        self.assertEqual(self.encerrar_live.call_count, 3)
        self.assertIn("encerre pela Página", obs.texto_log())

    def test_script_registra_e_remove_o_evento(self):
        obs.callbacks.clear()
        with patch.object(t, "controlador", self.c):
            t.script_load(None)
            self.assertEqual(obs.callbacks, [t._evento])
            t.script_unload()
        self.assertEqual(obs.callbacks, [])


class TesteConfig(Base):
    """Edição dos horários no painel."""

    def setUp(self):
        super().setUp()
        self.agora = datetime(2026, 12, 29, 14, 0)
        self.aplicar("18:00")

    def aplicar(self, horario, ativo=True):
        config = t.Config(
            agendador_ativo=ativo, pasta_videos=str(self.pasta), cena="Terço", fonte="Vídeo",
            chaves_youtube=dict(CHAVES), horarios={})
        try:
            config.horarios["misericordia"] = t.rodizio.ler_horario(horario)
        except ValueError:
            config.horarios["misericordia"] = None
        self.c.aplicar_config(config)

    def test_so_aceita_o_horario_depois_de_parar_de_digitar(self):
        for texto in ("1", "13", "13:", "13:0", "13:00"):
            self.aplicar(texto)
            self.tick()
        self.assertEqual(self.c.config.horarios, {})
        self.tick(t.ESPERA_EDICAO)
        self.assertEqual(self.c.config.horarios, {"misericordia": time(13)})
        self.assertNotIn("inválido", obs.texto_log())

    def test_horario_que_ja_passou_na_edicao_nao_dispara(self):
        self.aplicar("13:55")
        self.tick(t.ESPERA_EDICAO)
        self.tick()
        self.assertEqual(obs.inicios, [])

    def test_horario_futuro_dispara(self):
        self.aplicar("14:02")
        self.tick(t.ESPERA_EDICAO)
        self.agora = datetime(2026, 12, 29, 14, 2)
        self.tick()
        self.assertEqual(len(obs.inicios), 1)

    def test_ativar_o_agendador_nao_dispara_horario_passado(self):
        self.aplicar("18:00", ativo=False)
        self.agora = datetime(2026, 12, 29, 18, 5)
        self.aplicar("18:00")
        self.tick()
        self.assertEqual(obs.inicios, [])

    def test_obs_aberto_com_atraso_ainda_dispara(self):
        self.c.configurado = False
        self.agora = datetime(2026, 12, 29, 15, 5)
        self.aplicar("15:00")
        self.tick()
        self.assertEqual(len(obs.inicios), 1)

    def test_horario_invalido_desativa_o_terco(self):
        self.aplicar("15:3")
        self.tick(t.ESPERA_EDICAO)
        self.assertEqual(self.c.config.horarios, {})
        self.assertIn("inválido", obs.texto_log())


class TesteTextos(unittest.TestCase):
    def test_textos_reais_recebem_a_data(self):
        video = t.rodizio.Video("misericordia", Path("ana.mp4"), "misericordia/ana.mp4")
        titulo, descricao = t.ler_textos("misericordia", video, datetime(2026, 12, 29))
        self.assertIn("29/12/2026", titulo)
        self.assertNotIn("\n", titulo)
        self.assertIn("Reze conosco", descricao)


if __name__ == "__main__":
    unittest.main()
