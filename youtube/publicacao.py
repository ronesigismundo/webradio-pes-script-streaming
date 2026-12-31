"""Publicação sequencial e organização de playlists, sem tela.

Portado de `js/ui-publicacao.js` e `js/ui-organizar.js`. Roda numa thread; a tela recebe os
avisos por um objeto `Eventos`.
"""
import base64
from dataclasses import dataclass, field
from typing import Protocol

from youtube import regras
from youtube.api import ErroYouTube
from youtube.login import ErroLogin, SessaoExpirada

INTERVALO_ENTRE_CHAMADAS = 0.6
REGIAO_CATEGORIAS = "BR"
TENTATIVAS_DE_LEITURA = 4
ESPERA_ENTRE_LEITURAS = 2.0

PENDENTE, PUBLICANDO, OK, JA_EXISTE = "pendente", "publicando", "ok", "ja_existe"
FALHOU, MINIATURA_FALHOU, PLAYLIST_FALHOU = "falhou", "miniatura_falhou", "playlist_falhou"
FALHAS = (FALHOU, MINIATURA_FALHOU, PLAYLIST_FALHOU)
ROTULOS = {
    PENDENTE: "Pendente", PUBLICANDO: "Publicando...", OK: "Criada", JA_EXISTE: "Já existe",
    FALHOU: "Falhou", MINIATURA_FALHOU: "Criada, miniatura falhou",
    PLAYLIST_FALHOU: "Criada, playlist falhou",
}


class Cancelado(Exception):
    """O programa está sendo fechado."""


class Eventos(Protocol):
    """O que a publicação precisa da tela. Chamado a partir da thread de trabalho."""

    def log(self, texto: str, tipo: str = "info") -> None: ...
    def mudou(self, live: "Live") -> None: ...
    def progresso(self, feitos: int, total: int) -> None: ...
    def confirmar(self, pergunta: str) -> bool: ...
    def aguardar_login(self) -> None: ...
    def pausa(self, segundos: float) -> None:
        """Espera e levanta `Cancelado` se o programa estiver fechando."""


@dataclass(eq=False)
class Programa:
    """Um modelo carregado, com o período e a chave desta rodada."""

    arquivo: str
    modelo: dict
    data_inicial: str = ""
    data_final: str = ""
    dias: set = field(default_factory=set)
    horario: str = ""
    stream_id: str = ""


@dataclass(eq=False)
class ItemPlaylist:
    nome: str
    ok: bool = False
    erro: str = ""


@dataclass(eq=False)
class Live:
    """Uma linha da prévia."""

    programa: Programa
    data: str
    hora: str
    titulo: str = ""
    titulo_editado: bool = False
    selecionada: bool = True
    status: str = PENDENTE
    mensagem: str = ""
    broadcast_id: str = ""
    vinculada: bool = False
    miniatura_ok: bool = False
    playlists: list[ItemPlaylist] | None = None

    def resolver_titulo(self):
        return regras.resolver_placeholders(self.programa.modelo["tituloTemplate"],
                                            self.programa.modelo["nome"], self.data, self.hora)

    def mudar_hora(self, hora):
        self.hora = hora
        if not self.titulo_editado:
            self.titulo = self.resolver_titulo()

    @property
    def rotulo(self):
        return f"{regras.formatar_data_br(self.data)} {self.hora} - {self.titulo}"

    def erros(self, agora=None):
        return regras.validar_live(self.titulo, self.data, self.hora,
                                   self.programa.modelo["descricao"], agora)

    def playlists_pendentes(self):
        return [p for p in self.playlists or [] if not p.ok]


def texto_da_situacao(live, agora=None):
    """Texto da coluna "Situação" da prévia."""
    if live.status == PENDENTE:
        erros = live.erros(agora)
        return " ".join(erros) if erros else ROTULOS[PENDENTE]
    rotulo = ROTULOS[live.status]
    return f"{rotulo}: {live.mensagem}" if live.mensagem else rotulo


