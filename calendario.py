"""Campo de data com calendário: dá para digitar ou escolher o dia com o mouse ou o teclado."""
import calendar
import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk

import agenda as ag
import tema

MESES = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto",
         "Setembro", "Outubro", "Novembro", "Dezembro")
DIAS = ("Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb")
APAGADO = "#b9b4ae"
PASSOS = {"<Left>": -1, "<Right>": 1, "<Up>": -7, "<Down>": 7}


def semanas(ano, mes):
    """As 6 semanas exibidas, de domingo a sábado, para a altura não mudar entre os meses."""
    primeiro = date(ano, mes, 1)
    inicio = primeiro - timedelta(days=(primeiro.weekday() + 1) % 7)
    return [[inicio + timedelta(days=7 * s + d) for d in range(7)] for s in range(6)]


def somar_meses(dia, quantos):
    """Mesmo dia em outro mês, ou o último dia se o mês for mais curto.

    >>> somar_meses(date(2027, 1, 31), 1)
    datetime.date(2027, 2, 28)
    """
    total = dia.year * 12 + dia.month - 1 + quantos
    ano, mes = total // 12, total % 12 + 1
    return date(ano, mes, min(dia.day, calendar.monthrange(ano, mes)[1]))


def ler_ou_nada(texto):
    try:
        return ag.ler_data(texto)
    except ValueError:
        return None


def icone(widget):
    """Desenho de um calendário, na escala da tela."""
    u = max(1, round(tema.px(widget, 14) / 14))
    figura = tk.PhotoImage(master=widget, width=14 * u, height=14 * u)

    def pintar(cor, x1, y1, x2, y2):
        figura.put(cor, to=(x1 * u, y1 * u, x2 * u, y2 * u))

    pintar(tema.VINHO, 0, 2, 14, 14)
    pintar(tema.VINHO, 3, 0, 5, 2)
    pintar(tema.VINHO, 9, 0, 11, 2)
    pintar(tema.BRANCO, 1, 5, 13, 13)
    for y in (6, 9):
        for x in (3, 6, 9):
            pintar(tema.VINHO, x, y, x + 2, y + 2)
    return figura


class CampoData(ttk.Frame):
    """Entrada DD/MM/AAAA com botão de calendário.

    `minimo()` devolve o primeiro dia que pode ser escolhido no calendário.
    """

    def __init__(self, pai, variavel, minimo=date.today):
        super().__init__(pai)
        self.variavel = variavel
        self.minimo = minimo
        self.janela = None
        self.entrada = ttk.Entry(self, textvariable=variavel, width=11)
        self.entrada.pack(side="left", fill="y")
        self.entrada.bind("<Down>", lambda _: self.botao.invoke())
        self.figura = icone(self)
        self.botao = ttk.Button(self, image=self.figura, style="Data.TButton",
                                command=self.abrir)
        self.botao.pack(side="left", fill="y")

    def abrir(self):
        if self.janela and self.janela.winfo_exists():
            return
        self.janela = Calendario(self, ler_ou_nada(self.variavel.get()), self.minimo())

    def escolher(self, dia):
        self.variavel.set(f"{dia:%d/%m/%Y}")


