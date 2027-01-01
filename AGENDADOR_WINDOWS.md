# Agendador de Terços ao Vivo no Windows (sem OBS)

O programa agenda os terços gravados e os envia ao YouTube e ao Facebook com o FFmpeg. O
vídeo vai como está, sem moldura.

A janela tem duas abas:

| Aba | Para que serve |
|---|---|
| **Programação** | Agendar os terços gravados. No horário, o programa envia o vídeo sozinho (seções 1 a 5). |
| **Programar transmissão** | Criar no canal do YouTube as lives agendadas, a partir de modelos `.json` (seções 6 e 7). O envio do vídeo continua sendo feito pela aba Programação. |

O cartão do alto (próximo terço, **NO AR**, **Parar transmissão** e avisos) fica sempre
visível, nas duas abas. As abas são independentes: agendar um terço não cria live no YouTube,
e criar uma live não agenda terço.

> **Regra principal: os terços só são transmitidos com o programa aberto.** Minimizado conta
> como aberto. Fechado, nada é transmitido e nenhum vídeo é convertido.

> **Não transmita em dobro:** no OBS, em **Ferramentas > Scripts**, deixe **desmarcado**
> "Ativar agendador dos terços". O script do OBS fica só para as lives manuais.

## 1. Instalar

1. **Python 3.14** (já instalado neste computador). Ele precisa incluir o `tkinter`
   (opção "tcl/tk" do instalador).
2. **FFmpeg**. Há duas formas de instalar; use **só uma**.

   **Opção A: pelo terminal (recomendada).** Abra o **PowerShell** pelo menu Iniciar, cole a
   linha abaixo e aperte Enter. Se ele pedir para aceitar os termos, digite `Y`.

   ```powershell
   winget install --id Gyan.FFmpeg -e
   ```

   Feche o PowerShell, abra de novo e confira:

   ```powershell
   ffmpeg -version
   ```

   Se aparecer um texto começando com `ffmpeg version`, está instalado: **pule a opção B**. Se
   o Agendador estava aberto, feche e abra de novo.

   **Opção B: pelo navegador, só se a opção A der erro.**
   1. Em <https://www.gyan.dev/ffmpeg/builds/>, baixe o `ffmpeg-release-essentials.zip`.
   2. Extraia o conteúdo em `C:\ffmpeg`.
   3. No Agendador, em **Configurações > Programa ffmpeg**, clique em **Procurar**, escolha o
      `ffmpeg.exe` (fica na pasta `bin`) e clique em **Salvar**.
3. Copie a pasta do projeto inteira para, por exemplo, `C:\pascom-streaming`. Nada mais
   precisa ser instalado.
4. **Facebook:** se ainda não foi configurado neste computador, siga os passos 1 a 3 do
   [SETUP_WINDOWS.md](SETUP_WINDOWS.md) (`python configurar_facebook.py configurar`).

## 2. Organizar os vídeos

```
videos\
  misericordia\
  mariano\gozosos\      segunda e sábado
  mariano\dolorosos\    terça e sexta
  mariano\gloriosos\    quarta e domingo
  mariano\luminosos\    quinta
```

O nome do arquivo identifica a pessoa (`maria.mp4`). O ideal é entregar MP4 com vídeo H.264,
áudio AAC, até 1920x1080 e um keyframe a cada 2 segundos. O programa sempre prepara
uma cópia antes (veja "Preparo dos vídeos"); o original não é alterado.

## 3. Primeiro uso

