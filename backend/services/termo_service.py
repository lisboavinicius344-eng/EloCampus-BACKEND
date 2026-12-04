"""Termo de responsabilidade: gerado no empréstimo, assinado por link.

Fluxo (contrato em docs/CONTRATO-DOCUMENTOS-E-TERMOS.md do front):
1. Ao registrar um empréstimo (com TERMOS_ATIVOS=true), nasce um termo
   pendente e a pessoa recebe por e-mail um link com validade.
2. Na página do link ela abre o PDF do termo, confere e manifesta a
   concordância. O sistema gera o PDF final com a assinatura eletrônica
   (data, hora e IP), guarda no armazenamento como documento do empréstimo e
   grava só o vínculo no banco.
3. A pessoa recebe um e-mail com o link do termo assinado.

O código do link nunca é gravado: só o seu SHA-256. O termo não bloqueia o
empréstimo; fica pendente para a equipe cobrar.
"""
import hashlib
import logging
import os
import re
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from database.conexao import Conexao
from services import (
    armazenamento, documento_service, historico_service, termo_pdf,
    termo_texto, url_publica,
)
from services.lembrete_service import _html
from services.n8n_service import _notificar, url_webhook


logger = logging.getLogger(__name__)

WEBHOOK = "N8N_EMAIL_WEBHOOK_URL"
VALIDADE_PADRAO_HORAS = 72
TIPO_PDF = "application/pdf"
VALIDADE_DO_LINK_DE_LEITURA = 10 * 60


class TermoRecusado(Exception):
    """Pedido que não pode ser atendido; status é o código HTTP."""

    def __init__(self, mensagem, status):
        super().__init__(mensagem)
        self.status = status


def ativos():
    """Termos ligados: TERMOS_ATIVOS=true e armazenamento pronto (o PDF
    assinado não tem onde ficar sem ele)."""
    return (
        os.getenv("TERMOS_ATIVOS", "").strip().lower() == "true"
        and armazenamento.configurado()
    )


def _validade():
    try:
        horas = int(os.getenv("TERMO_VALIDADE_HORAS", VALIDADE_PADRAO_HORAS))
    except ValueError:
        horas = VALIDADE_PADRAO_HORAS

    return timedelta(hours=min(max(horas, 1), 24 * 30))


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _novo_token():
    token = secrets.token_urlsafe(32)
    return token, _hash(token)


def _site():
    return os.getenv("SITE_URL", "https://elocampus.com.br").strip().rstrip("/")


def link_de_assinatura(token):
    return f"{_site()}/pages/termo-assinatura.html?token={token}"


def _normalizar(texto):
    sem_acento = unicodedata.normalize("NFKD", str(texto or ""))
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def status_efetivo(status, expira_em, agora=None):
    """"expirado" não é gravado: é pendente com o prazo vencido."""
    agora = agora or datetime.now(timezone.utc)

    if status == "pendente" and expira_em <= agora:
        return "expirado"

    return status


def _status_para_o_front(status, expira_em, enviado_em):
    """Os nomes que o front reconhece: pendente, aguardando_assinatura,
    assinado, expirado, cancelado."""
    efetivo = status_efetivo(status, expira_em)

    if efetivo == "pendente" and enviado_em:
        return "aguardando_assinatura"

    return efetivo


# ---------------------------------------------------------------- links de leitura
def _serializador():
    segredo = os.getenv("FLASK_SECRET_KEY")

    if not segredo:
        raise RuntimeError("FLASK_SECRET_KEY não configurada.")

    return URLSafeTimedSerializer(segredo, salt="elocampus-termo")


def verificar_link_de_leitura(termo_id, codigo):
    try:
        valor = _serializador().loads(codigo, max_age=VALIDADE_DO_LINK_DE_LEITURA)
    except (BadSignature, SignatureExpired):
        return False

    return valor == str(termo_id)


