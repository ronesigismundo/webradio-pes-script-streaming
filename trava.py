"""Trava de arquivo entre processos e troca atômica que tolera o Windows."""
import os
import time
from pathlib import Path

if os.name == "nt":
    import msvcrt

    def _travar(descritor):
        msvcrt.locking(descritor, msvcrt.LK_NBLCK, 1)
else:
    import fcntl

    def _travar(descritor):
        fcntl.flock(descritor, fcntl.LOCK_EX | fcntl.LOCK_NB)

TENTATIVAS = 40
PAUSA = 0.05


class Trava:
    """Trava exclusiva; o sistema a solta se o processo morrer.

    Exemplo:
        with Trava(pasta / "config.lock", esperar=10):
            ...
    """

    def __init__(self, arquivo, esperar=0):
        self.arquivo = Path(arquivo)
        self.esperar = esperar
        self._descritor = None

    def adquirir(self):
        """Devolve False se outro processo continuar com a trava após `esperar` segundos."""
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        descritor = os.open(self.arquivo, os.O_RDWR | os.O_CREAT, 0o600)
        fim = time.monotonic() + self.esperar
        while True:
            try:
                _travar(descritor)
            except OSError:
                if time.monotonic() >= fim:
                    os.close(descritor)
                    return False
                time.sleep(PAUSA)
            else:
                self._descritor = descritor
                return True

    def liberar(self):
        if self._descritor is not None:
            os.close(self._descritor)
            self._descritor = None

    def __enter__(self):
        if not self.adquirir():
            raise TimeoutError(f"Outro processo está usando {self.arquivo.name}")
        return self

    def __exit__(self, *_):
        self.liberar()


def _insistir(operacao):
    """No Windows, ler e substituir o mesmo arquivo ao mesmo tempo falha por um instante."""
    for tentativa in range(TENTATIVAS):
        try:
            return operacao()
        except PermissionError:
            if tentativa == TENTATIVAS - 1:
                raise
            time.sleep(PAUSA)


def substituir(origem, destino):
    _insistir(lambda: os.replace(origem, destino))


def ler_texto(arquivo):
    return _insistir(lambda: Path(arquivo).read_text(encoding="utf-8"))
