# Backup automático

Copia o **banco** e os **arquivos** (fotos, termos, comprovantes) para o
Google Drive, **criptografados** antes de sair do servidor. Os dumps têm
senhas (em hash), e-mails e matrículas: sem criptografia, quem acessar a
conta do Google leria tudo.

> Este serviço foi escrito e conferido na sintaxe, mas **ainda não foi
> executado de ponta a ponta** (precisa do banco, do armazenamento e da
> conta do Google reais). Teste uma vez à mão e **teste a restauração**
> antes de confiar nele.

## O que roda

`backup.sh`, uma vez por execução: dump do banco (`pg_dump`, conferido com
`pg_restore --list`), criptografia AES-256, envio, limpeza dos dumps com
mais de 30 dias e cópia do bucket de arquivos (com `rclone crypt`).
A cópia dos arquivos **nunca apaga** nada no Drive.

## Variáveis (no serviço de backup do Easypanel)

| Variável | Para quê |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | As mesmas do backend |
| `STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, `STORAGE_BUCKET`, `STORAGE_SECURE` | As mesmas do backend. Sem `STORAGE_ENDPOINT`, só o banco é copiado |
| `BACKUP_PASSPHRASE` | Senha da criptografia. **Sem ela, o backup não abre.** Guarde também fora do servidor (gerenciador de senhas) |
| `BACKUP_DESTINO` | Pasta no Drive, ex.: `gdrive:ElocampusBackups` |
| `BACKUP_DIAS_BANCO` | Quantos dias de dumps manter (padrão 30) |
| `BACKUP_PING_URL` | Opcional: URL de "push" do Uptime Kuma, avisada só quando o backup dá certo |
| `RCLONE_CONFIG_GDRIVE_TYPE=drive`, `RCLONE_CONFIG_GDRIVE_CLIENT_ID`, `RCLONE_CONFIG_GDRIVE_CLIENT_SECRET`, `RCLONE_CONFIG_GDRIVE_TOKEN` | Acesso ao Drive (abaixo) |

## Ligar a conta do Google (passo que só a pessoa dona da conta faz)

1. Na conta que vai guardar os backups, abrir o Google Cloud Console, criar
   um projeto, ativar a **Google Drive API** e criar um **ID do cliente
   OAuth** do tipo *Aplicativo para computador*.
2. **Publicar o app** (status "Em produção", mesmo sem verificação). Em modo
   de teste, o Google invalida o token a cada 7 dias e o backup para.
3. Num computador com navegador e o `rclone` instalado:
   `rclone authorize "drive" "<CLIENT_ID>" "<CLIENT_SECRET>"`
   Entre com a conta, autorize, e copie o JSON que aparece no terminal
   para `RCLONE_CONFIG_GDRIVE_TOKEN`.
4. Conferir o e-mail da conta antes: o enunciado cita duas grafias
   (`elocampos.estagio` e `estagio.elocampos`). **Não adivinhe**.

Não grave o token nem a `BACKUP_PASSPHRASE` no repositório.

## Publicar e agendar

1. No Easypanel, criar um serviço a partir de `backup/Dockerfile`
   (contexto `backup/`, com `PG_VERSION` igual ao do servidor do banco).
2. Preencher as variáveis acima.
3. Adicionar um **Cron Job** do serviço, ex.: `0 3 * * *` (3h da manhã),
   com o comando `sh /backup.sh`.
4. Rodar uma vez na mão e conferir o Drive.

## Restaurar (teste isto uma vez por mês, num banco vazio)

```sh
rclone copyto gdrive:ElocampusBackups/banco/banco-AAAA-MM-DD_HHMM.dump.gpg banco.dump.gpg
gpg --batch --passphrase "$BACKUP_PASSPHRASE" --output banco.dump --decrypt banco.dump.gpg
pg_restore --no-owner --dbname "postgresql://usuario:senha@host/banco_novo" banco.dump
```

Os arquivos: `rclone copy CRIPTO: ./arquivos` (com as mesmas variáveis
`RCLONE_CONFIG_CRIPTO_*` do script) e depois reenviar ao bucket.
