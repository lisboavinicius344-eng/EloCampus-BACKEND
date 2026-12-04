"""Documentos (comprovantes, fotos, notas, termos) guardados no armazenamento.

O arquivo vai para o armazenamento (MinIO/S3); o banco guarda só o endereço,
o tipo, o tamanho e o hash. O navegador nunca recebe credenciais do
armazenamento: abre o arquivo por um link temporário assinado pela API.

Imagens são comprimidas; PDFs são conferidos pelo conteúdo e limitados em
tamanho.
"""
import hashlib
import logging
import os
import re

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from database.conexao import Conexao
from services import armazenamento, imagem_equipamento, url_publica


logger = logging.getLogger(__name__)

TIPOS_REGISTRO = ("emprestimo", "equipamento", "solicitante")
TIPOS_DOCUMENTO = (
    "termo_responsabilidade", "comprovante", "fotografia", "nota_fiscal", "outro",
)
TIPOS_ARQUIVO = ("application/pdf", "image/jpeg", "image/png", "image/webp")

LIMITE_PADRAO = 10 * 1024 * 1024
# Fotos de documento (comprovantes, notas) precisam continuar legíveis:
# limite maior que o das fotos de equipamento (200 KB), mas ainda enxuto.
IMAGEM_TAMANHO_MAXIMO = 600 * 1024
IMAGEM_LADO_MAXIMO = 1800
VALIDADE_DO_LINK = 10 * 60


class DocumentoRecusado(Exception):
    """Pedido recusado; status é o código HTTP da resposta."""

    def __init__(self, mensagem, status):
        super().__init__(mensagem)
        self.status = status


def limite_em_bytes():
    try:
        return max(1, int(os.getenv("DOCUMENTO_MAX_BYTES", LIMITE_PADRAO)))
    except ValueError:
        return LIMITE_PADRAO


def _serializador():
    segredo = os.getenv("FLASK_SECRET_KEY")

    if not segredo:
        raise RuntimeError("FLASK_SECRET_KEY não configurada.")

    return URLSafeTimedSerializer(segredo, salt="elocampus-documento")


# ---------------------------------------------------------------- links
def assinar_link(documento_id):
    return _serializador().dumps(str(documento_id))


def verificar_link(documento_id, codigo):
    """True se o link é de verdade deste documento e ainda não venceu."""
    try:
        valor = _serializador().loads(codigo, max_age=VALIDADE_DO_LINK)
    except (BadSignature, SignatureExpired):
        return False

    return valor == str(documento_id)


def url_do_arquivo(documento_id, baixar=False):
    codigo = assinar_link(documento_id)
    url = url_publica.api(f"/documentos/{documento_id}/arquivo?t={codigo}")
    return f"{url}&baixar=1" if baixar else url


# ---------------------------------------------------------------- arquivo
def _tamanho_texto(bytes_):
    if bytes_ < 1024 * 1024:
        return f"{max(1, round(bytes_ / 1024))} KB"

    return f"{bytes_ / 1024 / 1024:.1f}".replace(".", ",") + " MB"


def nome_seguro(nome):
    """Só o nome do arquivo, sem pasta nem caracteres de controle."""
    nome = re.split(r"[\\/]", str(nome or ""))[-1]
    nome = re.sub(r"[\x00-\x1f\x7f\"]", "", nome).strip()

    return nome[:200] or "documento"


