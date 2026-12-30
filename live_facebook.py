"""Criação e encerramento de uma live fora da thread do OBS, sem depender do obspython."""
import threading
import time

import facebook_api as fb

# Três tentativas de 5 s com pausas de 2 s cabem no limite de descarregar o script.
TENTATIVAS_ENCERRAR = 3
LIMITE_ENCERRAR = 5
PAUSA_ENCERRAR = 2


def descrever(erro):
    """Texto seguro para o log: erros inesperados podem carregar tokens, então só o tipo."""
    return str(erro) if isinstance(erro, fb.ErroFacebook) else f"erro inesperado ({type(erro).__name__})"


class LiveFacebook:
    """Uma live criada em segundo plano, que pode ser cancelada a qualquer momento.

    Se for cancelada antes de a Meta responder, a própria thread de criação encerra a live.
    As mensagens para o log vão para `avisos`, pois só a thread do OBS pode registrá-las.

    Exemplo:
        live = LiveFacebook("Terço", "Oração", avisos)
        live.criar()
        ...
        if live.destino:      # (servidor, chave)
            ...
        live.cancelar()       # encerra na Meta
    """

    def __init__(self, titulo, descricao, avisos):
        self.titulo = titulo
        self.descricao = descricao
        self.avisos = avisos
        self.destino = None
        self.falhou = False
        self.cancelada = False
        self.threads = []
        self._trava = threading.Lock()
        self._id = None
        self._token = None

    def criar(self):
        self._em_segundo_plano(self._criar)

    def cancelar(self):
        with self._trava:
            self.cancelada = True
            live_id, self._id = self._id, None
        if live_id:
            self._em_segundo_plano(self._encerrar, live_id)

    def aguardar(self, limite):
        """Espera até `limite` segundos, no total, as chamadas em andamento."""
        fim = time.monotonic() + limite
        for thread in list(self.threads):
            thread.join(max(0, fim - time.monotonic()))

    def _em_segundo_plano(self, alvo, *argumentos):
        thread = threading.Thread(target=alvo, args=argumentos, daemon=True)
        self.threads.append(thread)
        thread.start()

    def _criar(self):
        try:
            config = fb.carregar_config()
            self._token = config["token_pagina"]
            live, aviso = fb.criar_live_tolerante(
                config["pagina_id"], self._token, self.titulo, self.descricao,
                config.get("paginas_post_cruzado", []))
            if aviso:
                self.avisos.put(("aviso", aviso))
            live_id = live["id"]
        except Exception as erro:  # nenhuma falha pode ficar presa na thread
            self.falhou = True
            self.avisos.put(("erro", f"Facebook: não criei a live. {descrever(erro)}"))
            return
        try:
            destino = fb.separar_url(live["secure_stream_url"])
        except Exception as erro:
            self.falhou = True
            self.avisos.put(("erro", f"Facebook: {descrever(erro)}"))
            self._encerrar(live_id)
            return
        with self._trava:
            if not self.cancelada:
                self._id = live_id
                self.destino = destino
                return
        self._encerrar(live_id)

    def _encerrar(self, live_id):
        for tentativa in range(1, TENTATIVAS_ENCERRAR + 1):
            try:
                fb.encerrar_live(live_id, self._token, LIMITE_ENCERRAR)
            except Exception as erro:
                falha = descrever(erro)
                if tentativa < TENTATIVAS_ENCERRAR:
                    time.sleep(PAUSA_ENCERRAR)
            else:
                self.avisos.put(("info", "Facebook: live encerrada"))
                return
        self.avisos.put(("erro", f"Facebook: não consegui encerrar a live {live_id}; "
                                 f"encerre pela Página. {falha}"))