def _url_da_equipe(termo_id):
    codigo = _serializador().dumps(str(termo_id))
    return url_publica.api(f"/termos/{termo_id}/documento?t={codigo}")


# ---------------------------------------------------------------- consultas
_BASE = """
    SELECT t.id, t.emprestimo_id, t.status, t.expira_em, t.texto_versao,
           t.solicitante_id, t.criado_em, t.enviado_em, t.assinado_em,
           t.assinado_nome, t.documento_id,
           s.nome, s.matricula, s.email,
           e.data_emprestimo, e.data_prevista_devolucao
    FROM termos_responsabilidade t
    JOIN solicitantes s ON s.id = t.solicitante_id
    JOIN emprestimos e ON e.id = t.emprestimo_id
"""

_ITENS = """
    SELECT eq.id, eq.nome, eq.numero_patrimonio
    FROM itens_emprestimo ie
    JOIN equipamentos eq ON eq.id = ie.equipamento_id
    WHERE ie.emprestimo_id = %s
    ORDER BY ie.id
"""


class _Termo:
    """Uma linha de _BASE com nomes, para não depender de posições."""

    CAMPOS = (
        "id", "emprestimo_id", "status", "expira_em", "texto_versao",
        "solicitante_id", "criado_em", "enviado_em", "assinado_em",
        "assinado_nome", "documento_id", "nome", "matricula", "email",
        "retirada", "prevista",
    )

    def __init__(self, linha):
        for campo, valor in zip(self.CAMPOS, linha):
            setattr(self, campo, valor)

    @property
    def situacao(self):
        return _status_para_o_front(self.status, self.expira_em, self.enviado_em)


def _por_token(cursor, token, travar=False):
    cursor.execute(
        _BASE + " WHERE t.token_hash = %s" + (" FOR UPDATE OF t" if travar else ""),
        (_hash(token),),
    )
    linha = cursor.fetchone()

    if linha is None:
        raise TermoRecusado(
            "Link inválido, expirado ou revogado. Peça um novo à equipe do acervo.",
            404,
        )

    return _Termo(linha)


def _por_emprestimo(cursor, emprestimo_id, travar=False):
    cursor.execute(
        _BASE + " WHERE t.emprestimo_id = %s" + (" FOR UPDATE OF t" if travar else ""),
        (emprestimo_id,),
    )
    linha = cursor.fetchone()
    return _Termo(linha) if linha else None


def _equipamentos(cursor, emprestimo_id):
    cursor.execute(_ITENS, (emprestimo_id,))
    return cursor.fetchall()


def _dados_do_pdf(termo, itens, assinatura=None):
    return {
        "id": str(termo.id),
        "texto_versao": termo.texto_versao,
        "solicitante": {
            "nome": termo.nome, "matricula": termo.matricula, "email": termo.email,
        },
        "emprestimo": {
            "id": termo.emprestimo_id, "retirada": termo.retirada,
            "prevista": termo.prevista,
        },
        "itens": [(n, p) for _, n, p in itens],
        "assinatura": assinatura,
    }


def _para_dict(termo, itens, url=None, link_assinatura=None):
    """O objeto de termo do contrato com o front."""
    nomes = ", ".join(n for _, n, _ in itens)
    resposta = {
        "id": str(termo.id),
        "status": termo.situacao,
        "emprestimo_id": termo.emprestimo_id,
        "solicitante_nome": termo.nome,
        "equipamento_nome": nomes,
        "equipamentos": [
            {"id": i, "nome": n, "numero_patrimonio": p} for i, n, p in itens
        ],
        "gerado_em": termo.criado_em.isoformat(),
        "atualizado_em": (termo.assinado_em or termo.enviado_em or termo.criado_em).isoformat(),
        "expira_em": termo.expira_em.isoformat(),
        "enviado_em": termo.enviado_em.isoformat() if termo.enviado_em else None,
        "assinado_em": termo.assinado_em.isoformat() if termo.assinado_em else None,
        "assinado_nome": termo.assinado_nome,
        "texto_versao": termo.texto_versao,
    }

    if url:
        resposta["url"] = url

    if link_assinatura:
        resposta["link_assinatura"] = link_assinatura

    return resposta


