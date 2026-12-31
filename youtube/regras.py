"""Lógica pura (sem tela e sem rede), portada do `js/core.js` da extensão.

Placeholders, grade de datas, validações, conversão para UTC e ordem cronológica. Os
modelos (.json) continuam com as mesmas chaves da extensão.
"""
import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

LIMITE_TITULO = 100
LIMITE_DESCRICAO_BYTES = 5000
LIMITE_MINIATURA_BYTES = 2 * 1024 * 1024
PRIVACIDADES = ("public", "unlisted", "private")
# Configurações avançadas da transmissão (campos booleanos do modelo) e seus padrões.
PADROES_TRANSMISSAO = {"inicioAutomatico": True, "interrupcaoAutomatica": True, "dvr": True,
                       "video360": False}
# Playlists mantidas em ordem cronológica quando o modelo não define "playlistsCronologicas".
PLAYLISTS_CRONOLOGICAS_PADRAO = ("SITE",)
DIAS_SEMANA = ("Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb")  # 0 = domingo


def ler_data(texto):
    """"AAAA-MM-DD" -> date; None se inválida.

    >>> ler_data("2026-02-30") is None
    True
    """
    achado = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", texto or "", re.ASCII)
    if not achado:
        return None
    try:
        return date(*map(int, achado.groups()))
    except ValueError:
        return None


def ler_hora(texto):
    """"HH:MM" -> (hora, minuto); None se inválida."""
    achado = re.fullmatch(r"(\d{2}):(\d{2})", texto or "", re.ASCII)
    if not achado:
        return None
    hora, minuto = map(int, achado.groups())
    return (hora, minuto) if hora <= 23 and minuto <= 59 else None


def formatar_data_br(texto):
    dia = ler_data(texto)
    return f"{dia:%d/%m/%Y}" if dia else ""


def formatar_hora_titulo(texto):
    """"15:00" -> "15H"; "15:30" -> "15H30"; "08:00" -> "8H"."""
    lida = ler_hora(texto)
    if not lida:
        return ""
    hora, minuto = lida
    return f"{hora}H" if minuto == 0 else f"{hora}H{minuto:02d}"


def resolver_placeholders(modelo, nome, data, hora):
    """Substitui {NOME}, {DATA} e {HORA}, sem diferenciar maiúsculas de minúsculas."""
    valores = {"NOME": nome or "", "DATA": formatar_data_br(data),
               "HORA": formatar_hora_titulo(hora)}
    return re.sub(r"\{(NOME|DATA|HORA)\}", lambda a: valores[a.group(1).upper()], str(modelo),
                  flags=re.IGNORECASE)


def validar_periodo(data_inicial, data_final, dias_semana, horario):
    """Erros do período, dos dias e do horário informados para um modelo."""
    erros = []
    inicio, fim = ler_data(data_inicial), ler_data(data_final)
    if not inicio:
        erros.append("Informe a data inicial.")
    if not fim:
        erros.append("Informe a data final.")
    if inicio and fim and inicio > fim:
        erros.append("A data final não pode ser anterior à inicial.")
    if not dias_semana:
        erros.append("Selecione ao menos um dia da semana.")
    if not ler_hora(horario):
        erros.append("Informe um horário válido (HH:MM).")
    return erros


def gerar_grade(data_inicial, data_final, dias_semana, horario):
    """[(data, hora)] do período (inclusive) nos dias escolhidos; 0 = domingo.

    >>> gerar_grade("2026-11-16", "2026-11-18", [1, 3], "15:00")
    [('2026-11-16', '15:00'), ('2026-11-18', '15:00')]
    """
    if validar_periodo(data_inicial, data_final, dias_semana, horario):
        return []
    inicio, fim = ler_data(data_inicial), ler_data(data_final)
    dias = (inicio + timedelta(days=n) for n in range((fim - inicio).days + 1))
    return [(d.isoformat(), horario) for d in dias if d.isoweekday() % 7 in dias_semana]


def formatar_iso_utc(momento):
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def para_utc_iso(data, hora):
    """Data e hora do fuso local -> ISO 8601 em UTC; None se inválidas."""
    dia, lida = ler_data(data), ler_hora(hora)
    if not dia or not lida:
        return None
    try:
        return formatar_iso_utc(datetime(dia.year, dia.month, dia.day, *lida))
    except (ValueError, OverflowError, OSError):  # o Windows recusa datas fora do alcance
        return None


