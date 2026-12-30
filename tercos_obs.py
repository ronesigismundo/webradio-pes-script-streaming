"""Script do OBS: terços agendados e live manual no Facebook sem clique.

Carregue em Ferramentas > Scripts (OBS 30 ou mais novo).

- Terço agendado: a transmissão principal passa temporariamente para a chave do YouTube
  daquele terço, e o Facebook sai por uma saída própria do script.
- Live manual (botão ou atalho): a principal passa temporariamente para a live criada
  no Facebook pela API.
- O "Iniciar transmissão" normal do OBS não é alterado.

O OBS roda os timers na thread gráfica e os eventos e botões na thread da interface. Botões
e atalho só enfileiram comandos para `Controlador.tick`. A cena só é trocada em
`Controlador.evento`: trocá-la pelo timer travaria o OBS, pois ele esperaria a interface
segurando o GIL. As chamadas à Meta rodam em outras threads, que nunca usam o obspython.
"""
import queue
import threading
import time
import traceback
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

import obspython as obs

import facebook_api as fb
import obs_saidas
import rodizio
from live_facebook import LiveFacebook, descrever

PASTA_TEXTOS = Path(__file__).resolve().parent / "textos"
NOMES = {rodizio.MISERICORDIA: "Terço da Misericórdia", rodizio.MARIANO: "Terço Mariano"}
HORARIOS_PADRAO = {rodizio.MISERICORDIA: "15:00", rodizio.MARIANO: "18:00"}
# Mesmo tipo e servidor do serviço nativo, para manter os ajustes recomendados do encoder.
SERVICO_YOUTUBE = {"service": "YouTube - RTMPS", "server": "rtmps://a.rtmps.youtube.com:443/live2"}

INTERVALO_MS = 500
ESPERA_INICIO = 90          # principal conectar
ESPERA_FACEBOOK = 30        # antes de tocar o vídeo sem o Facebook
ESPERA_SAIDA = 60           # saída extra conectar
ESPERA_LIVE_MANUAL = 60     # a Meta responder
ESPERA_VIDEO = 15           # o vídeo começar a andar
ESPERA_PARADA = 30          # entre as tentativas de parar
ESPERA_EDICAO = 5           # sem digitar, para aceitar um horário novo
LIMITE_DESCARREGAR = 25     # espera pelas chamadas à Meta
DURACAO_MAXIMA = 60 * 60

OCIOSO = "ocioso"
PREPARANDO_MANUAL = "preparando live manual"
MANUAL = "live manual"
INICIANDO = "iniciando terço"
AGUARDANDO_FACEBOOK = "aguardando Facebook"
TOCANDO = "tocando terço"
ENCERRANDO = "encerrando"

DICA_MANUAL = ("Nada foi transmitido. Use o 'Iniciar transmissão' normal do OBS "
               "e clique em 'Transmitir ao vivo' no Facebook.")


@dataclass
class Config:
    agendador_ativo: bool = False
    facebook_ativo: bool = True
    horarios: dict = field(default_factory=lambda: {
        terco: rodizio.ler_horario(texto) for terco, texto in HORARIOS_PADRAO.items()})
    pasta_videos: str = ""
    cena: str = ""
    fonte: str = ""
    chaves_youtube: dict = field(default_factory=dict)
    titulo_manual: str = ""
    descricao_manual: str = ""


def registrar(mensagem, nivel=None):
    obs.script_log(obs.LOG_INFO if nivel is None else nivel, mensagem)


def avisar(mensagem):
    registrar(mensagem, obs.LOG_WARNING)


def ler_textos(terco, video, dia):
    """Título (1ª linha) e descrição do terço; um arquivo ausente não impede a live."""
    try:
        texto = (PASTA_TEXTOS / f"{terco}.txt").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        avisar(f"Não consegui ler textos/{terco}.txt; usando um título simples")
        texto = NOMES[terco] + " - {data}"
    titulo, _, descricao = texto.strip().partition("\n")
    return tuple(rodizio.preencher(parte.strip(), dia, video.misterio, video.pessoa)
                 for parte in (titulo, descricao))


