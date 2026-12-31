"""Trabalho em segundo plano: a rede fica fora da thread do Tk, e os widgets, dentro dela."""
import logging
import queue
import threading

from youtube.publicacao import Cancelado

INTERVALO_MS = 80


class Tarefas:
    """Threads de trabalho e a fila de chamadas para a thread da tela."""

    def __init__(self, widget):
        self.widget = widget
        self.cancelar = threading.Event()  # o programa está fechando
        self._fila = queue.Queue()
        self._agendado = None
        widget.bind("<Destroy>", self._ao_destruir, add="+")
        self._bombear()

    def _ao_destruir(self, evento):
        if evento.widget is self.widget and self._agendado:
            self.widget.after_cancel(self._agendado)
            self._agendado = None

    def na_tela(self, funcao, *argumentos):
        """Pode ser chamada de qualquer thread."""
        self._fila.put((funcao, argumentos))

    def executar(self, trabalho, ao_terminar):
        """Roda `trabalho` numa thread; `ao_terminar(resultado, erro)` roda na tela."""
        def rodar():
            try:
                resultado, falha = trabalho(), None
            except Exception as erro:
                resultado, falha = None, erro
            self.na_tela(ao_terminar, resultado, falha)

        thread = threading.Thread(target=rodar, daemon=True)
        thread.start()
        return thread

    def pausa(self, segundos):
        """Na thread de trabalho: espera, a menos que o programa esteja fechando."""
        if self.cancelar.wait(segundos):
            raise Cancelado

    def esperar(self, evento):
        """Na thread de trabalho: aguarda o evento ou o fechamento do programa."""
        while not evento.wait(0.2):
            if self.cancelar.is_set():
                raise Cancelado

    def perguntar(self, funcao):
        """Na thread de trabalho: executa `funcao` na tela e devolve o resultado."""
        pronto, resposta = threading.Event(), []

        def responder():
            try:
                resposta.append(funcao())
            finally:
                pronto.set()

        self.na_tela(responder)
        self.esperar(pronto)
        return resposta[0] if resposta else False

    def processar(self):
        """Entrega as chamadas pendentes (também usado pelos testes)."""
        while True:
            try:
                funcao, argumentos = self._fila.get_nowait()
            except queue.Empty:
                return
            try:
                funcao(*argumentos)
            except Exception:  # uma falha não pode parar a fila
                logging.exception("Falha ao atualizar a aba do YouTube")

    def _bombear(self):
        # Reagenda antes: um diálogo aberto aqui dentro não pode parar a fila.
        self._agendado = self.widget.after(INTERVALO_MS, self._bombear)
        self.processar()
