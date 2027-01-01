"""Acompanha o envio de um terço a vários destinos, um processo por destino (sem subprocess).

`lancar(destino, posicao)` devolve um objeto com `segundos` (posição já enviada desde o
lançamento), `codigo()` (None enquanto roda) e `parar()`.
"""
import logging
from dataclasses import dataclass

import midia

DURACAO_MAXIMA = 60 * 60
MINIMO_NO_AR = 3.0       # segundos enviados para considerar o destino no ar
SEM_AVANCO = 30          # processo parado há tanto tempo é reiniciado
# O mesmo, para quem já estava enviando: quem assiste vê a imagem travada. Um pouco acima da
# espera do ffmpeg, que depois do erro ainda demora a fechar a conexão.
SEM_AVANCO_NO_AR = midia.ESPERA_REDE + 1
ESTAVEL = 60             # segundos enviados para esquecer as falhas anteriores
# Crescentes para suportar uma queda de rede sem estourar a janela da Meta.
PAUSAS_RECONEXAO = (1, 5, 10, 20, 30, 45)
FOLGA_FIM = 10           # diferença aceita entre o enviado e a duração


@dataclass
class Destino:
    """`janela`: tempo máximo fora do ar depois de ter conectado (Facebook: 2 a 3 min).

    Sem janela, insiste até o fim do vídeo, se a duração for conhecida.
    """

    nome: str
    url: str
    janela: float | None = None
    processo: object = None
    lancamentos: int = 0
    falhas: int = 0          # seguidas, sem um período estável entre elas
    concluido: bool = False
    desistiu: bool = False
    esteve_no_ar: bool = False
    proxima: float = 0.0
    base: float = 0.0
    avanco: float = 0.0
    visto: float = 0.0
    caiu_em: float | None = None

    def __repr__(self):  # a URL tem a chave
        return f"Destino({self.nome})"

    @property
    def encerrado(self):
        return self.concluido or self.desistiu


