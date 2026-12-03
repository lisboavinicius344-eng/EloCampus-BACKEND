-- Fotos dos equipamentos fora do PostgreSQL.
--
-- Cria a coluna com o endereço do arquivo no armazenamento (MinIO/S3) e
-- ajusta a regra que exigia a foto dentro da tabela. Não mexe nas fotos
-- que já existem: elas continuam funcionando até serem copiadas pelo
-- script migrar_arquivos_para_storage.py.
-- Rode ANTES do deploy do backend que usa a coluna. Pode rodar mais de
-- uma vez sem efeito colateral.

BEGIN;

ALTER TABLE equipamentos
    ADD COLUMN IF NOT EXISTS imagem_chave VARCHAR(200);

ALTER TABLE equipamentos
    DROP CONSTRAINT IF EXISTS equipamentos_imagem_completa;

-- Há foto (imagem_tipo) quando ela está no banco OU no armazenamento.
ALTER TABLE equipamentos
    ADD CONSTRAINT equipamentos_imagem_completa
    CHECK (((imagem IS NOT NULL) OR (imagem_chave IS NOT NULL)) = (imagem_tipo IS NOT NULL));

COMMENT ON COLUMN equipamentos.imagem_chave IS
    'Endereço da foto no armazenamento de arquivos (MinIO/S3). Quando preenchido, a foto não fica mais em "imagem".';

COMMIT;
