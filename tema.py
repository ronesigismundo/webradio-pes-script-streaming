"""Aparência do programa: cores da Paróquia Espírito Santo, fontes e estilos ttk.

Só estilos próprios sobre o tema "clam" do Tk, sem dependências.
"""
import os
import sys
import tkinter as tk
from tkinter import font, ttk

import caminhos

VINHO = "#84231c"
VINHO_ESCURO = "#651a15"
AMARELO = "#fff200"            # só sobre fundo escuro, ou como fundo de texto escuro
MARINHO = "#010039"            # "no ar", como no site da paróquia
BRANCO = "#ffffff"
FUNDO = "#f4f3f1"
BORDA = "#d9d5d0"
TEXTO = "#1f1d1b"
SUAVE = "#57524d"
SELECAO = "#f2dedc"
AVISO_FUNDO = "#fff3bf"
AVISO_TEXTO = "#4a3b00"

# situação -> (texto, cor do texto, fundo da linha)
SITUACOES = {
    "agendado": ("●  Agendado", TEXTO, BRANCO),
    "transmitindo": ("►  Transmitindo", BRANCO, MARINHO),
    "transmitido": ("✔  Transmitido", "#1b5e20", "#eaf5ea"),
    "falhou": ("✖  Falhou", "#8a3b00", "#ffedd9"),
    "perdido": ("—  Perdido", "#3d4752", "#e6e9ed"),
}

FAMILIA = "Segoe UI"


def preparar_processo():
    """Windows, antes de criar a janela: nitidez com escala e ícone próprio na barra."""
    if os.name != "nt":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pascom.AgendadorDeTercos")


def px(widget, valor):
    """Converte uma medida pensada em 96 dpi para a escala da tela."""
    return round(valor * max(1.0, widget.winfo_fpixels("1i") / 96))


def fonte(tamanho=10, *estilos):
    return (FAMILIA, tamanho, *estilos)


def imagem(widget, caminho):
    """PNG do projeto no tamanho original; None se faltar ou estiver ilegível."""
    try:
        return tk.PhotoImage(master=widget, file=str(caminho))
    except (tk.TclError, OSError):
        return None


def ajustar_larguras(disponivel, colunas):
    """Larguras para caber em `disponivel`; `colunas` traz pares (largura, mínimo).

    A sobra vai para a última coluna. Faltando espaço, cada uma cede na proporção do que tem
    acima do mínimo.

    >>> ajustar_larguras(150, [(100, 50), (100, 100)])
    [50, 100]
    """
    total = sum(largura for largura, _ in colunas)
    if disponivel >= total:
        larguras = [largura for largura, _ in colunas]
        larguras[-1] += disponivel - total
        return larguras
    folga = sum(largura - minimo for largura, minimo in colunas)
    parte = min(1.0, (total - disponivel) / folga) if folga else 0
    return [round(largura - (largura - minimo) * parte) for largura, minimo in colunas]


def _criar_marcas(raiz, estilo):
    """Caixa de seleção com "visto"; a do tema clam desenha um X, que parece erro."""
    if "Marca.indicator" in estilo.element_names():
        return
    lado, traco, folga = px(raiz, 17), px(raiz, 3), px(raiz, 7)

    def caixa(borda, fundo):
        desenho = tk.PhotoImage(master=raiz, width=lado + folga, height=lado)
        desenho.put(borda, to=(0, 0, lado, lado))
        desenho.put(fundo, to=(1, 1, lado - 1, lado - 1))
        return desenho

    vazia, marcada = caixa("#77716b", BRANCO), caixa(VINHO, VINHO)
    # Duas retas: de (22%, 50%) a (42%, 70%) e daí a (80%, 28%).
    for (x0, y0), (x1, y1) in (((0.20, 0.48), (0.40, 0.68)), ((0.40, 0.68), (0.78, 0.26))):
        for passo in range(lado + 1):
            x = round(lado * (x0 + (x1 - x0) * passo / lado))
            y = round(lado * (y0 + (y1 - y0) * passo / lado))
            marcada.put(BRANCO, to=(x, y, min(x + traco - 1, lado), min(y + traco - 1, lado)))
    raiz._marcas = (vazia, marcada)  # o Tk não guarda a referência
    estilo.element_create("Marca.indicator", "image", vazia, ("selected", marcada))