class Transmissao:
    """`prazo`: até quando insistir em um destino que ainda não entrou no ar (relógio)."""

    def __init__(self, destinos, lancar, relogio, duracao=None, prazo=None):
        self.destinos = destinos
        self.lancar = lancar
        self.relogio = relogio
        self.duracao = duracao
        self.prazo = prazo
        self.inicio = relogio()
        self.no_ar = False
        self.no_limite = False

    @property
    def terminada(self):
        return all(d.encerrado for d in self.destinos)

    def tempos(self):
        """(segundos no ar, segundos até o fim); o segundo é None sem a duração do vídeo."""
        decorrido = self.relogio() - self.inicio if self.no_ar else 0
        if not self.duracao:
            return decorrido, None
        return decorrido, max(0, min(self.duracao, DURACAO_MAXIMA) - decorrido)

    def tick(self):
        agora = self.relogio()
        if agora - self.inicio >= DURACAO_MAXIMA and not self.terminada:
            logging.warning("Limite de 60 minutos atingido")
            self.no_limite = True
            for destino in self.destinos:
                if destino.processo and self._chegou_ao_fim(destino, destino.processo.segundos):
                    destino.processo.parar()
                    self._concluir(destino)
            self.parar()
        for destino in self.destinos:
            if destino.encerrado:
                continue
            if destino.processo is None:
                if agora >= destino.proxima:
                    self._lancar(destino, agora)
            else:
                self._acompanhar(destino, agora)

    def _lancar(self, destino, agora):
        if not self.no_ar:
            self.inicio = agora  # ninguém assistiu ainda: recomeça do início
        posicao = agora - self.inicio
        fora = destino.janela and destino.caiu_em and agora - destino.caiu_em > destino.janela
        if fora or (self.duracao and posicao >= self.duracao - 2):
            destino.desistiu = True
            return
        destino.lancamentos += 1
        destino.base, destino.avanco, destino.visto = posicao, 0.0, agora
        try:
            destino.processo = self.lancar(destino, posicao)
        except Exception as erro:  # um destino não pode derrubar a supervisão dos outros
            logging.error("%s: não consegui executar o ffmpeg (%s)", destino.nome,
                          type(erro).__name__)
            self._falhar(destino, agora)

    def _acompanhar(self, destino, agora):
        codigo = destino.processo.codigo()
        enviado = destino.processo.segundos
        if enviado > destino.avanco:
            destino.avanco, destino.visto = enviado, agora
        if enviado >= MINIMO_NO_AR:
            if not destino.esteve_no_ar:
                logging.info("%s no ar", destino.nome)
            elif destino.caiu_em is not None:
                logging.info("%s voltou ao ar %.0f s depois da falha", destino.nome,
                             agora - destino.caiu_em)
            destino.esteve_no_ar = self.no_ar = True
            destino.caiu_em = None
        if enviado >= ESTAVEL:
            destino.falhas = 0
        fim = self._chegou_ao_fim(destino, enviado)
        if codigo is None:
            enviando = enviado >= MINIMO_NO_AR and not fim
            if agora - destino.visto > (SEM_AVANCO_NO_AR if enviando else SEM_AVANCO):
                destino.processo.parar()
                if fim:  # travou só no fechamento da conexão
                    self._concluir(destino)
                else:
                    logging.warning("%s: envio parado", destino.nome)
                    self._falhar(destino, agora)
            return
        if fim or (codigo == 0 and enviado > 0 and not self.duracao):
            self._concluir(destino)
        else:
            logging.warning("%s: conexão encerrada (código %s)", destino.nome, codigo)
            self._falhar(destino, agora)

    def _chegou_ao_fim(self, destino, enviado):
        return bool(self.duracao and enviado > 0
                    and destino.base + enviado >= self.duracao - FOLGA_FIM)

    def _concluir(self, destino):
        destino.processo = None
        destino.concluido = destino.esteve_no_ar = self.no_ar = True
        logging.info("%s: vídeo completo", destino.nome)

    def _falhar(self, destino, agora):
        destino.processo = None
        destino.falhas += 1
        if destino.esteve_no_ar and destino.caiu_em is None:
            destino.caiu_em = agora
        if destino.esteve_no_ar:  # sem janela (YouTube), tenta até o fim do vídeo
            insistir = destino.janela is None and bool(self.duracao)
        else:
            insistir = self.prazo is not None and agora < self.prazo
        if destino.falhas > len(PAUSAS_RECONEXAO) and not insistir:
            destino.desistiu = True
            logging.error("%s: desisti após %d tentativas", destino.nome, destino.lancamentos)
        else:
            pausa = min(destino.falhas, len(PAUSAS_RECONEXAO)) - 1
            destino.proxima = agora + PAUSAS_RECONEXAO[pausa]

    def parar(self):
        for destino in self.destinos:
            if destino.processo:
                destino.processo.parar()
                destino.processo = None
            if not destino.concluido:
                destino.desistiu = True

    def resumo(self):
        """(sucesso, motivo legível). Sucesso: algum destino recebeu o vídeo até o fim."""
        partes, ressalva = [], self.no_limite
        for d in self.destinos:
            if d.concluido and d.lancamentos == 1:
                partes.append(f"{d.nome}: completo")
                continue
            ressalva = True
            if d.concluido:
                partes.append(f"{d.nome}: completo, com {d.lancamentos - 1} reconexão(ões)")
            elif self.no_limite and d.esteve_no_ar and d.caiu_em is None:
                partes.append(f"{d.nome}: no ar até o corte")
            elif d.esteve_no_ar:
                partes.append(f"{d.nome}: caiu e não voltou")
            else:
                partes.append(f"{d.nome}: não conectou")
        if self.no_limite:
            partes.insert(0, "Cortado no limite de 60 minutos")
        sucesso = any(d.concluido for d in self.destinos)
        return sucesso, "; ".join(partes) if ressalva or not sucesso else ""
