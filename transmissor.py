"""Dispara os terços agendados, em threads do próprio programa.

Só há transmissão e conversão enquanto a janela está aberta (`painel.py` cria o `Motor`).
"""
import logging
import queue
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import agenda as ag
import caminhos
import configuracao
import facebook_api as fb
import midia
import preparo
import processos
import registro
import rodizio
from live_facebook import descrever
from transmissao import Destino, Transmissao

YOUTUBE = "rtmps://a.rtmps.youtube.com:443/live2"
JANELA_FACEBOOK = 150            # a Meta aceita reconectar na mesma URL por 2 a 3 minutos
TENTATIVAS_ENCERRAR = 3
LIMITE_ENCERRAR = 5
PAUSA_ENCERRAR = 2
REPETIR_ENCERRAMENTO = 300
DESISTIR_DA_LIVE = timedelta(days=2)
LIVE_ENCERRADA = {"VOD", "LIVE_STOPPED", "PROCESSING"}  # status que confirmam o fim
PAUSA_CRIAR_LIVE = 15            # quando o pedido certamente não chegou à Meta
ESPERA_ENCERRAMENTOS = 30        # pelas threads que encerram lives, ao fechar
ANTECEDENCIA_SEM_CONVERSAO = timedelta(minutes=5)

PERDIDO_FECHADO = "O programa estava fechado no horário"
PERDIDO_SEM_CONFIRMACAO = "Programa aberto com atraso e a transmissão não foi confirmada"
PERDIDO_OCUPADO = "Outra transmissão ainda estava no ar"
PERDIDO_SEM_RESPOSTA = "O computador estava suspenso ou o programa não respondeu no horário"
INTERROMPIDO = "O programa fechou durante a transmissão; não foi retransmitido"
PARADO_PELO_BOTAO = "Interrompido pelo botão Parar transmissão"
OBS_ABERTO = "OBS aberto"
OBS_NAO_VERIFICADO = "Não foi possível verificar se o OBS está aberto"
PAUSA_OBS = 5                    # entre as verificações enquanto um terço espera
VIGIA_OBS = 10                   # entre as verificações para o aviso da tela


class Falha(Exception):
    """Motivo pelo qual um terço não pôde ser transmitido."""


