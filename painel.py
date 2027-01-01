"""Programa do Agendador de Terços ao Vivo: a tela (tkinter) e, em threads, o transmissor.

Os terços só são transmitidos enquanto a janela está aberta (minimizada conta).
Usa caixas de diálogo próprias: as do Windows tocam sons, que sairiam na placa de áudio
usada pela rádio.
"""
import logging
import math
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog, ttk

import agenda as ag
import calendario
import caminhos
import configuracao
import facebook_api as fb
import preparo
import processos
import registro
import rodizio
import tema
import trava
import transmissor
from live_facebook import descrever
from tela_logs import AbaLogs
from tema import ajustar_larguras
from youtube.tela import AbaYouTube

NOME = "Agendador de Terços ao Vivo"
ATUALIZAR_MS = 1000
CONTAGEM_INICIAL = timedelta(seconds=5)  # antes do horário
AVISO_FINAL = 5                          # segundos, depois de terminar
ESPERA_FECHAR = 40          # pelo fim da transmissão e da live
ESPERA_FIM_DE_SESSAO = 8    # o Windows não espera muito mais que isso
DIAS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
ATALHOS_DE_PERIODO = ("Esta semana", "Este mês", "Próximo mês")
EXPLICACAO_PROGRAMACAO = ("Aqui você agenda as transmissões dos terços: no horário programado, "
                         "cada uma entra ao vivo sozinha, com este programa aberto.")
ORIENTACAO_VAZIA = ("Nenhum terço agendado.\n\nEscolha o período e os terços acima e clique em "
                    "\"Gerar agendamentos\".")
PASTAS = ("misericordia", "mariano/gozosos", "mariano/dolorosos", "mariano/gloriosos",
          "mariano/luminosos")