1. Dê dois cliques em `Agendador.pyw`. A pasta `recursos\` traz o logotipo da paróquia e o
   ícone; sem ela o programa abre sem eles. Se não abrir, rode no PowerShell, dentro da pasta:
   `pythonw Agendador.pyw`.
2. No botão **Configurações** (no alto, à direita), escolha a **Pasta dos vídeos** (a pasta `videos`).
3. Confira o **Programa ffmpeg** (é preenchido sozinho quando está no PATH).
4. Cole a chave do YouTube de cada terço (as mesmas do Aitum). No YouTube Studio, confira se
   a chave está com **início automático** e **parada automática** ligados.
5. Deixe marcado **Não transmitir os terços se o OBS estiver aberto**.
6. Clique em **Salvar** e depois em **Testar**. O teste só lê e confere; não publica nada.
7. Clique em **Criar atalho na Área de Trabalho**.

**Sons do Windows:** eles saem pela placa de áudio, junto com a rádio. As mensagens do
programa são silenciosas, mas as janelas **Procurar** são do Windows e podem tocar som. Em
**Configurações > Sistema > Som > Mais configurações de som > Sons**, escolha o esquema
**Nenhum som**.

No Windows, em **Configurações > Sistema > Energia**, deixe o computador **nunca suspender**.
Suspenso, ele não transmite.

## 4. Primeiro teste

**Publica de verdade no YouTube e no Facebook.** Combine o horário e faça longe das 15h e
das 18h.

1. Coloque um vídeo curto em `misericordia`, com o nome `000-teste.mp4`.
2. Em **Gerar agendamentos**, gere só o dia de hoje, só o Terço da Misericórdia, com o horário daqui
   a pelo menos **15 minutos**. A conversão não começa nos 5 minutos anteriores a um terço, e
   um vídeo longo pode precisar de bem mais folga. Se hoje já houver um item da Misericórdia, exclua-o antes.
3. Se a gravação do item não for o `000-teste.mp4`, use **Trocar gravação**.
4. Espere a coluna **Preparo do vídeo** mostrar "pronto".
5. No horário, confira o YouTube, o Facebook, o fim automático e a situação "transmitido".
   Confirme também que a rádio (Zara) continuou normal.
6. Apague o `000-teste.mp4`, exclua o item de teste e **gere novamente o dia de hoje** com o
   horário normal (15:00), se ele ainda não tiver passado.

## 5. Uso no dia a dia

1. Abra o programa e deixe-o aberto (pode minimizar). Ele não abre sozinho com o Windows:
   depois de reiniciar o computador, abra-o de novo.
2. Escolha o período digitando as datas ou clicando no botão do calendário (há atalhos para **Esta semana**, **Este mês** e **Próximo mês**), os
   terços e os horários e clique em **Gerar agendamentos**.
3. Confira a lista. Selecione itens (Ctrl ou Shift) para **Excluir**; selecione um para
   **Trocar gravação**. Só aparecem as gravações da pasta certa.

O relógio no alto, à direita, mostra a hora e a data do computador, que são as que o programa
usa para iniciar os terços. Se estiverem erradas, acerte o relógio do Windows.

O cartão no alto mostra o próximo terço e quanto falta. Nos últimos 5 segundos, ele faz a
contagem de 5 a 1; ao terminar, mostra por 5 segundos se a transmissão foi finalizada ou
interrompida (o motivo fica na lista). Durante a transmissão ele fica
azul-marinho, com **NO AR**, o tempo decorrido, a situação do YouTube e do Facebook e uma contagem
regressiva até o fim do vídeo. O botão **Parar transmissão** encerra tudo, sem retomar.

### Gerar de novo

Gerar um período já gerado não duplica nem altera os itens existentes, mesmo com outro
horário. Para mudar o horário, exclua os itens e gere de novo. **Um item excluído é recriado**
se o período for gerado outra vez. Horários que já passaram não são criados. A gravação de
cada item é escolhida pelo rodízio, simulado dia a dia.

### Situações

| Situação | Significado |
|---|---|
| agendado | Aguardando o horário |
| transmitindo | No ar |
| transmitido | Pelo menos um destino recebeu o vídeo até o fim; veja o motivo |
| falhou | Não foi ao ar ou não chegou ao fim |
| perdido | Passou o horário com mais de 10 minutos de atraso |

Dois cliques em um item mostram o motivo completo.

### Regras

- **Atraso:** há 10 minutos de tolerância. Se você abrir o programa dentro dela, ele
  **pergunta** antes de colocar o terço no ar.
- **Sem conexão no horário:** enquanto um destino não entrar no ar, o programa insiste até 10
  minutos depois do horário (durante esse tempo o cartão mostra "CONECTANDO"). A live do
  Facebook só é pedida de novo quando é certo que o pedido não chegou à Meta. Se a resposta se
  perdeu, o motivo manda **conferir a Página**, pois a live pode ter sido criada.
- **OBS aberto:** com a opção ligada, uma faixa amarela avisa. No horário, o programa espera
  o OBS ser fechado por até 10 minutos; depois marca "perdido" com o motivo "OBS aberto". Se
  não conseguir verificar o OBS, também não transmite. Se o OBS for aberto durante um terço,
  o programa só avisa.
- **Uma transmissão por vez**, com limite de 60 minutos. Um vídeo cortado pelo limite fica
  como "falhou", com o motivo; a coluna **Preparo do vídeo** avisa antes.
- **Queda de um destino:** o outro continua. A regra abaixo vale para quem já estava no ar. O programa reconecta no ponto em que a
  transmissão está (o trecho da queda se perde), com pausas crescentes de 1 a 45
  segundos. No YouTube, ele insiste até o fim do vídeo. Um envio que fica cerca de 6 segundos travado é
  refeito logo em seguida. No
  Facebook, a mesma live só aceita reconexão por 2 a 3 minutos
  ([Meta](https://developers.facebook.com/docs/live-video-api/support)); o programa desiste
  após 2 minutos e meio (ou 7 falhas seguidas, sem 1 minuto estável entre elas) e encerra a live, sem parar o YouTube.
- **Live não encerrada:** uma faixa amarela avisa e o programa tenta de novo a cada 5 minutos.
  Confira a Página. Após 2 dias, faz uma última tentativa e desiste.
- **Fechar o programa** com agendamentos futuros ou no ar pede confirmação. No ar, o envio e
  a live do Facebook são encerrados. Ao desligar o Windows, ele tenta o mesmo.
- **Queda de energia ou travamento:** na próxima abertura, o terço interrompido é marcado
  como falha, a live presa é encerrada e **nada é retransmitido sozinho**.

### Preparo dos vídeos

Com o programa aberto, cada vídeo agendado é conferido e convertido **uma única vez**,
com prioridade mínima e 2 threads. A conversão não roda durante uma transmissão nem nos 5
minutos anteriores; se for interrompida, recomeça do zero depois. Um vídeo longo pode levar
dezenas de minutos: gere a agenda com antecedência. A conferência do vídeo continua perto do
horário; só a conversão é adiada. A coluna **Preparo do vídeo** também avisa quando o vídeo
passa de 60 minutos ou quando áudio e vídeo têm durações diferentes em vários segundos.

A cópia ganha **10 segundos de imagem parada, sem som, no início e mais 10 no fim**:

- **No início**, porque o YouTube e o Facebook abrem a live em momentos diferentes. Assim, a
  oração tende a começar com os dois já no ar.
- **No fim**, porque o público assiste com atraso e a live encerra para todos quando o envio
  acaba. Assim, o corte tende a cair nesse trecho e não no fim da oração.

A contagem "termina em" e a coluna **Duração** incluem esses 20 segundos; a duração aparece
depois que o vídeo é conferido.

A cópia tem **taxa constante de 4000 kbps**, a mesma que o OBS usava aqui, para o envio ser
regular mesmo com a imagem quase parada. Ela ocupa cerca de **31 MB por minuto** (470 MB para
15 minutos, 940 MB para 30), no disco do Windows. Somando os dois destinos, o envio usa cerca de
8,5 Mbps da internet.

Se chegar o horário sem o preparo:

1. vídeo H.264 (yuv420p) com áudio AAC é enviado como está, sem a imagem parada no início e no fim;
2. senão, o programa usa outra gravação já pronta da mesma pasta;
3. se não houver, o item falha.

Os convertidos ficam em `%LOCALAPPDATA%\pascom-streaming\cache` e podem ser apagados com o
programa fechado.

### Aba Logs

Mostra o que o programa fez, do mais recente para o mais antigo, e se atualiza sozinha. Avisos
ficam em amarelo e erros em laranja.

- **Mostrar > Só avisos e erros** esconde as linhas normais.
- **Dois cliques** em uma linha mostram o texto inteiro.
- **Copiar** leva as linhas selecionadas (Ctrl ou Shift) ou, sem seleção, todas as da lista, para
  colar em uma mensagem.
- **Abrir pasta dos logs** mostra os arquivos. A aba lê os dois mais recentes, até 2000 linhas.

"Facebook voltou ao ar 4 s depois da falha" indica uma queda já resolvida.

## 6. Preparar o acesso ao YouTube (uma vez)

A aba **Programar transmissão** usa a conta Google do canal. Para isso é preciso um
"cliente OAuth" do tipo **App para computador**. O cliente criado para a extensão do Chrome
**não serve**, mas o projeto do Google Cloud é o mesmo. Os nomes dos menus mudam de tempos em
tempos.

### No Google Cloud

1. Abra <https://console.cloud.google.com/> e selecione, no alto, o **projeto que já existe**
   (o da extensão).
2. Em **APIs e serviços > Biblioteca**, confirme que a **YouTube Data API v3** está ativada.
3. Em **Google Auth Platform > Acesso a dados**, confirme o escopo
   `https://www.googleapis.com/auth/youtube`. O programa usa só esse.
