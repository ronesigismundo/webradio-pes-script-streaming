"""Aba "Programar transmissão": conexão com o Google e as subabas."""
import logging
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, ttk

import configuracao
import tema
from youtube import login
from youtube.api import ClienteYouTube, ErroYouTube
from youtube.publicacao import Cancelado, associar_streams
from youtube.tarefas import Tarefas
from youtube.tela_lives import PaginaLives
from youtube.tela_modelo import PaginaModelo
from youtube.tela_organizar import PaginaOrganizar
from youtube.tela_programar import PaginaModelos
from youtube.tela_publicar import PaginaPublicar
from youtube.widgets import Mensagem, quebrar_conforme_a_largura

EXPLICACAO = ("Aqui você programa transmissões no YouTube: o programa cria as lives agendadas "
              "no canal. O envio do vídeo é feito pela aba Programação.")


class AbaYouTube(ttk.Frame):
    """Conteúdo da aba. Guarda o estado comum às subabas.

    `dialogo(pai, titulo, texto, confirmar)` é a caixa de diálogo sem som do programa.
    """

    def __init__(self, pai, dialogo, icone=None, sessao=None):
        super().__init__(pai)
        self.dialogo = dialogo
        self.sessao = sessao or login.Sessao()
        self.cliente = ClienteYouTube(self.sessao)
        self.tarefas = Tarefas(self)
        self.programas = []  # modelos carregados
        self.streams = []
        self.lives = []  # linhas da prévia
        self.ocupado = ""  # "publicando" ou "organizando": uma escrita por vez
        self.escrita = None  # thread que altera o canal
        self.cancelar_login = None
        self._login_feito = threading.Event()
        self._montar(icone)

    def px(self, valor):
        return tema.px(self, valor)

    # -- montagem --------------------------------------------------------------

    def _montar(self, icone):
        p = self.px
        cartao = tk.Frame(self, bg=tema.BRANCO, highlightbackground=tema.BORDA,
                          highlightthickness=1, padx=p(10), pady=p(2))
        cartao.pack(fill="x", padx=p(12), pady=(p(4), 0))
        if icone:
            # As regras de marca pedem que o ícone leve ao YouTube.
            atalho = tk.Label(cartao, image=icone, bg=tema.BRANCO, cursor="hand2")
            atalho.pack(side="left", padx=(0, p(10)))
            atalho.bind("<Button-1>", lambda _: webbrowser.open("https://www.youtube.com/"))
        botoes = tk.Frame(cartao, bg=tema.BRANCO)
        botoes.pack(side="right")
        self.botao_entrar = ttk.Button(botoes, text="Entrar com Google", command=self.entrar)
        self.botao_entrar.pack(side="right")
        self.botao_cliente = ttk.Button(botoes, text="Importar cliente do Google",
                                        command=self.importar_cliente)
        self.botao_cliente.pack(side="right", padx=(0, p(8)))
        textos = tk.Frame(cartao, bg=tema.BRANCO)
        textos.pack(side="left", fill="x", expand=True, padx=(0, p(10)))
        self.explicacao = quebrar_conforme_a_largura(
            ttk.Label(textos, text=EXPLICACAO, style="Cartao.TLabel", justify="left"))
        self.explicacao.pack(fill="x")
        self.status_conta = Mensagem(textos, "Cartao.TLabel")
        self.status_conta.pack(fill="x")

        self.faixa = tema.rotulo(
            self, "", 10, "bold", cor=tema.AVISO_TEXTO, fundo=tema.AVISO_FUNDO, pady=p(6),
            padx=p(12), anchor="w", justify="left")

        self.subabas = ttk.Notebook(self, style="Sub.TNotebook")
        self.subabas.pack(fill="both", expand=True)
        self.modelos = PaginaModelos(self.subabas, self)
        self.publicar = PaginaPublicar(self.subabas, self)
        self.agendadas = PaginaLives(self.subabas, self)
        self.editor = PaginaModelo(self.subabas, self)
        self.organizar = PaginaOrganizar(self.subabas, self)
        for pagina, titulo in ((self.modelos, "1. Modelos e datas"),
                               (self.publicar, "2. Conferir e publicar"),
                               (self.agendadas, "Lives já programadas"),
                               (self.editor, "Criar/editar modelo"),
                               (self.organizar, "Organizar playlist")):
            self.subabas.add(pagina, text=titulo)
        self.subabas.bind("<<NotebookTabChanged>>", lambda _: self._ao_mudar_pagina())
        self.atualizar_conta()

    def _ao_mudar_pagina(self):
        pagina = self.subabas.nametowidget(self.subabas.select())
        if pagina is self.agendadas:
            self.agendadas.ao_abrir()

    def ao_abrir(self):
        """A aba principal foi escolhida."""
        self.atualizar_conta()
        self.modelos.buscar_streams_se_preciso()

    # -- avisos ----------------------------------------------------------------

    def avisar(self, texto, titulo="Aviso"):
        self.dialogo(self.winfo_toplevel(), titulo, texto)

    def confirmar(self, texto, titulo="Confirmação"):
        return self.dialogo(self.winfo_toplevel(), titulo, texto, confirmar=True)

    # -- conta -----------------------------------------------------------------

    def conta(self):
        """(tem cliente, está conectada), sem deixar um config.json ruim derrubar a tela."""
        try:
            return self.sessao.tem_cliente(), self.sessao.conectada()
        except Exception:
            return False, False

    def atualizar_conta(self):
        tem_cliente, conectada = self.conta()
        if self.cancelar_login:
            self.status_conta.mostrar("Aguardando você autorizar no navegador...", "aviso")
        elif conectada:
            self.status_conta.mostrar("Conta do Google conectada.", "ok")
        elif tem_cliente:
            self.status_conta.mostrar("Não conectado. Clique em \"Entrar com Google\".")
        else:
            self.status_conta.mostrar("Para começar, importe o arquivo do cliente do Google "
                                      "(veja o guia).", "aviso")
        self.botao_entrar.configure(
            text="Cancelar login" if self.cancelar_login else
            "Entrar de novo" if conectada else "Entrar com Google")
        self.botao_entrar.state(["!disabled" if tem_cliente else "disabled"])
        self.botao_cliente.state(["disabled" if self.cancelar_login or self.ocupado else
                                  "!disabled"])

    def importar_cliente(self):
        caminho = filedialog.askopenfilename(
            parent=self.winfo_toplevel(), title="Arquivo do cliente do Google (.json)",
            filetypes=[("Arquivo JSON", "*.json")])
        if not caminho:
            return
        try:
            login.importar_cliente(caminho)
        except Exception as erro:
            self.avisar(self.texto_do_erro(erro), "Não importei")
            return
        self.sessao.invalidar()
        self.atualizar_conta()
        self.avisar("Cliente importado. Agora clique em \"Entrar com Google\".\n\nO arquivo "
                    "baixado contém uma chave secreta: guarde-o em local seguro ou apague-o.")

    def entrar(self):
        """Abre o navegador para o login; um segundo clique cancela."""
        if self.cancelar_login:
            self.cancelar_login.set()
            return
        cancelar = self.cancelar_login = threading.Event()
        self.atualizar_conta()

        def terminou(_, erro):
            self.cancelar_login = None
            if erro is None:
                # Pode ser outra conta: o que veio do canal é lido de novo.
                self.streams = []
                self._login_feito.set()
                self.faixa.pack_forget()
            elif not isinstance(erro, login.LoginCancelado):
                self.avisar(self.texto_do_erro(erro), "Login")
            self.atualizar_conta()
            if erro is None:
                self.modelos.buscar_streams_se_preciso()

        self.tarefas.executar(lambda: self.sessao.entrar(cancelar), terminou)

    def aguardar_login(self):
        """Na thread de trabalho: pede novo login na tela e espera por ele."""
        self._login_feito.clear()
        self.tarefas.na_tela(self._mostrar_expirada)
        self.tarefas.esperar(self._login_feito)

    def _mostrar_expirada(self):
        self.faixa.configure(
            text="⚠  Sua sessão com o Google expirou. Entre de novo com o Google (botão acima) "
                 "para continuar de onde parou.")
        self.faixa.pack(fill="x", padx=self.px(16), pady=(self.px(6), 0), before=self.subabas)
        self.atualizar_conta()

    def exigir_login(self, mensagem):
        """True se há login; senão, explica em `mensagem`."""
        if self.conta()[1]:
            return True
        mensagem.mostrar("Entre com o Google (botão no alto desta aba) antes de continuar.",
                         "aviso")
        return False

    # -- tarefas ---------------------------------------------------------------

    @staticmethod
    def texto_do_erro(erro):
        if isinstance(erro, (login.ErroLogin, ErroYouTube)) or type(erro).__name__ in (
                "ErroImagem", "ErroFacebook"):
            return str(erro)
        logging.error("Falha inesperada na aba do YouTube", exc_info=erro)
        return f"Falha inesperada ({type(erro).__name__}). Veja o log."

    def buscar(self, trabalho, ao_concluir, mensagem):
        """Leitura em segundo plano; erros vão para `mensagem`."""
        def terminou(resultado, erro):
            if erro is None:
                ao_concluir(resultado)
            elif not isinstance(erro, Cancelado):
                mensagem.mostrar(self.texto_do_erro(erro), "erro")
            self.atualizar_conta()

        self.tarefas.executar(trabalho, terminou)

    def ocupar(self, motivo):
        """Reserva o canal para uma publicação ou organização; False se já há uma."""
        if self.ocupado:
            return False
        self.ocupado = motivo
        self.atualizar_controles()
        return True

    def liberar(self):
        self.ocupado = ""
        self.atualizar_controles()

    def atualizar_controles(self):
        for pagina in (self.modelos, self.publicar, self.organizar):
            pagina.atualizar_controles()
        self.atualizar_conta()

    def definir_streams(self, streams):
        self.streams = streams
        associar_streams(self.todos_os_programas(), streams)

    def todos_os_programas(self):
        """Os carregados e os já removidos que ainda têm lives na prévia."""
        return list(dict.fromkeys([*self.programas, *(item.programa for item in self.lives)]))

    def ffmpeg(self):
        try:
            return configuracao.localizar_ffmpeg(configuracao.ler())
        except Exception:
            return ""

    # -- fechamento ------------------------------------------------------------

    def aviso_ao_fechar(self):
        if self.ocupado == "publicando":
            return ("HÁ UMA PUBLICAÇÃO NO YOUTUBE EM ANDAMENTO.\n\nFechar agora a interrompe. "
                    "Uma live já criada pode ficar sem a chave, a miniatura ou as playlists: "
                    "confira no YouTube Studio.")
        if self.ocupado == "organizando":
            return ("A playlist está sendo organizada. Fechar agora deixa a ordem pela "
                    "metade; analise de novo depois.")
        return ""

    def encerrar(self):
        """Pede às threads que parem antes da próxima chamada."""
        self.tarefas.cancelar.set()
        if self.cancelar_login:
            self.cancelar_login.set()

    def parado(self):
        return self.escrita is None or not self.escrita.is_alive()