def instante(iso):
    """ISO 8601 (com "Z" ou deslocamento) -> datetime com fuso."""
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def nome_dia_semana(data):
    dia = ler_data(data)
    return DIAS_SEMANA[dia.isoweekday() % 7] if dia else ""


def tamanho_bytes(texto):
    return len(str(texto).encode("utf-8", "replace"))


def tamanho_bytes_base64(base64):
    """Tamanho aproximado do conteúdo decodificado."""
    limpo = re.sub(r"\s", "", str(base64))
    enchimento = len(limpo) - len(limpo.rstrip("="))
    return len(limpo) * 3 // 4 - enchimento


def tamanho_titulo(titulo):
    """Como o navegador conta: um emoji vale 2."""
    return len(titulo.encode("utf-16-le", "replace")) // 2


def validar_titulo(titulo):
    erros = []
    texto = str(titulo or "")
    if not texto.strip():
        erros.append("O título não pode ficar vazio.")
    if tamanho_titulo(texto) > LIMITE_TITULO:
        erros.append(f"O título tem {tamanho_titulo(texto)} caracteres "
                     f"(máximo {LIMITE_TITULO}).")
    if re.search("[<>]", texto):
        erros.append("O título não pode conter os caracteres < ou >.")
    return erros


def validar_descricao(descricao):
    erros = []
    texto = str(descricao or "")
    total = tamanho_bytes(texto)
    if total > LIMITE_DESCRICAO_BYTES:
        erros.append(f"A descrição tem {total} bytes (máximo {LIMITE_DESCRICAO_BYTES} bytes "
                     "em UTF-8).")
    if re.search("[<>]", texto):
        erros.append("A descrição não pode conter os caracteres < ou >.")
    return erros


def validar_live(titulo, data, hora, descricao, agora=None):
    """Validação completa de uma live antes de publicar."""
    erros = validar_titulo(titulo) + validar_descricao(descricao)
    iso = para_utc_iso(data, hora)
    if not iso:
        erros.append("Data/hora inválida.")
    elif instante(iso) <= (agora or datetime.now(timezone.utc)):
        erros.append("A data/hora precisa estar no futuro.")
    return erros


def chave_live(titulo, inicio_iso):
    """Chave para detectar lives duplicadas (título e início)."""
    return f"{str(titulo).strip()}|{instante(inicio_iso).timestamp() if inicio_iso else ''}"


def normalizar_nome(nome):
    """Sem acentos, minúsculo e com espaços únicos.

    >>> normalizar_nome("  WEBRÁDIO  ")
    'webradio'
    """
    decomposto = unicodedata.normalize("NFD", str(nome))
    sem_acentos = re.sub("[\u0300-\u036f]", "", decomposto)
    return " ".join(sem_acentos.lower().split())


def contem_playlist(nomes, nome):
    alvo = normalizar_nome(nome)
    return any(normalizar_nome(n) == alvo for n in nomes)


def _titulo_de(recurso):
    return (recurso.get("snippet") or {}).get("title")


def encontrar_playlist(nome, playlists_do_canal):
    """A playlist do canal cujo título casa com o nome; None se não houver."""
    alvo = normalizar_nome(nome)
    return next((p for p in playlists_do_canal
                 if p.get("snippet") and normalizar_nome(_titulo_de(p)) == alvo), None)


def encontrar_stream(nome, streams_do_canal):
    """(stream, ambíguo) pelo nome; com nomes equivalentes, prefere o idêntico."""
    alvo = normalizar_nome(nome or "")
    if not alvo:
        return None, False
    equivalentes = [s for s in streams_do_canal
                    if s.get("snippet") and normalizar_nome(_titulo_de(s)) == alvo]
    identicos = [s for s in equivalentes if _titulo_de(s) == nome]
    candidatos = identicos or equivalentes
    return (candidatos[0] if len(candidatos) == 1 else None), len(candidatos) > 1


