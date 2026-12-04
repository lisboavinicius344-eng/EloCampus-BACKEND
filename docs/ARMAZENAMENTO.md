# Armazenamento de arquivos fora do PostgreSQL

Objetivo: o banco guarda **dados**; arquivos (fotos, termos, comprovantes,
documentos) ficam num armazenamento próprio, e o banco guarda só o endereço.

## Decisões já tomadas no código

- **Protocolo S3.** O back usa o cliente `minio`, que fala S3. Serve para o
  MinIO e para qualquer alternativa compatível (Garage, SeaweedFS,
  Cloudflare R2, Backblaze B2). Trocar de ferramenta é mudar as variáveis
  `STORAGE_*`, não o código. Antes de escolher, confira qual imagem do MinIO
  está disponível e a licença (AGPL) para o uso da instituição.
- **Só o endereço no banco.** Fotos: coluna `equipamentos.imagem_chave`.
  A foto continua sendo servida pelo back em
  `GET /equipamentos/{id}/imagem` (pública, como antes): **o front não muda**.
  O bucket fica **privado**.
- **Sempre comprimido.** Fotos: o back já reduz para no máximo 200 KB antes
  de guardar. O mesmo vale para qualquer imagem nova. Outros documentos terão
  limite de tamanho; PDFs gerados pelo sistema já saem enxutos.
- **Nome de arquivo único** (`equipamentos/{id}/{uuid}`): trocar a foto cria
  um arquivo novo, e o antigo é apagado só depois que a troca valeu.
- **Sem configuração, nada muda.** Sem `STORAGE_*`, as fotos continuam no
  banco. Dá para subir o código antes de ter o MinIO.
- **Armazenamento fora do ar:** o pedido falha em poucos segundos com 503 e
  mensagem clara (nunca trava o servidor).

## Variáveis do back

`STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`,
`STORAGE_BUCKET` (padrão `elocampus`), `STORAGE_SECURE` (padrão `true`),
`STORAGE_REGION` (opcional). Exemplo em `backend/.env.example`.

## Passo a passo para colocar no ar (nesta ordem)

1. **Criar o armazenamento** no Easypanel (MinIO ou alternativa), com
   **volume persistente**. Criar um usuário de acesso só para o app (não usar
   o administrador).
2. **Rodar a migração** `backend/database/migracoes/003_arquivos_fora_do_banco.sql`
   no banco de produção (antes do deploy; é segura e repetível).
3. **Preencher as variáveis `STORAGE_*`** no serviço do back e fazer o deploy.
4. **Testar:** trocar a foto de um equipamento pelo site e abrir a foto.
5. **Copiar as fotos antigas** (na pasta `backend`):
   `python migrar_arquivos_para_storage.py copiar` (conta) e depois
   `... copiar --executar` (copia, **lê de volta e compara** cada foto).
6. **Backup** do banco e do armazenamento (veja `backup/README.md`) e
   conferir algumas fotos antigas no site.
7. **Só então apagar do banco:** `python migrar_arquivos_para_storage.py apagar --executar`.
   Ele só apaga a foto cujo arquivo guardado for **idêntico** ao do banco.
8. Rodar `VACUUM FULL equipamentos;` fora do horário de uso, para o
   PostgreSQL devolver o espaço. (Na sequência, uma migração futura pode
   remover a coluna `imagem`.)

## Backup

`backup/`: dump do banco e cópia dos arquivos para o Google Drive,
criptografados, agendados pelo Easypanel. Precisa que a dona da conta do
Google faça a autorização uma vez. **Ainda não foi executado de ponta a
ponta**: teste o backup e a restauração.

## Documentos e termo de responsabilidade

**Implementados no back** (contrato do front em
`docs/CONTRATO-DOCUMENTOS-E-TERMOS.md`; rotas em `docs/API.md`, seções 19 e
20). O termo vem **desligado**: só liga com `TERMOS_ATIVOS=true`, e isso só
deve acontecer **depois que o backup estiver funcionando e testado**.

Como funciona (decisão da equipe: **assinatura desenhada, presencial**):