def _checar_acesso(usuario, termo):
    if usuario["papel"] in ("admin", "operador"):
        return

    if termo.solicitante_id != usuario.get("solicitante_id"):
        raise TermoRecusado("Permissão insuficiente.", 403)


def do_emprestimo(usuario, emprestimo_id):
    """O termo do empréstimo, para a equipe ou para a própria pessoa.
    Retorna None se o empréstimo ainda não tem termo (não é erro: a tela
    mostra "Não gerado" e oferece gerar)."""
    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            termo = _por_emprestimo(cursor, emprestimo_id)

            if termo is None:
                return None

            _checar_acesso(usuario, termo)
            itens = _equipamentos(cursor, emprestimo_id)
            documento_id = termo.documento_id

    # Assinado: o PDF final. Antes disso: o PDF para conferência.
    url = (
        documento_service.url_do_arquivo(documento_id)
        if documento_id else _url_da_equipe(termo.id)
    )
    return _para_dict(termo, itens, url=url)


def obter_publico(token):
    """Dados para a página do link. Não revela matrícula nem e-mail."""
    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            termo = _por_token(cursor, token)
            itens = _equipamentos(cursor, termo.emprestimo_id)

    resposta = _para_dict(
        termo, itens,
        url=url_publica.api(f"/termos/assinatura/{token}/documento"),
    )
    resposta["exige_matricula"] = bool(termo.matricula)
    return resposta


# ---------------------------------------------------------------- criação
def criar_com_seguranca(emprestimo):
    """Chamado ao registrar o empréstimo. Nunca derruba o empréstimo."""
    if not ativos():
        return

    try:
        criado = criar_para_emprestimo(emprestimo)

        if criado:
            _enviar_link(emprestimo["id"], emprestimo["solicitante_id"], criado[1])
    except Exception:
        logger.exception(
            "Não foi possível criar o termo do empréstimo %s.", emprestimo.get("id")
        )


def criar_para_emprestimo(emprestimo):
    """Cria o termo pendente. Retorna (id, token) ou None se já existe."""
    token, token_hash = _novo_token()

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute("""
                INSERT INTO termos_responsabilidade
                    (emprestimo_id, solicitante_id, token_hash, texto_versao, expira_em)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (emprestimo_id) DO NOTHING
                RETURNING id
            """, (
                emprestimo["id"], emprestimo["solicitante_id"], token_hash,
                termo_texto.VERSAO, datetime.now(timezone.utc) + _validade(),
            ))
            linha = cursor.fetchone()

    return (linha[0], token) if linha else None


def gerar(usuario, emprestimo_id):
    """Gera o termo de forma idempotente (para empréstimos feitos antes de
    os termos serem ligados). Retorna o termo, sem link de assinatura."""
    if not ativos():
        raise TermoRecusado("Os termos de responsabilidade não estão ativados.", 409)

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                "SELECT solicitante_id FROM emprestimos WHERE id = %s", (emprestimo_id,)
            )
            emprestimo = cursor.fetchone()

    if emprestimo is None:
        raise TermoRecusado("Empréstimo não encontrado.", 404)

    criar_para_emprestimo({"id": emprestimo_id, "solicitante_id": emprestimo[0]})
    return do_emprestimo(usuario, emprestimo_id)