class Controlador:
    """Máquina de estados das transmissões, avançada por `tick` a cada meio segundo."""

    def __init__(self, agora=datetime.now, relogio=time.monotonic):
        self.agora = agora
        self.relogio = relogio
        self.config = Config()
        self.comandos = queue.Queue()
        self.avisos = queue.Queue()
        self.agenda = rodizio.Agenda()
        self.historico = rodizio.Historico(fb.caminho_config().with_name("historico.json"))
        self.troca = obs_saidas.TrocaServico()
        self.estado = OCIOSO
        self.desde = 0.0
        self.live = None
        self.lives = []
        self.saida = None
        self.saidas_encerrando = []
        self.configurado = False
        self.horarios_pedidos = {}
        self.edicoes = {}
        # Estado da transmissão principal, informado pelos eventos do OBS.
        self.inicio_pendente = None
        self.pedi_inicio = False
        self.meu_inicio = False
        self.inicio_externo = False
        self.parou_antes = False
        self.cenas = None  # (cena do terço, cena anterior)
        self._zerar()

    def _zerar(self):
        self.terco = None
        self.video = None
        self.fonte_preparada = False
        self.facebook_dispensado = False
        self.saida_anunciada = False
        self.saida_desde = 0.0
        self.no_ar = False
        self.parar_ao_conectar = False
        self.tempo_midia = 0
        self.tocando = False
        self.ultima_parada = 0.0

    def _mudar(self, estado):
        self.estado = estado
        self.desde = self.relogio()

    def _decorrido(self):
        return self.relogio() - self.desde

    # -- configuração -----------------------------------------------------------

    def aplicar_config(self, nova):
        """Adota o painel. Horário editado só vale depois de `ESPERA_EDICAO` sem mudar."""
        if not self.configurado:
            # Ao abrir o OBS vale o que está salvo, com a tolerância de atraso.
            self.configurado = True
            self.horarios_pedidos = dict(nova.horarios)
            for terco, horario in nova.horarios.items():
                if horario is None:
                    self._horario_invalido(terco)
            self.config = replace(nova, horarios={t: h for t, h in nova.horarios.items() if h})
            return
        ativou = nova.agendador_ativo and not self.config.agendador_ativo
        for terco, horario in nova.horarios.items():
            if horario != self.horarios_pedidos.get(terco):
                self.horarios_pedidos[terco] = horario
                self.edicoes[terco] = (self.relogio(), self.agora())
        efetivos = {t: h for t, h in self.config.horarios.items() if t not in self.edicoes}
        self.config = replace(nova, horarios=efetivos)
        if ativou:
            for terco, horario in efetivos.items():
                self.agenda.ignorar_passado(self.agora(), terco, horario)

    def _aplicar_edicoes(self):
        for terco, (instante, momento) in list(self.edicoes.items()):
            if self.relogio() - instante < ESPERA_EDICAO:
                continue
            del self.edicoes[terco]
            horario = self.horarios_pedidos[terco]
            if horario is None:
                self._horario_invalido(terco)
                continue
            self.agenda.ignorar_passado(momento, terco, horario)
            self.config.horarios[terco] = horario
            registrar(f"{NOMES[terco]}: horário {horario:%H:%M}")

    def _horario_invalido(self, terco):
        registrar(f"Horário inválido do {NOMES[terco]}; use HH:MM", obs.LOG_ERROR)

    # -- eventos do OBS (thread da interface) ------------------------------------

    def evento(self, evento):
        try:
            if evento == obs.OBS_FRONTEND_EVENT_STREAMING_STARTING:
                self._ao_iniciar()
            elif evento == obs.OBS_FRONTEND_EVENT_STREAMING_STARTED:
                self.inicio_pendente = None
            elif evento == obs.OBS_FRONTEND_EVENT_STREAMING_STOPPED:
                self.inicio_pendente = None
                if self.meu_inicio:
                    self.meu_inicio = False
                    self.parou_antes = True
                self._voltar_cena()
        except Exception as erro:
            self._registrar_falha(erro)

    def _ao_iniciar(self):
        self.inicio_pendente = self.relogio()
        self.meu_inicio, self.pedi_inicio = self.pedi_inicio, False
        if not self.meu_inicio:
            self.inicio_externo = True
            self.cenas = None
        elif self.estado == INICIANDO:
            anterior = self._cena_atual()
            if anterior != self.config.cena and self._mostrar_cena(self.config.cena):
                self.cenas = (self.config.cena, anterior)

    def _voltar_cena(self):
        if not self.cenas:
            return
        (do_terco, anterior), self.cenas = self.cenas, None
        # Só volta se o operador não tiver escolhido outra cena.
        if self._cena_atual() == do_terco:
            self._mostrar_cena(anterior)

    def _cena_atual(self):
        cena = obs.obs_frontend_get_current_scene()
        if not cena:
            return ""
        try:
            return obs.obs_source_get_name(cena)
        finally:
            obs.obs_source_release(cena)

    def _mostrar_cena(self, nome):
        """Somente na thread da interface."""
        cena = obs.obs_get_source_by_name(nome)
        if not cena:
            return False
        try:
            obs.obs_frontend_set_current_scene(cena)
        finally:
            obs.obs_source_release(cena)
        return True

    def ocupado(self):
        """Há transmissão principal no ar, terminando ou ainda conectando."""
        if obs_saidas.principal_ativa():
            return True
        # Uma falha imediata pode não gerar o evento de parada, por isso o prazo.
        return (self.inicio_pendente is not None
                and self.relogio() - self.inicio_pendente < ESPERA_INICIO)

    def _pedir_inicio(self):
        self.pedi_inicio = True
        self.meu_inicio = self.inicio_externo = self.parou_antes = False
        obs.obs_frontend_streaming_start()

    # -- ciclo ----------------------------------------------------------------

    def tick(self):
        try:
            self._entregar_avisos()
            self._avancar_saidas()
            # O estado avança antes de comandos e agenda: o que eles iniciam só é tratado no
            # ciclo seguinte, quando o OBS já aplicou as mudanças na fonte.
            self._avancar()
            self._executar_comandos()
            self._verificar_agenda()
        except Exception as erro:  # uma falha não pode matar o timer
            self._registrar_falha(erro)

    def _registrar_falha(self, erro):
        local = traceback.extract_tb(erro.__traceback__)[-1]
        registrar(f"Falha interna em {Path(local.filename).name}:{local.lineno}: "
                  f"{type(erro).__name__}", obs.LOG_ERROR)

    def _avancar_saidas(self):
        agora = self.relogio()
        self.saidas_encerrando = [s for s in self.saidas_encerrando
                                  if not s.avancar(agora, ESPERA_SAIDA)]

    def _entregar_avisos(self):
        niveis = {"info": obs.LOG_INFO, "aviso": obs.LOG_WARNING, "erro": obs.LOG_ERROR}
        while not self.avisos.empty():
            nivel, mensagem = self.avisos.get()
            registrar(mensagem, niveis[nivel])
        if self.historico.aviso:
            avisar(self.historico.aviso)
            self.historico.aviso = ""

    def _executar_comandos(self):
        acoes = {"manual": self._iniciar_manual, "encerrar_facebook": self._encerrar_a_pedido}
        while not self.comandos.empty():
            acoes[self.comandos.get()]()

    def _verificar_agenda(self):
        self._aplicar_edicoes()
        if not self.config.agendador_ativo:
            return
        agora = self.agora()
        for terco, horario in self.config.horarios.items():
            acao = self.agenda.verificar(agora, terco, horario,
                                         self.historico.ultima_exibicao(terco))
            if acao == "pular":
                avisar(f"{NOMES[terco]}: pulado, atraso maior que 10 minutos")
            elif acao == "disparar":
                self._iniciar_terco(terco)

    def _avancar(self):
        passos = {OCIOSO: self._ocioso, PREPARANDO_MANUAL: self._preparando_manual,
                  MANUAL: self._manual, INICIANDO: self._iniciando,
                  AGUARDANDO_FACEBOOK: self._aguardando_facebook, TOCANDO: self._tocando,
                  ENCERRANDO: self._encerrando}
        passos[self.estado]()

    def _ocioso(self):
        if self.troca.pendente and not self.ocupado():
            self.troca.restaurar()

    # -- live manual ------------------------------------------------------------

    def _iniciar_manual(self):
        if self.estado != OCIOSO or self.ocupado():
            avisar("Pedido ignorado: já há transmissão ou live em preparação")
            return
        dia = self.agora()
        titulo = rodizio.preencher(self.config.titulo_manual, dia).strip()
        self._criar_live(titulo or "Transmissão ao vivo",
                         rodizio.preencher(self.config.descricao_manual, dia))
        self._mudar(PREPARANDO_MANUAL)
        registrar("Criando a live no Facebook; a transmissão começa quando a Meta responder")

    def _preparando_manual(self):
        if self.ocupado():
            avisar("A transmissão começou por outro meio; a live criada pelo script será "
                   "encerrada e o OBS não será alterado")
            self._encerrar_facebook()
            self._mudar(OCIOSO)
        elif self.live.destino:
            servidor, chave = self.live.destino
            try:
                self.troca.aplicar("rtmp_custom",
                                   {"server": servidor, "key": chave, "use_auth": False})
                self._pedir_inicio()
            except Exception:
                registrar(f"Não consegui preparar o OBS. {DICA_MANUAL}", obs.LOG_ERROR)
                self._encerrar_facebook()
                self.troca.restaurar()
                self._mudar(OCIOSO)
                raise
            self._mudar(MANUAL)
        elif self.live.falhou or self._decorrido() > ESPERA_LIVE_MANUAL:
            registrar(f"A live manual não foi criada. {DICA_MANUAL}", obs.LOG_ERROR)
            self._encerrar_facebook()
            self._mudar(OCIOSO)

    def _manual(self):
        if obs.obs_frontend_streaming_active():
            if self.parar_ao_conectar:
                self._finalizar(parar=True)
            elif not self.no_ar:
                self.no_ar = True
                registrar("Live manual no ar no Facebook")
        elif self.no_ar:
            registrar("Transmissão parada; encerrando a live do Facebook")
            self._finalizar(parar=False)
        elif self.parou_antes:
            registrar(f"A conexão com o Facebook falhou. {DICA_MANUAL}", obs.LOG_ERROR)
            self._finalizar(parar=False)
        elif self._decorrido() > ESPERA_INICIO:
            registrar(f"A transmissão não iniciou. {DICA_MANUAL}", obs.LOG_ERROR)
            self._abortar()

    # -- terço agendado ---------------------------------------------------------

    def _iniciar_terco(self, terco):
        nome = NOMES[terco]
        if self.estado != OCIOSO or self.ocupado():
            avisar(f"{nome}: pulado, já há transmissão ou live em preparação")
            return
        chave = self.config.chaves_youtube.get(terco, "")
        if not chave:
            registrar(f"{nome}: não transmitido, falta a chave do YouTube no painel",
                      obs.LOG_ERROR)
            return
        try:
            video = rodizio.escolher_video(self.config.pasta_videos, terco,
                                           self.agora().date(), self.historico)
        except rodizio.ErroRodizio as erro:
            registrar(f"{nome}: não transmitido. {erro}", obs.LOG_ERROR)
            return
        cena = obs.obs_get_source_by_name(self.config.cena)
        fonte = obs.obs_get_source_by_name(self.config.fonte)
        try:
            if not cena or not obs.obs_scene_from_source(cena):
                registrar(f"{nome}: não transmitido, escolha a cena no painel", obs.LOG_ERROR)
                return
            if not fonte or obs.obs_source_get_unversioned_id(fonte) != "ffmpeg_source":
                registrar(f"{nome}: não transmitido, escolha a fonte de mídia no painel",
                          obs.LOG_ERROR)
                return
            self._zerar()
            self.terco, self.video = terco, video
            self._mudar(INICIANDO)
            try:
                self._preparar_fonte(fonte, video)
                self.troca.aplicar("rtmp_common", {**SERVICO_YOUTUBE, "key": chave})
                self._pedir_inicio()
            except Exception:
                self._abortar()
                raise
            registrar(f"{nome}: iniciando com {video.relativo}")
        finally:
            obs.obs_source_release(cena)
            obs.obs_source_release(fonte)

    def _preparar_fonte(self, fonte, video):
        dados = obs_saidas.criar_dados({
            "is_local_file": True, "local_file": str(video.caminho), "looping": False,
            "restart_on_activate": False, "close_when_inactive": False,
            "clear_on_media_end": True, "speed_percent": 100})
        try:
            obs.obs_source_update(fonte, dados)
        finally:
            obs.obs_data_release(dados)

    def _com_fonte(self, funcao):
        """Aplica `funcao` à fonte de mídia e libera a referência."""
        fonte = obs.obs_get_source_by_name(self.config.fonte)
        if not fonte:
            return None
        try:
            return funcao(fonte)
        finally:
            obs.obs_source_release(fonte)

    def _iniciando(self):
        if not self.fonte_preparada:
            # Ao trocar de arquivo a fonte toca sozinha; fica parada até a hora certa.
            self._com_fonte(obs.obs_source_media_stop)
            self.fonte_preparada = True
        if obs.obs_frontend_streaming_active():
            registrar(f"{NOMES[self.terco]}: YouTube no ar")
            if self.config.facebook_ativo and not self.facebook_dispensado:
                self._criar_live(*ler_textos(self.terco, self.video, self.agora()))
                self._mudar(AGUARDANDO_FACEBOOK)
            else:
                self._tocar()
        elif self.parou_antes:
            registrar(f"{NOMES[self.terco]}: a conexão com o YouTube falhou; confira a chave "
                      "e a internet", obs.LOG_ERROR)
            self._finalizar(parar=False)
        elif self._decorrido() > ESPERA_INICIO:
            registrar(f"{NOMES[self.terco]}: a transmissão para o YouTube não iniciou; "
                      "confira a chave e a internet", obs.LOG_ERROR)
            self._abortar()

    def _aguardando_facebook(self):
        if not obs.obs_frontend_streaming_active():
            self._parado_pelo_operador()
            return
        self._cuidar_da_saida()
        conectado = self.saida is not None and self.saida.ativa()
        sem_facebook = self.live is None or self.live.falhou
        if conectado or sem_facebook or self._decorrido() >= ESPERA_FACEBOOK:
            self._tocar()

    def _tocar(self):
        self.tempo_midia = self._com_fonte(obs.obs_source_media_get_time) or 0
        self._com_fonte(obs.obs_source_media_restart)
        self._mudar(TOCANDO)

    def _tocando(self):
        if not obs.obs_frontend_streaming_active():
            self._parado_pelo_operador()
            return
        self._cuidar_da_saida()
        estado = self._com_fonte(obs.obs_source_media_get_state)
        nome = NOMES[self.terco]
        if not self.tocando:
            # O estado diz "tocando" mesmo se o arquivo não abriu; o tempo precisa andar.
            tempo = self._com_fonte(obs.obs_source_media_get_time) or 0
            if (estado == obs.OBS_MEDIA_STATE_PLAYING and tempo > 0
                    and tempo != self.tempo_midia):
                self.tocando = True
                self._anotar_exibicao()
            elif estado == obs.OBS_MEDIA_STATE_ERROR or self._decorrido() > ESPERA_VIDEO:
                registrar(f"{nome}: o vídeo {self.video.relativo} não tocou; confira o "
                          "arquivo e se a fonte de mídia está na cena do terço", obs.LOG_ERROR)
                self._finalizar(parar=True)
        elif estado in (obs.OBS_MEDIA_STATE_ENDED, obs.OBS_MEDIA_STATE_STOPPED,
                        obs.OBS_MEDIA_STATE_ERROR, obs.OBS_MEDIA_STATE_NONE, None):
            registrar(f"{nome}: vídeo terminou")
            self._finalizar(parar=True)
        elif self._decorrido() > DURACAO_MAXIMA:
            avisar(f"{nome}: limite de 60 minutos atingido")
            self._finalizar(parar=True)

    def _anotar_exibicao(self):
        try:
            self.historico.registrar(self.video, self.agora())
        except OSError as erro:
            avisar(f"Não consegui gravar o histórico ({type(erro).__name__})")

    def _parado_pelo_operador(self):
        registrar(f"{NOMES[self.terco]}: transmissão parada fora do script")
        self._finalizar(parar=False)

    # -- encerramento -----------------------------------------------------------

    def _finalizar(self, parar):
        self._encerrar_facebook()
        if self.terco:
            self._com_fonte(obs.obs_source_media_stop)
        if parar:
            obs.obs_frontend_streaming_stop()
        self._mudar(ENCERRANDO)
        self.ultima_parada = self.desde

    def _abortar(self):
        """Desiste de uma transmissão que o script iniciou, mesmo que ainda conectando."""
        self.pedi_inicio = False
        self._finalizar(parar=False)
        obs_saidas.parar_principal()

    def _encerrando(self):
        if self.ocupado():
            # Uma transmissão que o operador já iniciou de novo não pode ser parada.
            if (not self.inicio_externo and obs_saidas.principal_ativa()
                    and self.relogio() - self.ultima_parada >= ESPERA_PARADA):
                registrar("A transmissão não parou; tentando de novo", obs.LOG_ERROR)
                self.ultima_parada = self.relogio()
                obs_saidas.parar_principal()
            return
        self.troca.restaurar()
        self._zerar()
        self._mudar(OCIOSO)

    def _encerrar_a_pedido(self):
        if self.estado == PREPARANDO_MANUAL:
            self._encerrar_facebook()
            self._mudar(OCIOSO)
            registrar("Live manual cancelada; nada foi transmitido")
        elif self.estado == MANUAL:
            # Na live manual a principal é o próprio Facebook.
            registrar("Encerrando a live manual e a transmissão principal")
            if self.no_ar:
                self._finalizar(parar=True)
            else:
                # Parar uma saída que está conectando travaria a imagem.
                self._encerrar_facebook()
                self.parar_ao_conectar = True
        elif self.estado in (INICIANDO, AGUARDANDO_FACEBOOK, TOCANDO):
            self.facebook_dispensado = True
            self._encerrar_facebook()
            registrar("Facebook encerrado; o YouTube continua")
        else:
            registrar("Não há live do script no Facebook")

    # -- Facebook ---------------------------------------------------------------

    def _criar_live(self, titulo, descricao):
        self.live = LiveFacebook(titulo, descricao, self.avisos)
        self.lives = [*[live for live in self.lives if any(t.is_alive() for t in live.threads)],
                      self.live]
        self.live.criar()

    def _cuidar_da_saida(self):
        """Inicia a saída do Facebook quando a live existir e acompanha a conexão."""
        if not self.live:
            return
        if self.saida is None:
            if self.live.destino:
                self.saida = obs_saidas.SaidaExtra()
                self.saida_desde = self.relogio()
                if not self.saida.iniciar(*self.live.destino, self.saida_desde):
                    registrar("Facebook: o OBS não iniciou a saída; o YouTube continua",
                              obs.LOG_ERROR)
                    self._encerrar_facebook()
        elif self.saida.ativa():
            if not self.saida_anunciada:
                self.saida_anunciada = True
                registrar("Facebook no ar")
        elif self.saida.conectou:
            registrar("Facebook: a conexão caiu; o YouTube continua", obs.LOG_ERROR)
            self._encerrar_facebook()
        elif self.relogio() - self.saida_desde > ESPERA_SAIDA:
            registrar("Facebook: a saída não conectou; o YouTube continua", obs.LOG_ERROR)
            self._encerrar_facebook()

    def _encerrar_facebook(self):
        if self.saida:
            self.saida.encerrar(self.relogio())
            self.saidas_encerrando.append(self.saida)
            self.saida = None
        if self.live:
            self.live.cancelar()
            self.live = None

    def descarregar(self):
        """Encerra o que o script iniciou e devolve o OBS ao estado original.

        Roda na thread da interface e pode travá-la por alguns segundos.
        """
        iniciou_transmissao = self.estado in (MANUAL, INICIANDO, AGUARDANDO_FACEBOOK, TOCANDO)
        self._encerrar_facebook()
        if iniciou_transmissao:
            if self.terco:
                self._com_fonte(obs.obs_source_media_stop)
            obs_saidas.parar_principal()
        # Não haverá outro ciclo: libera já, mesmo as saídas ainda ativas.
        for saida in self.saidas_encerrando:
            saida.liberar()
        self.saidas_encerrando = []
        self.troca.restaurar()
        fim = time.monotonic() + LIMITE_DESCARREGAR
        for live in self.lives:
            live.aguardar(max(0, fim - time.monotonic()))
        self._mudar(OCIOSO)
        self._entregar_avisos()

    # -- painel -----------------------------------------------------------------

    def proximo_video(self, terco):
        """Texto com a próxima gravação do terço, sem alterar o histórico."""
        agora = self.agora()
        dia = agora.date()
        ultima = self.historico.ultima_exibicao(terco)
        ja_passou = agora.time() > self.config.horarios.get(terco, agora.time())
        if ja_passou or (ultima and ultima.date() == dia):
            dia += timedelta(days=1)
        try:
            video = rodizio.escolher_video(self.config.pasta_videos, terco, dia, self.historico)
        except rodizio.ErroRodizio as erro:
            return f"{NOMES[terco]}: {erro}"
        return f"Próximo {NOMES[terco]} ({dia:%d/%m}): {video.relativo}"