1. **Empréstimo:** a última etapa do passo a passo é "Assinar". A pessoa lê o
   termo e desenha a assinatura no quadro, na frente do funcionário.
2. **Reserva:** reservar não exige assinatura. Ela acontece na retirada, no
   botão "Entregar agora".
3. O sistema gera o PDF com o desenho, guarda no armazenamento **como
   documento do empréstimo** e grava só o vínculo e o hash, tudo na mesma
   transação do empréstimo. A assinatura é obrigatória: sem ela, nada é
   registrado. A pessoa recebe a cópia por e-mail.
4. **Plano B:** link por e-mail com "concordo", para quando a pessoa não
   está presente (a equipe pede pelo botão de enviar assinatura).
5. Documentos avulsos (comprovantes, fotos, notas) seguem o mesmo caminho:
   upload pela equipe, imagens comprimidas, link temporário para abrir.

Para colocar no ar (nesta ordem):

1. **Migração `004_documentos_e_termos.sql`** no banco, antes do deploy (cria
   as tabelas `documentos` e `termos_responsabilidade`; a rotina "zerar dados"
   também passa a consultá-las).
2. Deploy do back. Os **documentos** já funcionam com o armazenamento
   configurado; os **termos** continuam desligados.
3. Backup funcionando e **restauração testada**.
4. Só então `TERMOS_ATIVOS=true` (e `SITE_URL`, se o endereço do site for
   outro) no back e novo deploy.

Decisões que **precisam da validação da equipe e de quem responde pela
instituição** (o código foi feito com estes padrões e é fácil de mudar):

- **O texto do termo** é o do modelo enviado pela equipe da UFOB
  (`services/termo_texto.py`). Falta a revisão de quem responde pela
  instituição. Ao mudar uma cláusula, mude a `VERSAO`: cada termo guarda a
  versão que a pessoa leu. O layout do PDF fica em `services/termo_pdf.py`.
- **Acessórios:** a coluna saiu do termo por decisão da equipe (o sistema não
  tem esse dado).
- **Assinatura eletrônica simples:** desenho + data + hora + IP da máquina +
  quem registrou a entrega + hash do arquivo. Se a instituição exigir outro
  nível (certificado digital, por exemplo), é uma decisão fora do código.
- **A assinatura é obrigatória** na retirada (empréstimo e "Entregar agora").
  Se o armazenamento estiver fora do ar, a retirada não é registrada.
- **Validade do link:** 72 horas (`TERMO_VALIDADE_HORAS`); a equipe pode gerar
  outro quando quiser.
- **Guarda e LGPD:** por quanto tempo guardar, quem acessa e o que fazer ao
  zerar os dados (hoje, "zerar dados" apaga os termos e os arquivos de
  empréstimos e equipamentos, mas preserva os documentos de solicitantes).

### Pastas no bucket

| Pasta | O que guarda |
|---|---|
| `equipamentos/{id}/{uuid}` | fotos dos equipamentos |
| `termos/emprestimo/{id}/{uuid}` | PDFs dos termos de responsabilidade assinados |
| `documentos/{tipo}/{id}/{uuid}` | demais anexos enviados pela equipe |

**E-mail com o termo assinado.** Depois de salvar a assinatura, o back chama o workflow `termo-assinado` do n8n (`POST {N8N_WEBHOOK_BASE_URL}/termo-assinado`, ou a URL completa em `N8N_TERMO_ASSINADO_WEBHOOK_URL`, com o cabeçalho `X-EloCampus-Webhook-Secret`). Corpo: `emprestimo_id`, `nome`, `email`, `assinado_em` (ISO, -03:00) e `arquivo_url` (link temporário de 15 min para baixar o PDF). O n8n baixa o PDF e envia o e-mail com anexo e cópia para a conta do estágio. Se o workflow não estiver publicado ou não responder, o back envia o e-mail antigo, com o link do termo.

O termo assinado é gravado em `termos/` por `termo_service` (constante `PASTA_DOS_TERMOS`). Backup e regras de acesso podem tratar essa pasta à parte.
