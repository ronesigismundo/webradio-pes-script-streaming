"""Configurações do agendador, guardadas na chave "agendador" do config.json existente."""
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

import facebook_api as fb
import rodizio

CHAVE = "agendador"


@dataclass
class Config:
    pasta_videos: str = ""
    ffmpeg: str = ""
    youtube_ativo: bool = True
    facebook_ativo: bool = True
    bloquear_com_obs: bool = True
    chaves_youtube: dict = field(default_factory=dict)
    horarios: dict = field(default_factory=lambda: dict(rodizio.HORARIOS_PADRAO))


def pasta_dados():
    return fb.caminho_config().parent


def pasta_cache():
    """Vídeos convertidos ficam fora do perfil móvel do Windows, quando possível."""
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) / "pascom-streaming" if base else pasta_dados()) / "cache"


def arquivo_log():
    return pasta_dados() / "logs" / "agendador.log"


def bruta():
    """Todo o config.json; vazio se ainda não existir."""
    return fb.carregar_config() if fb.caminho_config().exists() else {}


def ler():
    padrao = Config()
    salvo = bruta().get(CHAVE, {})
    dados = {nome: salvo.get(nome, valor) for nome, valor in asdict(padrao).items()}
    dados["horarios"] = {**padrao.horarios, **dados["horarios"]}
    return Config(**dados)


def gravar(config):
    fb.salvar_config({CHAVE: asdict(config)})


def localizar_ffmpeg(config):
    """Caminho configurado ou o do PATH; vazio se não houver."""
    if config.ffmpeg:
        return config.ffmpeg if Path(config.ffmpeg).is_file() else ""
    return shutil.which("ffmpeg") or ""


def localizar_ffprobe(ffmpeg):
    """O ffprobe que acompanha o ffmpeg; senão o do PATH."""
    if not ffmpeg:
        return ""
    vizinho = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
    return str(vizinho) if vizinho.is_file() else shutil.which("ffprobe") or ""