controlador = Controlador()
_atalho = None
ATALHO = "tercos.live_manual"


def _tick():
    controlador.tick()


def _evento(evento):
    controlador.evento(evento)


def ler_config(settings):
    """Converte as configurações do painel; horário inválido vira None."""
    horarios = {}
    for terco in rodizio.TERCOS:
        try:
            horarios[terco] = rodizio.ler_horario(
                obs.obs_data_get_string(settings, f"horario_{terco}"))
        except ValueError:
            horarios[terco] = None
    texto = obs.obs_data_get_string
    return Config(
        agendador_ativo=obs.obs_data_get_bool(settings, "agendador_ativo"),
        facebook_ativo=obs.obs_data_get_bool(settings, "facebook_ativo"),
        horarios=horarios,
        pasta_videos=texto(settings, "pasta_videos"),
        cena=texto(settings, "cena"),
        fonte=texto(settings, "fonte"),
        chaves_youtube={terco: texto(settings, f"chave_youtube_{terco}").strip()
                        for terco in rodizio.TERCOS},
        titulo_manual=texto(settings, "titulo_manual"),
        descricao_manual=texto(settings, "descricao_manual"))


# -- botões e atalho (só enfileiram) ----------------------------------------------

def _pedir_live_manual(props=None, prop=None):
    controlador.comandos.put("manual")
    return False