def _enviar_link(emprestimo_id, solicitante_id, token):
    """Envia o link por e-mail. Retorna True se o n8n aceitou."""
    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                "SELECT nome, email FROM solicitantes WHERE id = %s", (solicitante_id,)
            )
            pessoa = cursor.fetchone()

    if not pessoa or not pessoa[1]:
        return False

    nome, email = pessoa
    horas = int(_validade().total_seconds() // 3600)
    mensagem = {
        "para": email,
        "destinatarios": email,
        "assunto": "ELO Campus - assine o termo de responsabilidade",
        "mensagem_html": _html(
            nome.split()[0],
            "Termo de responsabilidade",
            "Você retirou equipamentos no acervo. Para concluir, leia e "
            "assine o termo de responsabilidade pelo link abaixo.",
            f"O link vale por {horas} horas. Se você não retirou nenhum "
            "equipamento, ignore este e-mail.",
            botao="Ler e assinar o termo",
            link=link_de_assinatura(token),
        ),
    }

    if not url_webhook(WEBHOOK) or not _notificar(WEBHOOK, "email", mensagem):
        return False

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                "UPDATE termos_responsabilidade SET enviado_em = NOW() "
                "WHERE emprestimo_id = %s",
                (emprestimo_id,),
            )

    return True


def enviar_assinatura(usuario, emprestimo_id):
    """Novo link de assinatura (o anterior deixa de valer), enviado por
    e-mail. Cria o termo se ainda não existir. Retorna (termo, email_enviado).

    O link volta na resposta para a equipe poder entregá-lo no balcão
    quando a pessoa não tem e-mail ou o envio falhou.
    """
    if not ativos():
        raise TermoRecusado("Os termos de responsabilidade não estão ativados.", 409)

    token, token_hash = _novo_token()
    expira_em = datetime.now(timezone.utc) + _validade()

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                "SELECT solicitante_id FROM emprestimos WHERE id = %s", (emprestimo_id,)
            )
            emprestimo = cursor.fetchone()

            if emprestimo is None:
                raise TermoRecusado("Empréstimo não encontrado.", 404)

            solicitante_id = emprestimo[0]
            termo = _por_emprestimo(cursor, emprestimo_id, travar=True)

            if termo is None:
                cursor.execute("""
                    INSERT INTO termos_responsabilidade
                        (emprestimo_id, solicitante_id, token_hash, texto_versao, expira_em)
                    VALUES (%s, %s, %s, %s, %s)
                """, (emprestimo_id, solicitante_id, token_hash, termo_texto.VERSAO, expira_em))
            elif termo.status == "assinado":
                raise TermoRecusado("Este termo já foi assinado.", 409)
            elif termo.status == "cancelado":
                raise TermoRecusado("Este termo foi cancelado.", 409)
            else:
                cursor.execute("""
                    UPDATE termos_responsabilidade
                    SET token_hash = %s, expira_em = %s, status = 'pendente'
                    WHERE id = %s
                """, (token_hash, expira_em, termo.id))

    enviado = _enviar_link(emprestimo_id, solicitante_id, token)
    resposta = do_emprestimo(usuario, emprestimo_id)
    resposta["link_assinatura"] = link_de_assinatura(token)
    return resposta, enviado


