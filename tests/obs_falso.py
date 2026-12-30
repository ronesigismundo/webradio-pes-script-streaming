"""obspython falso, com contagem de referências para flagrar vazamentos e liberações a mais.

Como no OBS, a parada não é instantânea, há um intervalo "conectando", os eventos chegam fora
do timer e certas chamadas travariam: elas são anotadas em `violacoes`.
"""
import types


class Ref:
    def __init__(self, registro, nome="", tipo="", dados=None):
        self.nome, self.tipo, self.dados = nome, tipo, dados if dados is not None else {}
        self.refs = 1
        self.ativa = self.conectando = self.reconectando = False
        self.parada_em = 0
        self.video = self.audio = None
        self.servico = None
        registro.append(self)

    def soltar(self):
        assert self.refs > 0, f"liberado a mais: {self.tipo} {self.nome}"
        self.refs -= 1


class ObsFalso(types.ModuleType):
    LOG_INFO, LOG_WARNING, LOG_ERROR = 300, 200, 100
    OBS_MEDIA_STATE_NONE, OBS_MEDIA_STATE_PLAYING, OBS_MEDIA_STATE_STOPPED = 0, 1, 5
    OBS_MEDIA_STATE_ENDED, OBS_MEDIA_STATE_ERROR = 6, 7
    OBS_FRONTEND_EVENT_STREAMING_STARTING, OBS_FRONTEND_EVENT_STREAMING_STARTED = 0, 1
    OBS_FRONTEND_EVENT_STREAMING_STOPPED = 3

    def __init__(self):
        super().__init__("obspython")
        self.reiniciar()

    def reiniciar(self):
        self.objetos = []
        self.logs = []
        self.no_ar = False
        self.inicios = []
        self.paradas = 0
        self.forcadas = []
        self.violacoes = []
        self.eventos = []
        self.callbacks = []
        self.em_timer = False
        self.descarregando = False
        self.parada_travada = False
        self.emite_parada = True
        self.saidas_iniciadas = []
        self.iniciar_saida_extra = True
        self.original = Ref(self.objetos, "default_service", "rtmp_custom",
                            {"server": "fixo", "key": "CHAVE-FIXA-FB"})
        self.servico = self.original
        self.principal = Ref(self.objetos, "principal", "saida")
        self.cenas = {n: Ref(self.objetos, n, "cena") for n in ("Missa", "Terço", "Aviso")}
        self.fonte = Ref(self.objetos, "Vídeo", "ffmpeg_source")
        self.cena_atual = self.cenas["Missa"]
        self.midia_estado = self.OBS_MEDIA_STATE_NONE
        self.midia_tempo = 0
        self.acoes_midia = []

    # -- controles usados pelos testes
    def iniciar_por_fora(self):
        """O operador clica em "Iniciar transmissão": ainda conectando."""
        self.principal.conectando = True
        self.eventos.append(self.OBS_FRONTEND_EVENT_STREAMING_STARTING)

    def conectar(self):
        self.principal.conectando = False
        self.no_ar = self.principal.ativa = True
        self.eventos.append(self.OBS_FRONTEND_EVENT_STREAMING_STARTED)

    def desconectar(self):
        """A transmissão principal termina (parada ou falha de conexão)."""
        self.principal.conectando = self.no_ar = self.principal.ativa = False
        self.principal.parada_em = 0
        if self.emite_parada:
            self.eventos.append(self.OBS_FRONTEND_EVENT_STREAMING_STOPPED)

    def conectar_facebook(self):
        saida = self.saidas()[-1]
        saida.conectando, saida.ativa = False, True

    def entregar_eventos(self):
        """Simula a thread da interface."""
        while self.eventos:
            evento = self.eventos.pop(0)
            for callback in list(self.callbacks):
                callback(evento)

    def concluir_paradas(self):
        for saida in (self.principal, *self.saidas()):
            if saida.parada_em and not self.parada_travada:
                saida.parada_em -= 1
                if not saida.parada_em:
                    if saida is self.principal:
                        self.desconectar()
                    else:
                        saida.ativa = False

    def vazamentos(self):
        fixos = [self.original, self.principal, self.fonte, *self.cenas.values()]
        return [(o.tipo, o.nome, o.refs) for o in self.objetos
                if o.refs != (1 if o in fixos else 0)]

    def saidas(self):
        return [o for o in self.objetos if o.tipo == "rtmp_output"]

    def texto_log(self):
        return "\n".join(m for _, m in self.logs)

    # -- API
    def script_log(self, nivel, mensagem):
        self.logs.append((nivel, mensagem))

    def obs_data_create(self):
        return Ref(self.objetos, tipo="data")

    def obs_data_set_string(self, dados, chave, valor):
        dados.dados[chave] = valor

    obs_data_set_bool = obs_data_set_int = obs_data_set_string

    def obs_data_release(self, dados):
        dados.soltar()

    def obs_frontend_streaming_active(self):
        return self.no_ar

    def obs_frontend_add_event_callback(self, callback):
        self.callbacks.append(callback)

    def obs_frontend_remove_event_callback(self, callback):
        self.callbacks.remove(callback)

    def obs_frontend_streaming_start(self):
        self.inicios.append((self.servico.tipo, dict(self.servico.dados)))
        self.iniciar_por_fora()

    def obs_frontend_streaming_stop(self):
        self.paradas += 1
        # Como no OBS, "parar" ignora a saída que ainda está conectando.
        if self.principal.ativa and not self.principal.parada_em:
            self.no_ar = False
            self.principal.parada_em = 2

    def obs_frontend_get_streaming_output(self):
        self.principal.refs += 1
        return self.principal

    def obs_frontend_get_streaming_service(self):
        return self.servico

    def obs_frontend_set_streaming_service(self, servico):
        servico.refs += 1
        self.servico.soltar()
        self.servico = servico

    def obs_service_create(self, tipo, nome, dados, teclas):
        return Ref(self.objetos, nome, tipo, dict(dados.dados))

    def obs_service_get_ref(self, servico):
        servico.refs += 1
        return servico

    def obs_service_get_name(self, servico):
        return servico.nome

    def obs_service_release(self, servico):
        servico.soltar()

    def obs_output_active(self, saida):
        return saida.ativa

    def obs_output_force_stop(self, saida):
        self.forcadas.append(saida.nome)
        if saida is self.principal:
            if not self.parada_travada:
                self.desconectar()
        elif saida.conectando and not self.descarregando:
            self.violacoes.append("parar uma saída conectando trava a thread")
        elif saida.ativa:
            saida.reconectando = False
            saida.parada_em = 2

    def obs_output_release(self, saida):
        if (saida is not self.principal and (saida.ativa or saida.parada_em)
                and not self.descarregando):
            self.violacoes.append("liberar uma saída ativa trava a thread")
        saida.soltar()

    def obs_output_reconnecting(self, saida):
        return saida.reconectando

    def obs_output_get_video_encoder(self, saida):
        return "video"

    def obs_output_get_audio_encoder(self, saida, indice):
        return "audio"

    def obs_output_create(self, tipo, nome, dados, teclas):
        return Ref(self.objetos, nome, tipo)

    def obs_output_set_video_encoder(self, saida, encoder):
        saida.video = encoder

    def obs_output_set_audio_encoder(self, saida, encoder, indice):
        saida.audio = encoder

    def obs_output_set_service(self, saida, servico):
        saida.servico = servico

    def obs_output_start(self, saida):
        self.saidas_iniciadas.append(dict(saida.servico.dados))
        saida.conectando = self.iniciar_saida_extra
        return self.iniciar_saida_extra

    def obs_get_source_by_name(self, nome):
        for fonte in (self.fonte, *self.cenas.values()):
            if fonte.nome == nome:
                fonte.refs += 1
                return fonte
        return None

    def obs_source_release(self, fonte):
        if fonte:
            fonte.soltar()

    def obs_source_get_name(self, fonte):
        return fonte.nome

    def obs_source_get_unversioned_id(self, fonte):
        return fonte.tipo

    def obs_scene_from_source(self, fonte):
        return fonte if fonte.tipo == "cena" else None

    def obs_frontend_get_current_scene(self):
        self.cena_atual.refs += 1
        return self.cena_atual

    def obs_frontend_set_current_scene(self, cena):
        if self.em_timer:
            self.violacoes.append("set_current_scene no timer causa deadlock")
        self.cena_atual = cena

    def timer_add(self, funcao, intervalo):
        pass

    def obs_hotkey_register_frontend(self, nome, descricao, callback):
        return 1

    def obs_data_get_array(self, dados, nome):
        return None

    def obs_hotkey_load(self, atalho, teclas):
        pass

    def obs_data_array_release(self, teclas):
        pass

    def obs_source_update(self, fonte, dados):
        fonte.dados = dict(dados.dados)

    def obs_source_media_stop(self, fonte):
        self.acoes_midia.append("parar")
        self.midia_estado = self.OBS_MEDIA_STATE_STOPPED

    def obs_source_media_restart(self, fonte):
        self.acoes_midia.append("reiniciar")
        self.midia_estado = self.OBS_MEDIA_STATE_PLAYING

    def obs_source_media_get_state(self, fonte):
        return self.midia_estado

    def obs_source_media_get_time(self, fonte):
        return self.midia_tempo
