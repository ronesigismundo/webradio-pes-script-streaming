"""Comandos do ffmpeg/ffprobe e avaliação dos vídeos (sem executar nada).

Critérios, das recomendações do YouTube (answer/2853702) e da Meta (Live Video API):
H.264 yuv420p, áudio AAC, keyframe a cada 2 s (máximo 4), até 1080p e 60 qps.
"""
import json
from dataclasses import dataclass

MAXIMO_KEYFRAME = 4.0
FOLGA = 0.1  # arredondamento dos tempos dos quadros
DURACAO_MAXIMA = 60 * 60          # corte da transmissão, para o aviso no preparo
DIFERENCA_AUDIO_VIDEO = 3.0
# Imagem parada e silêncio nas pontas. No início, cobrem o tempo em que cada plataforma abre a
# live; no fim, o atraso de quem assiste, pois a live encerra para todos quando o envio acaba.
# Mudar estes valores refaz as cópias do cache.
SEGUNDOS_INICIAIS = 10
SEGUNDOS_FINAIS = 10
SEGUNDOS_EXTRAS = SEGUNDOS_INICIAIS + SEGUNDOS_FINAIS
# Taxa constante, como a do OBS: com taxa variável, a imagem quase parada gera picos a cada
# keyframe e quase nada entre eles. Mudar este valor também refaz as cópias do cache.
VIDEO_KBPS = 4000
ESPERA_REDE = 5                   # segundos sem conseguir enviar até o ffmpeg desistir
RECUPERACAO = 2                   # velocidade do envio para tirar um atraso
MAXIMO_VIDEO_BPS = 9_000_000
MAXIMO_AUDIO_BPS = 330_000
LADO_MAIOR, LADO_MENOR = 1920, 1080


class ErroMidia(Exception):
    """O arquivo não pode ser analisado ou preparado."""


@dataclass(frozen=True)
class Info:
    codec_video: str
    pix_fmt: str
    largura: int
    altura: int
    qps: float
    bps_video: int
    codec_audio: str
    taxa_amostragem: int
    canais: int
    bps_audio: int
    rotacao: int
    duracao: float | None
    keyframe: float = 0.0
    sem_tempo: bool = False           # quadros sem PTS: o FLV não aceita a cópia
    diferenca_av: float = 0.0         # segundos entre as durações de áudio e vídeo


def _numero(valor, tipo=int):
    try:
        return tipo(valor)
    except (TypeError, ValueError):
        return tipo(0)


def comando_sondagem(ffprobe, arquivo):
    return [ffprobe, "-v", "error", "-of", "json", "-show_format", "-show_streams", str(arquivo)]


def comando_keyframes(ffprobe, arquivo):
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
            "packet=pts_time,dts_time,flags", "-of", "csv=p=0", str(arquivo)]


def _duracao_da_trilha(trilha):
    """Em segundos; MKV informa só na marca "DURATION" (HH:MM:SS.sss)."""
    if trilha.get("duration"):
        return _numero(trilha["duration"], float)
    partes = str(trilha.get("tags", {}).get("DURATION", "")).split(":")
    if len(partes) != 3:
        return 0.0
    horas, minutos, segundos = (_numero(p, float) for p in partes)
    return horas * 3600 + minutos * 60 + segundos


def interpretar(saida_json):
    """Lê a saída de `comando_sondagem`."""
    try:
        dados = json.loads(saida_json)
        trilhas = dados["streams"]
        video = next(t for t in trilhas if t.get("codec_type") == "video"
                     and not t.get("disposition", {}).get("attached_pic"))
    except (ValueError, KeyError, TypeError, StopIteration):
        raise ErroMidia("Arquivo sem vídeo legível") from None
    audio = next((t for t in trilhas if t.get("codec_type") == "audio"), None)
    if audio is None:
        raise ErroMidia("O vídeo não tem áudio")
    formato = dados.get("format", {})
    numerador, _, denominador = str(video.get("avg_frame_rate", "0/1")).partition("/")
    qps = _numero(numerador, float) / (_numero(denominador or 1, float) or 1)
    rotacao = next((_numero(d["rotation"]) for d in video.get("side_data_list", [])
                    if "rotation" in d), _numero(video.get("tags", {}).get("rotate")))
    bps_audio = _numero(audio.get("bit_rate"))
    # MKV e outros não informam a taxa por trilha.
    bps_video = (_numero(video.get("bit_rate"))
                 or max(0, _numero(formato.get("bit_rate")) - bps_audio))
    tempos = _duracao_da_trilha(video), _duracao_da_trilha(audio)
    diferenca = abs(tempos[0] - tempos[1]) if all(tempos) else 0.0
    return Info(video.get("codec_name", ""), video.get("pix_fmt", ""), _numero(video.get("width")),
                _numero(video.get("height")), qps, bps_video, audio.get("codec_name", ""),
                _numero(audio.get("sample_rate")), _numero(audio.get("channels")), bps_audio,
                rotacao, _numero(formato.get("duration"), float) or None,
                diferenca_av=diferenca)


def _quadros(saida_csv):
    """(pts, dts, é keyframe) de cada linha "pts,dts,marcas"; None se o tempo faltar."""
    for linha in saida_csv.splitlines():
        campos = linha.split(",")
        if len(campos) < 3:
            continue
        pts, dts = (_tempo(c) for c in campos[:2])
        yield pts, dts, campos[2].startswith("K")