def gerar_lives(programas):
    """(lives em ordem de data, problemas). Com problemas, a lista vem vazia."""
    lives, problemas = [], []
    for programa in programas:
        periodo = (programa.data_inicial, programa.data_final, programa.dias, programa.horario)
        erros = regras.validar_periodo(*periodo)
        if erros:
            problemas.append(f"{programa.modelo['nome']}: {' '.join(erros)}")
            continue
        for data, hora in regras.gerar_grade(*periodo):
            live = Live(programa, data, hora)
            live.titulo = live.resolver_titulo()
            lives.append(live)
    if problemas:
        return [], problemas
    return sorted(lives, key=lambda item: (item.data, item.hora)), []


def associar_streams(programas, streams):
    """Mantém a chave escolhida se ainda existir; senão usa a indicada no modelo."""
    ids = {s["id"] for s in streams}
    for programa in programas:
        if programa.stream_id not in ids:
            stream, _ = regras.encontrar_stream(programa.modelo["nomeStream"], streams)
            programa.stream_id = stream["id"] if stream else ""


def aviso_do_stream(programa, streams):
    """Por que a chave do modelo não foi selecionada; vazio se não houver problema."""
    if programa.stream_id:
        return ""
    nome = programa.modelo["nomeStream"]
    if not nome:
        return "Este modelo não define uma chave. Escolha uma."
    if regras.encontrar_stream(nome, streams)[1]:
        return f'Há mais de uma chave chamada "{nome}" no canal. Escolha uma.'
    return f'A chave "{nome}", definida no modelo, não existe no canal. Escolha outra.'


def validar_antes(alvos, agora=None):
    """Erros que impedem a publicação."""
    erros = []
    sem_chave = dict.fromkeys(item.programa for item in alvos
                              if not item.vinculada and not item.programa.stream_id)
    erros += [f"{p.modelo['nome']}: escolha a chave de transmissão (etapa 1)."
              for p in sem_chave]
    if not alvos:
        erros.append("Nenhuma live selecionada para publicar.")
    for live in alvos:
        if not live.broadcast_id:  # já criada: só falta concluir etapas
            erros += [f"{live.rotulo}: {erro}" for erro in live.erros(agora)]
    return erros


def pendentes_selecionadas(live):
    return live.selecionada and live.status in (PENDENTE, *FALHAS)


def com_playlist_pendente(live):
    return bool(live.broadcast_id) and bool(live.playlists_pendentes())


def resumo(lives):
    conta = {s: sum(item.status == s for item in lives) for s in ROTULOS}
    return (f"Concluído: {conta[OK]} criada(s), {conta[JA_EXISTE]} já existia(m), "
            f"{conta[MINIATURA_FALHOU]} com miniatura falha, {conta[PLAYLIST_FALHOU]} com "
            f"playlist falha, {conta[FALHOU]} com falha.")


class _ComLogin:
    """Chamadas que esperam um novo login quando a sessão expira."""

    def __init__(self, cliente, eventos):
        self.cliente = cliente
        self.eventos = eventos

    def chamar(self, operacao, *argumentos):
        while True:
            self.eventos.pausa(0)
            try:
                resultado = operacao(*argumentos)
            except SessaoExpirada:
                self.eventos.log("Sessão expirada. Aguardando novo login para continuar...",
                                 "aviso")
                self.eventos.aguardar_login()
                self.eventos.log("Sessão renovada. Continuando.", "ok")
                continue
            self.eventos.pausa(INTERVALO_ENTRE_CHAMADAS)
            return resultado


