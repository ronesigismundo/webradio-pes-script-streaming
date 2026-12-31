"""Criar ou editar um modelo .json por formulário."""
import base64
import json
import tkinter as tk
from datetime import date
from tkinter import filedialog, ttk

import tema
from youtube import miniatura, regras
from youtube.tela_programar import hora_normalizada
from youtube.widgets import Mensagem, Rolagem, quebrar_conforme_a_largura

PRIVACIDADES = dict(zip(regras.PRIVACIDADES, ("Pública", "Não listada", "Privada")))
LARGURA_DA_PREVIA = 240
OPCOES_DA_TRANSMISSAO = (("inicioAutomatico", "Ativar o início automático"),
                         ("interrupcaoAutomatica", "Ativar a interrupção automática"),
                         ("dvr", "Ativar DVR (voltar e pausar durante a live)"),
                         ("video360", "Vídeo em 360°"))


class PaginaModelo(Rolagem):
    def __init__(self, pai, app):
        super().__init__(pai)
        self.app = app
        self.miniatura = None
        self.playlists_do_canal = []
        self.cronologicas = {}  # nome normalizado -> escolha; sem escolha, vale o padrão
        p = app.px
        topo = ttk.Frame(self.corpo)
        topo.pack(fill="x")
        ttk.Button(topo, text="Abrir modelo existente", command=self.abrir).pack(side="left")
        ttk.Button(topo, text="Novo (limpar)", command=self.limpar).pack(side="left", padx=p(8))
        ttk.Button(topo, text="Salvar modelo (.json)", style="Principal.TButton",
                   command=self.salvar).pack(side="right")
        self.mensagem = Mensagem(self.corpo)
        self.mensagem.pack(fill="x", pady=p(4))
        colunas = ttk.Frame(self.corpo)
        colunas.pack(fill="x")
        esquerda, direita = ttk.Frame(colunas), ttk.Frame(colunas)
        for numero, quadro in enumerate((esquerda, direita)):
            colunas.columnconfigure(numero, weight=1, uniform="metade")
            quadro.grid(row=0, column=numero, sticky="new", padx=(0, p(12)))
        self._montar_textos(esquerda)
        self._montar_opcoes(direita)
        self.limpar()

    # -- montagem --------------------------------------------------------------

    def _rotulo(self, pai, texto, **opcoes):
        rotulo = quebrar_conforme_a_largura(
            ttk.Label(pai, text=texto, justify="left", **opcoes))
        rotulo.pack(fill="x", pady=(self.app.px(6), 0))
        return rotulo

    def _montar_textos(self, pai):
        p = self.app.px
        self.nome, self.titulo, self.categoria, self.horario, self.stream = (
            tk.StringVar(self) for _ in range(5))
        self._rotulo(pai, "Nome do programa (valor de {NOME})")
        ttk.Entry(pai, textvariable=self.nome, width=20).pack(fill="x")
        self._rotulo(pai, "Título (use {NOME}, {DATA} e {HORA})")
        ttk.Entry(pai, textvariable=self.titulo, width=20).pack(fill="x")
        self.exemplo = self._rotulo(pai, "", style="Suave.TLabel")
        self._rotulo(pai, "Descrição (texto livre, com hashtags)")
        quadro = ttk.Frame(pai)
        quadro.pack(fill="x")
        self.descricao = tk.Text(quadro, height=8, width=20, wrap="word", relief="solid", bd=1,
                                 bg=tema.BRANCO, fg=tema.TEXTO, font="TkDefaultFont",
                                 highlightthickness=0, undo=True)
        barra = ttk.Scrollbar(quadro, command=self.descricao.yview)
        self.descricao.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.descricao.pack(side="left", fill="x", expand=True)
        # O Tab passa ao próximo campo, como nos demais.
        self.descricao.bind("<Tab>", lambda e: (e.widget.tk_focusNext().focus_set(), "break")[1])
        self.descricao.bind("<<Modified>>", lambda _: self._descricao_mudou())
        self.contador = self._rotulo(pai, "", style="Suave.TLabel")

        linha = ttk.Frame(pai)
        linha.pack(fill="x", pady=(p(6), 0))
        for coluna, texto in enumerate(("ID da categoria", "Privacidade", "Horário sugerido")):
            ttk.Label(linha, text=texto).grid(row=0, column=coluna, sticky="w", padx=(0, p(10)))
        ttk.Entry(linha, textvariable=self.categoria, width=8).grid(row=1, column=0, sticky="w")
        self.privacidade = ttk.Combobox(linha, state="readonly", width=13,
                                        values=list(PRIVACIDADES.values()))
        self.privacidade.grid(row=1, column=1, sticky="w", padx=(0, p(10)))
        ttk.Entry(linha, textvariable=self.horario, width=8).grid(row=1, column=2, sticky="w")

        self._rotulo(pai, "Chave de transmissão: o NOME dela no YouTube Studio (opcional; não "
                          "cole o código secreto)")
        self.combo_stream = ttk.Combobox(pai, textvariable=self.stream, width=20)
        self.combo_stream.pack(fill="x")
        ttk.Button(pai, text="Carregar chaves do canal", command=self.carregar_chaves).pack(
            anchor="w", pady=(p(4), 0))
        for variavel in (self.nome, self.titulo, self.horario):
            variavel.trace_add("write", lambda *_: self._atualizar_exemplo())

    def _montar_opcoes(self, pai):
        p = self.app.px
        self.opcoes = {}
        self._rotulo(pai, "Transmissão")
        for campo, texto in OPCOES_DA_TRANSMISSAO:
            self.opcoes[campo] = tk.BooleanVar(self)
            ttk.Checkbutton(pai, text=texto, variable=self.opcoes[campo]).pack(anchor="w")
        self._rotulo(pai, "Sem o início automático, o Studio pode acusar \"chave já em uso\" "
                          "quando várias lives usam a mesma chave.", style="Suave.TLabel")

        self._rotulo(pai, "Miniatura (16:9, 1280x720 ou maior, até 2 MB)")
        linha = ttk.Frame(pai)
        linha.pack(fill="x")
        ttk.Button(linha, text="Escolher imagem", command=self.escolher_imagem).pack(side="left")
        self.botao_remover = ttk.Button(linha, text="Remover", command=self.remover_imagem)
        self.imagem = ttk.Label(pai)
        self.imagem.pack(anchor="w", pady=(p(4), 0))
        self.status_imagem = Mensagem(pai)
        self.status_imagem.pack(fill="x")

        self._rotulo(pai, "Playlists (opcional): um nome por linha")
        self.nomes = tk.Text(pai, height=3, width=20, relief="solid", bd=1, bg=tema.BRANCO,
                             fg=tema.TEXTO, font="TkDefaultFont", highlightthickness=0)
        self.nomes.pack(fill="x")
        self.nomes.bind("<KeyRelease>", lambda _: self.renderizar_playlists())
        ttk.Button(pai, text="Carregar playlists do canal",
                   command=self.carregar_playlists).pack(anchor="w", pady=p(4))
        self.lista_playlists = ttk.Frame(pai)
        self.lista_playlists.pack(fill="x")
        self._rotulo(pai, "\"Em ordem\" encaixa cada live pela data e hora (a playlist precisa "
                          "ter ordenação manual). Cada playlist custa 50 unidades de cota por "
                          "live.", style="Suave.TLabel")

    # -- formulário ------------------------------------------------------------

    def _texto(self, caixa):
        return caixa.get("1.0", "end-1c")

    def _definir_texto(self, caixa, texto):
        caixa.delete("1.0", "end")
        caixa.insert("1.0", texto)

    def ler_formulario(self):
        privacidade = next(k for k, v in PRIVACIDADES.items() if v == self.privacidade.get())
        nomes = self.nomes_selecionados()
        horario = self.horario.get().strip()
        return {
            "versao": 1,
            "nome": self.nome.get(),
            "tituloTemplate": self.titulo.get(),
            "descricao": self._texto(self.descricao),
            "categoriaId": self.categoria.get().strip() or "29",
            "privacidade": privacidade,
            "horarioSugerido": hora_normalizada(horario) if horario else "",
            "nomeStream": self.stream.get(),
            **{campo: variavel.get() for campo, variavel in self.opcoes.items()},
            "playlists": nomes,
            "playlistsCronologicas": [n for n in nomes if self.eh_cronologica(n)],
            "miniatura": self.miniatura,
        }

    def preencher(self, modelo):
        self.nome.set(modelo["nome"])
        self.titulo.set(modelo["tituloTemplate"])
        self._definir_texto(self.descricao, modelo["descricao"])
        self.categoria.set(modelo["categoriaId"])
        self.privacidade.set(PRIVACIDADES[modelo["privacidade"]])
        self.horario.set(modelo["horarioSugerido"])
        self.stream.set(modelo["nomeStream"])
        for campo, variavel in self.opcoes.items():
            variavel.set(modelo[campo])
        self._definir_texto(self.nomes, "\n".join(modelo["playlists"]))
        self.cronologicas = {
            regras.normalizar_nome(n):
                regras.contem_playlist(modelo["playlistsCronologicas"], n)
            for n in modelo["playlists"]}
        self.miniatura = modelo["miniatura"]
        self.status_imagem.mostrar()
        self.renderizar_playlists()
        self.mostrar_imagem()
        self._atualizar_exemplo()

    def limpar(self):
        self.preencher({
            "nome": "", "tituloTemplate": "{NOME} - {DATA} - {HORA}", "descricao": "",
            "categoriaId": "29", "privacidade": "public", "horarioSugerido": "",
            "nomeStream": "", **regras.PADROES_TRANSMISSAO, "playlists": [],
            "playlistsCronologicas": [], "miniatura": None})
        self.mensagem.mostrar()

    def _descricao_mudou(self):
        self.descricao.edit_modified(False)
        total = regras.tamanho_bytes(self._texto(self.descricao))
        self.contador.configure(
            text=f"{total} / {regras.LIMITE_DESCRICAO_BYTES} bytes",
            foreground="#9b1c00" if total > regras.LIMITE_DESCRICAO_BYTES else tema.SUAVE)

    def _atualizar_exemplo(self):
        titulo = regras.resolver_placeholders(
            self.titulo.get(), self.nome.get(), date.today().isoformat(),
            hora_normalizada(self.horario.get()) or "15:00")
        self.exemplo.configure(text=f"Exemplo: {titulo}")

    # -- arquivos --------------------------------------------------------------

    def abrir(self):
        caminho = filedialog.askopenfilename(
            parent=self.winfo_toplevel(), title="Modelo para editar",
            filetypes=[("Modelo de live", "*.json")])
        if caminho:
            self.carregar_arquivo(caminho)

    def carregar_arquivo(self, caminho):
        modelo, erros = regras.ler_modelo(caminho)
        if erros:
            self.mensagem.mostrar("Arquivo inválido:\n" + "\n".join(erros), "erro")
            return
        self.preencher(modelo)
        self.mensagem.mostrar(f"Modelo \"{modelo['nome']}\" carregado para edição.", "ok")

    def salvar(self):
        modelo, erros = regras.validar_modelo(self.ler_formulario())
        if erros:
            self.mensagem.mostrar("Corrija antes de salvar:\n" + "\n".join(erros), "erro")
            return
        caminho = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(), title="Salvar modelo",
            initialfile=regras.nome_de_arquivo(modelo["nome"]), defaultextension=".json",
            filetypes=[("Modelo de live", "*.json")])
        if not caminho:
            return
        try:
            with open(caminho, "w", encoding="utf-8") as arquivo:
                arquivo.write(json.dumps(modelo, ensure_ascii=False, indent=2) + "\n")
        except (OSError, UnicodeError):
            self.mensagem.mostrar("Não consegui gravar o arquivo neste local.", "erro")
            return
        self.mensagem.mostrar("Modelo salvo. Para usá-lo, carregue-o na etapa 1.", "ok")

    # -- miniatura -------------------------------------------------------------

    def escolher_imagem(self):
        caminho = filedialog.askopenfilename(
            parent=self.winfo_toplevel(), title="Imagem da miniatura",
            filetypes=[("Imagens", "*.jpg *.jpeg *.png *.webp *.bmp *.gif"),
                       ("Todos os arquivos", "*.*")])
        if caminho:
            self.carregar_imagem(caminho)

    def carregar_imagem(self, caminho):
        ffmpeg = self.app.ffmpeg()
        self.status_imagem.mostrar("Processando imagem...")

        def concluir(resultado):
            self.miniatura, avisos = resultado
            self.mostrar_imagem()
            self.status_imagem.mostrar("Atenção:\n" + "\n".join(avisos) if avisos else
                                       "Miniatura carregada.", "aviso" if avisos else "ok")

        self.app.buscar(lambda: miniatura.preparar(caminho, ffmpeg), concluir,
                        self.status_imagem)

    def remover_imagem(self):
        self.miniatura = None
        self.mostrar_imagem()
        self.status_imagem.mostrar()

    def mostrar_imagem(self):
        """A prévia é gerada pelo ffmpeg, fora da thread da tela."""
        atual = self.miniatura
        self.imagem.configure(image="", text="Sem miniatura." if not atual else "Carregando...")
        self._foto = None
        if not atual:
            self.botao_remover.pack_forget()
            return
        self.botao_remover.pack(side="left", padx=self.app.px(8))
        ffmpeg, largura = self.app.ffmpeg(), self.app.px(LARGURA_DA_PREVIA)

        def concluir(png, _):
            if self.miniatura is not atual:
                return
            if png:
                self._foto = tk.PhotoImage(master=self, data=base64.b64encode(png))
                self.imagem.configure(image=self._foto, text="")
            else:
                kb = regras.tamanho_bytes_base64(atual["dadosBase64"]) // 1024
                self.imagem.configure(text=f"Miniatura incluída ({kb} KB). Sem prévia: o "
                                           "ffmpeg não está configurado.")

        self.app.tarefas.executar(lambda: miniatura.previa(atual, ffmpeg, largura), concluir)

    # -- canal -----------------------------------------------------------------

    def nomes_selecionados(self):
        return regras.analisar_lista_playlists(self._texto(self.nomes))

    def eh_cronologica(self, nome):
        chave = regras.normalizar_nome(nome)
        if chave in self.cronologicas:
            return self.cronologicas[chave]
        return regras.contem_playlist(regras.PLAYLISTS_CRONOLOGICAS_PADRAO, nome)

    def renderizar_playlists(self):
        """Playlists do canal e as digitadas; a caixa de texto é a fonte dos nomes."""
        for filho in self.lista_playlists.winfo_children():
            filho.destroy()
        selecionadas = self.nomes_selecionados()
        do_canal = [p["snippet"]["title"] for p in self.playlists_do_canal]
        nomes = do_canal + [n for n in selecionadas if not regras.contem_playlist(do_canal, n)]
        for linha, nome in enumerate(nomes):
            escolhida = regras.contem_playlist(selecionadas, nome)
            marcada = tk.BooleanVar(self, escolhida)
            caixa = ttk.Checkbutton(
                self.lista_playlists, text=nome, variable=marcada,
                command=lambda n=nome, v=marcada: self.marcar_playlist(n, v.get()))
            caixa.grid(row=linha, column=0, sticky="w")
            caixa.variavel = marcada  # o Tk não guarda a referência
            if escolhida:
                ordem = tk.BooleanVar(self, self.eh_cronologica(nome))
                opcao = ttk.Checkbutton(
                    self.lista_playlists, text="em ordem", variable=ordem,
                    command=lambda n=nome, v=ordem: self.cronologicas.__setitem__(
                        regras.normalizar_nome(n), v.get()))
                opcao.grid(row=linha, column=1, sticky="w", padx=self.app.px(12))
                opcao.variavel = ordem

    def marcar_playlist(self, nome, marcada):
        alvo = regras.normalizar_nome(nome)
        outras = [n for n in self.nomes_selecionados() if regras.normalizar_nome(n) != alvo]
        self._definir_texto(self.nomes, "\n".join(outras + [nome] * marcada))
        self.renderizar_playlists()

    def carregar_playlists(self):
        if not self.app.exigir_login(self.mensagem):
            return
        self.mensagem.mostrar("Carregando playlists...")

        def concluir(playlists):
            self.playlists_do_canal = playlists
            self.renderizar_playlists()
            self.mensagem.mostrar(f"{len(playlists)} playlist(s) do canal.", "ok")

        self.app.buscar(self.app.cliente.listar_playlists, concluir, self.mensagem)

    def carregar_chaves(self):
        if not self.app.exigir_login(self.mensagem):
            return
        self.mensagem.mostrar("Carregando chaves...")

        def concluir(streams):
            nomes = list(dict.fromkeys(filter(None, (s["snippet"]["title"] for s in streams))))
            self.combo_stream.configure(values=nomes)
            self.mensagem.mostrar(f"{len(nomes)} nome(s) de chave no canal. Escolha no campo "
                                  "da chave.", "ok")

        self.app.buscar(self.app.cliente.listar_streams, concluir, self.mensagem)