def _pedir_encerramento(props=None, prop=None):
    controlador.comandos.put("encerrar_facebook")
    return False


def _atalho_pressionado(pressionado):
    if pressionado:
        _pedir_live_manual()


def _testar_conexao(props=None, prop=None):
    avisos = controlador.avisos

    def testar():
        try:
            config = fb.carregar_config()
            pagina = fb.consultar_pagina(config["pagina_id"], config["token_pagina"])
            avisos.put(("info", f"Conexão com o Facebook OK: Página {pagina.get('name')}"))
        except Exception as erro:
            avisos.put(("erro", f"Teste do Facebook falhou. {descrever(erro)}"))

    threading.Thread(target=testar, daemon=True).start()
    return False


# -- funções chamadas pelo OBS ------------------------------------------------------

def script_description():
    return ("Terços da Misericórdia e Mariano no YouTube e no Facebook, e live manual no "
            "Facebook sem clique. O resultado dos botões aparece no Log de script.")


def script_defaults(settings):
    obs.obs_data_set_default_bool(settings, "agendador_ativo", False)
    obs.obs_data_set_default_bool(settings, "facebook_ativo", True)
    for terco, horario in HORARIOS_PADRAO.items():
        obs.obs_data_set_default_string(settings, f"horario_{terco}", horario)


