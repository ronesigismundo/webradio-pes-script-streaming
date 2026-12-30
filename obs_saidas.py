"""Objetos do OBS com contagem de referência: troca temporária de serviço e saída extra.

Usar somente dentro da thread dos scripts do OBS.
"""
import obspython as obs

NOME_SERVICO_TEMPORARIO = "tercos_servico_temporario"


def criar_dados(valores):
    """Monta um obs_data_t; quem chama deve liberar com obs_data_release."""
    dados = obs.obs_data_create()
    for chave, valor in valores.items():
        if isinstance(valor, bool):
            obs.obs_data_set_bool(dados, chave, valor)
        elif isinstance(valor, int):
            obs.obs_data_set_int(dados, chave, valor)
        else:
            obs.obs_data_set_string(dados, chave, valor)
    return dados


def _criar_servico(tipo, nome, valores):
    dados = criar_dados(valores)
    try:
        servico = obs.obs_service_create(tipo, nome, dados, None)
    finally:
        obs.obs_data_release(dados)
    if not servico:
        raise RuntimeError("O OBS não criou o serviço de transmissão")
    return servico


def principal_ativa():
    """Indica se a transmissão principal está no ar ou ainda terminando."""
    if obs.obs_frontend_streaming_active():
        return True
    saida = obs.obs_frontend_get_streaming_output()
    if not saida:
        return False
    try:
        return obs.obs_output_active(saida)
    finally:
        obs.obs_output_release(saida)


def parar_principal():
    """Para a transmissão principal, inclusive uma que ainda esteja conectando."""
    obs.obs_frontend_streaming_stop()
    saida = obs.obs_frontend_get_streaming_output()
    if not saida:
        return
    try:
        # O "parar" do OBS ignora saídas que ainda não conectaram.
        if not obs.obs_output_active(saida):
            obs.obs_output_force_stop(saida)
    finally:
        obs.obs_output_release(saida)


class TrocaServico:
    """Troca o serviço da transmissão principal e devolve o original depois.

    Nada é gravado no perfil: `obs_frontend_save_streaming_service` nunca é chamado.
    """

    def __init__(self):
        self._original = None
        self._temporario = None

    @property
    def pendente(self):
        return self._temporario is not None

    def aplicar(self, tipo, valores):
        if self.pendente:
            raise RuntimeError("O serviço original ainda não foi restaurado")
        atual = obs.obs_frontend_get_streaming_service()  # referência emprestada
        original = obs.obs_service_get_ref(atual)
        if not original:
            raise RuntimeError("Não consegui guardar o serviço de transmissão atual")
        try:
            temporario = _criar_servico(tipo, NOME_SERVICO_TEMPORARIO, valores)
        except Exception:
            obs.obs_service_release(original)
            raise
        self._original, self._temporario = original, temporario
        obs.obs_frontend_set_streaming_service(temporario)

    def restaurar(self):
        if not self.pendente:
            return
        atual = obs.obs_frontend_get_streaming_service()
        # Se o perfil mudou nesse meio-tempo, o serviço do novo perfil é preservado.
        if atual and obs.obs_service_get_name(atual) == NOME_SERVICO_TEMPORARIO:
            obs.obs_frontend_set_streaming_service(self._original)
        obs.obs_service_release(self._temporario)
        obs.obs_service_release(self._original)
        self._original = self._temporario = None


class SaidaExtra:
    """Saída RTMP própria, que reaproveita os encoders da transmissão principal.

    Parar e liberar uma saída ativa ou conectando congela a thread do OBS. Por isso
    `avancar` é chamado a cada ciclo até ser seguro liberar.
    """

    def __init__(self):
        self.conectou = False
        self._saida = None
        self._servico = None
        self._iniciou = False
        self._inicio = 0.0
        self._pedido = None
        self._parando = False

    def iniciar(self, servidor, chave, agora):
        principal = obs.obs_frontend_get_streaming_output()
        if not principal:
            return False
        try:
            video = obs.obs_output_get_video_encoder(principal)  # emprestadas
            audio = obs.obs_output_get_audio_encoder(principal, 0)
            if not video or not audio:
                return False
            self._servico = _criar_servico("rtmp_custom", "tercos_facebook_servico",
                                           {"server": servidor, "key": chave, "use_auth": False})
            self._saida = obs.obs_output_create("rtmp_output", "tercos_facebook", None, None)
            if not self._saida:
                return False
            obs.obs_output_set_video_encoder(self._saida, video)
            obs.obs_output_set_audio_encoder(self._saida, audio, 0)
            obs.obs_output_set_service(self._saida, self._servico)
        finally:
            obs.obs_output_release(principal)
        self._inicio = agora
        self._iniciou = obs.obs_output_start(self._saida)
        return self._iniciou

    def ativa(self):
        ativa = self._saida is not None and obs.obs_output_active(self._saida)
        self.conectou = self.conectou or ativa
        return ativa

    def encerrar(self, agora):
        """Pede o fim da saída; quem libera é `avancar`."""
        if self._pedido is None:
            self._pedido = agora

    def avancar(self, agora, espera):
        """Para e libera sem travar. Devolve True quando não há mais nada a fazer.

        `espera` é o prazo para uma conexão ou reconexão em andamento se resolver.
        """
        if self._saida and self._iniciou:
            if self.ativa():
                reconectando = obs.obs_output_reconnecting(self._saida)
                if not self._parando and not (reconectando and agora - self._pedido < espera):
                    obs.obs_output_force_stop(self._saida)
                    self._parando = True
                return False
            # Inativa e nunca conectada pode ser uma saída que ainda está conectando.
            if not self.conectou and agora - self._inicio < espera:
                return False
        self.liberar()
        return True

    def liberar(self):
        """Libera na hora, mesmo que trave por alguns segundos; usado ao descarregar."""
        if self._saida:
            if obs.obs_output_active(self._saida):
                obs.obs_output_force_stop(self._saida)
            obs.obs_output_release(self._saida)
            self._saida = None
        if self._servico:
            obs.obs_service_release(self._servico)
            self._servico = None
