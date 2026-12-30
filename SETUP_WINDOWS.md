# Instalação no Windows

Este guia prepara o computador da transmissão para colocar a live no ar na Página
**Webradio PES de Cristo** sem clicar em "Transmitir ao vivo" no Facebook.

> **Estado atual:** já é possível configurar o acesso e testar a live. O script do OBS,
> que vai iniciar os terços às 15h e às 18h, ainda não foi criado.

## O que você precisa

- Windows com OBS Studio e o plugin Aitum Multistream.
- A pasta deste projeto.
- O arquivo de configuração já pronto **ou** acesso ao portfólio **PES-Pascom** na Meta.

## 1. Instalar o Python

1. Baixe o instalador de 64 bits em <https://www.python.org/downloads/windows/>.
   O projeto foi testado com a versão 3.12.
2. Na primeira tela, marque **Add python.exe to PATH** e clique em **Install Now**.
3. Abra o **PowerShell** pelo menu Iniciar e confira:

   ```powershell
   python --version
   ```

   Deve aparecer `Python 3.12` ou outra versão 3. Se abrir a Microsoft Store, veja
   [Problemas comuns](#problemas-comuns).

## 2. Copiar o projeto

Copie a pasta do projeto para `C:\pascom-streaming` e entre nela:

```powershell
cd C:\pascom-streaming
dir
```

A lista deve mostrar `configurar_facebook.py` e `facebook_api.py`.

## 3. Configurar o acesso ao Facebook

Escolha **uma** das opções.

### Opção A: já existe uma configuração pronta

Use esta opção se a configuração foi feita no WSL ou em outro computador.

1. Crie a pasta de destino e abra-a:

   ```powershell
   mkdir "$env:APPDATA\pascom-streaming" -Force
   explorer "$env:APPDATA\pascom-streaming"
   ```

2. Copie para ela o arquivo `config.json`. No WSL, ele fica em
   `~/.config/pascom-streaming/config.json`. Para chegar até lá pelo Explorador de
   Arquivos, digite `\\wsl.localhost` na barra de endereço.
3. Se usou um pen drive, apague o arquivo dele depois.

### Opção B: gerar um token novo

1. Abra <https://business.facebook.com/settings> e selecione **PES-Pascom**.
2. Vá em **Usuários > Usuários do sistema > obs-tercos**.
3. Confira se os ativos atribuídos incluem:
   - a Página **Webradio PES de Cristo**, com **Conteúdo**;
   - o app **Terços PES**, com **Desenvolver app**.
4. Clique em **Gerar token** e escolha o app **Terços PES** e a expiração **Nunca**.
   Não use o app PASCOM Live Monitor: os tokens dele saíram inválidos.
5. Marque só `pages_manage_posts`, `pages_read_engagement` e `pages_show_list`.
6. Copie o token e deixe a janela aberta. Ele não é mostrado de novo.
7. No PowerShell, rode:

   ```powershell
   python configurar_facebook.py configurar
   ```

8. Em **ID do app**, só tecle **Enter**.
9. Cole o token com o **botão direito do mouse** e tecle **Enter**. Nada aparece na tela,
   e isso é normal.
10. Digite o número da **Webradio PES de Cristo**.
11. Em **IDs das Páginas para post cruzado**, digite `250878824955530` (Paróquia Espírito
    Santo). Para transmitir só na Webradio, tecle **Enter**.

O resultado esperado é `Página "Webradio PES de Cristo" configurada em ...`.

> **Segurança:** o `config.json` permite publicar na Página. Não o envie por WhatsApp ou
> e-mail nem o coloque em pasta compartilhada. Se ele vazar, use **Anular tokens** no
> `obs-tercos` e gere outro.

## 4. Testar a live

**O teste publica uma live de verdade**, também nas Páginas do post cruzado. Escolha um horário longe das 15h e das 18h.

Antes de começar:

- Anote o servidor e a chave do Facebook que estão no Aitum.
- Deixe uma imagem neutra no OBS.
- Lembre que o YouTube também entra no ar se for a transmissão principal do OBS.
- Combine com alguém que não tenha função no app Terços PES para assistir.

Passos:

1. Rode o comando e digite `PUBLICAR`:

   ```powershell
   python configurar_facebook.py testar
   ```

2. Copie o **servidor** e a **chave** exibidos para a saída do Facebook no Aitum.
3. Inicie a transmissão no OBS e depois a saída do Facebook.
   **Não clique em nada no Facebook.**
4. Espere uns 30 segundos e tecle **Enter**. O programa mostra o status, o link
   e o resultado do post cruzado.
5. Envie o link à pessoa combinada e confirme se ela consegue assistir.
6. Tecle **Enter** para encerrar e responda `s` se quiser apagar o vídeo.
7. Pare a transmissão no OBS e **restaure o servidor e a chave antigos no Aitum**.

O teste deu certo se a live entrou no ar sem clique **e** a outra pessoa conseguiu assistir.

## Problemas comuns

| O que aparece | O que fazer |
|---|---|
| `python` abre a Microsoft Store ou não é reconhecido | Reinstale marcando **Add python.exe to PATH** e abra o PowerShell de novo |
| `can't open file 'configurar_facebook.py'` | Entre na pasta: `cd C:\pascom-streaming` |
| `Configuração não encontrada` | Refaça o passo 3 |
| `Recebidos 0 caracteres` ou `não parece um token` | Copie o token de novo e cole com o botão direito |
| `Malformed access token` | Confira se o token foi gerado com o app **Terços PES** |
| `O token não tem as permissões` | Gere outro token com as três permissões |
| `Nenhuma Página encontrada` | Confira os ativos do `obs-tercos` (passo 3, opção B) |
| "Nenhuma permissão disponível" ao gerar o token | Confira se o app Terços PES está atribuído ao `obs-tercos` e atualize a página |
| Só quem tem função no app vê a live | O app pode estar em modo de desenvolvimento e precisar ser publicado |
| `Post cruzado NÃO encontrado` | Confira na outra Página. Se não estiver lá, verifique o vínculo de post cruzado entre as Páginas e o acesso do `obs-tercos` |
| `Não consegui encerrar a live` | Encerre pela própria Página no Facebook |