4. Em **Google Auth Platform > Clientes**, clique em **Criar cliente**, escolha o tipo
   **App para computador** (Desktop), dê um nome (ex.: `Agendador de Terços`) e clique em
   **Criar**.
5. **Baixe o JSON na hora** (botão **Fazer o download do JSON**). A chave secreta só é
   mostrada nesse momento. Se perder, gere uma nova chave no cliente (ou crie outro cliente).
6. Em **Google Auth Platform > Público-alvo**, escolha o status:
   - **Em teste:** só entram os e-mails listados em **Usuários de teste** (inclua o da conta do
     canal) e a autorização **vence a cada 7 dias**: será preciso entrar de novo toda semana.
   - **Em produção** (recomendado aqui): a autorização não tem esse prazo de 7 dias. Sem a
     verificação do Google, aparece o aviso de app não verificado e há um limite de 100
     usuários, o que basta para uso interno.

### No programa

1. Abra a aba **Programar transmissão** e clique em **Importar cliente do Google**; escolha o
   arquivo baixado. Depois pode apagar o arquivo ou guardá-lo em local seguro.
2. Clique em **Entrar com Google**. O navegador abre: escolha a **conta do canal** (em conta de
   marca, o canal da paróquia).
3. No aviso "O Google não verificou este app", clique em **Avançado** e siga para o app.
4. **Marque a permissão do YouTube** e continue. Quando o navegador mostrar "Autorização
   recebida", volte ao programa.