class Publicador(_ComLogin):
    """Duplicadas, criação, vínculo com a chave, miniatura e playlists."""

    def __init__(self, cliente, eventos):
        super().__init__(cliente, eventos)
        self.playlists_do_canal = []
        # playlist -> itens da última leitura; None se ela não aceitar posição.
        self.itens_por_playlist = {}

    def executar(self, lives, alvos, etapa=""):
        """Publica `alvos`. `etapa`: "" (tudo), "miniatura" ou "playlists".

        Devolve (mensagem, tipo) do resultado.
        """
        self.itens_por_playlist = {}
        self.eventos.progresso(0, len(alvos))
        try:
            if etapa != "miniatura" and not self._preparar_playlists(alvos):
                return "Publicação cancelada por causa das playlists.", "aviso"
            if not etapa:
                if not self._conferir_categorias(alvos):
                    return "Publicação cancelada por causa da categoria.", "aviso"
                self._marcar_duplicadas(alvos)
            for feitos, live in enumerate(alvos, 1):
                if live.status != JA_EXISTE:
                    if etapa == "miniatura":
                        self._finalizar(live, playlists=False)
                    elif etapa == "playlists":
                        self._finalizar(live, miniatura=False)
                    else:
                        self._processar(live)
                self.eventos.progresso(feitos, len(alvos))
        except (ErroYouTube, ErroLogin) as erro:
            for live in alvos:
                if live.status == PUBLICANDO:
                    self._definir(live, FALHOU, str(erro))
            texto = f"Publicação interrompida: {erro}"
            self.eventos.log(texto, "erro")
            return texto, "erro"
        texto = resumo(lives)
        tipo = "aviso" if any(item.status in FALHAS for item in lives) else "ok"
        self.eventos.log(texto, tipo)
        return texto, tipo

    def _definir(self, live, status, mensagem=""):
        live.status, live.mensagem = status, mensagem
        self.eventos.mudou(live)

    def _preparar_playlists(self, alvos):
        """Carrega as playlists do canal; pergunta se algum nome não existir."""
        nomes = list({regras.normalizar_nome(n): n for item in alvos
                      for n in item.programa.modelo["playlists"]}.values())
        if not nomes:
            return True
        self.eventos.log("Carregando as playlists do canal...")
        self.playlists_do_canal = self.chamar(self.cliente.listar_playlists)
        titulos = [p["snippet"]["title"] for p in self.playlists_do_canal if p.get("snippet")]
        self.eventos.log(f"{len(titulos)} playlist(s) retornada(s) pelo canal: "
                         f"{' | '.join(titulos) or '(nenhuma)'}")
        ausentes = [n for n in nomes
                    if not regras.encontrar_playlist(n, self.playlists_do_canal)]
        if not ausentes:
            return True
        aviso = f"Playlists não encontradas no canal: {', '.join(ausentes)}."
        self.eventos.log(aviso, "aviso")
        return self.eventos.confirmar(
            f"{aviso}\n\nAs lives serão criadas, mas ficarão marcadas como \"playlist falhou\" "
            "para essas playlists (você pode criá-las e reenviar só essa etapa).\n\n"
            "Deseja continuar?")

    def _conferir_categorias(self, alvos):
        """As categorias usadas existem e são atribuíveis? Se não, pergunta."""
        categorias = {c["id"]: c.get("snippet") or {} for c in
                      self.chamar(self.cliente.listar_categorias, REGIAO_CATEGORIAS)}
        usadas = list(dict.fromkeys(item.programa.modelo["categoriaId"] for item in alvos))
        self.eventos.log(f"{len(categorias)} categoria(s) retornada(s) para "
                         f"{REGIAO_CATEGORIAS}. Categorias usadas nos modelos: "
                         f"{', '.join(usadas)}.")
        for numero in usadas:
            dados = categorias.get(numero)
            self.eventos.log(f"Categoria {numero}: \"{dados.get('title')}\", atribuível: "
                             f"{'sim' if dados.get('assignable') else 'não'}." if dados
                             else f"Categoria {numero} não veio na lista.")
        invalidas = [n for n in usadas if not categorias.get(n, {}).get("assignable")]
        if not invalidas:
            return True
        aviso = (f"A categoria {', '.join(invalidas)} não existe ou não é atribuível na "
                 f"região {REGIAO_CATEGORIAS}.")
        self.eventos.log(aviso, "aviso")
        return self.eventos.confirmar(f"{aviso}\n\nDeseja continuar mesmo assim?")

    def _marcar_duplicadas(self, alvos):
        pendentes = [item for item in alvos if not item.broadcast_id]
        if not pendentes:
            return
        self.eventos.log("Consultando lives já agendadas para evitar duplicatas...")
        existentes = self.chamar(self.cliente.listar_broadcasts_agendados)
        chaves = {regras.chave_live(b["snippet"].get("title", ""),
                                    b["snippet"].get("scheduledStartTime"))
                  for b in existentes if b.get("snippet")}
        for live in pendentes:
            iso = regras.para_utc_iso(live.data, live.hora)
            if regras.chave_live(live.titulo, iso) in chaves:
                self._definir(live, JA_EXISTE, "mesmo título e horário de uma live agendada")
                self.eventos.log(f"Ignorada (já existe): {live.rotulo}", "aviso")

    def _processar(self, live):
        self._definir(live, PUBLICANDO)
        try:
            if not live.broadcast_id:
                resposta = self.chamar(
                    self.cliente.inserir_broadcast, live.titulo.strip(),
                    regras.para_utc_iso(live.data, live.hora), live.programa.modelo)
                live.broadcast_id = resposta["id"]
                self.eventos.log(f"Live criada ({live.broadcast_id}): {live.rotulo}", "ok")
            if not live.vinculada:
                self.chamar(self.cliente.vincular_stream, live.broadcast_id,
                            live.programa.stream_id)
                live.vinculada = True
                self.eventos.log(f"Stream vinculado: {live.rotulo}", "ok")
        except ErroYouTube as erro:
            parcial = (f" (a live {live.broadcast_id} já foi criada; a retentativa continua "
                       "da etapa pendente)") if live.broadcast_id else ""
            self._definir(live, FALHOU, str(erro))
            self.eventos.log(f"Falha em {live.rotulo}: {erro}{parcial}", "erro")
            return
        self._finalizar(live)

    def _finalizar(self, live, miniatura=True, playlists=True):
        """Miniatura e/ou playlists, e a situação resultante."""
        erro_miniatura = ""
        if miniatura and not live.miniatura_ok:
            imagem = live.programa.modelo["miniatura"]
            try:
                if imagem:
                    self.chamar(self.cliente.definir_miniatura, live.broadcast_id,
                                base64.b64decode(imagem["dadosBase64"]), imagem["mimeType"])
                    self.eventos.log(f"Miniatura enviada: {live.rotulo}", "ok")
                live.miniatura_ok = True
            except (ErroYouTube, ValueError) as erro:
                erro_miniatura = str(erro)
                self.eventos.log(f"Live criada, mas a miniatura falhou em {live.rotulo}: "
                                 f"{erro}", "erro")
        if playlists:
            self._enviar_playlists(live)
        detalhes = "; ".join(f"{p.nome} ({p.erro})" for p in live.playlists_pendentes())
        if not live.miniatura_ok:
            partes = (erro_miniatura, detalhes and f"playlists: {detalhes}")
            self._definir(live, MINIATURA_FALHOU, " | ".join(filter(None, partes)))
        elif live.playlists_pendentes():
            self._definir(live, PLAYLIST_FALHOU, detalhes)
        else:
            self._definir(live, OK)

    def _enviar_playlists(self, live):
        if live.playlists is None:
            live.playlists = [ItemPlaylist(n) for n in live.programa.modelo["playlists"]]
        cronologicas = live.programa.modelo["playlistsCronologicas"]
        for item in live.playlists_pendentes():
            playlist = regras.encontrar_playlist(item.nome, self.playlists_do_canal)
            try:
                if not playlist:
                    raise ErroYouTube(motivo="playlistNotFound")
                if regras.contem_playlist(cronologicas, item.nome):
                    self._adicionar_em_ordem(live, playlist)
                else:
                    self.chamar(self.cliente.adicionar_a_playlist, playlist["id"],
                                live.broadcast_id)
                item.ok, item.erro = True, ""
                self.eventos.log(f"Adicionada à playlist \"{item.nome}\": {live.rotulo}", "ok")
            except ErroYouTube as erro:
                item.erro = str(erro)
                self.eventos.log(f"Playlist \"{item.nome}\" falhou em {live.rotulo}: {erro}",
                                 "erro")

    def _adicionar_em_ordem(self, live, playlist):
        """Insere na posição da data e hora e confere o resultado."""
        lista = playlist["id"]
        if lista not in self.itens_por_playlist:
            self.itens_por_playlist[lista] = self.chamar(
                self.cliente.listar_itens_com_horario, lista)
        itens = self.itens_por_playlist[lista]
        if itens is None:
            self.chamar(self.cliente.adicionar_a_playlist, lista, live.broadcast_id)
            return
        inicio = regras.para_utc_iso(live.data, live.hora)
        try:
            self.chamar(self.cliente.adicionar_a_playlist, lista, live.broadcast_id,
                        regras.posicao_cronologica(itens, inicio))
        except ErroYouTube as erro:
            if erro.motivo != "manualSortRequired":
                raise
            self.eventos.log(f"A playlist \"{playlist['snippet']['title']}\" não está com "
                             "ordenação manual; as lives serão adicionadas sem ordenar.",
                             "aviso")
            self.itens_por_playlist[lista] = None
            self.chamar(self.cliente.adicionar_a_playlist, lista, live.broadcast_id)
            return
        self._conferir_posicao(live, playlist, inicio)

    def _ler_ate_conter(self, lista, video_id):
        for tentativa in range(TENTATIVAS_DE_LEITURA):
            itens = self.chamar(self.cliente.listar_itens_com_horario, lista)
            if any(i["videoId"] == video_id for i in itens):
                return itens
            if tentativa < TENTATIVAS_DE_LEITURA - 1:
                self.eventos.pausa(ESPERA_ENTRE_LEITURAS)
        raise ErroYouTube(detalhe="o YouTube ainda não mostra a live na playlist")

    def _conferir_posicao(self, live, playlist, inicio):
        """Move a live se o YouTube não respeitou a posição pedida."""
        lista, titulo = playlist["id"], playlist["snippet"]["title"]
        try:
            itens = self._ler_ate_conter(lista, live.broadcast_id)
            atual = next(i for i, item in enumerate(itens)
                         if item["videoId"] == live.broadcast_id)
            item = itens.pop(atual)
            correta = regras.posicao_cronologica(itens, inicio)
            if atual != correta:
                self.chamar(self.cliente.mover_item_da_playlist, item["id"], lista,
                            item["videoId"], correta)
                self.eventos.log(f"Em \"{titulo}\", o YouTube colocou a live na posição "
                                 f"{atual + 1}; movida para a {correta + 1}.")
            itens.insert(correta, {**item, "inicioISO": inicio})
            self.itens_por_playlist[lista] = itens
        except (ErroYouTube, ErroLogin) as erro:
            # A live já está na playlist: falhar aqui não pode levar a uma nova inserção.
            self.itens_por_playlist.pop(lista, None)
            self.eventos.log(f"Live adicionada a \"{titulo}\", mas a posição não foi "
                             f"confirmada: {erro} Se precisar, use \"Organizar playlist\".",
                             "aviso")


