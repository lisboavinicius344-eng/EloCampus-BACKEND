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

## Termo de responsabilidade e assinatura (proposta, falta decidir)

Ainda **não implementado**: o texto dizia que é decisão coletiva. Proposta
para a equipe discutir (e para a Ana Clara dar a palavra final):

1. Ao registrar o empréstimo, o sistema gera o **termo em PDF** (dados da
   pessoa, equipamentos, prazo, regras) e cria um **link de assinatura**
   com validade (ex.: 72 h), de uso único.
2. O link vai por e-mail (pelo n8n, como a senha provisória). A pessoa abre,
   lê o termo, confirma a identidade (matrícula) e marca "li e concordo".
3. Ao assinar, o sistema grava no PDF a data, a hora e o IP, calcula o
   **hash (SHA-256)** do arquivo, salva o PDF assinado no armazenamento e
   envia a cópia por e-mail. O banco guarda só: empréstimo, situação
   (pendente, assinado, expirado), data, IP, hash e endereço do arquivo.
4. Sem termo assinado, o que acontece? **(decidir)** Bloquear a entrega do
   equipamento, só avisar a equipe ou só marcar como pendente.

Perguntas em aberto: o termo vale por empréstimo ou um por semestre? Aluno
menor de idade? Quem pode ver os termos (admin, operador)? Por quanto tempo
guardar (LGPD)? A assinatura eletrônica simples (aceite + hash + IP) basta
ou a instituição exige outro nível? Isso precisa de validação de quem
responde pela instituição, não só da equipe técnica.
