# Terços automáticos no YouTube e no Facebook

Estado atual: **Etapa 1**, teste da API do Facebook. O script do OBS ainda não foi criado.

## 1. Criar o app na Meta

Os nomes dos menus podem variar.

1. Acesse <https://developers.facebook.com/apps> com a conta que administra a Página e crie um app.
2. Adicione o caso de uso de gerenciamento de Páginas e as permissões `pages_manage_posts`,
   `pages_read_engagement` e `pages_show_list`.
3. Em **Configurações do app > Básico**, copie o **ID do app** e a **chave secreta**.

Requisitos da Meta: Página com 100 seguidores ou mais e conta com 60 dias ou mais.

## 2. Gerar o token

Use um **usuário do sistema** do portfólio empresarial. Os nomes dos menus podem variar.

1. Abra <https://business.facebook.com/settings> e selecione o portfólio dono do app.
2. Em **Usuários > Usuários do sistema**, adicione um (ex.: `obs-tercos`).
3. Em **Atribuir ativos**, inclua a Página, com permissão para conteúdo, e o app.
4. Clique em **Gerar token**, selecione o app e a validade **Nunca**, se disponível.
5. Marque `pages_manage_posts`, `pages_read_engagement` e `pages_show_list`.
6. Copie o token. Ele só é mostrado uma vez.

Alternativa: gerar um token de usuário em <https://developers.facebook.com/tools/explorer>.
Nesse caso, informe também o ID e a chave secreta do app no passo 3.

## 3. Configurar

No Windows, com Python instalado, abra o terminal na pasta destes arquivos:

    python configurar_facebook.py configurar

Com token de usuário do sistema, deixe o ID do app em branco e tecle Enter.

O acesso fica em `%APPDATA%\pascom-streaming\config.json`. Não compartilhe esse arquivo.
A chave secreta do app não é gravada.

## 4. Testar

**O teste publica uma live de verdade na Página.** Escolha um horário tranquilo.
Iniciar a transmissão no OBS também coloca o YouTube no ar, se ele for a transmissão principal.

1. Anote a chave do Facebook que está no Aitum, para restaurá-la depois.
2. Rode `python configurar_facebook.py testar` e siga as instruções.
3. Confirme dois pontos:
   - a live entrou no ar sem clique no Facebook;
   - alguém sem papel no app conseguiu assistir.
4. Restaure a chave original no Aitum.

Se só você enxergar a live, verifique se o app está em modo de desenvolvimento.
Se for preciso, publique o app e repita o teste.

## Testes automatizados

    python -m unittest discover tests
