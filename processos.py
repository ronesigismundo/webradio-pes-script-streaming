"""Execução de programas externos: ffmpeg, ffprobe, tasklist e PowerShell."""
import logging
import os
import subprocess
import threading
from functools import lru_cache
from pathlib import Path

import caminhos
import icone
import registro

JANELA_OCULTA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PRIORIDADE_ENVIO = getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0)
PRIORIDADE_CONVERSAO = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0)
PROCESSOS_DO_OBS = {"obs64.exe", "obs32.exe"}
# Os caminhos vão por variáveis de ambiente, para não depender de aspas no script.
SCRIPT_ATALHO = (
    "$ErrorActionPreference = 'Stop';"
    "$pasta = [Environment]::GetFolderPath('Desktop');"
    "$atalho = (New-Object -ComObject WScript.Shell).CreateShortcut("
    "(Join-Path $pasta 'Agendador de Tercos ao Vivo.lnk'));"
    "$atalho.TargetPath = $env:ATALHO_ALVO;"
    "$atalho.Arguments = $env:ATALHO_ARGUMENTOS;"
    "$atalho.WorkingDirectory = $env:ATALHO_PASTA;"
    "if ($env:ATALHO_ICONE) { $atalho.IconLocation = $env:ATALHO_ICONE };"
    "$atalho.Save()")
_job = None


def iniciar(comando, prioridade, **opcoes):
    """Popen sem janela, sem entrada e com a prioridade indicada."""
    if os.name == "nt":
        opcoes["creationflags"] = JANELA_OCULTA | prioridade
    return subprocess.Popen(comando, stdin=subprocess.DEVNULL, **opcoes)


def capturar(comando, limite=300, prioridade=PRIORIDADE_CONVERSAO, **opcoes):
    """Executa até o fim e devolve a saída; levanta OSError ou subprocess.SubprocessError."""
    processo = iniciar(comando, prioridade, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       encoding="utf-8", errors="replace", **opcoes)
    try:
        saida, _ = processo.communicate(timeout=limite)
    finally:
        if processo.poll() is None:
            processo.kill()
            processo.wait()
    if processo.returncode:
        raise subprocess.CalledProcessError(processo.returncode, Path(comando[0]).name)
    return saida


@lru_cache(maxsize=4)
def _opcoes_do_ffmpeg(ffmpeg, _modificado):
    return capturar([ffmpeg, "-hide_banner", "-h", "long"], 10, PRIORIDADE_ENVIO)


def ffmpeg_aceita(ffmpeg, opcao):
    """Se a versão instalada conhece a opção; na dúvida, False. Consulta uma vez por versão."""
    try:
        ajuda = _opcoes_do_ffmpeg(str(ffmpeg), Path(ffmpeg).stat().st_mtime_ns)
    except (OSError, subprocess.SubprocessError):
        return False
    return f"-{opcao} " in ajuda


def obs_aberto():
    """True ou False conforme o OBS esteja rodando; None se não der para verificar."""
    try:
        saida = capturar(["tasklist", "/FO", "CSV", "/NH"], 10, PRIORIDADE_ENVIO)
    except (OSError, subprocess.SubprocessError):
        return None
    nomes = {linha.partition(",")[0].strip('"').casefold() for linha in saida.splitlines()}
    if not any(nome.endswith(".exe") for nome in nomes):  # resposta inesperada
        return None
    return bool(nomes & PROCESSOS_DO_OBS)


def criar_atalho(arquivo_ico):
    """Atalho do programa na Área de Trabalho (Windows).

    `arquivo_ico` é gerado a partir do ícone do projeto; sem ele o atalho usa o padrão.
    """
    if os.name != "nt":
        raise OSError("O atalho só pode ser criado no Windows")
    alvo, argumentos = caminhos.comando_do_programa()
    ambiente = {**os.environ, "ATALHO_ALVO": alvo,
                "ATALHO_ARGUMENTOS": subprocess.list2cmdline(argumentos),
                "ATALHO_PASTA": str(Path(argumentos[0] if argumentos else alvo).parent)}
    try:
        ambiente["ATALHO_ICONE"] = str(icone.png_para_ico(caminhos.ICONE, arquivo_ico))
    except (OSError, ValueError):
        ambiente["ATALHO_ICONE"] = ""
    capturar(["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT_ATALHO],
             30, PRIORIDADE_ENVIO, env=ambiente)


def parar(processo):
    """Pede o fim e força se preciso. No Windows, o pedido já encerra na hora."""
    if processo.poll() is None:
        processo.terminate()
        try:
            processo.wait(5)
        except subprocess.TimeoutExpired:
            processo.kill()
            processo.wait(5)


class Envio:
    """Um ffmpeg enviando para um destino, com a posição alcançada e o log filtrado."""

    def __init__(self, comando, nome):
        self.segundos = 0.0
        self.nome = nome
        self._processo = iniciar(comando, PRIORIDADE_ENVIO, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
        try:
            self._progresso = threading.Thread(target=self._ler_progresso, daemon=True)
            self._progresso.start()
            threading.Thread(target=self._ler_erros, daemon=True).start()
        except Exception:  # sem leitura o processo ficaria solto
            self.parar()
            raise

    def _ler_progresso(self):
        with self._processo.stdout as saida:
            for linha in saida:
                chave, _, valor = linha.strip().partition("=")
                if chave == "out_time_us" and valor.isdigit():
                    self.segundos = int(valor) / 1e6

    def _ler_erros(self):
        repetidas = 0
        with self._processo.stderr as erros:
            for linha in erros:
                repetidas += 1
                if repetidas <= 50:  # um erro em laço não pode encher o log
                    logging.warning("ffmpeg %s: %s", self.nome, registro.ocultar(linha.strip()))

    def codigo(self):
        """Só informa o fim depois de lida a última posição."""
        codigo = self._processo.poll()
        return None if codigo is not None and self._progresso.is_alive() else codigo

    def parar(self):
        parar(self._processo)


def proteger_contra_orfaos():
    """Windows: coloca este processo num Job Object que mata os filhos quando ele morrer."""
    global _job
    if os.name != "nt":
        return True
    import ctypes
    from ctypes import wintypes

    class Basico(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class Estendido(ctypes.Structure):
        _fields_ = [("Basico", Basico), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                               wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    limites = Estendido()
    limites.Basico.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = (job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limites),
                                                 ctypes.sizeof(limites))
          and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()))
    _job = job  # o identificador fica aberto enquanto o processo viver
    return bool(ok)
