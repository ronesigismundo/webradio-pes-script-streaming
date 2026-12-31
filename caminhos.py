"""Onde ficam os arquivos do programa; o único lugar a ajustar se ele for empacotado.

Funciona a partir do código-fonte e dentro de um pacote do PyInstaller (incluindo `textos/`
com `--add-data textos:textos --add-data recursos:recursos`).
"""
import sys
from pathlib import Path

EMPACOTADO = getattr(sys, "frozen", False)
RECURSOS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
TEXTOS = RECURSOS / "textos"
LOGO = RECURSOS / "recursos" / "logo-pes-branco.png"
ICONE = RECURSOS / "recursos" / "icone.png"
# Ícone oficial do YouTube (uso pequeno), para escala normal e para 125% ou mais.
ICONE_YOUTUBE = RECURSOS / "recursos" / "youtube.png"
ICONE_YOUTUBE_GRANDE = RECURSOS / "recursos" / "youtube-grande.png"
LANCADOR = RECURSOS / "Agendador.pyw"


def comando_do_programa():
    """(executável, argumentos) para abrir o programa sem console."""
    executavel = Path(sys.executable)
    if EMPACOTADO:
        return str(executavel), []
    sem_console = executavel.with_name("pythonw.exe")
    return str(sem_console if sem_console.exists() else executavel), [str(LANCADOR)]
