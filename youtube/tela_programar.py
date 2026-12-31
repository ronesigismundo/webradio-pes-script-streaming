"""Etapa 1: carregar os modelos e definir período, dias, horário, chave e playlists."""
import os
import re
import tkinter as tk
from datetime import date
from tkinter import filedialog, ttk

import agenda as ag
import calendario
import tema
from youtube import publicacao, regras
from youtube.widgets import Mensagem, Rolagem


def data_iso(texto):
    """"DD/MM/AAAA" -> "AAAA-MM-DD"; vazio se inválida."""
    try:
        return ag.ler_data(texto).isoformat()
    except ValueError:
        return ""


def hora_normalizada(texto):
    """"8:00" -> "08:00"; o que não for horário fica como está, para a validação recusar."""
    texto = texto.strip()
    achado = re.fullmatch(r"(\d{1,2}):(\d{2})", texto, re.ASCII)
    return f"{int(achado[1]):02d}:{achado[2]}" if achado else texto


def rotulo_do_stream(stream):
    detalhes = " · ".join(filter(None, (stream["cdn"].get("resolution"),
                                        stream["cdn"].get("frameRate"),
                                        stream["status"].get("streamStatus"))))
    titulo = stream["snippet"]["title"] or "(sem título)"
    return f"{titulo} — {detalhes}" if detalhes else titulo


def _travar(quadro, travado):
    for filho in quadro.winfo_children():
        if isinstance(filho, ttk.Combobox):
            filho.state(["disabled" if travado else "!disabled", "readonly"])
        elif isinstance(filho, (ttk.Button, ttk.Checkbutton, ttk.Entry)):
            filho.state(["disabled" if travado else "!disabled"])
        _travar(filho, travado)