def periodo(atalho, hoje):
    """(de, até) dos atalhos de data; a semana termina no domingo.

    >>> periodo("Este mês", date(2026, 2, 10))
    (datetime.date(2026, 2, 10), datetime.date(2026, 2, 28))
    """
    if atalho == "Esta semana":
        return hoje, hoje + timedelta(days=6 - hoje.weekday())
    inicio = hoje
    if atalho == "Próximo mês":
        inicio = (hoje.replace(day=1) + timedelta(days=32)).replace(day=1)
    fim = (inicio.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return inicio, fim


def linha_do_item(item, preparos):
    """Valores das colunas da agenda."""
    nome = rodizio.NOMES[item.terco]
    if item.misterio:
        nome += f" ({item.misterio})"
    return (f"{item.data:%d/%m/%Y} {DIAS[item.data.weekday()]}", f"{item.hora:%H:%M}", nome,
            Path(item.gravacao).name or "(sem gravação)", duracao_do_item(item, preparos),
            texto_do_preparo(item, preparos),
            tema.SITUACOES[item.situacao][0], item.motivo)


def duracao_do_item(item, preparos):
    """Tempo no ar ("15:00"), com a imagem parada no início e no fim; vazio enquanto não foi medido."""
    feito = preparos.get(item.gravacao)
    return relogio_decorrido(feito.duracao) if feito and feito.duracao else ""


def texto_do_preparo(item, preparos):
    """Só lê o banco: consultar os arquivos aqui travaria a tela com pasta em rede."""
    if item.situacao != ag.AGENDADO or not item.gravacao:
        return ""
    feito = preparos.get(item.gravacao)
    if not feito:
        return "a verificar"
    if feito.situacao == preparo.CONVERTIDO:
        texto = "pronto (convertido)"
    else:
        texto = f"{feito.situacao}: {feito.motivo}"
    return f"{texto}. ATENÇÃO: {feito.aviso}" if feito.aviso else texto


def testar_instalacao(config):
    """Só lê e valida; nada é publicado. Devolve as linhas do relatório."""
    linhas = []
    ffmpeg = configuracao.localizar_ffmpeg(config)
    for nome, programa in (("ffmpeg", ffmpeg), ("ffprobe", configuracao.localizar_ffprobe(ffmpeg))):
        try:
            processos.capturar([programa, "-version"], 20)
            linhas.append(f"OK: {nome}")
        except Exception:
            linhas.append(f"FALHA: {nome} não encontrado ou não executa")
    for pasta in PASTAS:
        caminho = Path(config.pasta_videos) / pasta
        try:
            total = sum(1 for c in caminho.iterdir() if c.suffix.lower() in rodizio.EXTENSOES)
        except OSError:
            total = 0
        if not config.pasta_videos or not total:
            linhas.append(f"FALHA: nenhum vídeo em {pasta}")
        else:
            linhas.append(f"OK: {pasta}, {total} vídeo(s)")
    if config.youtube_ativo:
        for terco in rodizio.TERCOS:
            situacao = "OK: chave" if config.chaves_youtube.get(terco) else "FALHA: falta a chave"
            linhas.append(f"{situacao} do YouTube ({rodizio.NOMES[terco]})")
    else:
        linhas.append("YouTube desativado")
    if config.facebook_ativo:
        try:
            dados = fb.carregar_config()
            pagina = fb.consultar_pagina(dados["pagina_id"], dados["token_pagina"])
            linhas.append(f"OK: Facebook, Página {pagina.get('name')}")
        except KeyError:
            linhas.append("FALHA: Facebook não configurado (configurar_facebook.py configurar)")
        except Exception as erro:
            linhas.append(f"FALHA: Facebook. {registro.ocultar(descrever(erro))}")
    else:
        linhas.append("Facebook desativado")
    return linhas


def falta(intervalo):
    """Texto curto de quanto falta: "2 dias 3 h", "1 h 05 min" ou "4 min 09 s"."""
    total = max(0, int(intervalo.total_seconds()))
    dias, resto = divmod(total, 86400)
    horas, resto = divmod(resto, 3600)
    minutos, segundos = divmod(resto, 60)
    if dias:
        return f"{dias} dia(s) {horas} h"
    if horas:
        return f"{horas} h {minutos:02d} min"
    return f"{minutos} min {segundos:02d} s"


def futuros(itens, agora):
    return [i for i in itens if i.situacao == ag.AGENDADO and i.momento > agora]


def proximo_item(itens, agora):
    return min(futuros(itens, agora), key=lambda i: i.momento, default=None)


def cartao_do_proximo(item, agora):
    """(título, detalhe, contagem) do cartão de destaque."""
    if not item:
        return "Nenhum terço agendado", "Gere os agendamentos abaixo.", ""
    titulo = rodizio.NOMES[item.terco]
    if item.misterio:
        titulo += f" · mistérios {item.misterio}"
    dia = ("Hoje" if item.data == agora.date() else
           "Amanhã" if item.data == agora.date() + timedelta(days=1) else
           f"{DIAS[item.data.weekday()].capitalize()}, {item.data:%d/%m}")
    gravacao = Path(item.gravacao).name or "sem gravação"
    return titulo, f"{dia} às {item.hora:%H:%M}  ·  {gravacao}", falta(item.momento - agora)


def relogio_decorrido(segundos):
    minutos, segundos = divmod(int(segundos), 60)
    return f"{minutos:02d}:{segundos:02d}"


def texto_do_relogio(agora):
    """(hora, data) do relógio do cabeçalho.

    >>> texto_do_relogio(datetime(2026, 2, 10, 14, 59, 7))
    ('14:59:07', 'terça, 10/02/2026')
    """
    return f"{agora:%H:%M:%S}", f"{DIAS[agora.weekday()]}, {agora:%d/%m/%Y}"


def contagem_do_fim(restante):
    """(rótulo, contagem) do que falta para o vídeo acabar; vazios se não se sabe."""
    if restante is None:
        return "", ""
    if restante < 1:
        return "", "encerrando"
    return "termina em", relogio_decorrido(restante)


def item_entrando(itens, agora):
    """Item na contagem final ou que acabou de chegar ao horário e ainda não conectou."""
    return next((i for i in itens if i.situacao == ag.AGENDADO
                 and abs(i.momento - agora) <= CONTAGEM_INICIAL), None)


def contagem_de_entrada(item, agora):
    """(rótulo, contagem): de 5 a 1 e, no horário, "iniciando"."""
    segundos = math.ceil((item.momento - agora).total_seconds())
    return ("começa em", str(segundos)) if segundos > 0 else ("", "iniciando")


def resultado_final(item):
    """(selo, detalhe) mostrados logo depois da transmissão."""
    if item.situacao == ag.TRANSMITIDO:
        return "✔ TRANSMISSÃO FINALIZADA", item.motivo
    return "✖ TRANSMISSÃO INTERROMPIDA", item.motivo


def aviso_ao_fechar(itens, agora):
    """Texto da confirmação para fechar; vazio se não há o que perder."""
    if any(i.situacao == ag.TRANSMITINDO for i in itens):
        return ("HÁ UMA TRANSMISSÃO NO AR.\n\nFechar o programa encerra agora o envio ao "
                "YouTube e a live do Facebook. Fechar mesmo assim?")
    total = len(futuros(itens, agora))
    if total:
        return (f"Há {total} agendamento(s) futuro(s). Eles NÃO serão transmitidos enquanto o "
                "programa estiver fechado.\nPara continuar, apenas minimize.\n\nFechar?")
    return ""


AVISO_LIVE_ABERTA = ("Há uma live do Facebook ainda não encerrada. O programa continua tentando; "
                     "confira a Página.")


def aviso_do_obs(obs, no_ar):
    """Texto da faixa de aviso; vazio se não há o que avisar. `obs` é True, False ou None."""
    if obs is False:
        return ""
    if no_ar:
        return ("O OBS está aberto durante a transmissão. Confira se ele não está transmitindo "
                "também." if obs else "")
    if obs:
        return "O OBS está aberto: os terços NÃO serão transmitidos. Feche o OBS."
    return "Não consegui verificar se o OBS está aberto: os terços NÃO serão transmitidos."


def dialogo(pai, titulo, texto, confirmar=False):
    """Janela modal sem som. Devolve True se o usuário confirmar."""
    if pai.state() == "iconic":  # o diálogo de uma janela minimizada não aparece
        pai.deiconify()
    janela = tk.Toplevel(pai)
    janela.title(titulo)
    janela.transient(pai)
    janela.resizable(False, False)
    resposta = tk.BooleanVar(janela, False)
    ttk.Label(janela, text=texto, wraplength=tema.px(pai, 520), justify="left",
              padding=tema.px(pai, 24)).pack()
    botoes = ttk.Frame(janela, padding=(tema.px(pai, 24), 0, tema.px(pai, 24), tema.px(pai, 20)))
    botoes.pack(fill="x")

    def sim():
        resposta.set(True)
        janela.destroy()

    if confirmar:
        nao = ttk.Button(botoes, text="Não", command=janela.destroy)
        nao.pack(side="right")
        ttk.Button(botoes, text="Sim", command=sim).pack(side="right", padx=8)
        nao.focus_set()
    else:
        ok = ttk.Button(botoes, text="OK", command=sim)
        ok.pack(side="right")
        ok.focus_set()
    janela.bind("<Escape>", lambda _: janela.destroy())
    janela.wait_visibility()
    janela.grab_set()
    pai.wait_window(janela)
    return resposta.get()


class Painel:
    def __init__(self, raiz, agenda, motor):
        self.raiz = raiz
        self.agenda = agenda
        self.motor = motor
        self.perguntando = False
        self.fechando = False
        self.ultimo_no_ar = self.terminou_em = None
        self.resultados = queue.Queue()
        self.icone = tema.aplicar(raiz)
        self.config = self._ler_config()
        raiz.title(NOME)
        largura = min(tema.px(raiz, 1280), raiz.winfo_screenwidth() - 16)
        altura = min(tema.px(raiz, 720), raiz.winfo_screenheight() - 80)
        raiz.geometry(f"{largura}x{altura}")
        raiz.minsize(min(largura, tema.px(raiz, 1000)), min(altura, tema.px(raiz, 600)))
        self._montar_cabecalho()
        self._montar_destaque()
        corpo = self._montar_abas()
        self._montar_programacao(corpo)
        self._montar_lista(corpo)
        self._montar_configuracoes()
        if not self.config.pasta_videos:
            raiz.after_idle(self._abrir_configuracoes)
        raiz.protocol("WM_DELETE_WINDOW", self._fechar)
        # No Windows, o Tk envia este protocolo quando a sessão está terminando.
        raiz.protocol("WM_SAVE_YOURSELF", self._fim_de_sessao)
        self._atualizar()

    def _ler_config(self):
        try:
            return configuracao.ler()
        except fb.ErroFacebook as erro:
            dialogo(self.raiz, "Erro", str(erro))
            raise

    def avisar(self, texto, titulo="Aviso"):
        janela = getattr(self, "janela_config", None)
        aberta = janela is not None and janela.winfo_viewable()
        dialogo(janela if aberta else self.raiz, titulo, texto)

    # -- montagem ------------------------------------------------------------

    def _p(self, valor):
        return tema.px(self.raiz, valor)

    def _cartao(self, pai, **opcoes):
        return tk.Frame(pai, bg=tema.BRANCO, highlightbackground=tema.BORDA,
                        highlightcolor=tema.BORDA, highlightthickness=1, **opcoes)

    def _montar_cabecalho(self):
        p = self._p
        cabecalho = tk.Frame(self.raiz, bg=tema.VINHO, padx=p(20), pady=p(8))
        cabecalho.pack(fill="x")
        self.logo = tema.imagem(self.raiz, caminhos.LOGO)
        if self.logo:
            tk.Label(cabecalho, image=self.logo, bg=tema.VINHO, bd=0).pack(side="left")
        titulo = tk.Frame(cabecalho, bg=tema.VINHO)
        titulo.pack(side="left", padx=p(20) if self.logo else 0)
        tema.rotulo(titulo, NOME, 16, "bold", cor=tema.BRANCO,
                    fundo=tema.VINHO).pack(anchor="w")
        self.estado = tema.rotulo(titulo, cor=tema.BRANCO, fundo=tema.VINHO)
        self.estado.pack(anchor="w")
        ttk.Button(cabecalho, text="Configurações", style="Cabecalho.TButton",
                   command=self._abrir_configuracoes).pack(side="right")
        relogio = tk.Frame(cabecalho, bg=tema.VINHO)
        relogio.pack(side="right", padx=p(16))
        self.hora = tema.rotulo(relogio, "", 18, "bold", cor=tema.BRANCO, fundo=tema.VINHO)
        self.hora.pack()
        self.data = tema.rotulo(relogio, "", 9, cor=tema.BRANCO, fundo=tema.VINHO)
        self.data.pack()

    def _montar_abas(self):
        """Cria as abas; devolve o corpo da primeira."""
        p = self._p
        self.abas = ttk.Notebook(self.raiz)
        self.abas.pack(fill="both", expand=True, pady=(p(4), 0))
        corpo = ttk.Frame(self.abas, padding=(p(16), p(8), p(16), p(10)))
        ttk.Label(corpo, text=EXPLICACAO_PROGRAMACAO, style="Suave.TLabel").pack(anchor="w")
        self.abas.add(corpo, text="Programação")
        arquivo = caminhos.ICONE_YOUTUBE if p(100) < 120 else caminhos.ICONE_YOUTUBE_GRANDE
        self.icone_youtube = tema.imagem(self.raiz, arquivo)
        self.aba_youtube = AbaYouTube(self.abas, dialogo, self.icone_youtube)
        opcoes = ({"image": self.icone_youtube, "compound": "left"}
                  if self.icone_youtube else {})
        self.abas.add(self.aba_youtube, text=" Programar transmissão", **opcoes)
        self.aba_logs = AbaLogs(self.abas, configuracao.arquivo_log(), dialogo)
        self.abas.add(self.aba_logs, text="Logs")
        self.abas.bind("<<NotebookTabChanged>>", lambda _: self._ao_mudar_aba())
        return corpo

    def _ao_mudar_aba(self):
        if self.abas.select() == str(self.aba_youtube):
            self.aba_youtube.ao_abrir()

    def _montar_destaque(self):
        p = self._p
        # Fixo acima das abas: próximo terço, NO AR, botão de parar e avisos.
        self.destaque = self._cartao(self.raiz)
        self.destaque.pack(fill="x", padx=p(16), pady=(p(10), 0))
        # Próximo terço
        self.cartao_proximo = tk.Frame(self.destaque, bg=tema.BRANCO)
        tk.Frame(self.cartao_proximo, bg=tema.VINHO, width=p(6)).pack(side="left", fill="y")
        miolo = tk.Frame(self.cartao_proximo, bg=tema.BRANCO, padx=p(18), pady=p(10))
        miolo.pack(side="left", fill="both", expand=True)
        contagem = tk.Frame(self.cartao_proximo, bg=tema.BRANCO, padx=p(24))
        contagem.pack(side="right", fill="y")
        tema.rotulo(miolo, "PRÓXIMO TERÇO", 9, "bold", cor=tema.SUAVE).pack(anchor="w")
        self.proximo_titulo = tema.rotulo(miolo, "", 17, "bold", cor=tema.VINHO)
        self.proximo_titulo.pack(anchor="w")
        self.proximo_detalhe = tema.rotulo(miolo, "", 11)
        self.proximo_detalhe.pack(anchor="w")
        self.proximo_rotulo = tema.rotulo(contagem, "começa em", 9, cor=tema.SUAVE)
        self.proximo_rotulo.pack(anchor="e", pady=(p(14), 0))
        self.proximo_contagem = tema.rotulo(contagem, "", 22, "bold")
        self.proximo_contagem.pack(anchor="e")
        # No ar
        self.cartao_no_ar = tk.Frame(self.destaque, bg=tema.MARINHO, padx=p(20), pady=p(10))
        self.parar = ttk.Button(self.cartao_no_ar, text="Parar transmissão",
                                style="Parar.TButton", command=self._parar)
        self.parar.pack(side="right")
        escuro = {"fundo": tema.MARINHO}
        contagem = self.no_ar_direita = tk.Frame(self.cartao_no_ar, bg=tema.MARINHO, padx=p(24))
        contagem.pack(side="right")
        self.no_ar_rotulo = tema.rotulo(contagem, "", 9, cor=tema.BRANCO, **escuro)
        self.no_ar_rotulo.pack(anchor="e")
        self.no_ar_contagem = tema.rotulo(contagem, "", 22, "bold", cor=tema.AMARELO, **escuro)
        self.no_ar_contagem.pack(anchor="e")
        linha = tk.Frame(self.cartao_no_ar, bg=tema.MARINHO)
        linha.pack(anchor="w")
        self.no_ar_selo = tema.rotulo(linha, "● NO AR", 17, "bold", cor=tema.AMARELO, **escuro)
        self.no_ar_selo.pack(side="left")
        self.no_ar_tempo = tema.rotulo(linha, "", 17, cor=tema.BRANCO, **escuro)
        self.no_ar_tempo.pack(side="left", padx=p(16))
        self.no_ar_titulo = tema.rotulo(self.cartao_no_ar, "", 11, "bold", cor=tema.BRANCO,
                                        **escuro)
        self.no_ar_titulo.pack(anchor="w")
        self.no_ar_destinos = tema.rotulo(self.cartao_no_ar, "", 11, cor=tema.BRANCO, **escuro)
        self.no_ar_destinos.pack(anchor="w")
        self.cartao_proximo.pack(fill="x")
        # Avisos (OBS aberto, live não encerrada)
        self.faixa_obs = tema.rotulo(self.destaque, "", 10, "bold", cor=tema.AVISO_TEXTO,
                                     fundo=tema.AVISO_FUNDO, pady=p(6), padx=p(12),
                                     anchor="w", justify="left")

    def _montar_programacao(self, corpo):
        p = self._p
        cartao = self._cartao(corpo, padx=p(16), pady=p(8))
        cartao.pack(fill="x", pady=p(8))
        datas = tk.Frame(cartao, bg=tema.BRANCO)
        datas.pack(fill="x")
        hoje = date.today()
        self.de = tk.StringVar(value=f"{hoje:%d/%m/%Y}")
        self.ate = tk.StringVar(value=f"{hoje + timedelta(days=6):%d/%m/%Y}")
        for texto, variavel, minimo in (("De", self.de, date.today),
                                        ("Até", self.ate, self._minimo_ate)):
            ttk.Label(datas, text=texto, style="Cartao.TLabel").pack(side="left")
            calendario.CampoData(datas, variavel, minimo).pack(side="left",
                                                               padx=(p(6), p(14)))
        for atalho in ATALHOS_DE_PERIODO:
            ttk.Button(datas, text=atalho, command=lambda a=atalho: self._definir_periodo(a)
                       ).pack(side="left", padx=(0, p(6)))
        tercos = tk.Frame(cartao, bg=tema.BRANCO)
        tercos.pack(fill="x", pady=(p(10), 0))
        self.marcados, self.horarios = {}, {}
        for terco in rodizio.TERCOS:
            self.marcados[terco] = tk.BooleanVar(value=True)
            self.horarios[terco] = tk.StringVar(value=self.config.horarios[terco])
            ttk.Checkbutton(tercos, text=rodizio.NOMES[terco], variable=self.marcados[terco],
                            style="Cartao.TCheckbutton").pack(side="left")
            ttk.Label(tercos, text="às", style="Cartao.TLabel").pack(side="left", padx=p(6))
            ttk.Entry(tercos, textvariable=self.horarios[terco], width=6).pack(side="left",
                                                                               padx=(0, p(28)))
        ttk.Button(tercos, text="Gerar agendamentos", style="Principal.TButton",
                   command=self._gerar).pack(side="right")

    def _montar_lista(self, corpo):
        p = self._p
        # Os botões entram primeiro para nunca serem cortados em telas baixas.
        botoes = ttk.Frame(corpo)
        botoes.pack(side="bottom", fill="x", pady=(p(8), 0))
        ttk.Button(botoes, text="Trocar gravação", command=self._trocar).pack(side="left")
        ttk.Button(botoes, text="Excluir selecionados", style="Perigo.TButton",
                   command=self._excluir).pack(side="left", padx=p(8))
        ttk.Label(botoes, text="Dois cliques em um item mostram os detalhes.",
                  style="Suave.TLabel").pack(side="right")

        quadro = self._cartao(corpo)
        quadro.pack(fill="both", expand=True)
        # (id, título, largura, mínimo): encolhem até o mínimo em telas estreitas ou com escala.
        colunas = (("data", "Data", 144, 132), ("hora", "Hora", 52, 48),
                   ("terco", "Terço", 220, 180), ("gravacao", "Gravação", 124, 90),
                   ("duracao", "Duração", 86, 82),
                   ("preparo", "Preparo do vídeo", 250, 130), ("situacao", "Situação", 132, 124),
                   ("motivo", "Motivo", 200, 120))
        self.lista = ttk.Treeview(quadro, columns=[c[0] for c in colunas], show="headings",
                                  selectmode="extended", height=4)
        for nome, titulo, largura, minimo in colunas:
            self.lista.heading(nome, text=titulo, anchor="w")
            self.lista.column(nome, width=p(largura), minwidth=p(minimo), stretch=False)
        medidas = [(p(largura), p(minimo)) for _, _, largura, minimo in colunas]

        def encaixar(evento):
            for (nome, *_), largura in zip(colunas, ajustar_larguras(evento.width - 2, medidas)):
                self.lista.column(nome, width=largura)

        self.lista.bind("<Configure>", encaixar)
        for situacao, (_, cor, fundo) in tema.SITUACOES.items():
            self.lista.tag_configure(situacao, foreground=cor, background=fundo)
        barra = ttk.Scrollbar(quadro, command=self.lista.yview)
        self.lista.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.lista.pack(side="left", fill="both", expand=True)
        self.lista.bind("<Delete>", lambda _: self._excluir())
        self.lista.bind("<Double-1>", lambda _: self._detalhes())
        self.lista.bind("<Return>", lambda _: self._detalhes())
        self.lista.bind("<FocusIn>", lambda _: self._focar_primeiro())
        self.vazia = tema.rotulo(quadro, ORIENTACAO_VAZIA, 11, cor=tema.SUAVE, justify="center")

    def _montar_configuracoes(self):
        p = self._p
        janela = self.janela_config = tk.Toplevel(self.raiz)
        janela.withdraw()
        janela.title("Configurações")
        janela.transient(self.raiz)
        janela.resizable(False, False)
        janela.protocol("WM_DELETE_WINDOW", janela.withdraw)
        janela.bind("<Escape>", lambda _: janela.withdraw())
        corpo = ttk.Frame(janela, padding=p(16))
        corpo.pack(fill="both", expand=True)

        config = self.config
        self.pasta = tk.StringVar(value=config.pasta_videos)
        self.ffmpeg = tk.StringVar(value=config.ffmpeg or configuracao.localizar_ffmpeg(config))
        self.youtube = tk.BooleanVar(value=config.youtube_ativo)
        self.facebook = tk.BooleanVar(value=config.facebook_ativo)
        self.bloquear_obs = tk.BooleanVar(value=config.bloquear_com_obs)
        self.chaves = {t: tk.StringVar(value=config.chaves_youtube.get(t, ""))
                       for t in rodizio.TERCOS}

        def grupo(titulo):
            quadro = ttk.LabelFrame(corpo, text=titulo)
            quadro.pack(fill="x", pady=(0, p(10)))
            quadro.columnconfigure(1, weight=1)
            return quadro

        def campo(quadro, linha, texto, variavel, mascara="", procurar=None):
            ttk.Label(quadro, text=texto, width=26).grid(row=linha, column=0, sticky="w",
                                                         pady=p(4))
            ttk.Entry(quadro, textvariable=variavel, show=mascara, width=52).grid(
                row=linha, column=1, sticky="ew", padx=p(8))
            if procurar:
                ttk.Button(quadro, text="Procurar", command=lambda: variavel.set(
                    procurar(parent=janela) or variavel.get())).grid(row=linha, column=2)

        def opcao(quadro, linha, texto, variavel):
            ttk.Checkbutton(quadro, text=texto, variable=variavel).grid(
                row=linha, column=0, columnspan=3, sticky="w")

        arquivos = grupo("Vídeos e programas")
        campo(arquivos, 0, "Pasta dos vídeos", self.pasta, procurar=filedialog.askdirectory)
        campo(arquivos, 1, "Programa ffmpeg", self.ffmpeg, procurar=filedialog.askopenfilename)
        youtube = grupo("YouTube")
        opcao(youtube, 0, "Enviar ao YouTube", self.youtube)
        for linha, terco in enumerate(rodizio.TERCOS, 1):
            campo(youtube, linha, f"Chave: {rodizio.NOMES[terco]}", self.chaves[terco], "•")
        opcao(grupo("Facebook"), 0, "Enviar ao Facebook", self.facebook)
        opcao(grupo("Proteção"), 0, "Não transmitir os terços se o OBS estiver aberto",
              self.bloquear_obs)

        botoes = ttk.Frame(corpo)
        botoes.pack(fill="x")
        self.testar = ttk.Button(botoes, text="Testar", command=self._testar)
        self.testar.pack(side="left")
        ttk.Button(botoes, text="Criar atalho na Área de Trabalho",
                   command=self._atalho).pack(side="left", padx=p(8))
        ttk.Button(botoes, text="Fechar", command=janela.withdraw).pack(side="right")
        ttk.Button(botoes, text="Salvar", style="Principal.TButton",
                   command=self._salvar).pack(side="right", padx=p(8))

    def _abrir_configuracoes(self):
        janela = self.janela_config
        janela.deiconify()
        janela.lift()
        janela.focus_set()

    def _minimo_ate(self):
        return max(calendario.ler_ou_nada(self.de.get()) or date.min, date.today())

    def _definir_periodo(self, atalho):
        de, ate = periodo(atalho, date.today())
        self.de.set(f"{de:%d/%m/%Y}")
        self.ate.set(f"{ate:%d/%m/%Y}")

    def _focar_primeiro(self):
        """Para navegar a lista só com o teclado."""
        itens = self.lista.get_children()
        if itens and not self.lista.focus():
            self.lista.focus(itens[0])

    # -- ações -----------------------------------------------------------------

    def _formulario(self):
        return configuracao.Config(
            pasta_videos=self.pasta.get().strip(), ffmpeg=self.ffmpeg.get().strip(),
            youtube_ativo=self.youtube.get(), facebook_ativo=self.facebook.get(),
            bloquear_com_obs=self.bloquear_obs.get(),
            chaves_youtube={t: v.get().strip() for t, v in self.chaves.items()},
            horarios=self.config.horarios)

    def _gravar(self, config):
        try:
            configuracao.gravar(config)
        except (OSError, fb.ErroFacebook) as erro:
            self.avisar(f"Não consegui salvar as configurações. {erro}", "Erro")
            return False
        self.config = config
        return True

    def _salvar(self):
        if self._gravar(self._formulario()):
            self.avisar("Configurações salvas.")

    def _atalho(self):
        def trabalhar():
            try:
                processos.criar_atalho(configuracao.pasta_dados() / "atalho.ico")
                self.resultados.put(["Atalho criado na Área de Trabalho."])
            except (OSError, subprocess.SubprocessError) as erro:
                self.resultados.put([f"Não consegui criar o atalho ({type(erro).__name__})."])

        threading.Thread(target=trabalhar, daemon=True).start()

    def _testar(self):
        config = self._formulario()
        self.testar.state(["disabled"])

        def trabalhar():
            try:
                self.resultados.put(testar_instalacao(config))
            except Exception as erro:
                self.resultados.put([f"FALHA: {descrever(erro)}"])

        threading.Thread(target=trabalhar, daemon=True).start()

    def _gerar(self):
        try:
            de, ate = ag.ler_data(self.de.get()), ag.ler_data(self.ate.get())
            horarios = {}
            for terco in rodizio.TERCOS:
                if self.marcados[terco].get():
                    try:
                        horarios[terco] = rodizio.ler_horario(self.horarios[terco].get())
                    except ValueError:
                        raise ValueError(f"Horário inválido do {rodizio.NOMES[terco]}; "
                                         "use HH:MM.") from None
            historico = rodizio.Historico(configuracao.pasta_dados() / "historico.json")
            resultado = ag.gerar(self.agenda, self.config.pasta_videos, historico, de, ate,
                                 horarios, datetime.now())
        except ValueError as erro:
            self.avisar(str(erro), "Não gerei")
            return
        novos = {**self.config.horarios, **{t: f"{h:%H:%M}" for t, h in horarios.items()}}
        if novos != self.config.horarios:
            self.config.horarios = novos
            self._gravar(self.config)
        self._preencher()
        texto = (f"Criados: {resultado.criados}\nJá existiam: {resultado.existentes}\n"
                 f"Ignorados por já terem passado: {resultado.passados}")
        if resultado.avisos:
            texto += "\n\nAtenção:\n" + "\n".join(resultado.avisos)
        self.avisar(texto, "Agendamentos")

    def _selecionados(self):
        return [int(i) for i in self.lista.selection()]

    def _excluir(self):
        ids = self._selecionados()
        if not ids or not dialogo(self.raiz, "Excluir",
                                  f"Excluir {len(ids)} agendamento(s)?", confirmar=True):
            return
        excluidos = self.agenda.excluir(ids)
        self._preencher()
        if excluidos < len(ids):
            self.avisar("O item que está transmitindo não foi excluído.")

    def _trocar(self):
        ids = self._selecionados()
        item = self.agenda.obter(ids[0]) if len(ids) == 1 else None
        if not item or item.situacao != ag.AGENDADO:
            self.avisar("Selecione um único item com situação \"agendado\".")
            return
        try:
            videos = rodizio.listar_videos(self.config.pasta_videos, item.terco, item.data)
        except rodizio.ErroRodizio as erro:
            self.avisar(str(erro))
            return
        janela = tk.Toplevel(self.raiz)
        janela.title("Trocar gravação")
        janela.transient(self.raiz)
        janela.bind("<Escape>", lambda _: janela.destroy())
        ttk.Label(janela, text=f"{rodizio.NOMES[item.terco]} {item.misterio}, {item.data:%d/%m/%Y}",
                  padding=self._p(14)).pack()
        opcoes = tk.Listbox(janela, width=50, height=min(12, len(videos)), relief="solid", bd=1,
                            highlightthickness=1, highlightcolor=tema.VINHO, activestyle="none",
                            selectbackground=tema.VINHO, selectforeground=tema.BRANCO)
        opcoes.pack(padx=self._p(16))
        for numero, video in enumerate(videos):
            opcoes.insert("end", video.caminho.name)
            if video.relativo == item.gravacao:
                opcoes.selection_set(numero)

        def usar():
            escolha = opcoes.curselection()
            if not escolha:
                return
            trocou = self.agenda.trocar(item.id, videos[escolha[0]].relativo)
            janela.destroy()
            self._preencher()
            if not trocou:
                self.avisar("O item mudou de situação e não foi alterado.")

        opcoes.bind("<Double-1>", lambda _: usar())
        opcoes.bind("<Return>", lambda _: usar())
        ttk.Button(janela, text="Usar esta gravação", command=usar).pack(pady=self._p(14))
        janela.wait_visibility()
        janela.grab_set()
        opcoes.focus_set()

    def _detalhes(self):
        ids = self._selecionados()
        item = self.agenda.obter(ids[0]) if ids else None
        if item:
            preparos = self.agenda.preparos()
            texto = texto_do_preparo(item, preparos)
            self.avisar(f"Gravação: {item.gravacao or '(nenhuma)'}\nPreparo: {texto or '-'}\n"
                        f"Situação: {item.situacao}\nMotivo: {item.motivo or '-'}", "Detalhes")

    def _parar(self):
        if dialogo(self.raiz, "Parar transmissão",
                   "Interromper AGORA a transmissão no YouTube e no Facebook?\n"
                   "Ela não será retomada.", confirmar=True):
            if any(i.situacao == ag.TRANSMITINDO for i in self.agenda.listar()):
                self.motor.parar_transmissao()
            else:
                self.avisar("Não há transmissão no ar.")

    def _confirmar_atrasado(self):
        """Ao abrir dentro da tolerância, uma live pública só começa com autorização."""
        try:
            agora = datetime.now()
            item = next((i for i in self.agenda.listar()
                         if i.situacao == ag.AGENDADO and i.id not in self.motor.confirmados
                         and i.momento < self.motor.aberto_em
                         and timedelta(0) <= agora - i.momento <= rodizio.TOLERANCIA), None)
            if not item:
                return
            minutos = int((agora - item.momento).total_seconds() // 60)
            if dialogo(self.raiz, "Terço atrasado",
                       f"O {rodizio.NOMES[item.terco]} das {item.hora:%H:%M} está {minutos} min "
                       "atrasado.\n\nTransmitir AGORA, ao vivo, no YouTube e no Facebook?",
                       confirmar=True):
                self.motor.confirmar(item.id)
                if datetime.now() - item.momento > rodizio.TOLERANCIA:
                    self.avisar("A tolerância de 10 minutos acabou; o terço não será "
                                "transmitido.")
            else:
                self.agenda.perder(item.id, transmissor.PERDIDO_SEM_CONFIRMACAO)
        finally:  # um erro aqui não pode impedir a próxima pergunta
            self.perguntando = False

    # -- fechamento ----------------------------------------------------------------

    def _fechar(self):
        if self.fechando:
            return
        texto = "\n\n".join(filter(None, (aviso_ao_fechar(self.agenda.listar(), datetime.now()),
                                           self.aba_youtube.aviso_ao_fechar())))
        if texto and not texto.endswith("?"):
            texto += "\n\nFechar mesmo assim?"
        if texto and not dialogo(self.raiz, "Fechar o programa", texto, confirmar=True):
            return
        self.fechando = True
        self.aba_youtube.encerrar()
        self.motor.fechar()
        self.estado.configure(text="Encerrando, aguarde...")
        self.parar.configure(state="disabled")
        self._esperar_motor(datetime.now() + timedelta(seconds=ESPERA_FECHAR))

    def _esperar_motor(self, prazo):
        if (self.motor.aguardar(0) and self.aba_youtube.parado()) or datetime.now() > prazo:
            self.raiz.destroy()
        else:
            self.raiz.after(200, self._esperar_motor, prazo)

    def _fim_de_sessao(self):
        """Síncrono: ao retornar, o Windows pode matar o programa.

        O programa continua aberto, caso a saída do Windows seja cancelada.
        Uma publicação no YouTube não é esperada: o Windows dá pouco tempo.
        """
        if not self._algo_aberto():
            return
        self.motor.parar_transmissao("O Windows encerrou a sessão durante a transmissão",
                                     urgente=True)
        fim = time.monotonic() + ESPERA_FIM_DE_SESSAO
        while time.monotonic() < fim and self._algo_aberto():
            time.sleep(0.2)

    def _algo_aberto(self):
        """Envio no ar ou live do Facebook ainda não encerrada."""
        return (any(i.situacao == ag.TRANSMITINDO for i in self.agenda.listar())
                or bool(self.agenda.lives_abertas()))

    # -- atualização -------------------------------------------------------------

    def _preencher(self):
        preparos = self.agenda.preparos()
        itens = self.agenda.listar()
        atuais = {str(i.id) for i in itens}
        for antigo in set(self.lista.get_children()) - atuais:
            self.lista.delete(antigo)
        # Atualiza no lugar para não perder a seleção nem a rolagem.
        for posicao, item in enumerate(itens):
            chave = str(item.id)
            valores = linha_do_item(item, preparos)
            if self.lista.exists(chave):
                self.lista.item(chave, values=valores, tags=(item.situacao,))
                self.lista.move(chave, "", posicao)
            else:
                self.lista.insert("", posicao, iid=chave, values=valores, tags=(item.situacao,))
        if itens:
            self.vazia.place_forget()
        else:
            self.vazia.place(relx=0.5, rely=0.55, anchor="center")
        return itens

    def _mostrar_destaque(self, itens, agora):
        no_ar = next((i for i in itens if i.situacao == ag.TRANSMITINDO), None)
        # Sem contagem se o terço não vai entrar: OBS aberto ou transmissor com falha.
        liberado = self.motor.ativo and self.motor.obs is False
        entrando = item_entrando(itens, agora) if liberado else None
        final = self._recem_terminado(itens, no_ar, agora)
        if no_ar:
            self._mostrar_no_ar(no_ar, agora)
        elif entrando:
            self._mostrar_cartao_escuro(entrando, agora, "● PREPARE-SE",
                                        contagem=contagem_de_entrada(entrando, agora))
        elif final:
            selo, detalhe = resultado_final(final)
            self._mostrar_cartao_escuro(final, agora, selo, detalhe=detalhe)
        else:
            self._mostrar_proximo(itens, agora)
        aviso = aviso_do_obs(self.motor.obs, bool(no_ar))
        if not no_ar and self.agenda.lives_abertas():
            aviso = "\n".join(filter(None, (AVISO_LIVE_ABERTA, aviso)))
        if aviso:
            self.faixa_obs.configure(text=f"⚠  {aviso}")
            self.faixa_obs.pack(fill="x", side="bottom")
        else:
            self.faixa_obs.pack_forget()

    def _recem_terminado(self, itens, no_ar, agora):
        """O item que saiu do ar há poucos segundos; None se não houver."""
        if no_ar:
            self.ultimo_no_ar, self.terminou_em = no_ar.id, None
            return None
        item = next((i for i in itens if i.id == self.ultimo_no_ar), None)
        if item and self.terminou_em is None:
            self.terminou_em = agora
        # Arredonda porque a tela não atualiza exatamente a cada segundo.
        if not item or not (
                0 <= round((agora - self.terminou_em).total_seconds()) < AVISO_FINAL):
            self.ultimo_no_ar = None
            return None
        return item

    def _mostrar_no_ar(self, item, agora):
        conectado, decorrido, destinos, restante = (
            getattr(self.motor, "situacao", None) or (False, 0, {}, None))
        detalhe = "      ".join(
            f"{nome}: {destinos.get(nome, 'sem envio') if destinos else 'preparando'}"
            for nome in ("YouTube", "Facebook"))
        self._mostrar_cartao_escuro(
            item, agora, "● NO AR" if conectado else "● CONECTANDO",
            tempo=relogio_decorrido(decorrido) if conectado else "", detalhe=detalhe,
            contagem=contagem_do_fim(restante if conectado else None), parar=True)

    def _mostrar_cartao_escuro(self, item, agora, selo, tempo="", detalhe="",
                               contagem=("", ""), parar=False):
        """Cartão azul-marinho: contagem de entrada, NO AR e resultado."""
        self._trocar_cartao(self.cartao_no_ar, self.cartao_proximo)
        self.no_ar_selo.configure(text=selo)
        self.no_ar_tempo.configure(text=tempo)
        self.no_ar_rotulo.configure(text=contagem[0])
        self.no_ar_contagem.configure(text=contagem[1])
        titulo = cartao_do_proximo(item, agora)[0]
        self.no_ar_titulo.configure(text=f"{titulo}  ·  {Path(item.gravacao).name}")
        self.no_ar_destinos.configure(text=detalhe)
        if parar:
            self.parar.pack(side="right", before=self.no_ar_direita)
        else:
            self.parar.pack_forget()

    def _mostrar_proximo(self, itens, agora):
        self._trocar_cartao(self.cartao_proximo, self.cartao_no_ar)
        titulo, detalhe, contagem = cartao_do_proximo(proximo_item(itens, agora), agora)
        self.proximo_titulo.configure(text=titulo)
        self.proximo_detalhe.configure(text=detalhe)
        self.proximo_contagem.configure(text=contagem)
        self.proximo_rotulo.configure(text="começa em" if contagem else "")

    def _trocar_cartao(self, mostrar, esconder):
        esconder.pack_forget()
        mostrar.pack(fill="x", before=self.faixa_obs if self.faixa_obs.winfo_manager() else None)

    def _atualizar(self):
        if self.fechando:
            return
        agora = datetime.now()
        # Continua mesmo com diálogo aberto; acerta na virada do segundo, para o relógio não pular.
        self.raiz.after(ATUALIZAR_MS - agora.microsecond // 1000, self._atualizar)
        try:
            hora, data = texto_do_relogio(agora)
            self.hora.configure(text=hora)
            self.data.configure(text=data)
            itens = self._preencher()
            no_ar = any(i.situacao == ag.TRANSMITINDO for i in itens)
            if not self.motor.ativo:
                self.estado.configure(text="⚠  Transmissor com falha: feche e abra o programa")
            elif no_ar:
                self.estado.configure(text="Transmitindo")
            else:
                self.estado.configure(text="Ativo · mantenha o programa aberto")
            self._mostrar_destaque(itens, agora)
            self.parar.configure(state="normal" if no_ar else "disabled")
            if not self.perguntando:
                self.perguntando = True
                self.raiz.after_idle(self._confirmar_atrasado)
            if not self.resultados.empty():
                self.testar.state(["!disabled"])
                self.avisar("\n".join(self.resultados.get()), "Resultado")
        except Exception:  # a atualização periódica não pode parar
            logging.exception("Falha ao atualizar a tela")


def main():
    pasta = configuracao.pasta_dados()
    tema.preparar_processo()
    raiz = tk.Tk()
    instancia = trava.Trava(pasta / "programa.lock")
    if not instancia.adquirir():
        tema.aplicar(raiz)
        raiz.title(NOME)
        dialogo(raiz, "Aviso", "O programa já está aberto. Procure-o na barra de tarefas.")
        return 0
    registro.configurar(configuracao.arquivo_log())
    if not processos.proteger_contra_orfaos():
        logging.warning("Não consegui criar o Job Object; um ffmpeg pode sobrar se eu cair")
    banco = pasta / "agenda.db"
    agenda = ag.Agenda(banco)
    motor = transmissor.Motor(banco)
    motor.iniciar()
    logging.info("Programa aberto")
    try:
        Painel(raiz, agenda, motor)
        raiz.mainloop()
    finally:
        motor.fechar()
        motor.aguardar(10)
        agenda.fechar()
        instancia.liberar()
        logging.info("Programa fechado")
    return 0


if __name__ == "__main__":
    sys.exit(main())