def preparar_arquivo(conteudo):
    """Confere o arquivo pelo conteúdo (não pelo que o cliente declarou) e
    comprime imagens. Retorna (conteudo, content_type).

    Levanta ValueError com a mensagem para a pessoa.
    """
    if not conteudo:
        raise ValueError("O arquivo está vazio.")

    if len(conteudo) > limite_em_bytes():
        raise ValueError(
            f"O arquivo excede o limite de {_tamanho_texto(limite_em_bytes())}."
        )

    if conteudo.startswith(b"%PDF-"):
        return conteudo, "application/pdf"

    # Qualquer outro formato precisa ser uma imagem válida.
    try:
        conteudo, tipo = imagem_equipamento.comprimir(
            conteudo, IMAGEM_TAMANHO_MAXIMO, IMAGEM_LADO_MAXIMO
        )
    except ValueError:
        raise ValueError(
            "Formato não aceito. Use PDF, JPG, PNG ou WEBP."
        ) from None

    if tipo not in TIPOS_ARQUIVO:
        raise ValueError("Formato não aceito. Use PDF, JPG, PNG ou WEBP.")

    return conteudo, tipo


def inserir(cursor, tipo_registro, registro_id, tipo_documento, descricao,
            nome_arquivo, conteudo, content_type, usuario_id=None,
            pasta="documentos"):
    """Guarda o arquivo e grava a linha, dentro da transação de quem chama.
    `pasta` é a pasta no armazenamento (os termos assinados vão para
    "termos"). Retorna o id do documento."""
    chave = armazenamento.nova_chave(pasta, tipo_registro, registro_id)
    armazenamento.enviar(chave, conteudo, content_type)

    cursor.execute("""
        INSERT INTO documentos (
            tipo_registro, registro_id, tipo_documento, descricao,
            nome_arquivo, content_type, tamanho, sha256, arquivo_chave,
            criado_por
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
    """, (
        tipo_registro, str(registro_id), tipo_documento, descricao,
        nome_seguro(nome_arquivo), content_type, len(conteudo),
        hashlib.sha256(conteudo).hexdigest(), chave, usuario_id,
    ))

    return cursor.fetchone()[0]


# ---------------------------------------------------------------- registro
def _dono(cursor, tipo_registro, registro_id):
    """Retorna (existe, solicitante_dono). O dono decide quem, além da
    equipe, pode ver os documentos."""
    if tipo_registro == "emprestimo":
        cursor.execute(
            "SELECT solicitante_id FROM emprestimos WHERE id = %s", (registro_id,)
        )
    elif tipo_registro == "equipamento":
        cursor.execute("SELECT NULL FROM equipamentos WHERE id = %s", (registro_id,))
    else:
        cursor.execute("SELECT id FROM solicitantes WHERE id = %s", (registro_id,))

    linha = cursor.fetchone()
    return (linha is not None, linha[0] if linha else None)


def _validar_registro(tipo_registro, registro_id):
    if tipo_registro not in TIPOS_REGISTRO:
        raise ValueError(
            "Tipo de registro inválido. Use: " + ", ".join(TIPOS_REGISTRO) + "."
        )

    registro_id = str(registro_id or "").strip()

    if tipo_registro in ("emprestimo", "equipamento"):
        if not registro_id.isdigit() or int(registro_id) <= 0:
            raise ValueError("Informe um registro_id numérico válido.")
        return int(registro_id)

    if not registro_id or len(registro_id) > 250:
        raise ValueError("Informe um registro_id válido.")

    return registro_id


def _pode_ver(usuario, tipo_registro, dono):
    if usuario["papel"] in ("admin", "operador"):
        return True

    # Aluno e professor: só o que é deles.
    return (
        tipo_registro in ("emprestimo", "solicitante")
        and dono is not None
        and dono == usuario.get("solicitante_id")
    )


_COLUNAS = """
    id, tipo_registro, registro_id, tipo_documento, descricao, nome_arquivo,
    content_type, tamanho, criado_em
"""


def _para_dict(linha):
    (documento_id, tipo_registro, registro_id, tipo_documento, descricao,
     nome, content_type, tamanho, criado_em) = linha

    return {
        "id": str(documento_id),
        "tipo_registro": tipo_registro,
        "registro_id": registro_id,
        "tipo_documento": tipo_documento,
        "descricao": descricao,
        "nome": nome,
        "content_type": content_type,
        "tamanho": tamanho,
        "tamanho_formatado": _tamanho_texto(tamanho),
        "criado_em": criado_em.isoformat() if criado_em else None,
        # Links temporários: vencem em 10 minutos. Recarregar a lista gera
        # links novos.
        "url": url_do_arquivo(documento_id),
        "download_url": url_do_arquivo(documento_id, baixar=True),
    }