class PaginaModelos(Rolagem):
    def __init__(self, pai, app):
        super().__init__(pai)
        self.app = app
        self.buscando = False
        self.apos_buscar = []  # quem espera a busca das chaves em andamento
        p = app.px
        topo = ttk.Frame(self.corpo)
        topo.pack(fill="x")
        self.botao_carregar = ttk.Button(topo, text="Carregar modelos (.json)",
                                         command=self.escolher_arquivos)
        self.botao_carregar.pack(side="left")
        self.botao_streams = ttk.Button(topo, text="Atualizar chaves do canal",
                                        command=self.buscar_streams)
        self.botao_streams.pack(side="left", padx=p(8))
        self.botao_gerar = ttk.Button(topo, text="Gerar grade de lives",
                                      style="Principal.TButton", command=self.gerar)
        self.botao_gerar.pack(side="right")
        self.mensagem = Mensagem(self.corpo)
        self.mensagem.pack(fill="x", pady=(p(6), 0))
        self.cartoes = ttk.Frame(self.corpo)
        self.cartoes.pack(fill="x")
        self.combos = []  # (programa, combobox, aviso)
        self.renderizar()

    # -- modelos ---------------------------------------------------------------

    def escolher_arquivos(self):
        caminhos = filedialog.askopenfilenames(
            parent=self.winfo_toplevel(), title="Modelos de live",
            filetypes=[("Modelo de live", "*.json")])
        if caminhos:
            self.carregar(caminhos)

    def carregar(self, caminhos):
        problemas = []
        for caminho in caminhos:
            nome = os.path.basename(caminho)
            modelo, erros = regras.ler_modelo(caminho)
            if erros:
                problemas.append(f"{nome}: {' '.join(erros)}")
                continue
            self.app.programas.append(publicacao.Programa(
                nome, modelo, horario=modelo["horarioSugerido"]))
        self.mensagem.mostrar("Alguns arquivos não foram carregados:\n"
                              + "\n".join(problemas) if problemas else "", "erro")
        publicacao.associar_streams(self.app.todos_os_programas(), self.app.streams)
        self.renderizar()
        self.buscar_streams_se_preciso()

    def remover(self, programa):
        self.app.programas.remove(programa)
        self.renderizar()

    def renderizar(self):
        for filho in self.cartoes.winfo_children():
            filho.destroy()
        self.combos = []
        if not self.app.programas:
            ttk.Label(self.cartoes, style="Suave.TLabel", justify="left", text=(
                "Nenhum modelo carregado.\n\nClique em \"Carregar modelos (.json)\". Para criar "
                "um modelo novo, use \"Criar/editar modelo\".")).pack(anchor="w",
                                                                      pady=self.app.px(12))
        for programa in self.app.programas:
            self._cartao(programa)
        self.atualizar_streams()
        self.atualizar_controles()

    @staticmethod
    def _minimo_final(programa):
        inicial = programa.data_inicial
        return max(date.fromisoformat(inicial) if inicial else date.min, date.today())

    def _cartao(self, programa):
        p = self.app.px
        cartao = tk.Frame(self.cartoes, bg=tema.BRANCO, highlightbackground=tema.BORDA,
                          highlightthickness=1, padx=p(12), pady=p(8))
        cartao.pack(fill="x", pady=(p(8), 0))

        def linha():
            quadro = tk.Frame(cartao, bg=tema.BRANCO)
            quadro.pack(fill="x", pady=(0, p(4)))
            return quadro

        def texto(pai, conteudo, **opcoes):
            ttk.Label(pai, text=conteudo, style="Cartao.TLabel", **opcoes).pack(
                side="left", padx=(0, p(6)))

        topo = linha()
        remover = ttk.Button(topo, text="Remover", command=lambda: self.remover(programa))
        remover.pack(side="right")
        tema.rotulo(topo, programa.modelo["nome"], 11, "bold", cor=tema.VINHO).pack(side="left")
        tema.rotulo(topo, f"  ({programa.arquivo})", 9, cor=tema.SUAVE).pack(side="left")

        datas = linha()
        for rotulo, atributo, converter in (
                ("Data inicial", "data_inicial", data_iso),
                ("Data final", "data_final", data_iso),
                ("Horário", "horario", hora_normalizada)):
            valor = getattr(programa, atributo)
            if converter is data_iso:
                valor = regras.formatar_data_br(valor)
            variavel = tk.StringVar(cartao, valor)
            variavel.trace_add("write", lambda *_, v=variavel, a=atributo, c=converter:
                               setattr(programa, a, c(v.get())))
            texto(datas, rotulo)
            if converter is data_iso:
                minimo = (date.today if atributo == "data_inicial"
                          else lambda: self._minimo_final(programa))
                campo = calendario.CampoData(datas, variavel, minimo)
            else:
                campo = ttk.Entry(datas, textvariable=variavel, width=6)
            campo.pack(side="left", padx=(0, p(16)))
        texto(datas, "(datas em dd/mm/aaaa)", foreground=tema.SUAVE)

        dias = linha()
        texto(dias, "Dias")
        for numero, nome in enumerate(regras.DIAS_SEMANA):
            marcado = tk.BooleanVar(cartao, numero in programa.dias)
            ttk.Checkbutton(
                dias, text=nome, variable=marcado, style="Cartao.TCheckbutton",
                command=lambda n=numero, v=marcado: (programa.dias.add(n) if v.get()
                                                     else programa.dias.discard(n))
            ).pack(side="left", padx=(0, p(6)))

        chave = linha()
        texto(chave, "Chave de transmissão")
        combo = ttk.Combobox(chave, state="readonly", width=44)
        combo.pack(side="left")
        aviso = ttk.Label(cartao, style="Cartao.TLabel", foreground="#8a3b00")
        combo.bind("<<ComboboxSelected>>", lambda _: self._escolher(programa, combo, aviso))
        self.combos.append((programa, combo, aviso))

        modelo = programa.modelo
        if not modelo["playlists"]:
            return
        ttk.Label(cartao, text="Playlists (marque para encaixar a live em ordem cronológica):",
                  style="Cartao.TLabel").pack(anchor="w")
        quadro = linha()
        for indice, nome in enumerate(modelo["playlists"]):
            marcada = tk.BooleanVar(
                cartao, regras.contem_playlist(modelo["playlistsCronologicas"], nome))

            def alterar(nome=nome, marcada=marcada):
                outras = [n for n in modelo["playlistsCronologicas"] if n != nome]
                modelo["playlistsCronologicas"] = outras + [nome] * marcada.get()

            ttk.Checkbutton(quadro, text=f"{nome}: em ordem", variable=marcada,
                            style="Cartao.TCheckbutton", command=alterar).grid(
                row=indice // 3, column=indice % 3, sticky="w", padx=(0, p(16)))

    # -- chaves ----------------------------------------------------------------

    def _escolher(self, programa, combo, aviso):
        programa.stream_id = self.app.streams[combo.current()]["id"]
        aviso.pack_forget()

    def atualizar_streams(self):
        streams = self.app.streams
        for programa, combo, aviso in self.combos:
            combo.configure(values=[rotulo_do_stream(s) for s in streams])
            escolhida = next((i for i, s in enumerate(streams)
                              if s["id"] == programa.stream_id), None)
            if escolhida is None:
                combo.set("Escolha a chave de transmissão" if streams else
                          "(chaves do canal ainda não carregadas)")
            else:
                combo.current(escolhida)
            texto = publicacao.aviso_do_stream(programa, streams) if streams else ""
            aviso.configure(text=texto)
            if texto:
                aviso.pack(anchor="w", after=combo.master)
            else:
                aviso.pack_forget()

    def buscar_streams_se_preciso(self):
        if not self.app.streams and self.app.programas and self.app.conta()[1]:
            self.buscar_streams()

    def buscar_streams(self, depois=None):
        """Carrega as chaves do canal; `depois(streams, erro)` roda ao terminar."""
        if not self.app.exigir_login(self.mensagem):
            return
        if depois:
            self.apos_buscar.append(depois)
        if self.buscando:
            return
        self.buscando = True
        self.mensagem.mostrar("Carregando chaves do canal...")

        def terminou(streams, erro):
            self.buscando = False
            if erro:
                self.mensagem.mostrar(self.app.texto_do_erro(erro), "erro")
                self.app.atualizar_conta()
            else:
                self.app.definir_streams(streams)
                self.atualizar_streams()
                if streams:
                    self.mensagem.mostrar(f"{len(streams)} chave(s) encontrada(s) no canal.",
                                          "ok")
                else:
                    self.mensagem.mostrar("Nenhuma chave encontrada. Crie uma chave de "
                                          "transmissão no YouTube Studio.", "aviso")
            esperando, self.apos_buscar = self.apos_buscar, []
            for avisar in esperando:
                avisar(streams, erro)

        self.app.tarefas.executar(self.app.cliente.listar_streams, terminou)

    # -- grade -----------------------------------------------------------------

    def atualizar_controles(self):
        ocupado = bool(self.app.ocupado)
        self.botao_carregar.state(["disabled" if ocupado else "!disabled"])
        self.botao_gerar.state(["disabled" if ocupado or not self.app.programas
                                else "!disabled"])
        # Durante a publicação, chave, datas e playlists ficam travadas.
        _travar(self.cartoes, self.app.ocupado == "publicando")

    def gerar(self):
        lives, problemas = publicacao.gerar_lives(self.app.programas)
        if problemas:
            self.mensagem.mostrar("Revise a programação:\n" + "\n".join(problemas), "erro")
            return
        if not lives:
            self.mensagem.mostrar("Nenhuma data cai nos dias da semana escolhidos neste "
                                  "período.", "aviso")
            return
        if any(item.status != publicacao.PENDENTE for item in self.app.lives) and \
                not self.app.confirmar("Gerar a grade novamente descarta o resultado da "
                                       "publicação atual. Continuar?"):
            return
        self.mensagem.mostrar()
        self.app.publicar.definir_lives(lives)
        self.app.subabas.select(self.app.publicar)