def _atualizar_proximos(props, prop, settings):
    controlador.aplicar_config(ler_config(settings))
    for terco in rodizio.TERCOS:
        obs.obs_property_set_description(obs.obs_properties_get(props, f"proximo_{terco}"),
                                         controlador.proximo_video(terco))
    return True


def script_properties():
    props = obs.obs_properties_create()
    obs.obs_properties_add_bool(props, "agendador_ativo", "Ativar agendador dos terços")
    obs.obs_properties_add_bool(props, "facebook_ativo", "Enviar os terços ao Facebook")
    for terco in rodizio.TERCOS:
        obs.obs_properties_add_text(props, f"horario_{terco}",
                                    f"Horário do {NOMES[terco]} (HH:MM)", obs.OBS_TEXT_DEFAULT)
    pasta = obs.obs_properties_add_path(props, "pasta_videos", "Pasta dos vídeos",
                                        obs.OBS_PATH_DIRECTORY, None, None)

    cenas = obs.obs_properties_add_list(props, "cena", "Cena do terço",
                                        obs.OBS_COMBO_TYPE_LIST, obs.OBS_COMBO_FORMAT_STRING)
    obs.obs_property_list_add_string(cenas, "", "")
    for nome in obs.obs_frontend_get_scene_names():
        obs.obs_property_list_add_string(cenas, nome, nome)

    midias = obs.obs_properties_add_list(props, "fonte", "Fonte de mídia",
                                         obs.OBS_COMBO_TYPE_LIST, obs.OBS_COMBO_FORMAT_STRING)
    obs.obs_property_list_add_string(midias, "", "")
    fontes = obs.obs_enum_sources()
    try:
        for fonte in fontes:
            if obs.obs_source_get_unversioned_id(fonte) == "ffmpeg_source":
                nome = obs.obs_source_get_name(fonte)
                obs.obs_property_list_add_string(midias, nome, nome)
    finally:
        obs.source_list_release(fontes)

    for terco in rodizio.TERCOS:
        obs.obs_properties_add_text(props, f"chave_youtube_{terco}",
                                    f"Chave do YouTube do {NOMES[terco]}", obs.OBS_TEXT_PASSWORD)
    for terco in rodizio.TERCOS:
        obs.obs_properties_add_text(props, f"proximo_{terco}", controlador.proximo_video(terco),
                                    obs.OBS_TEXT_INFO)
    obs.obs_property_set_modified_callback(pasta, _atualizar_proximos)

    obs.obs_properties_add_text(props, "titulo_manual", "Título da live manual",
                                obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_text(props, "descricao_manual", "Descrição da live manual",
                                obs.OBS_TEXT_MULTILINE)
    obs.obs_properties_add_button(props, "iniciar_manual",
                                  "Iniciar live no Facebook sem clique", _pedir_live_manual)
    obs.obs_properties_add_button(props, "testar_facebook",
                                  "Testar conexão com o Facebook", _testar_conexao)
    obs.obs_properties_add_button(props, "encerrar_facebook",
                                  "Encerrar Facebook", _pedir_encerramento)
    return props


def script_update(settings):
    controlador.aplicar_config(ler_config(settings))


def script_load(settings):
    global _atalho
    _atalho = obs.obs_hotkey_register_frontend(
        ATALHO, "Iniciar live no Facebook sem clique", _atalho_pressionado)
    teclas = obs.obs_data_get_array(settings, ATALHO)
    obs.obs_hotkey_load(_atalho, teclas)
    obs.obs_data_array_release(teclas)
    obs.obs_frontend_add_event_callback(_evento)
    obs.timer_add(_tick, INTERVALO_MS)


def script_save(settings):
    if _atalho is None:
        return
    teclas = obs.obs_hotkey_save(_atalho)
    obs.obs_data_set_array(settings, ATALHO, teclas)
    obs.obs_data_array_release(teclas)


def script_unload():
    obs.obs_frontend_remove_event_callback(_evento)
    controlador.descarregar()
