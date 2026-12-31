"""Etapa 2: prévia editável, publicação com progresso e log, e as repetições."""
import logging
import tkinter as tk
from datetime import datetime
from tkinter import ttk

import registro
import tema
from youtube import publicacao, regras
from youtube.publicacao import Cancelado, Publicador
from youtube.widgets import Mensagem, Rolagem, tabela

MARCADA, DESMARCADA = "☑  Sim", "☐  Não"
CORES = {publicacao.OK: tema.SITUACOES["transmitido"][1:],
         publicacao.JA_EXISTE: (tema.AVISO_TEXTO, tema.AVISO_FUNDO),
         **{s: tema.SITUACOES["falhou"][1:] for s in publicacao.FALHAS}}
LIMITE_DE_ERROS = 8


def fuso_local():
    """"UTC-03:00", o deslocamento usado na conversão dos horários."""
    texto = datetime.now().astimezone().strftime("%z")
    return f"UTC{texto[:3]}:{texto[3:5]}"


class EventosDaTela:
    """`publicacao.Eventos` sobre a tela; os métodos são chamados da thread de trabalho."""

    def __init__(self, pagina):
        self.pagina = pagina
        self.tarefas = pagina.app.tarefas

    def log(self, texto, tipo="info"):
        texto = registro.ocultar(texto)
        logging.log(logging.ERROR if tipo == "erro" else logging.INFO, "YouTube: %s", texto)
        self.tarefas.na_tela(self.pagina.anotar, texto, tipo)

    def mudou(self, live):
        self.tarefas.na_tela(self.pagina.atualizar_linha, live)

    def progresso(self, feitos, total):
        self.tarefas.na_tela(self.pagina.mostrar_progresso, feitos, total)

    def confirmar(self, pergunta):
        return self.tarefas.perguntar(lambda: self.pagina.app.confirmar(pergunta))

    def aguardar_login(self):
        self.pagina.app.aguardar_login()

    def pausa(self, segundos):
        self.tarefas.pausa(segundos)


