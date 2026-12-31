"""Componentes da aba do YouTube."""
import tkinter as tk
from tkinter import ttk

import tema

CORES_DE_MENSAGEM = {"info": tema.SUAVE, "ok": "#1b5e20", "erro": "#9b1c00",
                     "aviso": "#8a3b00"}
CONFERIR_ALTURA_MS = 200
# Widgets que têm rolagem própria (ou mudam de valor com a roda do mouse).
COM_ROLAGEM_PROPRIA = ("Treeview", "Text", "Listbox", "TCombobox")


class Rolagem(ttk.Frame):
    """Página que ocupa o espaço disponível e, se faltar altura, ganha barra de rolagem.

    O conteúdo vai em `corpo`.
    """

    def __init__(self, pai, margem=12):
        super().__init__(pai)
        self.tela = tk.Canvas(self, background=tema.FUNDO, highlightthickness=0, width=1,
                              height=1)
        self.barra = ttk.Scrollbar(self, command=self.tela.yview)
        self.tela.configure(yscrollcommand=self.barra.set,
                            yscrollincrement=tema.px(self, 24))
        self.tela.pack(side="left", fill="both", expand=True)
        folga = tema.px(self, margem)
        self.corpo = ttk.Frame(self.tela, padding=(folga, folga))
        self._janela = self.tela.create_window(0, 0, anchor="nw", window=self.corpo)
        self.tela.bind("<Configure>", lambda _: self.ajustar())
        self.corpo.bind("<Configure>", lambda _: self.after_idle(self.ajustar))
        self.bind("<Map>", lambda _: self.after_idle(self.ajustar))
        self._pedida = 0
        self._vigia = None
        self.bind("<Destroy>", self._ao_destruir)
        self._vigiar()
        self.bind("<Enter>", lambda _: self._roda(True))
        self.bind("<Leave>", lambda _: self._roda(False))

    def _vigiar(self):
        """O conteúdo pode crescer sem que o quadro mude de tamanho, e o Tk não avisa."""
        self._vigia = self.after(CONFERIR_ALTURA_MS, self._vigiar)
        if self.winfo_ismapped() and self.corpo.winfo_reqheight() != self._pedida:
            self.ajustar()

    def _ao_destruir(self, evento):
        if evento.widget is self and self._vigia:
            self.after_cancel(self._vigia)
            self._vigia = None

    def ajustar(self):
        if not self.winfo_exists():
            return
        largura, altura = self.tela.winfo_width(), self.tela.winfo_height()
        pedida = self._pedida = self.corpo.winfo_reqheight()
        total = max(altura, pedida)
        self.tela.itemconfigure(self._janela, width=largura, height=total)
        self.tela.configure(scrollregion=(0, 0, largura, total))
        if pedida > altura > 1:
            self.barra.pack(side="right", fill="y", before=self.tela)
        else:
            self.barra.pack_forget()
            self.tela.yview_moveto(0)

    def _roda(self, ativar):
        for evento in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            if ativar:
                self.bind_all(evento, self._rolar)
            else:
                self.unbind_all(evento)

    def _rolar(self, evento):
        classe = evento.widget.winfo_class() if hasattr(evento.widget, "winfo_class") else ""
        if classe in COM_ROLAGEM_PROPRIA or not self.barra.winfo_manager():
            return
        passo = -1 if evento.num == 4 or getattr(evento, "delta", 0) > 0 else 1
        self.tela.yview_scroll(passo * 2, "units")


class Mensagem(ttk.Label):
    """Linha de situação, colorida por tipo, que quebra conforme a largura."""

    def __init__(self, pai, estilo="TLabel"):
        super().__init__(pai, style=estilo, justify="left", anchor="w")
        self.bind("<Configure>", lambda e: self.configure(wraplength=max(200, e.width - 4)))

    def mostrar(self, texto="", tipo="info"):
        self.configure(text=texto, foreground=CORES_DE_MENSAGEM[tipo])


def quebrar_conforme_a_largura(rotulo, folga=8):
    rotulo.bind("<Configure>",
                lambda e: rotulo.configure(wraplength=max(200, e.width - folga)))
    return rotulo


def tabela(pai, colunas, linhas=5):
    """(quadro, Treeview) com rolagem; `colunas` traz (id, título, largura, mínimo)."""
    quadro = tk.Frame(pai, bg=tema.BRANCO, highlightbackground=tema.BORDA,
                      highlightthickness=1)
    lista = ttk.Treeview(quadro, columns=[c[0] for c in colunas], show="headings",
                         height=linhas, selectmode="browse")
    for nome, titulo, largura, minimo in colunas:
        lista.heading(nome, text=titulo, anchor="w")
        # Largura inicial pequena: o encaixe abaixo distribui o espaço real.
        lista.column(nome, width=tema.px(pai, minimo), minwidth=tema.px(pai, minimo),
                     stretch=False)
    medidas = [(tema.px(pai, c[2]), tema.px(pai, c[3])) for c in colunas]

    def encaixar(evento):
        for (nome, *_), largura in zip(colunas,
                                       tema.ajustar_larguras(evento.width - 2, medidas)):
            lista.column(nome, width=largura)

    lista.bind("<Configure>", encaixar)
    barra = ttk.Scrollbar(quadro, command=lista.yview)
    lista.configure(yscrollcommand=barra.set)
    barra.pack(side="right", fill="y")
    lista.pack(side="left", fill="both", expand=True)
    return quadro, lista