# ---------------------------------------------------------------- assinatura
def assinar(token, concorda, ip, nome=None, matricula=None):
    """Registra a concordância. nome e matrícula são opcionais: se vierem,
    a matrícula é conferida com o cadastro e o nome fica registrado."""
    if concorda is not True:
        raise ValueError("Marque que leu o termo e concorda com ele.")

    nome = str(nome or "").strip()
    matricula = str(matricula or "").strip()

    if nome and (len(nome.split()) < 2 or len(nome) > 160):
        raise ValueError("Digite seu nome completo.")

    agora = datetime.now(timezone.utc)

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            termo = _por_token(cursor, token, travar=True)
            situacao = status_efetivo(termo.status, termo.expira_em, agora)

            if situacao == "assinado":
                raise TermoRecusado("Este termo já foi assinado.", 409)

            if situacao != "pendente":
                raise TermoRecusado(
                    "Este link expirou ou foi cancelado. Peça um novo à equipe "
                    "do acervo.", 409
                )

            if (
                matricula and termo.matricula
                and _normalizar(matricula) != _normalizar(termo.matricula)
            ):
                raise ValueError("A matrícula não confere com o cadastro.")

            itens = _equipamentos(cursor, termo.emprestimo_id)
            nome_registrado = nome or termo.nome
            pdf = termo_pdf.gerar(_dados_do_pdf(termo, itens, {
                "nome": nome_registrado, "em": agora, "ip": ip,
                "conferido_pelo_cadastro": not nome,
            }))

            # Dentro da transação: se o armazenamento falhar, a assinatura
            # não vale.
            documento_id = documento_service.inserir(
                cursor, "emprestimo", termo.emprestimo_id, "termo_responsabilidade",
                f"Termo assinado por {nome_registrado}",
                f"termo-emprestimo-{termo.emprestimo_id}.pdf", pdf, TIPO_PDF,
            )

            cursor.execute("""
                UPDATE termos_responsabilidade
                SET status = 'assinado', assinado_em = %s, assinado_nome = %s,
                    assinado_ip = %s, documento_id = %s
                WHERE id = %s
            """, (agora, nome_registrado, (ip or "")[:64] or None, documento_id, termo.id))

            for equipamento_id, _, _ in itens:
                historico_service.registrar(
                    cursor, equipamento_id, None, "termo_assinado",
                    f"Termo de responsabilidade assinado por {nome_registrado}.",
                    termo.emprestimo_id,
                )

    _avisar_assinado(termo.solicitante_id, termo.nome, token)

    return obter_publico(token)


def _avisar_assinado(solicitante_id, nome, token):
    """E-mail com o termo assinado. Falhar aqui não desfaz a assinatura."""
    try:
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute(
                    "SELECT email FROM solicitantes WHERE id = %s", (solicitante_id,)
                )
                email = (cursor.fetchone() or [None])[0]

        if not email or not url_webhook(WEBHOOK):
            return

        _notificar(WEBHOOK, "email", {
            "para": email,
            "destinatarios": email,
            "assunto": "ELO Campus - seu termo de responsabilidade assinado",
            "mensagem_html": _html(
                nome.split()[0],
                "Termo assinado",
                "Recebemos a sua assinatura. Guarde a cópia do termo pelo "
                "link abaixo.",
                "Em caso de dúvida, fale com a equipe do acervo.",
                botao="Abrir o termo assinado",
                link=link_de_assinatura(token),
            ),
        })
    except Exception:
        logger.exception("Não foi possível enviar a cópia do termo assinado.")


# ---------------------------------------------------------------- PDF
def _pdf_do_termo(termo, itens):
    """O PDF assinado (do armazenamento) ou, antes da assinatura, o PDF para
    conferência, gerado na hora."""
    if termo.documento_id:
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute(
                    "SELECT arquivo_chave FROM documentos WHERE id = %s",
                    (termo.documento_id,),
                )
                chave = cursor.fetchone()[0]

        return armazenamento.ler(chave)[0]

    return termo_pdf.gerar(_dados_do_pdf(termo, itens))


def pdf_publico(token):
    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            termo = _por_token(cursor, token)
            itens = _equipamentos(cursor, termo.emprestimo_id)

    return _pdf_do_termo(termo, itens), f"termo-emprestimo-{termo.emprestimo_id}.pdf"


def pdf_da_equipe(termo_id, codigo):
    """PDF para quem tem o link temporário emitido pela API. None se o link
    não vale ou o termo não existe."""
    if not verificar_link_de_leitura(termo_id, codigo):
        return None

    with Conexao.conectar() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(_BASE + " WHERE t.id = %s", (termo_id,))
            linha = cursor.fetchone()

            if linha is None:
                return None

            termo = _Termo(linha)
            itens = _equipamentos(cursor, termo.emprestimo_id)

    return _pdf_do_termo(termo, itens), f"termo-emprestimo-{termo.emprestimo_id}.pdf"
