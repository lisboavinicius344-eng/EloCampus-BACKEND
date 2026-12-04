
from flask import Blueprint, jsonify, request, g

from services import limite_tentativas as limites, termo_service
from services.emprestimo_service import EmprestimoService
from services.reserva_service import ReservaService
from services.auth_token import (
    PAPEIS_USUARIO_FINAL,
    requer_autenticacao,
    requer_papeis,
)


reservas_bp = Blueprint(
    "reservas",
    __name__,
    url_prefix="/api/reservas"
)

reserva_service = ReservaService()
emprestimo_service = EmprestimoService()


@reservas_bp.route("/", methods=["GET"])
@requer_autenticacao
def listar_reservas():
    usuario = g.usuario

    if usuario["papel"] in PAPEIS_USUARIO_FINAL:
        solicitante_id = usuario["solicitante_id"]

        if solicitante_id is None:
            return jsonify({
                "erro": "Sua conta não está vinculada a um solicitante."
            }), 403

        reservas = reserva_service.listar_por_solicitante(
            solicitante_id
        )
    else:
        reservas = reserva_service.listar()

    return jsonify({"reservas": reservas}), 200


@reservas_bp.route("/<int:reserva_id>", methods=["GET"])
@requer_autenticacao
def obter_reserva(reserva_id):
    reserva = reserva_service.obter_por_id(reserva_id)

    if reserva is None:
        return jsonify({"erro": "Reserva não encontrada."}), 404

    usuario = g.usuario

    if (
        usuario["papel"] in PAPEIS_USUARIO_FINAL
        and reserva["solicitante_id"] != usuario["solicitante_id"]
    ):
        return jsonify({"erro": "Permissão insuficiente."}), 403

    return jsonify({"reserva": reserva}), 200


@reservas_bp.route("/", methods=["POST"])
@requer_autenticacao
def cadastrar_reserva():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    usuario = g.usuario
    da_equipe = usuario["papel"] not in PAPEIS_USUARIO_FINAL

    if not da_equipe:
        solicitante_id = usuario["solicitante_id"]

        if solicitante_id is None:
            return jsonify({
                "erro": "Sua conta não está vinculada a um solicitante."
            }), 403

        # A identidade do solicitante vem do token autenticado.
        dados["solicitante_id"] = solicitante_id

        # A reserva do aluno não recebe um responsável escolhido pelo cliente.
        dados["usuario_responsavel_id"] = None
    else:
        # Reserva feita pela equipe: o responsável é quem está logado.
        dados["usuario_responsavel_id"] = usuario["id"]

    try:
        # Pedido de aluno ou professor espera aprovação; reserva feita
        # pela equipe já vale.
        reserva = reserva_service.cadastrar(dados, confirmada=da_equipe)

        return jsonify({
            "mensagem": (
                "Reserva confirmada." if da_equipe
                else "Pedido de reserva enviado para aprovação."
            ),
            "reserva": reserva
        }), 201

    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400


def _alterar_status(reserva_id, operacao):
    usuario = g.usuario

    try:
        if operacao in ("aprovar", "rejeitar"):
            # Somente admin e operador podem aprovar ou rejeitar.
            if usuario["papel"] not in ("admin", "operador"):
                return jsonify({
                    "erro": "Permissão insuficiente."
                }), 403

            reserva = reserva_service.alterar_status(
                reserva_id, operacao
            )

        elif operacao == "cancelar":
            if usuario["papel"] in PAPEIS_USUARIO_FINAL:
                solicitante_id = usuario["solicitante_id"]

                if solicitante_id is None:
                    return jsonify({
                        "erro": (
                            "Sua conta não está vinculada a um solicitante."
                        )
                    }), 403

                reserva = reserva_service.alterar_status(
                    reserva_id,
                    operacao,
                    solicitante_id=solicitante_id
                )
            else:
                reserva = reserva_service.alterar_status(
                    reserva_id, operacao
                )

        else:
            return jsonify({
                "erro": "Operação de reserva inválida."
            }), 400

        if reserva is None:
            return jsonify({"erro": "Reserva não encontrada."}), 404

        return jsonify({
            "mensagem": "Status da reserva atualizado com sucesso.",
            "reserva": reserva
        }), 200

    
    except ValueError as erro:
        if str(erro) == "Permissão insuficiente.":
            return jsonify({"erro": str(erro)}), 403
        return jsonify({"erro": str(erro)}), 400



@reservas_bp.route("/<int:reserva_id>/aprovar", methods=["PATCH"])
@requer_papeis("admin", "operador")
def aprovar_reserva(reserva_id):
    return _alterar_status(reserva_id, "aprovar")


@reservas_bp.route("/<int:reserva_id>/rejeitar", methods=["PATCH"])
@requer_papeis("admin", "operador")
def rejeitar_reserva(reserva_id):
    return _alterar_status(reserva_id, "rejeitar")


@reservas_bp.route("/<int:reserva_id>/cancelar", methods=["PATCH"])
@requer_autenticacao
def cancelar_reserva(reserva_id):
    return _alterar_status(reserva_id, "cancelar")


@reservas_bp.route("/<int:reserva_id>/retirar", methods=["POST"])
@requer_papeis("admin", "operador")
def registrar_retirada(reserva_id):
    """Registra o empréstimo de uma reserva aprovada e a conclui."""
    dados = request.get_json(silent=True)

    if dados is None:
        dados = {}

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    reserva = reserva_service.obter_por_id(reserva_id)

    if reserva is None:
        return jsonify({"erro": "Reserva não encontrada."}), 404

    # A assinatura do termo acontece aqui, na retirada, com a pessoa na
    # frente do funcionário.
    try:
        durante, depois = termo_service.preparar_assinatura_presencial(
            dados.get("assinatura"), g.usuario, limites.ip_do_cliente()
        )
    except ValueError as erro:
        return jsonify({"erro": str(erro), "campo": "assinatura"}), 422

    try:
        emprestimo = emprestimo_service.cadastrar(
            {
                "solicitante_id": reserva["solicitante_id"],
                "equipamentos": [
                    item["equipamento_id"] for item in reserva["itens"]
                ],
                # Por padrão, a devolução fica para o fim da reserva.
                "data_prevista_devolucao": dados.get(
                    "data_prevista_devolucao", reserva["data_fim"]
                ),
                "observacoes": dados.get(
                    "observacoes", reserva["observacoes"]
                ),
                "usuario_responsavel_id": g.usuario["id"],
            },
            reserva_id=reserva_id,
            durante=durante,
            depois=depois,
        )

        return jsonify({
            "mensagem": "Retirada registrada com sucesso.",
            "emprestimo": emprestimo
        }), 201

    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400
