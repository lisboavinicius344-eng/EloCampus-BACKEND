-- Documentos (arquivos no armazenamento) e termos de responsabilidade.
--
-- Tabelas novas: não mexem em nada que já existe. Rode ANTES do deploy do
-- backend que as usa (a rotina "zerar dados" também passa a consultá-las).
-- Pode rodar mais de uma vez sem efeito colateral.

BEGIN;

CREATE TABLE IF NOT EXISTS documentos (
    id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    tipo_registro   VARCHAR(20)  NOT NULL,
    registro_id     VARCHAR(250) NOT NULL,
    tipo_documento  VARCHAR(40)  NOT NULL,
    descricao       VARCHAR(300),
    nome_arquivo    VARCHAR(200) NOT NULL,
    content_type    VARCHAR(100) NOT NULL,
    tamanho         BIGINT       NOT NULL,
    sha256          CHAR(64)     NOT NULL,
    arquivo_chave   VARCHAR(200) NOT NULL UNIQUE,
    criado_em       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    criado_por      UUID         REFERENCES usuarios (id),

    CONSTRAINT documentos_tipo_registro_valido
        CHECK (tipo_registro IN ('emprestimo', 'equipamento', 'solicitante')),
    CONSTRAINT documentos_tipo_documento_valido
        CHECK (tipo_documento IN ('termo_responsabilidade', 'comprovante',
                                  'fotografia', 'nota_fiscal', 'outro')),
    CONSTRAINT documentos_tamanho_positivo
        CHECK (tamanho > 0)
);

CREATE INDEX IF NOT EXISTS documentos_registro_idx
    ON documentos (tipo_registro, registro_id, criado_em DESC);

COMMENT ON TABLE documentos IS
    'Documentos de equipamentos, empréstimos e solicitantes. O arquivo fica no armazenamento (MinIO/S3); aqui ficam só o endereço, o tipo, o tamanho e o hash.';
COMMENT ON COLUMN documentos.registro_id IS
    'Texto porque os registros misturam ids numéricos (equipamento, empréstimo) e UUID em texto (solicitante).';

CREATE TABLE IF NOT EXISTS termos_responsabilidade (
    id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    emprestimo_id   BIGINT       NOT NULL UNIQUE REFERENCES emprestimos (id),
    solicitante_id  VARCHAR(250) NOT NULL REFERENCES solicitantes (id),
    token_hash      CHAR(64)     NOT NULL UNIQUE,
    status          VARCHAR(20)  NOT NULL DEFAULT 'pendente',
    texto_versao    VARCHAR(40)  NOT NULL,
    expira_em       TIMESTAMPTZ  NOT NULL,
    criado_em       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    enviado_em      TIMESTAMPTZ,
    assinado_em     TIMESTAMPTZ,
    assinado_nome   VARCHAR(160),
    assinado_ip     VARCHAR(64),
    documento_id    UUID         REFERENCES documentos (id),

    CONSTRAINT termos_status_valido
        CHECK (status IN ('pendente', 'assinado', 'cancelado')),
    CONSTRAINT termos_assinado_completo
        CHECK (status <> 'assinado'
               OR (assinado_em IS NOT NULL AND documento_id IS NOT NULL))
);

COMMENT ON TABLE termos_responsabilidade IS
    'Termo de responsabilidade de cada empréstimo, assinado por link. O PDF assinado é um documento (tabela documentos).';
COMMENT ON COLUMN termos_responsabilidade.token_hash IS
    'SHA-256 do código do link. O código em si nunca é gravado.';
COMMENT ON COLUMN termos_responsabilidade.expira_em IS
    'Validade do link. "Expirado" não é gravado: é pendente com esta data no passado.';

COMMIT;