class Transmissor:
    def __init__(self, agenda, preparador, api=fb, envio=processos.Envio,
                 agora=datetime.now, relogio=time.monotonic, pausar=time.sleep,
                 aberto_em=None, confirmados=None, verificar_obs=processos.obs_aberto):
        self.agenda = agenda
        self.preparador = preparador
        self.api = api
        self.envio = envio
        self.agora = agora
        self.relogio = relogio
        self.pausar = pausar
        self.verificar_obs = verificar_obs
        self.bloqueios = {}        # item -> motivo pelo qual o OBS o impede
        self.proxima_verificacao = 0.0
        self.aberto_em = aberto_em or agora()
        self.confirmados = set() if confirmados is None else confirmados
        self.parada = threading.Event()
        self.motivo_parada = PARADO_PELO_BOTAO
        self.tentativas, self.limite = TENTATIVAS_ENCERRAR, LIMITE_ENCERRAR
        self.atual = None          # Transmissao em curso
        self.item = None
        self.video = None
        self.live = None           # (id, token)
        self.avisos = []
        self.anotado = False
        self.ocupado_ate_agora = False
        self.proxima_limpeza = 0.0
        self.prazo = 0.0           # até quando insistir em quem não entrou no ar
        self.tentar_live_em = None
        self.encerrando = {}       # live_id -> thread
        self.encerradas = queue.Queue()
        self.sem_gravar = []       # conclusões que o banco recusou

    def recuperar(self):
        """Depois de uma queda: marca a falha e encerra as lives que ficaram abertas."""
        if self.agenda.interrompidos(INTERROMPIDO):
            logging.error(INTERROMPIDO)
        self.agenda.esquecer_erros_de_preparo()  # reiniciar permite tentar de novo
        self._encerrar_pendentes()

    # -- ciclo ----------------------------------------------------------------

    def atrasado_na_abertura(self, item):
        """O horário passou com o programa fechado: só transmite se o usuário confirmar."""
        return item.momento < self.aberto_em and item.id not in self.confirmados

    def _motivo_perdido(self, item):
        if item.id in self.bloqueios:
            return self.bloqueios[item.id]
        if item.momento < self.aberto_em:
            if self.aberto_em - item.momento > rodizio.TOLERANCIA:
                return PERDIDO_FECHADO
            if item.id not in self.confirmados:
                return PERDIDO_SEM_CONFIRMACAO
        return PERDIDO_OCUPADO if self.ocupado_ate_agora else PERDIDO_SEM_RESPOSTA

    def tick(self):
        agora = self.agora()
        self.aberto_em = min(self.aberto_em, agora)  # o relógio pode ter sido corrigido
        self._recolher()
        self._gravar_pendentes()
        for item in self.agenda.marcar_perdidos(agora, self._motivo_perdido):
            logging.warning("%s de %s: perdido", rodizio.NOMES[item.terco],
                            item.data.strftime("%d/%m"))
        if self.atual:
            self._acompanhar()
            return
        self.ocupado_ate_agora = False
        self._limpar_parada()
        item = self.agenda.a_disparar(agora, lambda i: not self.atrasado_na_abertura(i))
        if item:
            if not self._bloqueado_pelo_obs(item):
                self._iniciar(item)
        elif self.relogio() >= self.proxima_limpeza:
            self._encerrar_pendentes()

    def _bloqueado_pelo_obs(self, item):
        """Com a opção ligada, só libera se for certo que o OBS está fechado."""
        try:
            ativo = configuracao.ler().bloquear_com_obs
        except (OSError, fb.ErroFacebook):
            ativo = True
        if not ativo:
            self.bloqueios.pop(item.id, None)
            return False
        if item.id in self.bloqueios and self.relogio() < self.proxima_verificacao:
            return True
        aberto = self.verificar_obs()
        if aberto is False:
            if self.bloqueios.pop(item.id, None):
                self.agenda.anotar(item.id, "")
            return False
        motivo = OBS_ABERTO if aberto else OBS_NAO_VERIFICADO
        if self.bloqueios.get(item.id) != motivo:
            logging.warning("%s: aguardando. %s", rodizio.NOMES[item.terco], motivo)
            self.agenda.anotar(item.id, f"Aguardando: {motivo}")
        self.bloqueios[item.id] = motivo
        self.proxima_verificacao = self.relogio() + PAUSA_OBS
        return True

    def _limpar_parada(self):
        self.parada.clear()
        self.motivo_parada = PARADO_PELO_BOTAO

    def _iniciar(self, item):
        if not self.agenda.reivindicar(item.id):
            return
        item = self.agenda.obter(item.id)  # a gravação pode ter sido trocada há pouco
        self.item, self.avisos, self.anotado, self.live = item, [], False, None
        self.tentar_live_em = None
        self.prazo = (self.relogio()
                      + (item.momento + rodizio.TOLERANCIA - self.agora()).total_seconds())
        nome = rodizio.NOMES[item.terco]
        logging.info("%s: preparando para entrar no ar", nome)
        try:
            self._montar(item)
        except (Falha, rodizio.ErroRodizio, fb.ErroFacebook) as erro:
            self._concluir(ag.FALHOU, str(erro))
        except Exception as erro:  # o item não pode ficar "transmitindo"
            logging.exception("Falha ao iniciar")
            self._concluir(ag.FALHOU, f"Erro interno ({type(erro).__name__}); veja o log")

    def _montar(self, item):
        config = configuracao.ler()
        ffmpeg = configuracao.localizar_ffmpeg(config)
        if not ffmpeg:
            raise Falha("ffmpeg não encontrado; confira as configurações")
        arquivo, duracao = self._arquivo(config, item, configuracao.localizar_ffprobe(ffmpeg))
        recuperar = processos.ffmpeg_aceita(ffmpeg, "readrate_catchup")
        destinos = []
        if config.youtube_ativo:
            chave = config.chaves_youtube.get(item.terco, "")
            if chave:
                registro.proteger(chave)
                destinos.append(Destino("YouTube", f"{YOUTUBE}/{chave}"))
            else:
                self.avisos.append("YouTube: falta a chave nas configurações")
        if config.facebook_ativo:
            url = self._criar_live(item)
            if url:
                destinos.append(Destino("Facebook", url, JANELA_FACEBOOK))
        if not destinos and self.tentar_live_em is None:
            raise Falha("Nenhum destino disponível. " + "; ".join(self.avisos))

        def lancar(destino, posicao):
            comando = midia.comando_envio(ffmpeg, arquivo, destino.url, posicao, recuperar)
            return self.envio(comando, destino.nome)

        self.atual = Transmissao(destinos, lancar, self.relogio, duracao, self.prazo)
        self.atual.tick()

    def _arquivo(self, config, item, ffprobe):
        """Gravação do item ou, se sumiu ou não serve, outra escolhida pelo rodízio."""
        preferida = None
        if item.gravacao:
            preferida = ag.video_do_item(config.pasta_videos, item)
            if not preferida.caminho.is_file():
                self.avisos.append(f"{item.gravacao} não foi encontrado")
                preferida = None
        if preferida is None:
            preferida = rodizio.escolher_video(config.pasta_videos, item.terco, item.data,
                                               self._historico())
        arquivo, duracao, aviso = self.preparador.na_hora(preferida.relativo, preferida.caminho,
                                                          ffprobe)
        video = preferida
        if arquivo is None:
            self.avisos.append(f"{preferida.relativo}: {aviso}")
            for video in rodizio.listar_videos(config.pasta_videos, item.terco, item.data):
                pronto = self.preparador.pronto(video.relativo, video.caminho)
                if pronto:
                    arquivo, duracao = pronto
                    break
            else:
                raise Falha("; ".join(self.avisos) + "; não há outra gravação pronta")
            self.avisos.append(f"usada {video.relativo}")
        elif aviso:
            self.avisos.append(aviso)
        self.video = video
        if video.relativo != item.gravacao:
            self.agenda.definir_gravacao(item.id, video.relativo)
            self.avisos.append(f"gravação trocada para {video.relativo}")
        return arquivo, duracao

    def _historico(self):
        return rodizio.Historico(configuracao.pasta_dados() / "historico.json")

    def _criar_live(self, item):
        """Cria a live e devolve a URL de envio; uma falha não impede o YouTube.

        Só agenda nova tentativa se o pedido certamente não chegou à Meta.
        """
        self.tentar_live_em = None
        try:
            config = self.api.carregar_config()
            token = config["token_pagina"]
            registro.proteger(token)
            titulo, descricao = rodizio.ler_textos(caminhos.TEXTOS, item.terco, self.video,
                                                   item.data, logging.warning)
            live, aviso = self.api.criar_live_tolerante(
                config["pagina_id"], token, titulo, descricao,
                config.get("paginas_post_cruzado", []))
            if aviso:
                logging.warning("%s", registro.ocultar(aviso))
                self.avisos.append("Facebook: post cruzado recusado")
            self.live = (live["id"], token)
            self.agenda.guardar_live(live["id"], self.agora())
            url = live["secure_stream_url"]
            servidor, chave = self.api.separar_url(url)
            registro.proteger(url, chave, chave.partition("?")[0])
        except Exception as erro:
            detalhe = ("configuração ou resposta incompleta" if isinstance(erro, KeyError)
                       else registro.ocultar(descrever(erro)))
            repetir = (getattr(erro, "nao_enviado", False)
                       and self.relogio() + PAUSA_CRIAR_LIVE < self.prazo)
            if repetir:
                self.tentar_live_em = self.relogio() + PAUSA_CRIAR_LIVE
                logging.warning("Facebook: sem acesso à Meta; vou tentar de novo. %s", detalhe)
                return None
            if getattr(erro, "incerto", not isinstance(erro, (fb.ErroFacebook, KeyError))):
                detalhe += ". CONFIRA A PÁGINA: a live pode ter sido criada"
            self.avisos.append(f"Facebook: não criei a live. {detalhe}")
            logging.error("%s", self.avisos[-1])
            self._soltar_live()  # criada, mas sem URL utilizável
            return None
        return url

    def _tentar_live_de_novo(self):
        if self.tentar_live_em is None or self.relogio() < self.tentar_live_em:
            return
        url = self._criar_live(self.item)
        if url:
            self.atual.destinos.append(Destino("Facebook", url, JANELA_FACEBOOK))

    def _acompanhar(self):
        self.ocupado_ate_agora = True
        if self.parada.is_set():
            self.atual.parar()
            self._anotar()
            self._concluir(ag.FALHOU, self.motivo_parada)
            return
        self._tentar_live_de_novo()
        self.atual.tick()
        self._anotar()
        if any(d.nome == "Facebook" and d.desistiu for d in self.atual.destinos):
            self._soltar_live()  # não espera o fim do YouTube
        if self.atual.terminada and self.tentar_live_em is None:
            sucesso, motivo = self.atual.resumo()
            if motivo:
                self.avisos.append(motivo)
            self._concluir(ag.TRANSMITIDO if sucesso else ag.FALHOU, "")

    def _anotar(self):
        """Só entra no histórico o que realmente foi ao ar."""
        if self.anotado or not (self.atual and self.atual.no_ar):
            return
        try:
            historico = self._historico()
            if historico.aviso:
                logging.warning(historico.aviso)
            historico.registrar(self.video, self.agora())
            self.anotado = True
        except OSError as erro:  # tenta de novo no próximo ciclo
            logging.warning("Não consegui gravar o histórico (%s)", type(erro).__name__)

    def _concluir(self, situacao, motivo):
        """Para os envios, grava o resultado e encerra a live, mesmo que o banco falhe."""
        if self.atual:
            self.atual.parar()
        self.atual = None
        self.tentar_live_em = None
        self._limpar_parada()
        motivo = registro.ocultar("; ".join(p for p in (motivo, *self.avisos) if p))
        logging.info("%s: %s. %s", rodizio.NOMES[self.item.terco], situacao, motivo)
        self.sem_gravar.append((self.item.id, situacao, motivo))
        self._gravar_pendentes()
        if self.live:
            live, self.live = self.live, None
            self._encerrar_live(*live)

    def _gravar_pendentes(self):
        while self.sem_gravar:
            try:
                self.agenda.concluir(*self.sem_gravar[0])
            except sqlite3.Error as erro:  # tenta de novo no próximo ciclo
                logging.error("Não consegui gravar a agenda (%s)", type(erro).__name__)
                return
            self.sem_gravar.pop(0)

    def estado(self):
        """Resumo do envio em curso para a tela: (no ar, segundos, {destino: situação}, restante)."""
        if not self.atual:
            return None
        destinos = {}
        for d in self.atual.destinos:
            if d.concluido:
                destinos[d.nome] = "completo"
            elif d.desistiu:
                destinos[d.nome] = "fora do ar"
            elif not d.esteve_no_ar:
                destinos[d.nome] = "conectando"
            else:
                destinos[d.nome] = "no ar" if d.processo and d.caiu_em is None else "reconectando"
        if self.tentar_live_em is not None:
            destinos["Facebook"] = "aguardando conexão"
        decorrido, restante = self.atual.tempos()
        return self.atual.no_ar, decorrido, destinos, restante

    # -- Facebook -------------------------------------------------------------

    def _pedir_fim(self, live_id, token):
        """True se a live está comprovadamente encerrada. Não usa o banco (roda em threads)."""
        for tentativa in range(1, self.tentativas + 1):
            try:
                self.api.encerrar_live(live_id, token, self.limite)
            except Exception as erro:
                falha = registro.ocultar(descrever(erro))
                # O código 100 também cobre falta de permissão: só o status confirma.
                if getattr(erro, "codigo", None) == 100 and self._ja_encerrada(live_id, token):
                    return True
                if tentativa < self.tentativas:
                    self.pausar(PAUSA_ENCERRAR)
            else:
                logging.info("Facebook: live encerrada")
                return True
        logging.error("Facebook: não encerrei a live %s; confira a Página. %s", live_id, falha)
        return False

    def _ja_encerrada(self, live_id, token):
        try:
            return self.api.consultar_live(live_id, token).get("status") in LIVE_ENCERRADA
        except Exception:
            return False

    def _resultado_do_fim(self, live_id, encerrada):
        if not encerrada:
            self.proxima_limpeza = self.relogio() + REPETIR_ENCERRAMENTO
            return
        try:
            self.agenda.esquecer_live(live_id)
        except sqlite3.Error as erro:  # a limpeza periódica confere de novo
            logging.error("Não consegui gravar a agenda (%s)", type(erro).__name__)

    def _encerrar_live(self, live_id, token):
        self._resultado_do_fim(live_id, self._pedir_fim(live_id, token))

    def _soltar_live(self):
        """Encerra a live atual em outra thread, sem parar a supervisão dos envios."""
        if not self.live:
            return
        (live_id, token), self.live = self.live, None
        thread = threading.Thread(
            target=lambda: self.encerradas.put((live_id, self._pedir_fim(live_id, token))),
            daemon=True)
        self.encerrando[live_id] = thread
        thread.start()

    def _recolher(self):
        while not self.encerradas.empty():
            live_id, encerrada = self.encerradas.get()
            self.encerrando.pop(live_id, None)
            self._resultado_do_fim(live_id, encerrada)

    def _encerrar_pendentes(self):
        self.proxima_limpeza = self.relogio() + REPETIR_ENCERRAMENTO
        for live_id, criada in self.agenda.lives_abertas():
            if live_id in self.encerrando:
                continue
            try:
                token = self.api.carregar_config()["token_pagina"]
            except Exception as erro:
                logging.error("Facebook: sem token para encerrar a live (%s)",
                              type(erro).__name__)
                return
            registro.proteger(token)
            self._encerrar_live(live_id, token)
            if self.agora() - criada > DESISTIR_DA_LIVE:  # depois de uma última tentativa
                logging.error("Facebook: desisti da live %s; confira a Página", live_id)
                self.agenda.esquecer_live(live_id)

    def apressar(self):
        """O Windows está saindo: uma tentativa curta; a próxima abertura completa o que faltar."""
        self.tentativas, self.limite = 1, 3

    def encerrar(self):
        """O programa está fechando."""
        if self.atual:
            self.atual.parar()
            self._anotar()
            self._concluir(ag.FALHOU, INTERROMPIDO)
        fim = time.monotonic() + ESPERA_ENCERRAMENTOS
        for thread in list(self.encerrando.values()):
            thread.join(max(0, fim - time.monotonic()))
        self._recolher()


