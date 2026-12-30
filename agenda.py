"""Agenda dos terços em SQLite.

Também guarda as lives do Facebook ainda abertas e o preparo dos vídeos. A tela, o
transmissor e o preparo rodam em threads diferentes: cada uma abre a sua própria `Agenda`.

Exemplo:
    agenda = Agenda(pasta / "agenda.db")
    gerar(agenda, "D:/videos", historico, de, ate, {"misericordia": time(15)}, datetime.now())
"""
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import rodizio

AGENDADO = "agendado"
TRANSMITINDO = "transmitindo"
TRANSMITIDO = "transmitido"
FALHOU = "falhou"
PERDIDO = "perdido"
MAXIMO_DIAS = 366

ESQUEMA = """
CREATE TABLE IF NOT EXISTS itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT NOT NULL,
    terco TEXT NOT NULL,
    hora TEXT NOT NULL,
    gravacao TEXT NOT NULL DEFAULT '',
    situacao TEXT NOT NULL DEFAULT 'agendado',
    motivo TEXT NOT NULL DEFAULT '',
    UNIQUE (data, terco)
);
CREATE TABLE IF NOT EXISTS lives (live_id TEXT PRIMARY KEY, criada_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS preparo (
    gravacao TEXT PRIMARY KEY,
    assinatura TEXT NOT NULL,
    situacao TEXT NOT NULL,
    motivo TEXT NOT NULL DEFAULT '',
    arquivo TEXT NOT NULL DEFAULT '',
    duracao REAL,
    aviso TEXT NOT NULL DEFAULT ''
);
"""


@dataclass(frozen=True)
class Item:
    id: int
    data: date
    terco: str
    hora: time
    gravacao: str
    situacao: str
    motivo: str

    @property
    def momento(self):
        return datetime.combine(self.data, self.hora)

    @property
    def misterio(self):
        return rodizio.misterio_do_dia(self.data) if self.terco == rodizio.MARIANO else ""


@dataclass(frozen=True)
class Preparo:
    gravacao: str
    assinatura: str
    situacao: str
    motivo: str
    arquivo: str
    duracao: float | None
    aviso: str


def _item(linha):
    return Item(linha[0], date.fromisoformat(linha[1]), linha[2], time.fromisoformat(linha[3]),
                linha[4], linha[5], linha[6])


class Agenda:
    def __init__(self, arquivo):
        Path(arquivo).parent.mkdir(parents=True, exist_ok=True)
        self._banco = sqlite3.connect(arquivo, timeout=15)
        with closing(self._banco.cursor()) as cursor:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.executescript(ESQUEMA)

    def fechar(self):
        self._banco.close()

    def _escrever(self, sql, *valores):
        with self._banco:
            return self._banco.execute(sql, valores).rowcount

    def _ler(self, sql, *valores):
        return self._banco.execute(sql, valores).fetchall()

    # -- itens --------------------------------------------------------------

    def listar(self):
        return [_item(linha) for linha in self._ler("SELECT * FROM itens ORDER BY data, hora, terco")]

    def obter(self, item_id):
        linhas = self._ler("SELECT * FROM itens WHERE id = ?", item_id)
        return _item(linhas[0]) if linhas else None

    def inserir(self, dia, terco, hora, gravacao="", motivo=""):
        """Devolve False se já existir item para a data e o terço."""
        return bool(self._escrever(
            "INSERT OR IGNORE INTO itens (data, terco, hora, gravacao, motivo) VALUES (?,?,?,?,?)",
            dia.isoformat(), terco, f"{hora:%H:%M}", gravacao, motivo))

    def excluir(self, ids):
        """Exclui os itens, menos o que estiver transmitindo. Devolve quantos saíram."""
        return sum(self._escrever("DELETE FROM itens WHERE id = ? AND situacao != ?",
                                  i, TRANSMITINDO) for i in ids)

    def trocar(self, item_id, gravacao):
        return bool(self._escrever(
            "UPDATE itens SET gravacao = ?, motivo = '' WHERE id = ? AND situacao = ?",
            gravacao, item_id, AGENDADO))

    def reivindicar(self, item_id):
        """Passa o item para "transmitindo", se ele ainda existir e estiver agendado."""
        return bool(self._escrever("UPDATE itens SET situacao = ? WHERE id = ? AND situacao = ?",
                                   TRANSMITINDO, item_id, AGENDADO))

    def anotar(self, item_id, motivo):
        self._escrever("UPDATE itens SET motivo = ? WHERE id = ?", motivo, item_id)

    def definir_gravacao(self, item_id, gravacao):
        self._escrever("UPDATE itens SET gravacao = ? WHERE id = ?", gravacao, item_id)

    def concluir(self, item_id, situacao, motivo=""):
        self._escrever("UPDATE itens SET situacao = ?, motivo = ? WHERE id = ?",
                       situacao, motivo, item_id)

    def perder(self, item_id, motivo):
        """Marca como perdido um item que ainda esteja agendado."""
        return bool(self._escrever("UPDATE itens SET situacao = ?, motivo = ? "
                                   "WHERE id = ? AND situacao = ?",
                                   PERDIDO, motivo, item_id, AGENDADO))

    def marcar_perdidos(self, agora, motivo):
        """Marca os atrasados além da tolerância; `motivo(item)` explica cada um."""
        return [i for i in self.listar()
                if i.situacao == AGENDADO and agora - i.momento > rodizio.TOLERANCIA
                and self.perder(i.id, motivo(i))]

    def a_disparar(self, agora, liberado=lambda item: True):
        """O agendado mais antigo cujo horário chegou, na tolerância e liberado."""
        return next((i for i in self.listar() if i.situacao == AGENDADO
                     and timedelta(0) <= agora - i.momento <= rodizio.TOLERANCIA
                     and liberado(i)), None)

    def interrompidos(self, motivo):
        """Ao iniciar o transmissor: o que ficou "transmitindo" falhou e não é repetido."""
        return self._escrever("UPDATE itens SET situacao = ?, motivo = ? WHERE situacao = ?",
                              FALHOU, motivo, TRANSMITINDO)

    # -- lives do Facebook ---------------------------------------------------

    def guardar_live(self, live_id, agora):
        self._escrever("INSERT OR REPLACE INTO lives VALUES (?, ?)",
                       live_id, agora.isoformat(timespec="seconds"))

    def lives_abertas(self):
        return [(live_id, datetime.fromisoformat(quando))
                for live_id, quando in self._ler("SELECT live_id, criada_em FROM lives")]

    def esquecer_live(self, live_id):
        self._escrever("DELETE FROM lives WHERE live_id = ?", live_id)

    # -- preparo ------------------------------------------------------------

    def preparos(self):
        return {linha[0]: Preparo(*linha) for linha in self._ler("SELECT * FROM preparo")}

    def esquecer_erros_de_preparo(self):
        self._escrever("DELETE FROM preparo WHERE situacao = 'erro'")

    def definir_preparo(self, gravacao, assinatura, situacao, motivo="", arquivo="", duracao=None,
                        aviso=""):
        self._escrever("INSERT OR REPLACE INTO preparo VALUES (?,?,?,?,?,?,?)",
                       gravacao, assinatura, situacao, motivo, arquivo, duracao, aviso)