class PaginaPublicar(Rolagem):
    def __init__(self, pai, app):
        super().__init__(pai, margem=6)
        self.app = app
        self.preenchendo = False
        p = app.px
        corpo = self.corpo
        self.resumo = Mensagem(corpo)
        self.resumo.pack(fill="x")

        botoes = ttk.Frame(corpo)
        botoes.pack(fill="x", pady=p(3))
        self.botao_publicar = ttk.Button(botoes, text="Publicar lives selecionadas",
                                         style="Principal.TButton", command=self.publicar)
        self.botao_publicar.pack(side="left")
        ttk.Label(botoes, text="Repetir:").pack(side="left", padx=(p(16), p(6)))
        self.botao_falhas = ttk.Button(botoes, text="Só as que falharam",
                                       command=self.repetir_falhas)
        self.botao_miniaturas = ttk.Button(botoes, text="Só miniaturas",
                                           command=self.repetir_miniaturas)
        self.botao_playlists = ttk.Button(botoes, text="Só playlists",
                                          command=self.repetir_playlists)
        for botao in (self.botao_falhas, self.botao_miniaturas, self.botao_playlists):
            botao.pack(side="left", padx=(0, p(6)))

        andamento = ttk.Frame(corpo)
        andamento.pack(fill="x")
        # A barra só aparece depois que uma publicação começa.
        self.progresso = ttk.Progressbar(andamento, length=p(120))
        self.contador = ttk.Label(andamento, style="Suave.TLabel")
        self.mensagem = Mensagem(andamento)
        self.mensagem.pack(side="right", fill="x", expand=True)

        quadro, self.lista = tabela(corpo, (
            ("incluir", "Incluir", 80, 74), ("data", "Data", 130, 122),
            ("hora", "Hora", 56, 52), ("titulo", "Título", 420, 220),
            ("modelo", "Modelo", 170, 100), ("situacao", "Situação", 240, 150)), linhas=3)
        quadro.pack(fill="both", expand=True, pady=(p(3), 0))
        for status, (cor, fundo) in CORES.items():
            self.lista.tag_configure(status, foreground=cor, background=fundo)
        self.lista.bind("<<TreeviewSelect>>", lambda _: self._mostrar_selecionada())
        self.lista.bind("<Button-1>", self._clique)
        self.lista.bind("<space>", lambda _: self.alternar())
        self.lista.bind("<Double-1>", self._duplo_clique)
        self.vazia = tema.rotulo(quadro, "Nenhuma grade gerada ainda. Comece pela etapa 1.", 11,
                                 cor=tema.SUAVE)

        edicao = ttk.Frame(corpo)
        edicao.pack(fill="x", pady=(p(6), 0))
        self.incluir = tk.BooleanVar(self)
        self.caixa = ttk.Checkbutton(edicao, text="Incluir", variable=self.incluir,
                                     command=self._gravar_inclusao)
        self.caixa.pack(side="left")
        self.hora = tk.StringVar(self)
        self.titulo = tk.StringVar(self)
        ttk.Label(edicao, text="Hora").pack(side="left", padx=(p(10), p(6)))
        self.campo_hora = ttk.Entry(edicao, textvariable=self.hora, width=6)
        self.campo_hora.pack(side="left")
        ttk.Label(edicao, text="Título").pack(side="left", padx=(p(10), p(6)))
        self.campo_titulo = ttk.Entry(edicao, textvariable=self.titulo, width=20)
        self.campo_titulo.pack(side="left", fill="x", expand=True)
        self.hora.trace_add("write", lambda *_: self._gravar_hora())
        self.titulo.trace_add("write", lambda *_: self._gravar_titulo())

        ttk.Label(corpo, text="Registro da publicação", style="Suave.TLabel").pack(
            anchor="w", pady=(p(8), 0))
        registro_quadro = ttk.Frame(corpo)
        registro_quadro.pack(fill="x")
        self.log = tk.Text(registro_quadro, height=4, width=20, wrap="word", state="disabled",
                           relief="solid", bd=1, bg=tema.BRANCO, fg=tema.TEXTO,
                           font="TkDefaultFont", highlightthickness=0)
        barra = ttk.Scrollbar(registro_quadro, command=self.log.yview)
        self.log.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.log.pack(side="left", fill="x", expand=True)
        for tipo, cor in (("erro", "#9b1c00"), ("aviso", "#8a3b00"), ("ok", "#1b5e20")):
            self.log.tag_configure(tipo, foreground=cor)
        self.definir_lives([])

    # -- prévia ----------------------------------------------------------------

    def definir_lives(self, lives):
        self.app.lives = lives
        publicacao.associar_streams(self.app.todos_os_programas(), self.app.streams)
        self.lista.delete(*self.lista.get_children())
        for numero, live in enumerate(lives):
            self.lista.insert("", "end", iid=str(numero))
            self.atualizar_linha(live)
        if lives:
            self.vazia.place_forget()
            self.lista.selection_set("0")
        else:
            self.vazia.place(relx=0.5, rely=0.55, anchor="center")
        self.mensagem.mostrar()
        self.mostrar_progresso(0, 0)
        self._mostrar_selecionada()
        self.atualizar_controles()

    def atualizar_linha(self, live):
        if live not in self.app.lives:
            return
        linha = str(self.app.lives.index(live))
        self.lista.item(linha, tags=(live.status,), values=(
            MARCADA if live.selecionada else DESMARCADA,
            f"{regras.formatar_data_br(live.data)} ({regras.nome_dia_semana(live.data)})",
            live.hora, live.titulo, live.programa.modelo["nome"],
            publicacao.texto_da_situacao(live)))

    def atualizar_resumo(self):
        total = len(self.app.lives)
        marcadas = sum(item.selecionada for item in self.app.lives)
        self.resumo.mostrar(f"{marcadas} de {total} live(s) selecionada(s). Os horários são os "
                            f"deste computador ({fuso_local()})." if total else "")

    def selecionada(self):
        escolha = self.lista.selection()
        return self.app.lives[int(escolha[0])] if escolha else None

    def _mostrar_selecionada(self):
        live = self.selecionada()
        self.preenchendo = True
        self.incluir.set(bool(live and live.selecionada))
        self.hora.set(live.hora if live else "")
        self.titulo.set(live.titulo if live else "")
        self.preenchendo = False
        self._habilitar_edicao()

    def _habilitar_edicao(self):
        live = self.selecionada()
        estado = "!disabled" if live and not self.app.ocupado else "disabled"
        self.caixa.state([estado])
        # Depois de criada no YouTube, mudar aqui não mudaria a live.
        editavel = estado if live and not live.broadcast_id else "disabled"
        self.campo_hora.state([editavel])
        self.campo_titulo.state([editavel])

    def _mudou(self, live):
        self.atualizar_linha(live)
        self.atualizar_resumo()

    def _gravar_inclusao(self):
        live = self.selecionada()
        if live and not self.app.ocupado:
            live.selecionada = self.incluir.get()
            self._mudou(live)

    def _gravar_hora(self):
        live = self.selecionada()
        if self.preenchendo or not live:
            return
        live.mudar_hora(self.hora.get().strip())
        self.preenchendo = True
        self.titulo.set(live.titulo)
        self.preenchendo = False
        self.atualizar_linha(live)

    def _gravar_titulo(self):
        live = self.selecionada()
        if self.preenchendo or not live:
            return
        live.titulo, live.titulo_editado = self.titulo.get(), True
        self.atualizar_linha(live)

    def alternar(self):
        live = self.selecionada()
        if live and not self.app.ocupado:
            live.selecionada = not live.selecionada
            self.incluir.set(live.selecionada)
            self._mudou(live)

    def _clique(self, evento):
        linha = self.lista.identify_row(evento.y)
        if linha and self.lista.identify_column(evento.x) == "#1":
            self.lista.selection_set(linha)
            self.lista.focus(linha)
            self._mostrar_selecionada()
            self.alternar()
            return "break"
        return None

    def _duplo_clique(self, evento):
        live = self.selecionada()
        if live and self.lista.identify_column(evento.x) != "#1":
            self.app.avisar(f"{live.rotulo}\n\n{publicacao.texto_da_situacao(live)}",
                            "Detalhes")

    # -- publicação ------------------------------------------------------------

    def atualizar_controles(self):
        livre = not self.app.ocupado
        lives = self.app.lives
        for botao, ativo in (
                (self.botao_publicar, bool(lives)),
                (self.botao_falhas, any(item.status in publicacao.FALHAS for item in lives)),
                (self.botao_miniaturas,
                 any(item.status == publicacao.MINIATURA_FALHOU for item in lives)),
                (self.botao_playlists,
                 any(publicacao.com_playlist_pendente(item) for item in lives))):
            botao.state(["!disabled" if livre and ativo else "disabled"])
        self.atualizar_resumo()
        self._habilitar_edicao()

    def publicar(self):
        self.executar(publicacao.pendentes_selecionadas)

    def repetir_falhas(self):
        self.executar(lambda live: live.status in publicacao.FALHAS)

    def repetir_miniaturas(self):
        self.executar(lambda live: live.status == publicacao.MINIATURA_FALHOU, "miniatura")

    def repetir_playlists(self):
        self.executar(publicacao.com_playlist_pendente, "playlists")

    def executar(self, filtro, etapa=""):
        if self.app.ocupado:
            self.mensagem.mostrar("Aguarde a operação em andamento terminar.", "aviso")
            return
        if not self.app.exigir_login(self.mensagem):
            return
        if not etapa and not self.app.streams:
            if self.app.modelos.apos_buscar:
                return
            self.mensagem.mostrar("Carregando as chaves do canal...")

            def seguir(streams, erro):
                if streams:
                    self.executar(filtro, etapa)
                else:
                    self.mensagem.mostrar(
                        self.app.texto_do_erro(erro) if erro else
                        "Nenhuma chave encontrada no canal. Crie uma no YouTube Studio.", "erro")

            self.app.modelos.buscar_streams(seguir)
            return
        alvos = [item for item in self.app.lives if filtro(item)]
        erros = [] if etapa else publicacao.validar_antes(alvos)
        if erros:
            resto = len(erros) - LIMITE_DE_ERROS
            mais = f"\n... e mais {resto}." if resto > 0 else ""
            self.mensagem.mostrar("Corrija antes de publicar:\n"
                                  + "\n".join(erros[:LIMITE_DE_ERROS]) + mais, "erro")
            return
        if not alvos or not self.app.ocupar("publicando"):
            return
        self.mensagem.mostrar("Publicando... não feche o programa.")
        publicador = Publicador(self.app.cliente, EventosDaTela(self))
        lives = self.app.lives

        def terminou(resultado, erro):
            self.app.liberar()
            if erro is None:
                self.mensagem.mostrar(*resultado)
            elif not isinstance(erro, Cancelado):
                texto = self.app.texto_do_erro(erro)
                logging.error("Publicação no YouTube interrompida (%s)", type(erro).__name__)
                for live in alvos:
                    if live.status == publicacao.PUBLICANDO:
                        live.status, live.mensagem = publicacao.FALHOU, texto
                        self.atualizar_linha(live)
                self.mensagem.mostrar(f"Publicação interrompida: {texto}", "erro")
                self.atualizar_controles()

        self.app.escrita = self.app.tarefas.executar(
            lambda: publicador.executar(lives, alvos, etapa), terminou)

    def anotar(self, texto, tipo="info"):
        self.log.configure(state="normal")
        self.log.insert("end", f"{datetime.now():%H:%M:%S}  {texto}\n", tipo)
        self.log.configure(state="disabled")
        self.log.see("end")

    def mostrar_progresso(self, feitos, total):
        self.progresso.configure(maximum=max(total, 1), value=feitos)
        self.contador.configure(text=f"{feitos} de {total}")
        if not total:
            self.progresso.pack_forget()
            self.contador.pack_forget()
        elif not self.progresso.winfo_manager():
            self.progresso.pack(side="left", before=self.mensagem)
            self.contador.pack(side="left", padx=self.app.px(8), before=self.mensagem)
