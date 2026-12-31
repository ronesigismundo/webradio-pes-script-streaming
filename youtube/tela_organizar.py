"""Organizar uma playlist em ordem cronológica."""
from datetime import datetime
from tkinter import ttk

import tema
from youtube import regras
from youtube.publicacao import Cancelado, Organizador
from youtube.widgets import Mensagem, Rolagem, quebrar_conforme_a_largura, tabela

AJUDA = ("Ordena pela data e hora agendadas, da mais próxima para a mais distante. A playlist "
         "precisa estar com ordenação manual. Nada é removido. Cada item movido custa 50 "
         "unidades de cota.")


class EventosDaOrganizacao:
    """O `Organizador` só usa o registro, a espera e o novo login."""

    def __init__(self, app):
        self.app = app

    def log(self, texto, tipo="info"):
        pass

    def aguardar_login(self):
        self.app.aguardar_login()

    def pausa(self, segundos):
        self.app.tarefas.pausa(segundos)


def formatar_inicio(inicio_iso):
    if not inicio_iso:
        return "Sem horário"
    return f"{regras.instante(inicio_iso).astimezone():%d/%m/%Y %H:%M}"


class PaginaOrganizar(Rolagem):
    def __init__(self, pai, app):
        super().__init__(pai)
        self.app = app
        self.playlists = []
        self.analise = None
        p = app.px
        quebrar_conforme_a_largura(ttk.Label(self.corpo, text=AJUDA, style="Suave.TLabel",
                                             justify="left")).pack(fill="x")
        linha = ttk.Frame(self.corpo)
        linha.pack(fill="x", pady=p(6))
        self.botao_carregar = ttk.Button(linha, text="Carregar playlists", command=self.carregar)
        self.botao_carregar.pack(side="left")
        self.combo = ttk.Combobox(linha, state="readonly", width=34)
        self.combo.pack(side="left", padx=p(8))
        self.combo.bind("<<ComboboxSelected>>", lambda _: self._trocar())
        self.botao_analisar = ttk.Button(linha, text="Analisar ordem", command=self.analisar)
        self.botao_analisar.pack(side="left")
        self.botao_aplicar = ttk.Button(linha, text="Aplicar ordem", style="Principal.TButton",
                                        command=self.aplicar)
        self.mensagem = Mensagem(self.corpo)
        self.mensagem.pack(fill="x")
        quadro, self.lista = tabela(self.corpo, (
            ("nova", "Nova", 70, 64), ("atual", "Atual", 70, 64),
            ("inicio", "Data e hora", 140, 130), ("titulo", "Título", 400, 200),
            ("situacao", "Situação", 120, 110)), linhas=3)
        quadro.pack(fill="both", expand=True, pady=(p(6), 0))
        self.lista.tag_configure("mover", foreground=tema.AVISO_TEXTO,
                                 background=tema.AVISO_FUNDO)
        self.atualizar_controles()

    def atualizar_controles(self):
        livre = not self.app.ocupado
        self.botao_carregar.state(["!disabled" if livre else "disabled"])
        self.combo.state(["!disabled" if livre else "disabled"])
        self.botao_analisar.state(["!disabled" if livre and self.combo.current() >= 0
                                   else "disabled"])
        total = len(self.analise.movimentos) if self.analise else 0
        if total:
            self.botao_aplicar.configure(text=f"Aplicar ({total} movimento(s))")
            self.botao_aplicar.pack(side="left", padx=self.app.px(8))
            self.botao_aplicar.state(["!disabled" if livre else "disabled"])
        else:
            self.botao_aplicar.pack_forget()

    def _mostrar_analise(self, analise):
        self.analise = analise
        self.lista.delete(*self.lista.get_children())
        if not analise:
            return
        movidos = {item["id"] for item, _ in analise.movimentos}
        atual = {item["id"]: n for n, item in enumerate(analise.itens, 1)}
        for nova, item in enumerate(analise.ordenados, 1):
            mover = item["id"] in movidos
            self.lista.insert("", "end", tags=("mover",) if mover else (), values=(
                nova, atual[item["id"]], formatar_inicio(item["inicioISO"]), item["titulo"],
                "Será movido" if mover else "Mantido"))

    def _trocar(self):
        self._mostrar_analise(None)
        self.mensagem.mostrar()
        self.atualizar_controles()

    def _executar(self, trabalho, ao_concluir):
        """Uma ação de cada vez, com os controles bloqueados e os erros na tela."""
        if not self.app.exigir_login(self.mensagem):
            return
        if not self.app.ocupar("organizando"):
            self.mensagem.mostrar("Aguarde a operação em andamento terminar.", "aviso")
            return

        def terminou(resultado, erro):
            self.app.ocupado = ""
            if erro is None:
                ao_concluir(resultado)
            elif not isinstance(erro, Cancelado):
                self.mensagem.mostrar(self.app.texto_do_erro(erro), "erro")
            self.app.atualizar_controles()

        self.app.escrita = self.app.tarefas.executar(trabalho, terminou)

    def _organizador(self):
        return Organizador(self.app.cliente, EventosDaOrganizacao(self.app))

    def carregar(self):
        organizador = self._organizador()

        def concluir(playlists):
            anterior = self._escolhida()
            self.playlists = playlists
            self.combo.configure(values=[p["snippet"]["title"] for p in playlists])
            preferidas = [nome for programa in self.app.programas
                          for nome in programa.modelo["playlistsCronologicas"]]
            sugerida = next(filter(None, (regras.encontrar_playlist(n, playlists)
                                          for n in preferidas)), None)
            ids = [p["id"] for p in playlists]
            escolha = anterior if anterior in ids else sugerida["id"] if sugerida else ""
            if escolha:
                self.combo.current(ids.index(escolha))
            else:
                self.combo.set("Escolha a playlist")
            self._mostrar_analise(None)
            self.mensagem.mostrar(f"{len(playlists)} playlist(s) do canal.", "ok")

        self.mensagem.mostrar("Carregando playlists...")
        self._executar(lambda: organizador.chamar(self.app.cliente.listar_playlists), concluir)

    def _escolhida(self):
        indice = self.combo.current()
        return self.playlists[indice]["id"] if 0 <= indice < len(self.playlists) else ""

    def analisar(self):
        playlist = self._escolhida()
        if not playlist:
            return
        organizador = self._organizador()

        def concluir(analise):
            self._mostrar_analise(analise)
            if not analise.itens:
                self.mensagem.mostrar("A playlist está vazia.", "aviso")
            elif not analise.movimentos:
                self.mensagem.mostrar("A playlist já está em ordem cronológica "
                                      f"({len(analise.itens)} item(ns)).", "ok")
            else:
                self.mensagem.mostrar(f"{len(analise.movimentos)} de {len(analise.itens)} "
                                      "item(ns) fora de ordem. Confira a prévia e aplique.")

        self._mostrar_analise(None)
        self.mensagem.mostrar("Lendo a playlist e os horários das lives...")
        self._executar(lambda: organizador.analisar(playlist), concluir)

    def aplicar(self):
        analise = self.analise
        if not analise:
            return
        organizador = self._organizador()
        avisar = lambda texto: self.app.tarefas.na_tela(self.mensagem.mostrar, texto)

        def concluir(resultado):
            nova, texto, tipo = resultado
            self._mostrar_analise(nova)
            self.mensagem.mostrar(f"{texto}  ({datetime.now():%H:%M})", tipo)

        self._executar(lambda: organizador.aplicar(analise, avisar), concluir)
