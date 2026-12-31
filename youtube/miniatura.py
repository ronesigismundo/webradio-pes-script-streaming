"""Preparo de miniaturas, portado de `js/imagem.js`; usa o ffmpeg no lugar do canvas."""
import base64
import struct
import subprocess
import tempfile
from pathlib import Path

import processos
from youtube import regras

LARGURA_MAXIMA = 1920
LARGURA_RECOMENDADA = 1280
QUALIDADES = (2, 4, 7, 12)  # -q:v do ffmpeg: quanto maior, menor o arquivo


class ErroImagem(Exception):
    pass


def dimensoes(conteudo):
    """(tipo, largura, altura) de um PNG ou JPEG; None para outros conteúdos."""
    if conteudo.startswith(b"\x89PNG\r\n\x1a\n") and len(conteudo) >= 24:
        return ("image/png", *struct.unpack(">II", conteudo[16:24]))
    if not conteudo.startswith(b"\xff\xd8"):
        return None
    posicao = 2
    while posicao + 9 <= len(conteudo) and conteudo[posicao] == 0xFF:
        marcador = conteudo[posicao + 1]
        if marcador == 0xFF:  # preenchimento
            posicao += 1
            continue
        if marcador in (0x01, *range(0xD0, 0xDA)):  # marcadores sem tamanho
            posicao += 2
            continue
        if 0xC0 <= marcador <= 0xCF and marcador not in (0xC4, 0xC8, 0xCC):
            altura, largura = struct.unpack(">HH", conteudo[posicao + 5:posicao + 9])
            return "image/jpeg", largura, altura
        posicao += 2 + struct.unpack(">H", conteudo[posicao + 2:posicao + 4])[0]
    return None


def _converter(ffmpeg, origem, destino, filtro, opcoes=()):
    try:
        processos.capturar([ffmpeg, "-v", "error", "-y", "-i", str(origem), "-frames:v", "1",
                            "-filter_complex", filtro, *opcoes, "-update", "1", str(destino)],
                           60)
        return Path(destino).read_bytes()
    except (OSError, subprocess.SubprocessError):
        raise ErroImagem("Não foi possível abrir a imagem. Use JPEG ou PNG.") from None


def _comprimir(ffmpeg, origem, largura):
    """JPEG com fundo branco, reduzido até caber em 2 MB."""
    escala = 1.0
    with tempfile.TemporaryDirectory() as pasta:
        destino = Path(pasta) / "miniatura.jpg"
        for _ in range(8):
            alvo = (f"trunc(min({LARGURA_MAXIMA},iw)*{escala:.4f}/2)*2" if not largura
                    else str(max(2, round(min(LARGURA_MAXIMA, largura) * escala / 2) * 2)))
            filtro = (f"[0:v]scale=w='{alvo}':h=-2,format=rgba,split[a][b];"
                      "[a]format=rgb24,drawbox=c=white:t=fill[f];[f][b]overlay,format=yuvj420p")
            for qualidade in QUALIDADES:
                conteudo = _converter(ffmpeg, origem, destino, filtro, ["-q:v", str(qualidade)])
                if len(conteudo) <= regras.LIMITE_MINIATURA_BYTES:
                    return conteudo
            escala *= 0.8
    raise ErroImagem("Não foi possível reduzir a imagem para menos de 2 MB.")


def preparar(caminho, ffmpeg):
    """(campo "miniatura" do modelo, avisos). `ffmpeg` vazio = não disponível."""
    try:
        original = Path(caminho).read_bytes()
    except OSError:
        raise ErroImagem("Não foi possível ler a imagem.") from None
    lidas = dimensoes(original)
    avisos = []
    grande = len(original) > regras.LIMITE_MINIATURA_BYTES
    if lidas and not grande:
        tipo, conteudo = lidas[0], original
    else:
        if not ffmpeg:
            motivo = "tem mais de 2 MB" if grande else "não é JPEG nem PNG"
            raise ErroImagem(f"A imagem {motivo} e o ffmpeg não está configurado para "
                             "convertê-la. Indique o ffmpeg em Configurações ou escolha um "
                             "JPEG ou PNG de até 2 MB.")
        tipo = "image/jpeg"
        conteudo = _comprimir(ffmpeg, caminho, lidas[1] if lidas else 0)
        avisos.append("A imagem tinha mais de 2 MB e foi redimensionada/comprimida (JPEG)."
                      if grande else "A imagem foi convertida para JPEG.")
    medidas = lidas or dimensoes(conteudo)
    if medidas:
        _, largura, altura = medidas
        iniciais = []
        if altura and abs(largura / altura - 16 / 9) > 0.02:
            iniciais.append("A imagem não está em 16:9 (recomendado pelo YouTube).")
        if largura < LARGURA_RECOMENDADA:
            iniciais.append(f"A largura é {largura}px (recomendado: "
                            f"{LARGURA_RECOMENDADA}x720 ou maior).")
        avisos = iniciais + avisos
    return {"mimeType": tipo,
            "dadosBase64": base64.b64encode(conteudo).decode("ascii")}, avisos


def previa(miniatura, ffmpeg, largura):
    """PNG pequeno (o Tk não abre JPEG); None se não houver ffmpeg ou a imagem falhar."""
    if not ffmpeg:
        return None
    with tempfile.TemporaryDirectory() as pasta:
        origem = Path(pasta) / "origem"
        try:
            origem.write_bytes(base64.b64decode(miniatura["dadosBase64"]))
            return _converter(ffmpeg, origem, Path(pasta) / "previa.png",
                              f"[0:v]scale={largura}:-2")
        except (OSError, ValueError, ErroImagem):
            return None