class Calendario(tk.Toplevel):
    def __init__(self, campo, escolhido, minimo):
        super().__init__(campo, bg=tema.BORDA, padx=1, pady=1)
        self.withdraw()
        self.overrideredirect(True)
        self.transient(campo.winfo_toplevel())
        self.campo = campo
        self.minimo = minimo
        self.escolhido = escolhido
        self.cursor = max(escolhido or minimo, minimo)
        self._montar()
        self._mostrar()
        self._posicionar()
        self.deiconify()
        self.lift()
        for tecla, passo in PASSOS.items():
            self.bind(tecla, lambda _, n=passo: self.mover(timedelta(days=n)))
        self.bind("<Prior>", lambda _: self.mudar_mes(-1))
        self.bind("<Next>", lambda _: self.mudar_mes(1))
        self.bind("<Return>", lambda _: self.escolher(self.cursor))
        self.bind("<Escape>", lambda _: self.fechar())
        self.bind("<Button-1>", self._clique)
        self.bind("<FocusOut>", lambda _: self.after_idle(self._perdeu_foco))
        self.wait_visibility()
        self.grab_set()  # para perceber o clique fora do calendário
        self.focus_force()

    def _montar(self):
        def p(valor):
            return tema.px(self, valor)

        corpo = tk.Frame(self, bg=tema.BRANCO, padx=p(8), pady=p(8))
        corpo.pack()
        topo = tk.Frame(corpo, bg=tema.BRANCO)
        topo.pack(fill="x", pady=(0, p(6)))
        self.anterior = self._seta(topo, "◄", -1, "left")
        self._seta(topo, "►", 1, "right")
        self.titulo = tema.rotulo(topo, "", 11, "bold", cor=tema.VINHO)
        self.titulo.pack(expand=True)
        grade = tk.Frame(corpo, bg=tema.BRANCO)
        grade.pack()
        for coluna, nome in enumerate(DIAS):
            tema.rotulo(grade, nome, 9, cor=tema.SUAVE).grid(row=0, column=coluna)
            grade.columnconfigure(coluna, minsize=p(36))
        self.celulas = []
        for posicao in range(42):
            celula = tema.rotulo(grade, "", 10, pady=p(4))
            celula.grid(row=posicao // 7 + 1, column=posicao % 7, sticky="nsew")
            celula.bind("<ButtonRelease-1>", lambda _, n=posicao: self.escolher(self.dias[n]))
            self.celulas.append(celula)

    def _seta(self, pai, texto, passo, lado):
        seta = tema.rotulo(pai, texto, 11, cor=tema.VINHO, padx=tema.px(self, 10),
                           cursor="hand2")
        seta.pack(side=lado)
        seta.bind("<ButtonRelease-1>", lambda _: self.mudar_mes(passo))
        return seta

    def _mostrar(self):
        mes = self.cursor.month
        self.titulo.configure(text=f"{MESES[mes - 1]} de {self.cursor.year}")
        self.dias = [d for semana in semanas(self.cursor.year, mes) for d in semana]
        hoje = date.today()
        primeiro_mes = self.cursor.replace(day=1) <= self.minimo
        self.anterior.configure(fg=APAGADO if primeiro_mes else tema.VINHO)
        for celula, dia in zip(self.celulas, self.dias):
            livre = dia >= self.minimo
            cor = tema.TEXTO if livre and dia.month == mes else APAGADO
            fundo = tema.BRANCO
            if dia == self.cursor:
                cor, fundo = tema.BRANCO, tema.VINHO
            elif dia == self.escolhido:
                fundo = tema.SELECAO
            celula.configure(text=dia.day, fg=cor, bg=fundo, cursor="hand2" if livre else "",
                             font=tema.fonte(10, *(["bold"] if dia == hoje else [])))

    def _posicionar(self):
        """Abaixo do campo; acima, ou mais à esquerda, se passar da borda do programa."""
        self.update_idletasks()
        campo, janela = self.campo, self.campo.winfo_toplevel()
        largura, altura = self.winfo_reqwidth(), self.winfo_reqheight()
        direita = janela.winfo_rootx() + janela.winfo_width()
        x = max(janela.winfo_rootx(), min(campo.winfo_rootx(), direita - largura))
        y = campo.winfo_rooty() + campo.winfo_height() + 2
        if y + altura > janela.winfo_rooty() + janela.winfo_height():
            y = max(janela.winfo_rooty(), campo.winfo_rooty() - altura - 2)
        self.geometry(f"+{x}+{y}")

    def mover(self, passo):
        self.cursor = max(self.cursor + passo, self.minimo)
        self._mostrar()

    def mudar_mes(self, quantos):
        self.cursor = max(somar_meses(self.cursor, quantos), self.minimo)
        self._mostrar()

    def escolher(self, dia):
        if dia >= self.minimo:
            self.campo.escolher(dia)
            self.fechar()

    def fechar(self):
        self.destroy()
        self.campo.entrada.focus_set()

    def _clique(self, evento):
        x, y = evento.x_root - self.winfo_rootx(), evento.y_root - self.winfo_rooty()
        if not (0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()):
            self.fechar()

    def _perdeu_foco(self):
        """Outro programa ou um aviso ficou na frente."""
        if self.winfo_exists() and self.focus_get() is not self:
            self.destroy()
