# Bot de verificação para Discord

## O que ele faz
- Recebe imagens somente no canal configurado.
- No modo manual, cria uma solicitação com botões ✅ Aprovar e ❌ Recusar.
- Informa ao usuário que a print está em análise.
- Ao aprovar, entrega o cargo Verificado e avisa o usuário.
- `/autoaprovar horario:22:00` agenda a ativação automática contínua.
- Quando o modo automático ativa, aprova também todas as solicitações pendentes.
- `/desativar_auto` volta ao modo manual.
- `/status_verificacao` mostra o estado do sistema.
- Guarda estado e solicitações em `data.json`, inclusive após reiniciar.

## Instalação no Windows
1. Instale Python 3.10 ou superior: https://www.python.org/downloads/
2. Extraia a pasta do ZIP.
3. Abra o Prompt de Comando dentro da pasta.
4. Execute:
   ```bash
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
5. Renomeie `.env.example` para `.env` e preencha os IDs e o token.
6. Execute:
   ```bash
   py bot.py
   ```

## Criar e configurar o bot no Discord
1. Acesse https://discord.com/developers/applications
2. Crie uma aplicação e adicione um Bot.
3. Em **Bot**, ative `SERVER MEMBERS INTENT` e `MESSAGE CONTENT INTENT`.
4. Em OAuth2 > URL Generator, marque `bot` e `applications.commands`.
5. Permissões recomendadas: View Channels, Send Messages, Read Message History,
   Embed Links, Attach Files e Manage Roles.
6. Convide o bot para o servidor.
7. No Discord, Configurações > Avançado > ative **Modo Desenvolvedor**.
8. Clique com o botão direito no servidor, canal, cargo Verificado e cargos da equipe
   para copiar os IDs correspondentes.
9. No servidor, coloque o cargo do bot acima do cargo Verificado na hierarquia.
10. Preencha o `.env` e inicie o bot.

## Comandos
- `/autoaprovar horario:22:00` — agenda para a próxima ocorrência desse horário.
  Se o horário de hoje já passou, agenda para o dia seguinte. A ativação é única;
  o modo fica ligado continuamente até `/desativar_auto`.
- `/desativar_auto` — desliga o modo automático.
- `/status_verificacao` — mostra modo e quantidade de pendentes.

## Importante
- O modo automático aprova qualquer mensagem com anexo de imagem no canal configurado.
  Ele não verifica visualmente se a pessoa cumpriu as instruções da comunidade.
- Ao ativar, todas as solicitações pendentes são aprovadas também.
- Use apenas em um canal exclusivo de verificação.
- O bot precisa permanecer online para executar o horário agendado.
- O token é uma senha: não envie para ninguém nem publique em prints.
- Se o bot não entregar o cargo, confira se ele tem `Manage Roles` e se seu cargo
  está acima do cargo Verificado.
- O estado é salvo localmente em `data.json`; mantenha backup desse arquivo.
