"""Registro de acessos e de logins, para investigar incidentes.

As linhas saem no log do serviço (aba de logs do Easypanel). Nunca são
registrados: senhas, tokens, cabeçalho Authorization, corpo das
requisições nem os parâmetros do endereço (a chave do monitoramento pode
vir em ?token=).

Tudo o que o cliente escreve (rota, e-mail, cabeçalhos) vai entre aspas,
com as quebras de linha escapadas e o tamanho limitado, para ninguém
forjar linhas nem encher o log.
"""
import logging

from flask import g, request

from services import limite_tentativas


logger = logging.getLogger("acesso")

# Consultada a cada 30 segundos pelo Docker: só é registrada se falhar.
ROTA_DE_SAUDE = "/api/health"


def _texto(valor, tamanho=200):
    """Valor vindo do cliente, seguro para uma linha de log."""
    return repr(str(valor or "")[:tamanho])


def _caminho_seguro(caminho):
    """Esconde o código do link de assinatura (/api/termos/assinatura/<código>):
    quem lê o log não deve conseguir assinar no lugar de ninguém."""
    partes = str(caminho or "").split("/")

    if caminho.startswith("/api/termos/assinatura/") and len(partes) > 4:
        partes[4] = "***"

    return "/".join(partes)


def _origem():
    """Quem fez a requisição.

    "ip" é o endereço usado pelo limite de tentativas. "encaminhado" e
    "cloudflare" mostram o caminho completo, quando há um proxy a mais.
    """
    return (
        f"ip={_texto(limite_tentativas.ip_do_cliente(), 60)} "
        f"encaminhado={_texto(request.headers.get('X-Forwarded-For'))} "
        f"cloudflare={_texto(request.headers.get('CF-Connecting-IP'), 60)}"
    )


def registrar_acesso(resposta):
    """Uma linha por requisição (usada em app.after_request)."""
    if request.path == ROTA_DE_SAUDE and resposta.status_code < 400:
        return resposta

    usuario = g.get("usuario")

    logger.info(
        "acesso status=%s metodo=%s rota=%s usuario=%s %s navegador=%s",
        resposta.status_code,
        _texto(request.method, 10),
        _texto(_caminho_seguro(request.path)),
        usuario["id"] if usuario else "-",
        _origem(),
        _texto(request.headers.get("User-Agent")),
    )
    return resposta


def perfil_alterado(autor, usuario, papel_anterior):
    """Auditoria da troca de perfil; a data e a hora vêm do próprio log."""
    logger.info(
        "perfil alterado por=%s email_autor=%s usuario=%s email=%s "
        "de=%s para=%s %s",
        autor["id"],
        _texto(autor.get("email"), 150),
        usuario["id"],
        _texto(usuario.get("email"), 150),
        papel_anterior,
        usuario["papel"],
        _origem(),
    )


def login_aceito(usuario):
    logger.info(
        "login aceito usuario=%s papel=%s email=%s %s",
        usuario["id"],
        usuario.get("papel"),
        _texto(usuario.get("email"), 150),
        _origem(),
    )


def login_recusado(email, motivo):
    logger.warning(
        "login recusado email=%s motivo=%s %s",
        _texto(email, 150),
        _texto(motivo),
        _origem(),
    )


def login_bloqueado(email, segundos):
    logger.warning(
        "login bloqueado por excesso de tentativas email=%s "
        "espera=%ss %s",
        _texto(email, 150),
        segundos,
        _origem(),
    )
