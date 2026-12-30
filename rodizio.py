"""Lógica pura do rodízio de gravações e dos horários, sem depender do OBS.

Exemplo:
    >>> from datetime import date
    >>> misterio_do_dia(date(2026, 12, 31))  # quinta-feira
    'luminosos'
"""
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import trava

MISERICORDIA = "misericordia"
MARIANO = "mariano"
TERCOS = (MISERICORDIA, MARIANO)

# Índices de date.weekday(): segunda é 0.
MISTERIOS = ("gozosos", "dolorosos", "gloriosos", "luminosos", "dolorosos", "gozosos", "gloriosos")
NOMES = {MISERICORDIA: "Terço da Misericórdia", MARIANO: "Terço Mariano"}
HORARIOS_PADRAO = {MISERICORDIA: "15:00", MARIANO: "18:00"}
EXTENSOES = {".mp4", ".mkv", ".mov", ".m4v", ".flv", ".ts", ".avi", ".webm"}
TOLERANCIA = timedelta(minutes=10)


class ErroRodizio(Exception):
    """Não há gravação que possa ser exibida."""


@dataclass(frozen=True)
class Video:
    terco: str
    caminho: Path
    relativo: str
    misterio: str = ""

    @property
    def pessoa(self):
        return self.caminho.stem


def misterio_do_dia(dia):
    return MISTERIOS[dia.weekday()]


class Historico:
    """Guarda em JSON quando cada gravação e cada terço foram exibidos.

    Arquivo ausente ou corrompido vale como histórico vazio; o problema fica em `aviso`.
    """

    def __init__(self, arquivo):
        self.arquivo = Path(arquivo)
        self.aviso = ""
        self.usos = {}
        self.ultimos = {}
        try:
            dados = json.loads(trava.ler_texto(self.arquivo))
            usos = {str(k): str(v) for k, v in dados["usos"].items()}
            ultimos = {}
            for terco, registro in dados["ultimos"].items():
                datetime.fromisoformat(registro["quando"])
                ultimos[terco] = {"pessoa": str(registro["pessoa"]), "quando": registro["quando"]}
            self.usos, self.ultimos = usos, ultimos
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as erro:
            self.aviso = f"Histórico ilegível, será recriado ({type(erro).__name__})"

    def ultima_exibicao(self, terco):
        registro = self.ultimos.get(terco)
        return datetime.fromisoformat(registro["quando"]) if registro else None

    def anotar(self, video, quando):
        """Anota a exibição só na memória, para simular o rodízio."""
        momento = quando.isoformat(timespec="seconds")
        self.usos[video.relativo] = momento
        self.ultimos[video.terco] = {"pessoa": video.pessoa, "quando": momento}

    def registrar(self, video, quando):
        """Anota a exibição e grava o arquivo de forma atômica."""
        self.anotar(video, quando)
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.arquivo.with_suffix(".tmp")
        temporario.write_text(json.dumps({"usos": self.usos, "ultimos": self.ultimos},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
        trava.substituir(temporario, self.arquivo)


def listar_videos(pasta_videos, terco, dia):
    """Gravações da pasta do terço naquele dia (no Mariano, a do mistério), em ordem de nome."""
    if not str(pasta_videos).strip():
        raise ErroRodizio("A pasta dos vídeos não foi escolhida no painel")
    misterio = misterio_do_dia(dia) if terco == MARIANO else ""
    raiz = Path(pasta_videos)
    pasta = raiz / terco / misterio
    try:
        videos = [Video(terco, c, c.relative_to(raiz).as_posix(), misterio)
                  for c in pasta.iterdir()
                  if c.is_file() and c.suffix.lower() in EXTENSOES and not c.name.startswith(".")]
    except OSError:
        raise ErroRodizio(f"Não consegui abrir a pasta de vídeos {pasta}") from None
    if not videos:
        raise ErroRodizio(f"Nenhum vídeo na pasta {pasta}")
    return sorted(videos, key=lambda v: v.relativo.casefold())


def escolher_video(pasta_videos, terco, dia, historico):
    """Escolhe a gravação usada há mais tempo, sem alterar o histórico.

    Evita quem apareceu na última exibição do mesmo terço, se houver outra pessoa.
    """
    videos = listar_videos(pasta_videos, terco, dia)
    anterior = historico.ultimos.get(terco, {}).get("pessoa", "").casefold()
    candidatos = [v for v in videos if v.pessoa.casefold() != anterior] or videos
    # Texto ISO ordena por data; a string vazia coloca os nunca usados na frente.
    return min(candidatos, key=lambda v: (historico.usos.get(v.relativo, ""), v.relativo.casefold()))


def ler_horario(texto):
    """Converte "HH:MM", com dois dígitos em cada parte; senão levanta ValueError."""
    texto = texto.strip()
    if not re.fullmatch(r"[0-9]{2}:[0-9]{2}", texto):
        raise ValueError("Use o formato HH:MM")
    return datetime.strptime(texto, "%H:%M").time()


@dataclass
class Agenda:
    """Dispara cada terço uma vez por dia, com tolerância de atraso."""

    tratados: set = field(default_factory=set)

    def ignorar_passado(self, momento, terco, horario):
        """Um horário que já tinha passado quando foi escolhido não dispara hoje."""
        if datetime.combine(momento.date(), horario) <= momento:
            self.tratados.add((momento.date(), terco, horario))

    def verificar(self, agora, terco, horario, ultima_exibicao=None):
        """Devolve "disparar", "pular" (atrasou demais) ou None.

        `ultima_exibicao` impede repetir o terço se o script for recarregado.
        """
        previsto = datetime.combine(agora.date(), horario)
        chave = (agora.date(), terco, horario)
        if chave in self.tratados or agora < previsto:
            return None
        self.tratados.add(chave)
        if ultima_exibicao and ultima_exibicao.date() == agora.date() and ultima_exibicao >= previsto:
            return None
        return "disparar" if agora - previsto <= TOLERANCIA else "pular"


def preencher(modelo, dia: date, misterio="", pessoa=""):
    """Substitui {data}, {misterio} e {pessoa}; outras chaves ficam como estão."""
    return (modelo.replace("{data}", dia.strftime("%d/%m/%Y"))
            .replace("{misterio}", misterio.capitalize())
            .replace("{pessoa}", pessoa))


def ler_textos(pasta_textos, terco, video, dia, avisar):
    """Título (1ª linha) e descrição do terço; um arquivo ausente não impede a live."""
    try:
        texto = (Path(pasta_textos) / f"{terco}.txt").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        avisar(f"Não consegui ler textos/{terco}.txt; usando um título simples")
        texto = NOMES[terco] + " - {data}"
    titulo, _, descricao = texto.strip().partition("\n")
    return tuple(preencher(parte.strip(), dia, video.misterio, video.pessoa)
                 for parte in (titulo, descricao))
