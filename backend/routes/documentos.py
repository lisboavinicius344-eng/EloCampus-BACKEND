"""Documentos. Contrato: docs/CONTRATO-DOCUMENTOS-E-TERMOS.md do front."""
from flask import Blueprint, Response, g, jsonify, request

from services import documento_service
from services.auth_token import requer_autenticacao
from services.documento_service import DocumentoRecusado


documentos_bp = Blueprint("documentos", __name__, url_prefix="/api/documentos")


def _erro(erro):
    return jsonify({"erro": str(erro)}), erro.status


@documentos_bp.route("/", methods=["GET"])
@requer_autenticacao
def listar_documentos():
    try:
        documentos = documento_service.listar(
            g.usuario,
            str(request.args.get("tipo_registro", "")).strip(),
            request.args.get("registro_id"),
        )
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 422
    except DocumentoRecusado as erro:
        return _erro(erro)

    return jsonify({"documentos": documentos}), 200


@documentos_bp.route("/", methods=["POST"])
@requer_autenticacao
def enviar_documento():
    arquivo = request.files.get("arquivo")

    if arquivo is None:
        return jsonify({"erro": "Envie o arquivo no campo \"arquivo\"."}), 422

    try:
        documento = documento_service.enviar(
            g.usuario,
            str(request.form.get("tipo_registro", "")).strip(),
            request.form.get("registro_id"),
            request.form.get("tipo_documento"),
            request.form.get("descricao"),
            arquivo.filename,
            arquivo.read(),
        )
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 422
    except DocumentoRecusado as erro:
        return _erro(erro)

    return jsonify({"mensagem": "Documento enviado.", "documento": documento}), 201


@documentos_bp.route("/<uuid:documento_id>", methods=["GET"])
@requer_autenticacao
def obter_documento(documento_id):
    try:
        return jsonify({"documento": documento_service.obter(g.usuario, str(documento_id))}), 200
    except DocumentoRecusado as erro:
        return _erro(erro)


@documentos_bp.route("/<uuid:documento_id>/arquivo", methods=["GET"])
def abrir_arquivo(documento_id):
    """Abre o arquivo pelo link temporário que a API entregou: o navegador
    não envia o token de login em <a>, <img> ou <iframe>."""
    arquivo = documento_service.abrir_com_link(
        str(documento_id), request.args.get("t", "")
    )

    if arquivo is None:
        return jsonify({"erro": "Link inválido ou vencido. Recarregue a página."}), 404

    conteudo, tipo, nome = arquivo
    resposta = Response(conteudo, mimetype=tipo)
    modo = "attachment" if request.args.get("baixar") else "inline"
    resposta.headers["Content-Disposition"] = f'{modo}; filename="{nome}"'
    resposta.headers["Cache-Control"] = "private, no-store"
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    return resposta