O login fica guardado; não é preciso entrar a cada abertura. Enquanto o programa espera o
navegador, o botão vira **Cancelar login** (desiste sozinho após 5 minutos). Para trocar de
conta, use **Entrar de novo**.

Canal: precisa estar habilitado para transmissões ao vivo, ter telefone verificado (para
miniaturas) e ter ao menos uma chave de transmissão.

## 7. Usar a aba Programar transmissão

### 1. Modelos e datas

Clique em **Carregar modelos (.json)** (são os mesmos arquivos da extensão; vários de uma
vez). Para cada um, informe data inicial e final (digite em dd/mm/aaaa ou
clique no botão do calendário), dias da semana e horário.
Confira a **chave de transmissão**, já escolhida pelo nome que está no modelo, e as playlists
(marcada = entra na ordem de data e hora). Clique em **Gerar grade de lives**.

### 2. Conferir e publicar

Clique em **Sim/Não** na coluna **Incluir** para tirar uma live. Selecione uma linha para
mudar a hora ou o título nos campos abaixo da lista. Clique em **Publicar lives
selecionadas** e acompanhe a barra e o registro. Dois cliques numa linha mostram a mensagem
inteira.

- Live que já existe no canal (mesmo título e horário) é marcada **Já existe** e ignorada.
- Se algo falhar, use **Só as que falharam**, **Só miniaturas** ou **Só playlists**. Live já
  criada não é criada de novo enquanto o programa estiver aberto.
- Se a sessão expirar no meio, aparece uma faixa amarela: entre de novo e ela continua.
- Não feche o programa durante a publicação. Se fechar, confira no YouTube Studio se ficou
  alguma live sem chave, miniatura ou playlist.
