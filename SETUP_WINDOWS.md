# Instalação no Windows

> Para os **terços agendados sem OBS**, siga [AGENDADOR_WINDOWS.md](AGENDADOR_WINDOWS.md) e
> deixe **desmarcado** o "Ativar agendador dos terços" no script do OBS, para não transmitir
> em dobro. Este guia continua valendo para a configuração do Facebook e as lives manuais.

Este guia instala no computador da transmissão o script que coloca os terços no ar às 15h e
às 18h e inicia lives no Facebook sem clicar em "Transmitir ao vivo".

**Nada muda no OBS nem no Aitum.** A transmissão principal continua sendo o Facebook com a
chave fixa, e as saídas do YouTube continuam como estão. O script troca o destino da
principal só durante um terço ou uma live manual e devolve o original no fim.

## O que você precisa

- Windows com OBS Studio 32.0.1 (ou 30 em diante) e o plugin Aitum Multistream.
- A pasta deste projeto.
- O arquivo de configuração já pronto **ou** acesso ao portfólio **PES-Pascom** na Meta.
- As chaves do YouTube dos dois terços, que já estão no Aitum.
- Os vídeos gravados, organizados como no [README](README.md#vídeos).

## 1. Instalar o Python

1. Baixe o instalador de 64 bits do **Python 3.12** em
   <https://www.python.org/downloads/release/python-31210/> ("Windows installer (64-bit)").
   O OBS 32.0.1 carrega no máximo o Python 3.12: versões mais novas não funcionam no script.
2. Na primeira tela, marque **Add python.exe to PATH** e clique em **Install Now**.
3. Abra o **PowerShell** pelo menu Iniciar e confira:

   ```powershell
   python --version
   ```

   Deve aparecer `Python 3.12`. Se abrir a Microsoft Store, veja
   [Problemas comuns](#problemas-comuns).

## 2. Copiar o projeto

Copie a **pasta inteira** do projeto para `C:\pascom-streaming` (os arquivos dependem uns dos
outros; não copie só alguns) e entre nela:

```powershell
cd C:\pascom-streaming
dir
```

A lista deve mostrar, entre outros, `tercos_obs.py`, `obs_saidas.py`, `rodizio.py`,
`trava.py`, `live_facebook.py`, `facebook_api.py`, `configurar_facebook.py` e a pasta
`textos`.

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

## 4. Instalar o script no OBS

### Ligar o Python

1. No OBS, abra **Ferramentas > Scripts > Configurações do Python**.
2. Escolha a pasta do Python 3.12, a que contém `python312.dll`. Em geral é
   `C:\Users\SEU_USUARIO\AppData\Local\Programs\Python\Python312`.
3. Deve aparecer a versão 3.12 carregada.

### Preparar a cena

1. Crie uma cena para os terços (ex.: `Terço`).
2. Adicione a ela uma **Fonte de mídia** (não use a fonte VLC), usada só pelo script.
3. Ajuste o tamanho do vídeo e confira se o áudio dela aparece no mixer e vai para a
   transmissão.

### Carregar e preencher

1. Em **Ferramentas > Scripts**, clique em **+** e escolha `C:\pascom-streaming\tercos_obs.py`.
2. Escolha a **Pasta dos vídeos**, a **Cena do terço** e a **Fonte de mídia**.
3. No Aitum, abra as saídas **Terço da Misericórdia** e **Terço Mariano**, copie cada chave e
   cole no campo correspondente do painel. Não altere nem apague as saídas.
4. Preencha o título e a descrição da live manual.
5. Clique em **Testar conexão com o Facebook** e confira o **Log de script**.
6. Se quiser um atalho, abra **Configurações > Atalhos** e defina a tecla de
   **Iniciar live no Facebook sem clique**.
7. Só depois do teste abaixo, marque **Ativar agendador dos terços**.

O servidor usado para o YouTube é o principal com RTMPS
(`rtmps://a.rtmps.youtube.com:443/live2`). Se uma saída do Aitum usar outro tipo de chave ou
de servidor, teste antes.

> **Segurança:** as chaves do YouTube ficam gravadas nas configurações da **coleção de cenas**
> do OBS. O campo apenas esconde o texto na tela. Não compartilhe a coleção exportada nem os
> arquivos dela.

### Ajustar o keyframe

A live manual usa um endereço personalizado, e nesse caso o OBS não impõe o intervalo de
keyframe de 2 segundos que o Facebook recomenda. Em **Configurações > Saída**, modo
**Avançado**, aba **Transmissão**, defina **Intervalo de keyframe: 2 s** e use vídeo H.264 e
áudio AAC. Se hoje o modo é **Simples**, anote a taxa de bits e o codificador antes de mudar.

### Primeiro teste

Publica de verdade, no YouTube e no Facebook. Combine o horário e faça o teste bem longe das
15h e das 18h.

1. Coloque um vídeo curto na pasta `misericordia`, com o nome `000-teste.mp4`. Outro nome
   pode não ser o escolhido.
2. Reabra a janela de Scripts e confira se **Próximo Terço da Misericórdia** mostra
   `misericordia/000-teste.mp4`.
3. Ative o agendador e mude o horário da Misericórdia para dali a 2 minutos, com dois
   dígitos em cada parte (ex.: `10:05`). O horário é aceito 5 segundos após a última tecla.
4. Não toque em nada. Confira o YouTube, o Facebook, o fim automático e, no OBS, se
   **Configurações > Transmissão** voltou ao Facebook com a chave de antes.
5. Restaure o horário `15:00` e apague o `000-teste.mp4`. O Windows pode recusar a exclusão
   enquanto o OBS estiver com o arquivo aberto; nesse caso, feche o OBS e apague.

O teste só não interfere no terço das 15h se terminar antes das 15h. A anotação dele no
histórico pode ficar: não altera a ordem das outras gravações da Misericórdia.

## 5. Uso no dia a dia

**Terços:** deixe o OBS aberto e o computador ligado, sem suspender. **Não ligue no Aitum a
saída do YouTube daquele terço**, pois o script já envia para a mesma chave. Às 15h e às 18h
as saídas do Aitum ligadas em uma live anterior devem estar paradas.

**Lives manuais (missas):**

1. Clique em **Iniciar live no Facebook sem clique** (no painel do script) ou use o atalho.
2. Espere a transmissão principal entrar no ar.
3. Ligue no Aitum a saída do YouTube desejada, como hoje.
4. Ao terminar, pare a transmissão no OBS **e** a saída no Aitum. O script encerra a live.

**Plano B:** se o log disser que a live não foi criada, use o **Iniciar transmissão** normal e
clique em **Transmitir ao vivo** no Facebook, como antes.

**Desativar o script:** desmarque o agendador ou remova o script na janela de Scripts. Não há
nada para restaurar no OBS nem no Aitum. Ao remover ou recarregar o script durante uma
transmissão iniciada por ele, ela é encerrada. Nesse momento o OBS pode ficar
congelado por alguns segundos.

Se o OBS fechar de forma inesperada durante um terço, a troca não fica gravada: ao reabrir, a
transmissão principal volta a ser a original. Não abra **Configurações > Transmissão** nem
salve ajustes dessa aba enquanto um terço ou uma live manual estiver começando ou no ar: o
destino temporário ficaria gravado no lugar do Facebook com chave fixa.

Depois de atualizar os arquivos do projeto, feche e abra o OBS.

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
| Configurações do Python não carregam | Instale o Python 3.12 de 64 bits e escolha a pasta que contém `python312.dll` |
| `falta a chave do YouTube` | Preencha a chave daquele terço no painel |
| `o vídeo ... não tocou` | Abra o arquivo no computador e confira se a fonte de mídia está na cena do terço |
| `a transmissão para o YouTube não iniciou` | Confira a chave do terço e a internet; feche a mensagem de erro do OBS |
| O OBS pede para configurar uma transmissão do YouTube | Há uma conta do YouTube conectada ao OBS. Desconecte em **Configurações > Transmissão** e use chaves |
| Imagem dobrada ou YouTube recusando o terço | Pare a saída daquele terço no Aitum |
| `Falha interna` | Guarde o log do OBS (**Ajuda > Arquivos de log**) e peça suporte |
