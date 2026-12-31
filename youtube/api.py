"""Cliente da YouTube Data API v3, portado do `js/youtube-client.js` da extensão."""
import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

import registro
from youtube.login import SessaoExpirada

BASE = "https://www.googleapis.com/youtube/v3"
BASE_UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
TEMPO_LIMITE = 30
TEMPO_LIMITE_ENVIO = 120
VIDEOS_POR_CONSULTA = 50

MENSAGENS = {
    "manualSortRequired": "A playlist não está com ordenação manual. No YouTube Studio, mude "
                          "a ordem dela para Manual.",
    "liveStreamingNotEnabled": "O canal não está habilitado para transmissões ao vivo. Ative "
                               "em studio.youtube.com (pode levar até 24h).",
    "userBroadcastsExceedLimit": "Limite de transmissões agendadas do canal atingido. Remova "
                                 "ou conclua lives antigas.",
    "invalidScheduledStartTime": "Horário de início inválido (precisa estar no futuro e "
                                 "dentro do limite aceito pelo YouTube).",
    "quotaExceeded": "Cota diária da API do YouTube esgotada. Tente novamente amanhã (a cota "
                     "é renovada à meia-noite, horário do Pacífico).",
    "forbidden": "Acesso negado. Verifique se a conta logada é a dona do canal e se o canal "
                 "está habilitado para lives.",
    "uploadRateLimitExceeded": "Muitos envios em pouco tempo. Aguarde alguns minutos e tente "
                               "de novo.",
    "rateLimitExceeded": "Muitas requisições em pouco tempo. Aguarde um pouco e tente de novo.",
    "invalidImage": "A imagem da miniatura é inválida (use JPEG ou PNG de até 2 MB).",
    "mediaBodyRequired": "O corpo da miniatura está vazio.",
    "badRequest": "Requisição inválida. Verifique título, descrição e demais campos.",
    "insufficientPermissions": "Permissões insuficientes. Entre de novo e marque a permissão "
                               "do YouTube.",
    "liveBroadcastNotFound": "Transmissão não encontrada.",
    "liveStreamNotFound": "Stream (chave de transmissão) não encontrado.",
    "playlistNotFound": "Playlist não encontrada no canal.",
    "playlistForbidden": "Sem permissão para acessar as playlists. Entre novamente e "
                         "autorize o acesso ao YouTube.",
    "playlistItemsNotAccessible": "Sem permissão para adicionar vídeos a esta playlist.",
    "playlistContainsMaximumNumberOfVideos": "A playlist atingiu o limite de vídeos.",
    "playlistOperationUnsupported": "Não é possível adicionar vídeos a esta playlist.",
    "videoAlreadyInPlaylist": "O vídeo já está nesta playlist.",
    "videoAlreadyInAnotherSeriesPlaylist": "O vídeo já está em outra playlist de série.",
    "videoNotFound": "Vídeo não encontrado (a live pode não aceitar playlist ainda).",
    "rede": "Falha de rede. Verifique a conexão e tente de novo.",
    "accessNotConfigured": "A YouTube Data API v3 não está ativada no projeto do Google Cloud.",
}


class ErroYouTube(Exception):
    """Falha da API, com mensagem amigável e sem segredos."""

    def __init__(self, status=0, motivo="", detalhe=""):
        detalhe = registro.ocultar(str(detalhe))
        sufixo = f": {detalhe}" if detalhe else "."
        codigo = f"HTTP {status}{', ' + motivo if motivo else ''}"
        super().__init__(MENSAGENS.get(motivo) or f"Erro da API ({codigo}){sufixo}")
        self.status = status
        self.motivo = motivo