def aplicar(raiz):
    """Define fontes, cores e estilos; devolve o ícone, que precisa ficar referenciado."""
    global FAMILIA
    if "Segoe UI" not in font.families(raiz):
        FAMILIA = font.nametofont("TkDefaultFont", root=raiz).actual("family")
    for nome in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
        font.nametofont(nome, root=raiz).configure(family=FAMILIA, size=10)
    raiz.configure(background=FUNDO)
    raiz.option_add("*Toplevel.background", FUNDO)
    raiz.option_add("*Listbox.font", "TkDefaultFont")
    p = lambda valor: px(raiz, valor)

    estilo = ttk.Style(raiz)
    estilo.theme_use("clam")
    estilo.configure(".", background=FUNDO, foreground=TEXTO, bordercolor=BORDA,
                     lightcolor=BRANCO, darkcolor=BORDA, focuscolor=VINHO, font="TkDefaultFont")
    estilo.configure("Cartao.TFrame", background=BRANCO)
    estilo.configure("Cartao.TLabel", background=BRANCO)
    estilo.configure("Suave.TLabel", foreground=SUAVE)

    estilo.configure("TButton", padding=(p(14), p(6)), background=BRANCO, relief="solid",
                     borderwidth=1, anchor="center")
    estilo.map("TButton", background=[("pressed", SELECAO), ("active", "#ece9e6")],
               foreground=[("disabled", "#8a857f")],
               bordercolor=[("focus", VINHO)])
    estilo.configure("Principal.TButton", background=VINHO, foreground=BRANCO, bordercolor=VINHO,
                     lightcolor=VINHO, darkcolor=VINHO, focuscolor=AMARELO,
                     font=fonte(10, "bold"), padding=(p(22), p(8)))
    estilo.map("Principal.TButton", background=[("pressed", VINHO_ESCURO),
                                                ("active", VINHO_ESCURO)],
               bordercolor=[("focus", TEXTO)])
    estilo.configure("Perigo.TButton", foreground="#9b1c00")
    estilo.configure("Cabecalho.TButton", background=VINHO, foreground=BRANCO,
                     bordercolor="#d9a9a5", lightcolor=VINHO, darkcolor=VINHO, focuscolor=AMARELO)
    estilo.map("Cabecalho.TButton", background=[("active", VINHO_ESCURO)],
               bordercolor=[("focus", AMARELO)])
    estilo.configure("Parar.TButton", background=BRANCO, foreground="#9b1c00",
                     focuscolor=MARINHO, font=fonte(11, "bold"), padding=(p(18), p(9)))
    estilo.map("Parar.TButton", bordercolor=[("focus", AMARELO)])

    estilo.configure("TEntry", fieldbackground=BRANCO, padding=(p(6), p(4)))
    estilo.map("TEntry", bordercolor=[("focus", VINHO)], lightcolor=[("focus", VINHO)])
    _criar_marcas(raiz, estilo)
    for nome, fundo in (("TCheckbutton", FUNDO), ("Cartao.TCheckbutton", BRANCO)):
        estilo.layout(nome, [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Marca.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                ("Checkbutton.label", {"sticky": "nswe"})]})]})])
        estilo.configure(nome, background=fundo, padding=p(3))
        estilo.map(nome, background=[("active", fundo)])
    estilo.configure("TLabelframe", background=FUNDO, padding=p(12))
    estilo.configure("TLabelframe.Label", foreground=VINHO, font=fonte(10, "bold"))

    estilo.configure("Treeview", background=BRANCO, fieldbackground=BRANCO, rowheight=p(30),
                     borderwidth=0)
    estilo.configure("Treeview.Heading", background="#ebe8e4", font=fonte(10, "bold"),
                     padding=(p(6), p(6)), relief="flat")
    estilo.map("Treeview", background=[("selected", SELECAO)], foreground=[("selected", TEXTO)])

    estilo.configure("Data.TButton", padding=(p(5), 0))

    # Abas principais e, dentro da aba do YouTube, as etapas.
    for nome, tamanho, folga in (("TNotebook", 11, (18, 6)), ("Sub.TNotebook", 10, (12, 4))):
        estilo.configure(nome, background=FUNDO, borderwidth=0,
                         tabmargins=(p(16), p(2), p(16), 0))
        aba = f"{nome}.Tab"
        estilo.configure(aba, padding=(p(folga[0]), p(folga[1])), background="#e6e3df",
                         foreground=SUAVE, font=fonte(tamanho, "bold"), focuscolor=VINHO)
        estilo.map(aba, background=[("selected", BRANCO), ("active", "#efedea")],
                   foreground=[("selected", VINHO)], expand=[("selected", (0, 0, 0, 0))],
                   padding=[("selected", (p(folga[0]), p(folga[1])))])  # o clam encolhe a ativa
    estilo.configure("Horizontal.TProgressbar", background=VINHO, troughcolor=BRANCO,
                     bordercolor=BORDA, lightcolor=VINHO, darkcolor=VINHO)
    estilo.configure("TCombobox", fieldbackground=BRANCO, padding=(p(6), p(3)))
    estilo.map("TCombobox", fieldbackground=[("readonly", BRANCO)],
               bordercolor=[("focus", VINHO)], selectbackground=[("readonly", BRANCO)],
               selectforeground=[("readonly", TEXTO)])

    # Enter também aciona o botão que está com o foco.
    raiz.bind_class("TButton", "<Return>", lambda evento: evento.widget.invoke())

    icone = imagem(raiz, caminhos.ICONE)
    if icone and not sys.platform.startswith("darwin"):
        raiz.iconphoto(True, icone)
    return icone


def rotulo(pai, texto="", tamanho=10, *estilos, cor=TEXTO, fundo=BRANCO, **opcoes):
    return tk.Label(pai, text=texto, font=fonte(tamanho, *estilos), fg=cor, bg=fundo,
                    **opcoes)