def posicao_cronologica(itens, inicio_iso):
    """Índice em que a live entra numa lista em ordem; itens sem horário são ignorados."""
    inicio = instante(inicio_iso)
    return next((i for i, item in enumerate(itens)
                 if item.get("inicioISO") and instante(item["inicioISO"]) > inicio), len(itens))


def _maior_crescente(valores):
    """Índices de uma maior subsequência crescente (o que não precisa ser movido)."""
    tamanhos, anteriores, melhor = [], [], -1
    for i, valor in enumerate(valores):
        tamanhos.append(1)
        anteriores.append(-1)
        for j in range(i):
            if valores[j] < valor and tamanhos[j] + 1 > tamanhos[i]:
                tamanhos[i], anteriores[i] = tamanhos[j] + 1, j
        if melhor == -1 or tamanhos[i] > tamanhos[melhor]:
            melhor = i
    indices = set()
    while melhor != -1:
        indices.add(melhor)
        melhor = anteriores[melhor]
    return indices


def _posicao_de(lista, item):
    """Índice pelo objeto, não pelo valor: a playlist pode ter itens iguais."""
    return next(i for i, outro in enumerate(lista) if outro is item)


def planejar_ordem_cronologica(itens):
    """(ordenados, movimentos) com o mínimo de movimentos.

    `movimentos` são (item, posição final) a aplicar em sequência. Itens sem horário (ex.:
    vídeo excluído) acompanham o item anterior.
    """
    ultimo = float("-inf")
    com_horario = []
    for indice, item in enumerate(itens):
        if item.get("inicioISO"):
            ultimo = instante(item["inicioISO"]).timestamp()
        com_horario.append((ultimo, indice, item))
    ordem = sorted(com_horario, key=lambda t: t[:2])
    ordenados = [item for _, _, item in ordem]
    mantidos = _maior_crescente([indice for _, indice, _ in ordem])
    atual = list(itens)
    movimentos = []
    for i, item in enumerate(ordenados):
        if i in mantidos:
            continue
        del atual[_posicao_de(atual, item)]
        posicao = 0 if i == 0 else _posicao_de(atual, ordenados[i - 1]) + 1
        atual.insert(posicao, item)
        movimentos.append((item, posicao))
    return ordenados, movimentos


def analisar_lista_playlists(texto):
    """Nomes separados por vírgula ou linha, sem vazios nem repetidos."""
    vistos, nomes = set(), []
    for parte in re.split(r"[,\n]", str(texto)):
        nome = " ".join(parte.split())
        chave = normalizar_nome(nome)
        if chave and chave not in vistos:
            vistos.add(chave)
            nomes.append(nome)
    return nomes


def _lista_de_nomes(valor):
    return isinstance(valor, list) and all(isinstance(n, str) and n.strip() for n in valor)


def _validar_miniatura(miniatura, erros):
    if miniatura is None:
        return None
    if not (isinstance(miniatura, dict) and isinstance(miniatura.get("mimeType"), str)
            and isinstance(miniatura.get("dadosBase64"), str)):
        erros.append('Campo "miniatura" deve ter "mimeType" e "dadosBase64" (texto).')
        return None
    tipo, dados = miniatura["mimeType"], miniatura["dadosBase64"]
    if tipo not in ("image/jpeg", "image/png"):
        erros.append("A miniatura deve ser image/jpeg ou image/png.")
    elif not re.fullmatch(r"[A-Za-z0-9+/\s]+={0,2}\s*", dados):
        erros.append('A miniatura em "dadosBase64" não é um base64 válido.')
    elif tamanho_bytes_base64(dados) > LIMITE_MINIATURA_BYTES:
        erros.append("A miniatura excede 2 MB (limite do YouTube).")
    else:
        return {"mimeType": tipo, "dadosBase64": re.sub(r"\s", "", dados)}
    return None


