# Agendador de Terços ao Vivo no Windows (sem OBS)

O programa agenda os terços gravados e os envia ao YouTube e ao Facebook com o FFmpeg. O
vídeo vai como está, sem moldura.

> **Regra principal: os terços só são transmitidos com o programa aberto.** Minimizado conta
> como aberto. Fechado, nada é transmitido e nenhum vídeo é convertido.

> **Não transmita em dobro:** no OBS, em **Ferramentas > Scripts**, deixe **desmarcado**
> "Ativar agendador dos terços". O script do OBS fica só para as lives manuais.

## 1. Instalar

1. **Python 3.14** (já instalado neste computador). Ele precisa incluir o `tkinter`
   (opção "tcl/tk" do instalador).
2. **FFmpeg**. No PowerShell:

   ```powershell
   winget install --id Gyan.FFmpeg -e
   ```

   Feche e abra o PowerShell e confira com `ffmpeg -version` e `ffprobe -version`. Sem o
   `winget`, baixe uma versão para Windows em <https://ffmpeg.org/download.html>, extraia em
   `C:\ffmpeg` e aponte o `C:\ffmpeg\bin\ffmpeg.exe` nas configurações do programa.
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
áudio AAC, até 1920x1080 e um keyframe a cada 2 segundos. Fora disso o programa converte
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
2. Escolha o período (há atalhos para **Esta semana**, **Este mês** e **Próximo mês**), os
   terços e os horários e clique em **Gerar agendamentos**.
3. Confira a lista. Selecione itens (Ctrl ou Shift) para **Excluir**; selecione um para
   **Trocar gravação**. Só aparecem as gravações da pasta certa.

O relógio no alto, à direita, mostra a hora e a data do computador, que são as que o programa
usa para iniciar os terços. Se estiverem erradas, acerte o relógio do Windows.

O cartão no alto mostra o próximo terço e quanto falta. Durante a transmissão ele fica
azul-marinho, com **NO AR**, o tempo decorrido e a situação do YouTube e do Facebook, e o botão **Parar transmissão** encerra tudo, sem retomar.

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
  transmissão está (o trecho da queda se perde), até 5 vezes, com pausas crescentes. No
  Facebook, a mesma live só aceita reconexão por 2 a 3 minutos
  ([Meta](https://developers.facebook.com/docs/live-video-api/support)); o programa desiste
  após 2 minutos e meio e encerra a live, sem parar o YouTube.
- **Live não encerrada:** uma faixa amarela avisa e o programa tenta de novo a cada 5 minutos.
  Confira a Página. Após 2 dias, faz uma última tentativa e desiste.
- **Fechar o programa** com agendamentos futuros ou no ar pede confirmação. No ar, o envio e
  a live do Facebook são encerrados. Ao desligar o Windows, ele tenta o mesmo.
- **Queda de energia ou travamento:** na próxima abertura, o terço interrompido é marcado
  como falha, a live presa é encerrada e **nada é retransmitido sozinho**.

### Preparo dos vídeos

Com o programa aberto, cada vídeo agendado é conferido e, se preciso, convertido **uma única
vez**, com prioridade mínima e 2 threads. A conversão não roda durante uma transmissão nem nos
5 minutos anteriores; se for interrompida, recomeça do zero depois. Um vídeo longo pode levar
dezenas de minutos: gere a agenda com antecedência. A conferência do vídeo continua perto do
horário; só a conversão é adiada. A coluna **Preparo do vídeo** também avisa quando o vídeo
passa de 60 minutos ou quando áudio e vídeo têm durações diferentes em vários segundos.
Vídeos AVI sem marcação de tempo são sempre convertidos.

Se chegar o horário sem o preparo:

1. vídeo H.264 (yuv420p) com áudio AAC é enviado como está, com aviso no motivo;
2. senão, o programa usa outra gravação já pronta da mesma pasta;
3. se não houver, o item falha.

Os convertidos ficam em `%LOCALAPPDATA%\pascom-streaming\cache` e podem ser apagados com o
programa fechado.

## Arquivos

Em `%APPDATA%\pascom-streaming`: `config.json` (acesso ao Facebook e chaves do YouTube; **não
compartilhe**), `agenda.db`, `historico.json` e a pasta `logs`. Os logs não contêm chaves,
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