def _tempo(texto):
    try:
        return float(texto)
    except ValueError:
        return None


def sem_tempo(saida_csv):
    return any(pts is None for pts, _, _ in _quadros(saida_csv))


def maior_intervalo(saida_csv):
    """Maior distância, em segundos, entre keyframes (e do último até o fim).

    Usa o DTS quando o PTS falta, como nos AVI.
    """
    quadros, chaves = [], []
    for pts, dts, chave in _quadros(saida_csv):
        tempo = dts if pts is None else pts
        if tempo is None:
            continue
        quadros.append(tempo)
        if chave:
            chaves.append(tempo)
    if not chaves:
        raise ErroMidia("Não encontrei keyframes no vídeo")
    chaves.sort()
    pontos = [min(quadros), *chaves, max(quadros)]
    return max(b - a for a, b in zip(pontos, pontos[1:]))


def pode_enviar_original(info):
    """O ffmpeg consegue copiar as trilhas para o RTMP e as plataformas as aceitam."""
    return (info.codec_video == "h264" and info.pix_fmt == "yuv420p" and info.codec_audio == "aac"
            and not info.sem_tempo)


def avisos(info):
    """O que a conversão não resolve e o usuário precisa saber antes."""
    lista = []
    if info.duracao and info.duracao > DURACAO_MAXIMA:
        lista.append("passa de 60 minutos e será cortado")
    if info.diferenca_av >= DIFERENCA_AUDIO_VIDEO:
        lista.append(f"áudio e vídeo diferem em {info.diferenca_av:.0f} s")
    return lista


def problemas(info):
    """Motivos para converter o arquivo; lista vazia se ele já está pronto."""
    lista = []
    if info.codec_video != "h264":
        lista.append(f"vídeo em {info.codec_video}, não H.264")
    if info.pix_fmt != "yuv420p":
        lista.append(f"formato de cor {info.pix_fmt}")
    if info.codec_audio != "aac":
        lista.append(f"áudio em {info.codec_audio}, não AAC")
    if info.taxa_amostragem not in (44100, 48000) or info.canais > 2:
        lista.append("áudio fora do padrão estéreo 44,1/48 kHz")
    if info.bps_audio > MAXIMO_AUDIO_BPS:
        lista.append("taxa de áudio alta")
    if info.keyframe > MAXIMO_KEYFRAME + FOLGA:
        lista.append(f"keyframe a cada {info.keyframe:.0f} s")
    if max(info.largura, info.altura) > LADO_MAIOR or min(info.largura, info.altura) > LADO_MENOR:
        lista.append(f"resolução {info.largura}x{info.altura}")
    if info.qps > 60.5:
        lista.append("mais de 60 quadros por segundo")
    if info.bps_video > MAXIMO_VIDEO_BPS:
        lista.append(f"taxa de vídeo de {info.bps_video / 1e6:.0f} Mbps")
    if info.rotacao % 360:
        lista.append("vídeo com rotação")
    if info.sem_tempo:
        lista.append("quadros sem marca de tempo (comum em AVI)")
    return lista


def comando_conversao(ffmpeg, origem, destino, info):
    largura, altura = info.largura, info.altura
    if info.rotacao % 180:  # o ffmpeg gira antes de filtrar
        largura, altura = altura, largura
    caixa = (LADO_MENOR, LADO_MAIOR) if altura > largura else (LADO_MAIOR, LADO_MENOR)
    filtro = (f"scale=w='min(iw,{caixa[0]})':h='min(ih,{caixa[1]})'"
              ":force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p"
              f",tpad=start_mode=clone:start_duration={SEGUNDOS_INICIAIS}"
              f":stop_mode=clone:stop_duration={SEGUNDOS_FINAIS}")
    taxa = f"{VIDEO_KBPS}k"
    return [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
            "-threads", "2", "-i", str(origem), "-map", "0:v:0", "-map", "0:a:0",
            "-filter_threads", "1", "-vf", filtro, "-fpsmax", "60",
            "-af", f"adelay={SEGUNDOS_INICIAIS * 1000}:all=1,apad=pad_dur={SEGUNDOS_FINAIS}",
            "-c:v", "libx264", "-preset", "veryfast", "-threads", "2",
            "-b:v", taxa, "-minrate", taxa, "-maxrate", taxa, "-bufsize", taxa,
            "-x264-params", "nal-hrd=cbr", "-fps_mode", "cfr",
            "-force_key_frames", "expr:gte(t,n_forced*2)",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart", "-f", "mp4", str(destino)]


def comando_envio(ffmpeg, arquivo, url, posicao=0.0, recuperar=False):
    """Envia o arquivo como está. A única entrada é o arquivo: nenhum dispositivo é aberto.

    `recuperar`: tira atrasos depressa; exige um ffmpeg com -readrate_catchup (8.0 ou mais novo).
    Sem isso, ele recupera só 5% por segundo.
    """
    ritmo = ["-re", *(["-readrate_catchup", str(RECUPERACAO)] if recuperar else [])]
    inicio = ["-ss", f"{posicao:.1f}"] if posicao > 0 else []
    return [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-loglevel", "warning",
            "-progress", "pipe:1", *ritmo, *inicio, "-i", str(arquivo),
            "-map", "0:v:0", "-map", "0:a:0", "-c", "copy",
            "-rw_timeout", str(ESPERA_REDE * 1_000_000), "-flvflags", "no_duration_filesize", "-f", "flv", url]