# -- preparo em segundo plano --------------------------------------------------

def horario_proximo(agenda, agora):
    """Há transmissão no ar ou prestes a começar: não é hora de converter."""
    return any(i.situacao == ag.TRANSMITINDO or (
        i.situacao == ag.AGENDADO
        and -rodizio.TOLERANCIA <= i.momento - agora <= ANTECEDENCIA_SEM_CONVERSAO)
        for i in agenda.listar())


def preparar_proximo(preparador, agenda):
    """Prepara o primeiro arquivo agendado que ainda precisa; um por chamada."""
    config = configuracao.ler()
    ffmpeg = configuracao.localizar_ffmpeg(config)
    ffprobe = configuracao.localizar_ffprobe(ffmpeg)
    if not (ffmpeg and ffprobe and config.pasta_videos):
        return
    for item in agenda.listar():
        if (item.situacao == ag.AGENDADO and item.gravacao and preparador.preparar(
                item.gravacao, Path(config.pasta_videos) / item.gravacao, ffmpeg, ffprobe)):
            return


class Motor:
    """Threads do transmissor e do preparo, vivas enquanto o programa estiver aberto.

    A tela só usa os eventos e o conjunto de confirmados; cada thread abre a sua `Agenda`.

    Exemplo:
        motor = Motor(pasta / "agenda.db")
        motor.iniciar()
        ...
        motor.fechar()
        motor.aguardar(30)
    """

    def __init__(self, banco, **opcoes):
        self.banco = banco
        self.opcoes = opcoes
        self.aberto_em = datetime.now()
        self.confirmados = set()
        self.obs = False           # último resultado para a tela: True, False ou None
        self.situacao = None       # `Transmissor.estado()` para a tela
        self.fechando = threading.Event()
        self.acordar = threading.Event()
        self._pedido = None        # (motivo, urgente)
        self._threads = [threading.Thread(target=alvo, daemon=True)
                         for alvo in (self._transmitir, self._preparar, self._vigiar_obs)]

    def iniciar(self):
        for thread in self._threads:
            thread.start()

    @property
    def ativo(self):
        return self._threads[0].is_alive()

    def confirmar(self, item_id):
        self.confirmados.add(item_id)
        self.acordar.set()

    def parar_transmissao(self, motivo=PARADO_PELO_BOTAO, urgente=False):
        self._pedido = (motivo, urgente)
        self.acordar.set()

    def fechar(self, urgente=False):
        if urgente:
            self._pedido = (INTERROMPIDO, True)
        self.fechando.set()
        self.acordar.set()

    def aguardar(self, limite):
        """True se as threads terminaram em até `limite` segundos."""
        fim = time.monotonic() + limite
        for thread in self._threads:
            if thread.is_alive():
                thread.join(max(0, fim - time.monotonic()))
        return not any(t.is_alive() for t in self._threads)

    def _atender(self, transmissor):
        pedido, self._pedido = self._pedido, None
        if pedido:
            motivo, urgente = pedido
            if urgente:
                transmissor.apressar()
            if transmissor.atual:
                transmissor.motivo_parada = motivo
                transmissor.parada.set()

    def _vigiar_obs(self):
        """Alimenta o aviso da tela; o bloqueio faz a própria verificação na hora."""
        anterior = False
        while not self.fechando.is_set():
            try:
                ativo = configuracao.ler().bloquear_com_obs
                self.obs = processos.obs_aberto() if ativo else False
                if self.obs != anterior:
                    logging.info("OBS: %s", {True: "aberto", False: "sem bloqueio",
                                             None: "não verificado"}[self.obs])
                    anterior = self.obs
            except Exception:
                logging.exception("Falha ao verificar o OBS")
                self.obs = None
            self.fechando.wait(VIGIA_OBS)

    def _transmitir(self):
        agenda = ag.Agenda(self.banco)
        preparador = preparo.Preparador(agenda, configuracao.pasta_cache(), lambda: True)
        transmissor = Transmissor(agenda, preparador, aberto_em=self.aberto_em,
                                  confirmados=self.confirmados, **self.opcoes)
        try:
            try:
                transmissor.recuperar()
            except Exception:
                logging.exception("Falha na recuperação")
            while not self.fechando.is_set():
                try:
                    self._atender(transmissor)
                    transmissor.tick()
                    self.situacao = transmissor.estado()
                    self.aberto_em = transmissor.aberto_em
                except Exception:  # uma falha não pode derrubar o transmissor
                    logging.exception("Falha no ciclo do transmissor")
                self.acordar.wait(1)
                self.acordar.clear()
        finally:
            self._atender(transmissor)
            transmissor.encerrar()
            agenda.fechar()

    def _preparar(self):
        agenda = ag.Agenda(self.banco)
        preparador = preparo.Preparador(
            agenda, configuracao.pasta_cache(), self.fechando.is_set,
            adiar=lambda: horario_proximo(agenda, datetime.now()))
        while not self.fechando.wait(5):
            try:
                preparar_proximo(preparador, agenda)
            except Exception:
                logging.exception("Falha no preparo dos vídeos")
        agenda.fechar()
