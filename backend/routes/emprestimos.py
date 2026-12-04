
from flask import Blueprint, jsonify, request, g

from services import limite_tentativas as limites, termo_service
from services.cobranca_service import CobrancaService, EnvioIndisponivel
from services.emprestimo_service import EmprestimoService
from services.auth_token import (
    PAPEIS_USUARIO_FINAL,
    requer_autenticacao,
    requer_papeis,
)


emprestimos_bp = Blueprint(
    "emprestimos",
    __name__,
    url_prefix="/api/emprestimos"
)

emprestimo_service = EmprestimoService()


@emprestimos_bp.route("/", methods=["GET"])
@requer_autenticacao
def listar_emprestimos():
    usuario = g.usuario

    if usuario["papel"] in PAPEIS_USUARIO_FINAL:
        solicitante_id = usuario["solicitante_id"]

        if solicitante_id is None:
            return jsonify({
                "erro": "Sua conta não está vinculada a um solicitante."
            }), 403

        emprestimos = emprestimo_service.listar_por_solicitante(
            solicitante_id
        )
    else:
        emprestimos = emprestimo_service.listar()

    return jsonify({"emprestimos": emprestimos}), 200


@emprestimos_bp.route("/<int:emprestimo_id>", methods=["GET"])
@requer_autenticacao
def obter_emprestimo(emprestimo_id):
    emprestimo = emprestimo_service.obter_por_id(emprestimo_id)

    if emprestimo is None:
        return jsonify({
            "erro": "Empréstimo não encontrado."
        }), 404

    usuario = g.usuario

    if (
        usuario["papel"] in PAPEIS_USUARIO_FINAL
        and emprestimo["solicitante_id"] != usuario["solicitante_id"]
    ):
        return jsonify({
            "erro": "Permissão insuficiente."
        }), 403

    return jsonify({"emprestimo": emprestimo}), 200


@emprestimos_bp.route("/", methods=["POST"])
@requer_papeis("admin", "operador")
def cadastrar_emprestimo():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    # O aluno faz a reserva; o empréstimo é registrado pela equipe.
    # O responsável é identificado pelo token, nunca pelo corpo enviado.
    dados["usuario_responsavel_id"] = g.usuario["id"]

    # Com os termos ligados, a assinatura desenhada é obrigatória e o termo
    # é gravado junto com o empréstimo (ou nada é gravado).
    try:
        durante, depois = termo_service.preparar_assinatura_presencial(
            dados.pop("assinatura", None), g.usuario, limites.ip_do_cliente()
        )
    except ValueError as erro:
        return jsonify({"erro": str(erro), "campo": "assinatura"}), 422

    try:
        emprestimo = emprestimo_service.cadastrar(
            dados, durante=durante, depois=depois
        )

        return jsonify({
            "mensagem": "Empréstimo cadastrado com sucesso.",
            "emprestimo": emprestimo
        }), 201

    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400


@emprestimos_bp.route(
    "/<int:emprestimo_id>/itens/<int:equipamento_id>/devolver",
    methods=["PATCH"]
)
@requer_papeis("admin", "operador")
def devolver_equipamento(emprestimo_id, equipamento_id):
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    # O responsável pela devolução é identificado pelo token autenticado.
    usuario_id = g.usuario["id"]

    try:
        emprestimo = emprestimo_service.devolver_equipamento(
            emprestimo_id=emprestimo_id,
            equipamento_id=equipamento_id,
            estado_na_devolucao=dados.get("estado_na_devolucao"),
            usuario_id=usuario_id,
            observacoes=dados.get("observacoes")
        )

        return jsonify({
            "mensagem": "Devolução registrada com sucesso.",
            "emprestimo": emprestimo
        }), 200

    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400


@emprestimos_bp.route("/<int:emprestimo_id>/cobrar", methods=["POST"])
@requer_papeis("admin", "operador")
def cobrar_emprestimo(emprestimo_id):
    """Envia na hora um e-mail de cobrança da devolução para a pessoa."""
    try:
        envio = CobrancaService().cobrar(emprestimo_id, g.usuario)
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400
    except EnvioIndisponivel as erro:
        return jsonify({"erro": str(erro)}), 503

    if envio is None:
        return jsonify({"erro": "Empréstimo não encontrado."}), 404

    return jsonify({
        "mensagem": f"Cobrança enviada para {envio['para']}.",
        "enviado_para": envio["para"],
        "assunto": envio["assunto"],
    }), 200