class ClienteYouTube:
    """Chamadas usadas pelo programa; `sessao` fornece o token (`token`, `invalidar`)."""

    def __init__(self, sessao, abrir=None):
        self.sessao = sessao
        self._abrir = abrir

    def _requisitar(self, metodo, url, consulta=None, corpo_json=None, corpo_bruto=None,
                    tipo="", limite=TEMPO_LIMITE):
        if consulta:
            url += "?" + urllib.parse.urlencode(consulta)
        corpo = corpo_bruto
        if corpo_json is not None:
            corpo, tipo = json.dumps(corpo_json).encode(), "application/json"
        for tentativa in (1, 2):  # um 401 é repetido uma vez, com um token novo
            requisicao = urllib.request.Request(url, data=corpo, method=metodo)
            requisicao.add_header("Authorization", f"Bearer {self.sessao.token()}")
            if tipo:
                requisicao.add_header("Content-Type", tipo)
            elif metodo == "POST":
                requisicao.add_header("Content-Length", "0")
            try:
                with (self._abrir or urllib.request.urlopen)(requisicao,
                                                             timeout=limite) as resposta:
                    texto = resposta.read()
                return json.loads(texto) if texto else {}
            except urllib.error.HTTPError as erro:
                if erro.code != 401:
                    raise self._erro_da_api(erro) from None
                self.sessao.invalidar()
            except (OSError, http.client.HTTPException):
                raise ErroYouTube(motivo="rede") from None
            except ValueError:
                raise ErroYouTube(detalhe="o YouTube devolveu uma resposta inválida") from None
        raise SessaoExpirada("Sessão expirada ou não autorizada. Entre novamente com o Google.")

    @staticmethod
    def _erro_da_api(erro):
        motivo = detalhe = ""
        try:
            corpo = json.loads(erro.read())["error"]
            detalhe = corpo.get("message", "")
            motivo = corpo["errors"][0].get("reason", "")
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            pass
        return ErroYouTube(erro.code, motivo, detalhe)

    def _todas_as_paginas(self, recurso, **consulta):
        itens, pagina = [], ""
        while True:
            parametros = {**consulta, "maxResults": "50"}
            if pagina:
                parametros["pageToken"] = pagina
            dados = self._requisitar("GET", f"{BASE}/{recurso}", parametros)
            itens += dados.get("items", [])
            pagina = dados.get("nextPageToken")
            if not pagina:
                return itens

    def listar_streams(self):
        """Chaves do canal, sem o código secreto, que a API devolve junto."""
        streams = []
        for item in self._todas_as_paginas("liveStreams", part="id,snippet,cdn,status",
                                           mine="true"):
            cdn = item.get("cdn") or {}
            registro.proteger((cdn.get("ingestionInfo") or {}).get("streamName"))
            streams.append({
                "id": item.get("id"),
                "snippet": {"title": (item.get("snippet") or {}).get("title", "")},
                "cdn": {k: cdn[k] for k in ("resolution", "frameRate") if k in cdn},
                "status": {"streamStatus": (item.get("status") or {}).get("streamStatus", "")}})
        return streams

    def listar_broadcasts_agendados(self):
        return self._todas_as_paginas("liveBroadcasts", part="id,snippet",
                                      broadcastStatus="upcoming")

    def listar_playlists(self):
        return self._todas_as_paginas("playlists", part="snippet", mine="true")

    def adicionar_a_playlist(self, playlist_id, video_id, posicao=None):
        """`posicao` (base zero) só é aceita em playlists com ordenação manual."""
        snippet = {"playlistId": playlist_id,
                   "resourceId": {"kind": "youtube#video", "videoId": video_id}}
        if posicao is not None:
            snippet["position"] = posicao
        return self._requisitar("POST", f"{BASE}/playlistItems", {"part": "snippet"},
                                corpo_json={"snippet": snippet})

    def mover_item_da_playlist(self, item_id, playlist_id, video_id, posicao):
        return self._requisitar(
            "PUT", f"{BASE}/playlistItems", {"part": "snippet"},
            corpo_json={"id": item_id, "snippet": {
                "playlistId": playlist_id, "position": posicao,
                "resourceId": {"kind": "youtube#video", "videoId": video_id}}})

    def listar_itens_com_horario(self, playlist_id):
        """[{id, videoId, titulo, inicioISO}] na ordem da playlist."""
        itens = self._todas_as_paginas("playlistItems", part="snippet", playlistId=playlist_id)
        videos = list(dict.fromkeys(i["snippet"]["resourceId"]["videoId"] for i in itens))
        inicios = {}
        for n in range(0, len(videos), VIDEOS_POR_CONSULTA):
            dados = self._requisitar("GET", f"{BASE}/videos", {
                "part": "liveStreamingDetails",
                "id": ",".join(videos[n:n + VIDEOS_POR_CONSULTA])})
            for video in dados.get("items", []):
                detalhes = video.get("liveStreamingDetails") or {}
                inicios[video["id"]] = detalhes.get("scheduledStartTime")
        return [{"id": i["id"], "videoId": i["snippet"]["resourceId"]["videoId"],
                 "titulo": i["snippet"].get("title", ""),
                 "inicioISO": inicios.get(i["snippet"]["resourceId"]["videoId"])}
                for i in itens]

    def listar_categorias(self, regiao):
        return self._requisitar("GET", f"{BASE}/videoCategories",
                                {"part": "snippet", "regionCode": regiao}).get("items", [])

    def inserir_broadcast(self, titulo, inicio_iso, modelo):
        dados = self._requisitar(
            "POST", f"{BASE}/liveBroadcasts", {"part": "snippet,status,contentDetails"},
            corpo_json={
                "snippet": {"title": titulo, "description": modelo["descricao"],
                            "scheduledStartTime": inicio_iso,
                            "categoryId": modelo["categoriaId"]},
                "status": {"privacyStatus": modelo["privacidade"],
                           "selfDeclaredMadeForKids": False},
                # Sem início automático, o Studio pode acusar "chave já em uso" quando
                # várias lives compartilham o mesmo stream.
                "contentDetails": {
                    "enableAutoStart": modelo["inicioAutomatico"],
                    "enableAutoStop": modelo["interrupcaoAutomatica"],
                    "enableDvr": modelo["dvr"],
                    "projection": "360" if modelo["video360"] else "rectangular"}})
        if not dados.get("id"):
            raise ErroYouTube(detalhe="o YouTube não informou a live criada; confira no Studio")
        return dados

    def vincular_stream(self, broadcast_id, stream_id):
        return self._requisitar("POST", f"{BASE}/liveBroadcasts/bind", {
            "id": broadcast_id, "streamId": stream_id, "part": "id,contentDetails"})

    def definir_miniatura(self, broadcast_id, conteudo, tipo):
        return self._requisitar("POST", f"{BASE_UPLOAD}/thumbnails/set",
                                {"videoId": broadcast_id}, corpo_bruto=conteudo, tipo=tipo,
                                limite=TEMPO_LIMITE_ENVIO)
