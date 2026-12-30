"""Configura o acesso à Página e testa se a live entra no ar sem clique.

Uso:
    python configurar_facebook.py configurar
    python configurar_facebook.py testar
"""
import argparse
import getpass
import re
import sys

import facebook_api as fb

PERMISSOES = {"pages_manage_posts", "pages_read_engagement", "pages_show_list"}


def ler_token(rotulo):
    """Lê o token sem exibi-lo e confere o formato antes de enviá-lo à Meta."""
    token = "".join(getpass.getpass(rotulo).split())
    print(f"Recebidos {len(token)} caracteres.")
    if not token:
        raise fb.ErroFacebook("Nada foi colado. Copie o token e tente de novo.")
    if not token.startswith("EAA"):
        raise fb.ErroFacebook("Isso não parece um token: ele deveria começar com EAA. Copie de novo.")
    if not re.fullmatch(r"[A-Za-z0-9]+", token):
        raise fb.ErroFacebook("O token tem caracteres inesperados. Copie de novo pelo botão da Meta.")
    if token.find("EAA", 3) > 0 and len(token) % 2 == 0 and token[:len(token) // 2] == token[len(token) // 2:]:
        raise fb.ErroFacebook("O token foi colado duas vezes. Cole uma vez só.")
    return token


def escolher_pagina(paginas):
    for numero, pagina in enumerate(paginas, 1):
        print(f"  {numero}. {pagina['name']}")
    while True:
        resposta = input("Número da Página: ").strip()
        if resposta.isdigit() and 1 <= int(resposta) <= len(paginas):
            return paginas[int(resposta) - 1]
        print("Opção inválida.")


def ler_post_cruzado():
    """Lê os IDs das Páginas que também recebem a live."""
    while True:
        resposta = input("IDs das Páginas para post cruzado, separados por vírgula (Enter = nenhuma): ")
        ids = [parte.strip() for parte in resposta.split(",") if parte.strip()]
        if all(re.fullmatch(r"[0-9]+", pagina) for pagina in ids):
            return ids
        print("Use só números, separados por vírgula.")


def mostrar_post_cruzado(live_id, token, esperadas):
    """Informa se a repostagem ocorreu, pois a Meta pode ignorá-la sem erro."""
    try:
        repostagens = fb.consultar_post_cruzado(live_id, token)
    except fb.ErroFacebook as erro:
        print(f"Não consegui consultar o post cruzado; confira na outra Página. {erro}")
        return
    encontradas = {r.get("from", {}).get("id"): r for r in repostagens}
    for pagina in esperadas:
        repostagem = encontradas.get(pagina)
        if repostagem:
            print(f"Post cruzado em \"{repostagem['from'].get('name', pagina)}\": {repostagem.get('status')}")
        else:
            print(f"Post cruzado NÃO encontrado na Página {pagina}. Confira direto nela.")


def configurar():
    print("Token de usuário do sistema: deixe o ID do app em branco e tecle Enter.")
    app_id = input("ID do app: ").strip()
    print("O que você colar a seguir não aparece na tela.")
    if app_id:
        app_secret = getpass.getpass("Chave secreta do app: ").strip()
        token_curto = ler_token("Token de usuário: ")
        token = fb.trocar_por_token_longo(app_id, app_secret, token_curto)
    else:
        token = ler_token("Token do usuário do sistema: ")
    faltando = PERMISSOES - fb.permissoes_concedidas(token)
    if faltando:
        raise fb.ErroFacebook("O token não tem as permissões: " + ", ".join(sorted(faltando)))
    paginas = fb.listar_paginas(token)
    if not paginas:
        raise fb.ErroFacebook("Nenhuma Página encontrada. Gere o token de novo e selecione a Página.")

    pagina = escolher_pagina(paginas)
    destino = fb.salvar_config({"pagina_id": pagina["id"], "pagina_nome": pagina["name"],
                                "token_pagina": pagina["access_token"],
                                "paginas_post_cruzado": ler_post_cruzado()})
    print(f"Página \"{pagina['name']}\" configurada em {destino}")
    print("Esse arquivo dá acesso à Página: não o compartilhe.")


def testar():
    config = fb.carregar_config()
    token = config["token_pagina"]
    post_cruzado = config.get("paginas_post_cruzado", [])
    print(f"ATENÇÃO: isto publica uma live de verdade na Página \"{config['pagina_nome']}\".")
    if post_cruzado:
        print(f"Ela também será publicada, por post cruzado, nas Páginas: {', '.join(post_cruzado)}")
    if input("Digite PUBLICAR para continuar: ").strip() != "PUBLICAR":
        print("Cancelado. Nada foi publicado.")
        return

    live = fb.criar_live(config["pagina_id"], token, "Teste técnico", "Teste de transmissão.",
                         post_cruzado)
    live_id = live["id"]
    try:
        servidor, chave = fb.separar_url(live["secure_stream_url"])
        print(f"\nNo Aitum, use na saída do Facebook (anote antes a chave atual):"
              f"\n  Servidor: {servidor}\n  Chave:    {chave}")
        print("\nInicie a transmissão no OBS e a saída do Facebook no Aitum.")
        print("NÃO clique em nada no Facebook.")
        input("Após uns 30 segundos de envio, tecle Enter: ")
        estado = fb.consultar_live(live_id, token)
        print(f"Status: {estado.get('status')}")
        link = estado.get("permalink_url", "")
        print(f"Link: {'https://www.facebook.com' + link if link.startswith('/') else link}")
        if post_cruzado:
            mostrar_post_cruzado(live_id, token, post_cruzado)
        print("Peça a alguém SEM papel no app para abrir o link e confirmar que vê o vídeo.")
        input("Depois de conferir, tecle Enter para encerrar a live: ")
    finally:
        try:
            fb.encerrar_live(live_id, token)
            print("Live encerrada. Pare a saída do Facebook no Aitum.")
        except fb.ErroFacebook as erro:
            print(f"Não consegui encerrar a live {live_id}; encerre pelo Facebook. {erro}", file=sys.stderr)

    if input("Apagar o vídeo de teste em definitivo? (s/N): ").strip().lower() == "s":
        fb.apagar_live(live_id, token)
        print("Vídeo apagado.")
        if post_cruzado:
            print("Confira se ele também sumiu das Páginas do post cruzado.")


def main():
    parser = argparse.ArgumentParser(description="Configuração e teste do Facebook Live")
    parser.add_argument("acao", choices=["configurar", "testar"])
    acao = parser.parse_args().acao
    try:
        {"configurar": configurar, "testar": testar}[acao]()
    except fb.ErroFacebook as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nInterrompido.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
