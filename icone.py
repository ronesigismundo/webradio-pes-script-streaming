"""Gera o .ico do atalho embutindo o PNG, o que o Windows aceita desde o Vista."""
import struct
from pathlib import Path

ASSINATURA_PNG = b"\x89PNG\r\n\x1a\n"


def png_para_ico(origem, destino):
    """Grava `destino` com uma única imagem; levanta OSError ou ValueError."""
    dados = Path(origem).read_bytes()
    if not dados.startswith(ASSINATURA_PNG):
        raise ValueError("O ícone não é um PNG")
    largura, altura = struct.unpack(">II", dados[16:24])
    if not (0 < largura <= 256 and 0 < altura <= 256):
        raise ValueError("O ícone precisa ter até 256x256")
    # Cabeçalho (reservado, tipo 1 = ícone, 1 imagem) e a entrada; 0 significa 256.
    cabecalho = struct.pack("<HHH", 0, 1, 1)
    entrada = struct.pack("<BBBBHHII", largura % 256, altura % 256, 0, 0, 1, 32, len(dados), 22)
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(cabecalho + entrada + dados)
    return destino
