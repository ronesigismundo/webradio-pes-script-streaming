"""Lives já programadas no canal (somente leitura)."""
import tkinter as tk
from datetime import datetime, timezone
from tkinter import ttk

import tema
from youtube import regras
from youtube.widgets import Mensagem, Rolagem, tabela

DIAS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def eh_terco(titulo):
    return "terco" in regras.normalizar_nome(titulo)


def linhas_das_lives(broadcasts):
    """[(data, hora, título, é terço)] em horário local, da mais próxima à mais distante.

    As sem horário marcado vão para o fim.
    """
    linhas = []
    for item in broadcasts:
        snippet = item.get("snippet") or {}
        titulo = snippet.get("title", "")
        inicio = snippet.get("scheduledStartTime")
        data = hora = ""
        ordem = datetime.max.replace(tzinfo=timezone.utc)
        if inicio:
            try:
                ordem = regras.instante(inicio)
                local = ordem.astimezone()
                data = f"{local:%d/%m/%Y} {DIAS[local.weekday()]}"
                hora = f"{local:%H:%M}"
            except (ValueError, OverflowError, OSError):
                pass
        linhas.append((ordem, (data or "sem data", hora, titulo, eh_terco(titulo))))
    return [linha for _, linha in sorted(linhas, key=lambda par: par[0])]


class PaginaLives(Rolagem):
    def __init__(self, pai, app):
        super().__init__(pai)
        self.app = app
        self.linhas = []
        self.carregada = False
        p = app.px
        topo = ttk.Frame(self.corpo)
        topo.pack(fill="x")
        self.botao = ttk.Button(topo, text="Atualizar", command=self.atualizar)
        self.botao.pack(side="left")
        self.so_tercos = tk.BooleanVar(self)
        ttk.Checkbutton(topo, text="Mostrar só os terços", variable=self.so_tercos,
                        command=self.preencher).pack(side="left", padx=p(12))
        self.mensagem = Mensagem(self.corpo)
        self.mensagem.pack(fill="x", pady=p(6))
        quadro, self.lista = tabela(self.corpo, (
            ("data", "Data", 170, 150), ("hora", "Hora", 60, 54),
            ("titulo", "Título", 600, 300)), linhas=3)
        quadro.pack(fill="both", expand=True)
        self.lista.tag_configure("terco", foreground=tema.VINHO, background=tema.SELECAO)

    def ao_abrir(self):
        if not self.carregada and self.app.conta()[1]:
            self.atualizar()
        elif not self.carregada:
            self.app.exigir_login(self.mensagem)

    def atualizar(self):
        if not self.app.exigir_login(self.mensagem):
            return
        self.botao.state(["disabled"])
        self.mensagem.mostrar("Consultando o canal...")

        def terminou(broadcasts, erro):
            self.botao.state(["!disabled"])
            if erro:
                self.mensagem.mostrar(self.app.texto_do_erro(erro), "erro")
                self.app.atualizar_conta()
                return
            self.carregada = True
            self.linhas = linhas_das_lives(broadcasts)
            self.preencher()

        self.app.tarefas.executar(self.app.cliente.listar_broadcasts_agendados, terminou)

    def preencher(self):
        if not self.carregada:
            return
        self.lista.delete(*self.lista.get_children())
        tercos = sum(linha[3] for linha in self.linhas)
        for data, hora, titulo, terco in self.linhas:
            if terco or not self.so_tercos.get():
                self.lista.insert("", "end", values=(data, hora, titulo),
                                  tags=("terco",) if terco else ())
        self.mensagem.mostrar(
            f"{len(self.linhas)} live(s) programada(s) no canal, {tercos} de terço. Consultado "
            f"às {datetime.now():%H:%M}." if self.linhas else
            "Nenhuma live programada no canal.", "ok")
