"""Log em arquivo com rotação, sem tokens, chaves ou URLs de envio."""
import logging
import re
import sys
from logging.handlers import RotatingFileHandler

_URL = re.compile(r"(?i)\b(rtmps?)://\S+")
_PARAMETRO = re.compile(
    r"(?i)\b(access_token|client_secret|fb_exchange_token|input_token)=[^&\s\"']+")
_TOKEN_META = re.compile(r"\bEAA[A-Za-z0-9]{10,}")
_segredos = set()


def proteger(*valores):
    """Registra valores que nunca podem aparecer em texto de log."""
    _segredos.update(v for v in valores if isinstance(v, str) and len(v) >= 4)


def ocultar(texto):
    for segredo in sorted(_segredos, key=len, reverse=True):
        texto = texto.replace(segredo, "***")
    texto = _URL.sub(r"\1://***", texto)
    texto = _PARAMETRO.sub(r"\1=***", texto)
    return _TOKEN_META.sub("***", texto)


class Formatador(logging.Formatter):
    """Filtra a linha pronta, o que inclui o texto de exceções."""

    def format(self, record):
        return ocultar(super().format(record))


def configurar(arquivo):
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    destinos = [RotatingFileHandler(arquivo, maxBytes=1_000_000, backupCount=5, encoding="utf-8")]
    if sys.stderr:  # o pythonw não tem console
        destinos.append(logging.StreamHandler())
    raiz = logging.getLogger()
    raiz.setLevel(logging.INFO)
    for destino in destinos:
        destino.setFormatter(Formatador("%(asctime)s %(levelname)s %(message)s"))
        raiz.addHandler(destino)
