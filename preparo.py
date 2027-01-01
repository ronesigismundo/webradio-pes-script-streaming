"""Análise e conversão antecipada dos vídeos agendados, para uma pasta de cache.

Todos são convertidos, ao menos para receber a imagem parada no início e no fim.
Um arquivo pronto não é refeito enquanto tamanho e data de modificação forem os mesmos.
"""
import hashlib
import logging
import subprocess
import time
from dataclasses import replace
from pathlib import Path

import midia
import processos
import registro

CONVERTIDO = "convertido"
PENDENTE = "aguardando conversão"
CONVERTENDO = "convertendo"
ERRO = "erro"


def assinatura(arquivo):
    """Muda com o arquivo, os segundos extras e a taxa de vídeo, para a cópia ser refeita."""
    estado = Path(arquivo).stat()
    return (f"{estado.st_size}-{estado.st_mtime_ns}-i{midia.SEGUNDOS_INICIAIS}"
            f"-f{midia.SEGUNDOS_FINAIS}-v{midia.VIDEO_KBPS}")


def nome_no_cache(gravacao, marca):
    return f"{hashlib.sha1(gravacao.encode()).hexdigest()[:12]}-{marca}.mp4"


def analisar(ffprobe, arquivo):
    try:
        info = midia.interpretar(processos.capturar(midia.comando_sondagem(ffprobe, arquivo)))
        quadros = processos.capturar(midia.comando_keyframes(ffprobe, arquivo))
    except (OSError, subprocess.SubprocessError):
        raise midia.ErroMidia("Não consegui analisar o arquivo com o ffprobe") from None
    return replace(info, keyframe=midia.maior_intervalo(quadros),
                   sem_tempo=midia.sem_tempo(quadros))


class Preparador:
    """Prepara um arquivo por vez.

    `ocupado()` impede qualquer trabalho; `adiar()` impede só a conversão (a análise é leve).
    """

    def __init__(self, agenda, cache, ocupado, analisar=analisar, adiar=lambda: False):
        self.agenda = agenda
        self.cache = Path(cache)
        self.ocupado = ocupado
        self.analisar = analisar
        self.adiar = adiar

    def _sem_converter(self):
        return self.ocupado() or self.adiar()

    def pronto(self, gravacao, origem):
        """(arquivo a enviar, duração) se o preparo terminou e o original não mudou."""
        registro_ = self.agenda.preparos().get(gravacao)
        if not registro_ or registro_.assinatura != assinatura(origem):
            return None
        convertido = self.cache / registro_.arquivo
        if registro_.situacao == CONVERTIDO and convertido.is_file():
            return convertido, registro_.duracao
        return None

    def na_hora(self, gravacao, origem, ffprobe):
        """Chegou o horário: (arquivo ou None, duração, aviso). Nunca converte aqui.

        Sem preparo, o original só é enviado se for H.264 yuv420p com AAC.
        """
        feito = self.pronto(gravacao, origem)
        if feito:
            return *feito, ""
        if not ffprobe:
            return Path(origem), None, "ffprobe não encontrado; arquivo enviado sem verificação"
        try:
            info = self.analisar(ffprobe, origem)
        except midia.ErroMidia as erro:
            return None, None, str(erro)
        falhas = midia.problemas(info)
        if not falhas:
            return Path(origem), info.duracao, ""
        if midia.pode_enviar_original(info):
            return (Path(origem), info.duracao,
                    "enviado sem conversão, fora do recomendado: " + ", ".join(falhas))
        return None, None, "vídeo sem preparo e incompatível: " + ", ".join(falhas)

    def preparar(self, gravacao, origem, ffmpeg, ffprobe):
        """Analisa e, se preciso, converte. Devolve False se não havia o que fazer agora."""
        origem = Path(origem)
        anterior = self.agenda.preparos().get(gravacao)
        try:
            marca = assinatura(origem)
        except OSError:
            if anterior and anterior.assinatura == "":
                return False
            self.agenda.definir_preparo(gravacao, "", ERRO, "arquivo não encontrado")
            return True
        if anterior and anterior.assinatura == marca:
            if anterior.situacao == ERRO or self.pronto(gravacao, origem):
                return False
            if anterior.situacao == PENDENTE and self._sem_converter():
                return False
        if self.ocupado():
            return False
        try:
            info = self.analisar(ffprobe, origem)
            motivo = ", ".join(midia.problemas(info)) or "para acrescentar os segundos do início e do fim"
            aviso = ", ".join(midia.avisos(info))
            self._converter(gravacao, origem, marca, info, motivo, ffmpeg, aviso)
        except (midia.ErroMidia, OSError) as erro:
            motivo = registro.ocultar(str(erro))
            logging.error("Preparo de %s falhou: %s", gravacao, motivo)
            self.agenda.definir_preparo(gravacao, marca, ERRO, motivo)
        return True

    def _converter(self, gravacao, origem, marca, info, motivo, ffmpeg, aviso):
        self.cache.mkdir(parents=True, exist_ok=True)
        destino = self.cache / nome_no_cache(gravacao, marca)
        temporario = destino.with_suffix(".parcial")
        duracao = info.duracao + midia.SEGUNDOS_EXTRAS if info.duracao else None

        def definir(situacao, arquivo=""):
            self.agenda.definir_preparo(gravacao, marca, situacao, motivo, arquivo,
                                        duracao, aviso)

        if not destino.is_file():
            if self._sem_converter():
                definir(PENDENTE)
                return
            definir(CONVERTENDO)
            logging.info("Convertendo %s (%s)", gravacao, motivo)
            if not self._executar(midia.comando_conversao(ffmpeg, origem, temporario, info)):
                temporario.unlink(missing_ok=True)
                definir(PENDENTE)
                return
            temporario.replace(destino)
        for antigo in self.cache.glob(destino.name.split("-")[0] + "-*.mp4"):
            if antigo != destino:
                antigo.unlink(missing_ok=True)
        definir(CONVERTIDO, destino.name)
        logging.info("Conversão de %s concluída", gravacao)

    def _executar(self, comando):
        """Devolve False se a conversão foi adiada por causa de uma transmissão."""
        processo = processos.iniciar(comando, processos.PRIORIDADE_CONVERSAO,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while processo.poll() is None:
                if self._sem_converter():
                    return False
                time.sleep(1)
        finally:
            processos.parar(processo)
        if processo.returncode:
            raise midia.ErroMidia(f"A conversão falhou (código {processo.returncode}); "
                                  "confira o espaço em disco e o arquivo")
        return True