@dataclass
class Analise:
    """Ordem proposta para uma playlist."""

    playlist_id: str
    itens: list
    ordenados: list
    movimentos: list


class Organizador(_ComLogin):
    """Põe uma playlist em ordem cronológica movendo o mínimo de itens."""

    def analisar(self, playlist_id):
        itens = self.chamar(self.cliente.listar_itens_com_horario, playlist_id)
        return Analise(playlist_id, itens, *regras.planejar_ordem_cronologica(itens))

    def aplicar(self, analise, avisar):
        """(análise a exibir ou None, mensagem, tipo). `avisar(texto)` informa o andamento."""
        avisar("Conferindo se a playlist mudou...")
        nova = self.analisar(analise.playlist_id)
        if [i["id"] for i in nova.itens] != [i["id"] for i in analise.itens]:
            return (nova, "A playlist mudou desde a análise. Confira a nova prévia e aplique "
                    "de novo.", "aviso")
        total = len(nova.movimentos)
        for feitos, (item, posicao) in enumerate(nova.movimentos):
            avisar(f"Movendo {feitos + 1} de {total}... não feche o programa.")
            try:
                self.chamar(self.cliente.mover_item_da_playlist, item["id"],
                            nova.playlist_id, item["videoId"], posicao)
            except (ErroYouTube, ErroLogin) as erro:
                return (None, f"Interrompido após {feitos} de {total} movimento(s): {erro} "
                        "Analise de novo para continuar.", "erro")
        avisar(f"{total} movimento(s) aplicado(s). Conferindo o resultado...")
        final = self.analisar(nova.playlist_id)
        if final.movimentos:
            return (None, f"{total} movimento(s) aplicado(s), mas o YouTube ainda não mostra "
                    "a ordem esperada. Aguarde um pouco e analise de novo.", "aviso")
        return final, f"Playlist em ordem cronológica: {total} movimento(s) aplicado(s).", "ok"