def validar_modelo(obj):
    """(modelo, erros). O modelo vem com os padrões aplicados; None se houver erro.

    No JSON, `null` num campo opcional é recusado, menos em "miniatura", como na extensão.

    >>> validar_modelo({"versao": 1, "nome": "X", "tituloTemplate": "T"})[0]["categoriaId"]
    '29'
    """
    if not isinstance(obj, dict):
        return None, ["O conteúdo do arquivo deve ser um objeto JSON."]
    erros = []
    versao = obj.get("versao")
    if isinstance(versao, bool) or versao != 1:
        erros.append('Campo "versao" ausente ou não suportado (esperado: 1).')
    for campo in ("nome", "tituloTemplate"):
        if not isinstance(obj.get(campo), str) or not obj[campo].strip():
            erros.append(f'Campo "{campo}" é obrigatório e deve ser texto.')
    if "descricao" in obj and not isinstance(obj["descricao"], str):
        erros.append('Campo "descricao" deve ser texto.')
    if "categoriaId" in obj and not (isinstance(obj["categoriaId"], str)
                                     and re.fullmatch(r"\d+", obj["categoriaId"], re.ASCII)):
        erros.append('Campo "categoriaId" deve ser um texto numérico (ex.: "29").')
    if "privacidade" in obj and obj["privacidade"] not in PRIVACIDADES:
        erros.append('Campo "privacidade" deve ser um destes valores: '
                     f'{", ".join(PRIVACIDADES)}.')
    if "horarioSugerido" in obj and obj["horarioSugerido"] != "":
        horario = obj["horarioSugerido"]
        if not isinstance(horario, str) or not ler_hora(horario):
            erros.append('Campo "horarioSugerido" deve estar no formato "HH:MM".')
    if "playlists" in obj and not _lista_de_nomes(obj["playlists"]):
        erros.append('Campo "playlists" deve ser uma lista de nomes de playlist (textos não '
                     'vazios).')
    if "playlistsCronologicas" in obj:
        cronologicas, playlists = obj["playlistsCronologicas"], obj.get("playlists", [])
        if not _lista_de_nomes(cronologicas):
            erros.append('Campo "playlistsCronologicas" deve ser uma lista de nomes de '
                         'playlist (textos não vazios).')
        elif _lista_de_nomes(playlists):
            ausentes = [n for n in cronologicas if not contem_playlist(playlists, n)]
            if ausentes:
                erros.append('Campo "playlistsCronologicas" tem nomes que não estão em '
                             f'"playlists": {", ".join(ausentes)}.')
    if "nomeStream" in obj and not isinstance(obj["nomeStream"], str):
        erros.append('Campo "nomeStream" deve ser texto (nome da chave de transmissão).')
    transmissao = {}
    for campo, padrao in PADROES_TRANSMISSAO.items():
        if campo in obj and not isinstance(obj[campo], bool):
            erros.append(f'Campo "{campo}" deve ser true ou false.')
        transmissao[campo] = obj.get(campo, padrao)
    miniatura = _validar_miniatura(obj.get("miniatura"), erros)
    if isinstance(obj.get("descricao"), str):
        erros += validar_descricao(obj["descricao"])
    if erros:
        return None, erros
    playlists = analisar_lista_playlists("\n".join(obj.get("playlists", [])))
    cronologicas = obj.get("playlistsCronologicas", PLAYLISTS_CRONOLOGICAS_PADRAO)
    return {
        "versao": 1,
        "nome": obj["nome"].strip(),
        "tituloTemplate": obj["tituloTemplate"],
        "descricao": obj.get("descricao", ""),
        "categoriaId": obj.get("categoriaId", "29"),
        "privacidade": obj.get("privacidade", "public"),
        "horarioSugerido": obj.get("horarioSugerido", ""),
        "nomeStream": obj.get("nomeStream", "").strip(),
        **transmissao,
        "playlists": playlists,
        "playlistsCronologicas": [n for n in playlists if contem_playlist(cronologicas, n)],
        "miniatura": miniatura,
    }, []


def ler_modelo(caminho):
    """(modelo, erros) de um arquivo .json (UTF-8, com ou sem BOM)."""
    try:
        with open(caminho, encoding="utf-8-sig") as arquivo:
            conteudo = json.load(arquivo)
    except OSError:
        return None, ["Não foi possível ler o arquivo."]
    except (ValueError, RecursionError) as erro:
        return None, [f"JSON inválido ({erro})."]
    return validar_modelo(conteudo)


def nome_de_arquivo(nome):
    base = re.sub(r"[^a-z0-9]+", "-", normalizar_nome(nome)).strip("-")
    return f"{base or 'template'}.json"
