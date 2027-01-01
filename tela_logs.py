"""Aba Logs: o registro do programa em uma tabela, com filtro e cópia."""
import logging
import os
import subprocess
import tkinter as tk
from tkinter import ttk

import registro
import tema
from youtube.widgets import tabela

EXPLICACAO = ("O que o programa fez, do mais recente para o mais antigo. A lista se atualiza "
              "sozinha.")
TUDO, SO_PROBLEMAS = "Tudo", "Só avisos e erros"
ATUALIZAR_MS = 2000
MAXIMO = 2000            # linhas na tabela
# nível -> (texto, cor do texto, fundo da linha)
NIVEIS = {
    "INFO": ("Informação", tema.TEXTO, tema.BRANCO),
    "WARNING": ("▲  Aviso", tema.AVISO_TEXTO, tema.AVISO_FUNDO),
    "ERROR": ("✖  Erro", "#8a3b00", "#ffedd9"),
}
NIVEIS["CRITICAL"] = NIVEIS["ERROR"]


def escolher(entradas, filtro):
    """As entradas a mostrar, da mais nova para a mais antiga."""
    if filtro == SO_PROBLEMAS:
        entradas = [e for e in entradas if e.nivel not in ("INFO", "DEBUG")]
    return entradas[::-1][:MAXIMO]


def como_texto(entradas):
    """Para colar em uma mensagem; recebe na ordem da tela e devolve na ordem dos fatos."""
    return "\n".join(f"{e.momento:%d/%m/%Y %H:%M:%S} {NIVEIS.get(e.nivel, NIVEIS['INFO'])[0]}: "
                     f"{e.texto}" for e in reversed(entradas))


class AbaLogs(ttk.Frame):
    def __init__(self, pai, arquivo, dialogo):
        p = lambda valor: tema.px(pai, valor)
        super().__init__(pai, padding=(p(16), p(8), p(16), p(10)))
        self.arquivo = arquivo
        self.dialogo = dialogo
        self.visiveis = []
        self._lido = None
        self._agendada = None
        ttk.Label(self, text=EXPLICACAO, style="Suave.TLabel").pack(anchor="w")
        barra = ttk.Frame(self)
        barra.pack(fill="x", pady=p(8))
        ttk.Label(barra, text="Mostrar").pack(side="left")
        self.filtro = tk.StringVar(self, TUDO)
        caixa = ttk.Combobox(barra, textvariable=self.filtro, values=(TUDO, SO_PROBLEMAS),
                             state="readonly", width=20)
        caixa.pack(side="left", padx=(p(6), p(14)))
        caixa.bind("<<ComboboxSelected>>", lambda _: self.atualizar(forcar=True))
        ttk.Button(barra, text="Abrir pasta dos logs", command=self._abrir_pasta
                   ).pack(side="right")
        ttk.Button(barra, text="Copiar", command=self.copiar).pack(side="right", padx=p(8))
        self.mensagem = ttk.Label(barra, style="Suave.TLabel")
        self.mensagem.pack(side="left")
        ttk.Label(self, text="Dois cliques em uma linha mostram o texto inteiro. Copiar leva as "
                  "linhas selecionadas ou, sem seleção, todas as da lista.",
                  style="Suave.TLabel").pack(side="bottom", anchor="w", pady=(p(8), 0))
        quadro, self.lista = tabela(self, (("momento", "Data e hora", 170, 160),
                                           ("nivel", "Tipo", 120, 110),
                                           ("texto", "O que aconteceu", 700, 300)))
        self.lista.configure(selectmode="extended")
        quadro.pack(fill="both", expand=True)
        for nivel, (_, cor, fundo) in NIVEIS.items():
            self.lista.tag_configure(nivel, foreground=cor, background=fundo)
        for evento in ("<Double-1>", "<Return>"):
            self.lista.bind(evento, lambda _: self._detalhes())
        self.lista.bind("<Control-c>", lambda _: self.copiar())
        self.bind("<Map>", lambda _: self._repetir())
        self.bind("<Unmap>", lambda _: self._pausar())
        self.bind("<Destroy>", lambda _: self._pausar())

    def _pausar(self):
        if self._agendada:
            self.after_cancel(self._agendada)
            self._agendada = None

    def _repetir(self):
        """Só lê o arquivo enquanto a aba está à vista."""
        self._pausar()
        self._agendada = self.after(ATUALIZAR_MS, self._repetir)
        self.atualizar()

    def atualizar(self, forcar=False):
        try:
            estado = self.arquivo.stat()
            marca = estado.st_size, estado.st_mtime_ns
            if marca == self._lido and not forcar:
                return
            entradas = registro.ler(self.arquivo)
        except FileNotFoundError:
            entradas, marca = [], None
        except OSError as erro:
            self.mensagem.configure(text=f"Não consegui ler o log ({type(erro).__name__})")
            return
        self._lido = marca
        self._mostrar(escolher(entradas, self.filtro.get()))

    def _mostrar(self, entradas):
        # Quem está lendo ou selecionando mais abaixo não pode perder o lugar.
        novas = len(entradas) - len(self.visiveis)
        mantem = 0 <= novas and entradas[novas:] == self.visiveis
        if not mantem:
            self.lista.delete(*self.lista.get_children())
            novas = len(entradas)
        for entrada in reversed(entradas[:novas]):
            self.lista.insert("", 0, values=(
                f"{entrada.momento:%d/%m/%Y %H:%M:%S}",
                NIVEIS.get(entrada.nivel, NIVEIS["INFO"])[0],
                entrada.texto.replace("\n", "  ")), tags=(entrada.nivel,))
        self.visiveis = entradas
        self.mensagem.configure(text="" if entradas else "Nada para mostrar.")

    def _selecionadas(self):
        return [self.visiveis[self.lista.index(i)] for i in self.lista.selection()]

    def copiar(self):
        entradas = self._selecionadas() or self.visiveis
        if not entradas:
            return
        self.clipboard_clear()
        self.clipboard_append(como_texto(entradas))
        self.mensagem.configure(text=f"{len(entradas)} linha(s) copiada(s).")

    def _detalhes(self):
        entradas = self._selecionadas()
        if entradas:
            self.dialogo(self.winfo_toplevel(), "Detalhes", como_texto(entradas[:1]))

    def _abrir_pasta(self):
        pasta = str(self.arquivo.parent)
        try:
            if os.name == "nt":
                os.startfile(pasta)
            else:
                subprocess.Popen(["xdg-open", pasta])
        except OSError as erro:
            logging.warning("Não consegui abrir a pasta dos logs (%s)", type(erro).__name__)
            self.dialogo(self.winfo_toplevel(), "Aviso", f"Abra a pasta manualmente:\n{pasta}")
