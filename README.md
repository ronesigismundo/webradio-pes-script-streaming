# Terços automáticos no YouTube e no Facebook

**Para agendar e transmitir os terços gravados sem OBS**, use o programa próprio:
[AGENDADOR_WINDOWS.md](AGENDADOR_WINDOWS.md). Com ele em uso, mantenha **desligado** o
agendador do script do OBS, para não transmitir em dobro. O texto abaixo trata do script do
OBS, usado nas lives manuais.

Script para o OBS (30 ou mais novo, pensado para o 32.0.1) no Windows:

| Situação | O que acontece |
|---|---|
| Terço agendado (15h e 18h) | A transmissão principal vai, só durante o terço, para a chave do YouTube daquele terço. O Facebook recebe uma live nova por uma saída própria do script. |
| Live manual (botão ou atalho) | O script cria a live no Facebook e a transmissão principal vai para ela, sem clique. O YouTube continua sendo ligado no Aitum. |
| **Iniciar transmissão** normal | O script não interfere. É o plano B. |

Nada muda no perfil do OBS nem no Aitum: o serviço original da transmissão principal volta
no fim. A instalação está em [SETUP_WINDOWS.md](SETUP_WINDOWS.md).

| Arquivo | Função |
|---|---|
| `tercos_obs.py` | Script carregado no OBS: painel, agendador e estados da transmissão |
| `obs_saidas.py` | Troca temporária de serviço e saída extra do Facebook |
| `rodizio.py` | Escolha do vídeo, histórico e horários (sem OBS) |
| `live_facebook.py` | Criação e encerramento da live em segundo plano (sem OBS) |
| `facebook_api.py` | Chamadas à API da Meta |
| `configurar_facebook.py` | Token, escolha da Página e teste da API |
| `Agendador.pyw`, `painel.py` | Agendador de Terços ao Vivo: abertura e tela |
| `agenda.py`, `transmissor.py`, `transmissao.py`, `preparo.py` | Agenda, disparo, envio e conversão |
| `midia.py`, `processos.py` | Comandos e execução do ffmpeg |
| `youtube/regras.py` | Aba **Programar transmissão**: modelos `.json`, datas, validações e ordem cronológica |
| `youtube/login.py`, `youtube/api.py` | Login Google (loopback com PKCE) e YouTube Data API |
| `youtube/publicacao.py`, `youtube/miniatura.py` | Publicação, organização de playlist e miniaturas |
| `youtube/tela*.py`, `youtube/widgets.py`, `youtube/tarefas.py` | Telas da aba e trabalho em segundo plano |
| `tela_logs.py` | Aba **Logs** |
| `calendario.py`, `tema.py` | Campo de data com calendário; cores, fontes e estilos |
| `configuracao.py`, `registro.py`, `trava.py`, `caminhos.py` | Configuração, log, travas e caminhos |
| `textos/` | Título (1ª linha) e descrição de cada terço, com `{data}`, `{misterio}` e `{pessoa}` |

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

A API já foi validada; use o teste ao trocar de computador, de Página ou de token.

1. No OBS, em **Configurações > Transmissão**, anote o servidor e a chave atuais.
2. Rode `python configurar_facebook.py testar`, use o servidor e a chave exibidos e inicie a
   transmissão.
3. Confirme dois pontos:
   - a live entrou no ar sem clique no Facebook;
   - alguém sem papel no app conseguiu assistir.
4. Restaure o servidor e a chave originais.

Se só você enxergar a live, verifique se o app está em modo de desenvolvimento.
Se for preciso, publique o app e repita o teste.

## 5. Usar o script

### Vídeos

```
videos/
  misericordia/
  mariano/gozosos/     segunda e sábado
  mariano/dolorosos/   terça e sexta
  mariano/gloriosos/   quarta e domingo
  mariano/luminosos/   quinta
```

O nome do arquivo identifica a pessoa (`maria.mp4`). Toca a gravação usada há mais tempo
(as nunca usadas primeiro), evitando quem apareceu no último terço do mesmo tipo.
Formatos: mp4, mkv, mov, m4v, flv, ts, avi e webm.

### Painel

| Campo ou botão | Uso |
|---|---|
| Ativar agendador dos terços | Desligado por padrão |
| Enviar os terços ao Facebook | Não afeta a live manual |
| Horários, pasta dos vídeos, cena e fonte de mídia | Configuração dos terços |
| Chaves do YouTube | Uma por terço; sem a chave, o terço não é transmitido |
| Próximo terço | Gravação que será escolhida; reabra a janela para atualizar |
| Título e descrição da live manual | Aceitam `{data}` |
| Iniciar live no Facebook sem clique | Também disponível como atalho do OBS |
| Testar conexão com o Facebook | Só leitura; o resultado aparece no Log de script |
| Encerrar Facebook | No terço, o YouTube continua. Na live manual, a transmissão principal para |

### Regras dos terços

- O horário tolera 10 minutos de atraso (OBS aberto tarde); depois disso o terço é pulado.
- Ao ativar o agendador ou mudar um horário, um horário que já passou não dispara no mesmo
  dia. O horário usa o formato `HH:MM` e é aceito 5 segundos após a última tecla.
- Com transmissão no ar ou live manual em preparação, o terço é pulado.
- O vídeo começa quando o YouTube e o Facebook estão no ar, ou 30 segundos depois do
  YouTube se o Facebook não vier. Falha no Facebook não interrompe o YouTube.
- A transmissão encerra no fim do vídeo, com limite de 60 minutos.
- O histórico fica em `historico.json`, ao lado do `config.json`. A gravação só é anotada
  quando começa a tocar.
- Se o Facebook recusar o post cruzado, a live é criada só na Página principal, com aviso no log.

## Testes automatizados

    python -m unittest discover tests

Os testes usam um `obspython` e um ffmpeg falsos e não acessam a rede.