- A publicação não interrompe os terços.

### Lives já programadas

Lista as lives agendadas no canal, com data, hora (deste computador) e título; os terços ficam
destacados. **Atualizar** consulta de novo. Nada é alterado nem apagado.

### Criar/editar modelo

Preencha o formulário (ou **Abrir modelo existente**) e clique em **Salvar modelo (.json)**.
Imagens acima de 2 MB, ou que não sejam JPEG/PNG, são convertidas pelo FFmpeg configurado.

### Organizar playlist

**Carregar playlists**, escolha uma, **Analisar ordem** e **Aplicar**. Só os itens fora de
ordem são movidos; nada é removido. A playlist precisa estar com ordenação **Manual**.

### Cota diária

A API permite 10.000 unidades por dia (renovadas à meia-noite do horário do Pacífico). Uma
live com miniatura e N playlists custa cerca de 52 + 50×N; cada item movido numa playlist
custa 50.

## Arquivos

Em `%APPDATA%\pascom-streaming`: `config.json` (acesso ao Facebook, chaves do YouTube, cliente
e login do Google; **não compartilhe**), `agenda.db`, `historico.json` e a pasta `logs`. Os logs não contêm chaves,
tokens ou endereços de envio. Enquanto um terço está no ar, o endereço de envio aparece na
linha de comando do ffmpeg para quem usa o Gerenciador de Tarefas deste computador.

## Problemas comuns

| O que aparece | O que fazer |
|---|---|
| Nada acontece ao abrir `Agendador.pyw` | Rode `python Agendador.pyw` no PowerShell e leia o erro |
| "O programa já está aberto" | Procure-o na barra de tarefas |
| `ffmpeg não encontrado` | Instale o FFmpeg ou aponte o `ffmpeg.exe` nas configurações |
| Faixa "O OBS está aberto" | Feche o OBS, inclusive o ícone perto do relógio |
| "Não consegui verificar se o OBS está aberto" | Veja o log; se `tasklist` não funcionar neste PC, desmarque a opção e controle o OBS manualmente |
| `falta a chave nas configurações` | Cole a chave daquele terço e salve |
| `YouTube: não conectou` | Confira a chave e a internet |
| Enviou, mas o YouTube não entrou no ar | Ligue o início automático da chave no YouTube Studio |
| `CONFIRA A PÁGINA` | Veja se há uma live vazia na Página e encerre ou apague |
| `não criei a live` | Clique em **Testar**; pode ser preciso gerar outro token |
| Preparo com "erro" | Confira o arquivo e o espaço em disco; feche e abra o programa para tentar de novo |
| `perdido: O programa estava fechado no horário` | Deixe o programa aberto |
| Live do Facebook continua aberta | Abra o programa com internet (ele tenta encerrar) ou encerre pela Página |
| "Este cliente é do tipo Aplicativo da Web" ou "não é um cliente OAuth do tipo App para computador" | Crie o cliente como **App para computador** e baixe o JSON |
| "O Google recusou o cliente OAuth" | Importe de novo o JSON; se a chave secreta foi trocada ou o cliente apagado, baixe um novo |
| `access_denied` no navegador | Em **Em teste**, inclua o e-mail em **Usuários de teste** |
| "Faltou marcar a permissão do YouTube" | Entre de novo e marque a caixa da permissão |
| Pede para entrar toda semana | O app está **Em teste**; mude para **Em produção** (seção 6) e entre de novo |
| "O login demorou demais" | Clique de novo em **Entrar com Google**; se o navegador não voltar, verifique se o antivírus bloqueia `127.0.0.1` |
| "A API... não está ativada" | Ative a **YouTube Data API v3** no mesmo projeto do cliente |
| `liveStreamingNotEnabled` / canal não habilitado | Ative em YouTube Studio > Criar > Transmitir ao vivo (até 24 h) |
| "Cota diária ... esgotada" | Aguarde a renovação ou divida a programação em dias diferentes |
| Lista de chaves vazia, ou lives no canal errado | Entre de novo escolhendo o canal certo |
| Live marcada **Já existe** depois de uma falha de rede | Ela foi criada; confira no Studio se está com a chave, a miniatura e as playlists |