def listar(usuario, tipo_registro, registro_id):
    registro_id = _validar_registro(tipo_registro, registro_id)

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            existe, dono = _dono(cursor, tipo_registro, registro_id)

            if not existe:
                raise DocumentoRecusado("Registro não encontrado.", 404)

            if not _pode_ver(usuario, tipo_registro, dono):
                raise DocumentoRecusado("Permissão insuficiente.", 403)

            cursor.execute(f"""
                SELECT {_COLUNAS} FROM documentos
                WHERE tipo_registro = %s AND registro_id = %s
                ORDER BY criado_em DESC, id
            """, (tipo_registro, str(registro_id)))
            linhas = cursor.fetchall()

    return [_para_dict(linha) for linha in linhas]


def enviar(usuario, tipo_registro, registro_id, tipo_documento, descricao,
           nome_arquivo, conteudo):
    """Upload feito pela equipe. Retorna o documento criado."""
    if usuario["papel"] not in ("admin", "operador"):
        raise DocumentoRecusado("Permissão insuficiente.", 403)

    if not armazenamento.configurado():
        raise armazenamento.ArmazenamentoIndisponivel(
            "O armazenamento de arquivos não está configurado."
        )

    registro_id = _validar_registro(tipo_registro, registro_id)
    tipo_documento = str(tipo_documento or "outro").strip()

    if tipo_documento not in TIPOS_DOCUMENTO:
        raise ValueError(
            "Tipo de documento inválido. Use: " + ", ".join(TIPOS_DOCUMENTO) + "."
        )

    descricao = str(descricao or "").strip()[:300] or None
    conteudo, content_type = preparar_arquivo(conteudo)

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            existe, _ = _dono(cursor, tipo_registro, registro_id)

            if not existe:
                raise DocumentoRecusado("Registro não encontrado.", 404)

            # O envio ao armazenamento acontece dentro da transação: se
            # falhar, nada é gravado.
            documento_id = inserir(
                cursor, tipo_registro, registro_id, tipo_documento, descricao,
                nome_arquivo, conteudo, content_type, usuario["id"],
            )
            cursor.execute(
                f"SELECT {_COLUNAS} FROM documentos WHERE id = %s", (documento_id,)
            )
            linha = cursor.fetchone()

    return _para_dict(linha)


def obter(usuario, documento_id):
    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                f"SELECT {_COLUNAS} FROM documentos WHERE id = %s", (documento_id,)
            )
            linha = cursor.fetchone()

            if linha is None:
                raise DocumentoRecusado("Documento não encontrado.", 404)

            _, dono = _dono(cursor, linha[1], _validar_registro(linha[1], linha[2]))

    if not _pode_ver(usuario, linha[1], dono):
        raise DocumentoRecusado("Permissão insuficiente.", 403)

    return _para_dict(linha)


def abrir_com_link(documento_id, codigo):
    """Conteúdo do arquivo para quem tem um link temporário válido.
    Retorna (conteudo, content_type, nome) ou None."""
    if not verificar_link(documento_id, codigo):
        return None

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute("""
                SELECT arquivo_chave, content_type, nome_arquivo
                FROM documentos WHERE id = %s
            """, (documento_id,))
            linha = cursor.fetchone()

    if linha is None:
        return None

    conteudo, _ = armazenamento.ler(linha[0])
    return conteudo, linha[1], linha[2]


def remover_do_armazenamento(chaves):
    """Apaga arquivos que perderam a linha no banco (ver zerar dados)."""
    for chave in chaves:
        armazenamento.remover(chave)