def ler_data(texto):
    try:
        return datetime.strptime(texto.strip(), "%d/%m/%Y").date()
    except ValueError:
        raise ValueError(f"Data inválida: \"{texto}\". Use DD/MM/AAAA.") from None


def video_do_item(pasta_videos, item):
    return rodizio.Video(item.terco, Path(pasta_videos) / item.gravacao, item.gravacao,
                         item.misterio)


@dataclass
class Resultado:
    criados: int = 0
    existentes: int = 0
    passados: int = 0
    avisos: tuple = ()


def gerar(agenda, pasta_videos, historico, de, ate, horarios, agora):
    """Cria os itens do período para os terços de `horarios` ({terço: time}).

    Itens existentes não mudam e horários passados são ignorados. A gravação vem do rodízio,
    simulado em ordem cronológica sobre o histórico e os itens já agendados. Um item excluído
    é recriado se o período for gerado de novo. `historico` é alterado só na memória.
    """
    if ate < de:
        raise ValueError("A data final é anterior à inicial.")
    if ate < agora.date():
        raise ValueError("O período já passou.")
    if (ate - de).days >= MAXIMO_DIAS:
        raise ValueError(f"Gere no máximo {MAXIMO_DIAS} dias de cada vez.")
    if not horarios:
        raise ValueError("Escolha pelo menos um terço.")
    if not str(pasta_videos).strip() or not Path(pasta_videos).is_dir():
        raise ValueError("Escolha uma pasta de vídeos válida nas configurações.")

    existentes = agenda.listar()
    ocupados = {(i.data, i.terco) for i in existentes}
    resultado, avisos = Resultado(), {}
    fila = [(i.momento, i.terco, i) for i in existentes
            if i.situacao in (AGENDADO, TRANSMITINDO) and agora - i.momento <= rodizio.TOLERANCIA]
    for numero in range((ate - de).days + 1):
        dia = de + timedelta(days=numero)
        for terco, hora in horarios.items():
            momento = datetime.combine(dia, hora)
            if (dia, terco) in ocupados:
                resultado.existentes += 1
            elif momento <= agora:
                resultado.passados += 1
            else:
                fila.append((momento, terco, None))

    for momento, terco, item in sorted(fila, key=lambda f: (f[0], f[1])):
        if item:
            if item.gravacao:
                historico.anotar(video_do_item(pasta_videos, item), momento)
            continue
        gravacao = motivo = ""
        try:
            video = rodizio.escolher_video(pasta_videos, terco, momento.date(), historico)
        except rodizio.ErroRodizio as erro:
            motivo = avisos[str(erro)] = str(erro)
        else:
            gravacao = video.relativo
            historico.anotar(video, momento)
        if agenda.inserir(momento.date(), terco, momento.time(), gravacao, motivo):
            resultado.criados += 1
    resultado.avisos = tuple(avisos)
    return resultado
