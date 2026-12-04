"""Termos de responsabilidade. Contrato: docs/CONTRATO-DOCUMENTOS-E-TERMOS.md
do front.

Rotas da equipe (e da própria pessoa, para ler) ficam em /api/emprestimos/<id>/termo;
as públicas, abertas pelo link do e-mail, em /api/termos/assinatura/<token>.
"""
from flask import Blueprint, Response, g, jsonify, request

from services import limite_tentativas as limites
from services import termo_service
from services.auth_token import requer_autenticacao, requer_papeis
from services.termo_service import TermoRecusado


termos_bp = Blueprint("termos", __name__, url_prefix="/api/termos")
termos_emprestimo_bp = Blueprint(
    "termos_emprestimo", __name__, url_prefix="/api/emprestimos"
)


def _muitas_tentativas(segundos):
    resposta = jsonify({"erro": limites.mensagem_de_espera(segundos)})
    resposta.headers["Retry-After"] = str(segundos)
    return resposta, 429


def _pdf(conteudo, nome):
    resposta = Response(conteudo, mimetype="application/pdf")
    resposta.headers["Content-Disposition"] = f'inline; filename="{nome}"'
    resposta.headers["Cache-Control"] = "private, no-store"
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    return resposta


def _erro(erro):
    return jsonify({"erro": str(erro)}), erro.status


# ---------------------------------------------------------------- pública
# O código do link vai no caminho (contrato com o front), por isso o
# registro de acessos o esconde (services/registro_acesso.py).
@termos_bp.route("/assinatura/<token>", methods=["GET"])
def ver_termo(token):
    ip = limites.ip_do_cliente()
    espera = limites.TERMO_LER_POR_IP.espera(ip)

    if espera:
        return _muitas_tentativas(espera)

    limites.TERMO_LER_POR_IP.registrar(ip)

    try:
        return jsonify({"termo": termo_service.obter_publico(token)}), 200
    except TermoRecusado as erro:
        return _erro(erro)


@termos_bp.route("/assinatura/<token>/assinar", methods=["POST"])
def assinar_termo(token):
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({"erro": "Envie os dados em formato JSON."}), 422

    ip = limites.ip_do_cliente()
    espera = limites.TERMO_ASSINAR_POR_IP.espera(ip)

    if espera:
        return _muitas_tentativas(espera)

    try:
        termo = termo_service.assinar(
            token, dados.get("concorda"), ip,
            nome=dados.get("nome"), matricula=dados.get("matricula"),
            assinatura=dados.get("assinatura"),
        )
    except ValueError as erro:
        # Só tentativas que falham contam: quem assina direito não é barrado.
        limites.TERMO_ASSINAR_POR_IP.registrar(ip)
        return jsonify({"erro": str(erro)}), 422
    except TermoRecusado as erro:
        limites.TERMO_ASSINAR_POR_IP.registrar(ip)
        return _erro(erro)

    return jsonify({"mensagem": "Termo assinado com sucesso.", "termo": termo}), 200


@termos_bp.route("/assinatura/<token>/documento", methods=["GET"])
def documento_publico(token):
    ip = limites.ip_do_cliente()
    espera = limites.TERMO_LER_POR_IP.espera(ip)

    if espera:
        return _muitas_tentativas(espera)

    limites.TERMO_LER_POR_IP.registrar(ip)

    try:
        return _pdf(*termo_service.pdf_publico(token))
    except TermoRecusado as erro:
        return _erro(erro)


# ---------------------------------------------------------------- texto do termo
@termos_bp.route("/modelo", methods=["GET"])
@requer_autenticacao
def modelo_do_termo():
    """Texto do termo e se os termos estão ligados (sem dados de ninguém)."""
    return jsonify(termo_service.modelo()), 200


# ---------------------------------------------------------------- link temporário
@termos_bp.route("/<uuid:termo_id>/documento", methods=["GET"])
def documento_da_equipe(termo_id):
    """PDF aberto pelo link temporário que a API entregou à equipe (o
    navegador não envia o token de login numa aba nova)."""
    arquivo = termo_service.pdf_da_equipe(str(termo_id), request.args.get("t", ""))

    if arquivo is None:
        return jsonify({"erro": "Link inválido ou vencido. Recarregue a página."}), 404

    return _pdf(*arquivo)


# ---------------------------------------------------------------- por empréstimo
@termos_emprestimo_bp.route("/<int:emprestimo_id>/termo", methods=["GET"])
@requer_autenticacao
def termo_do_emprestimo(emprestimo_id):
    try:
        return jsonify({"termo": termo_service.do_emprestimo(g.usuario, emprestimo_id)}), 200
    except TermoRecusado as erro:
        return _erro(erro)


@termos_emprestimo_bp.route("/<int:emprestimo_id>/termo/gerar", methods=["POST"])
@requer_papeis("admin", "operador")
def gerar_termo(emprestimo_id):
    try:
        return jsonify({
            "mensagem": "Termo gerado.",
            "termo": termo_service.gerar(g.usuario, emprestimo_id),
        }), 200
    except TermoRecusado as erro:
        return _erro(erro)


@termos_emprestimo_bp.route("/<int:emprestimo_id>/termo/enviar-assinatura", methods=["POST"])
@requer_papeis("admin", "operador")
def enviar_assinatura(emprestimo_id):
    try:
        termo, enviado = termo_service.enviar_assinatura(g.usuario, emprestimo_id)
    except TermoRecusado as erro:
        return _erro(erro)

    return jsonify({
        "mensagem": (
            "Link de assinatura enviado por e-mail."
            if enviado
            else "Não foi possível enviar o e-mail. Entregue o link à pessoa."
        ),
        "email_enviado": enviado,
        "termo": termo,
    }), 200
