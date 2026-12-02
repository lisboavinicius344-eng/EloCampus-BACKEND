from flask import Blueprint, g, jsonify, request

from services import registro_acesso
from services.auth_token import requer_papeis
from services.usuario_service import PerfilRecusado, UsuarioService


usuarios_bp = Blueprint(
    "usuarios",
    __name__,
    url_prefix="/api/usuarios"
)

usuario_service = UsuarioService()


def _protege_master(usuario_id):
    """Só o próprio master mexe na conta master (senha e desativação)."""
    alvo = usuario_service.obter_por_id(usuario_id)

    if alvo and alvo["master"] and not g.usuario["master"]:
        return jsonify({
            "erro": "Somente o administrador master pode alterar esta conta."
        }), 403

    return None


@usuarios_bp.route("/", methods=["GET"])
@requer_papeis("admin")
def listar_usuarios():
    return jsonify({"usuarios": usuario_service.listar()}), 200


@usuarios_bp.route("/<uuid:usuario_id>", methods=["GET"])
@requer_papeis("admin")
def obter_usuario(usuario_id):
    usuario = usuario_service.obter_por_id(usuario_id)

    if usuario is None:
        return jsonify({"erro": "Usuário não encontrado."}), 404

    return jsonify({"usuario": usuario}), 200


@usuarios_bp.route("/", methods=["POST"])
@requer_papeis("admin")
def cadastrar_usuario():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({"erro": "Envie os dados em formato JSON."}), 400

    try:
        usuario, enviado, senha = usuario_service.cadastrar(dados)
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    return jsonify(
        _resposta_senha_provisoria("Usuário cadastrado.", usuario, enviado)
    ), 201


@usuarios_bp.route("/<uuid:usuario_id>/reenviar-senha", methods=["PATCH"])
@requer_papeis("admin")
def reenviar_senha(usuario_id):
    # Reenviar troca a senha na hora: na própria conta, o admin ficaria
    # trancado para fora até abrir o e-mail.
    if str(usuario_id) == g.usuario["id"]:
        return jsonify({
            "erro": "Para a sua própria senha, use \"Alterar senha\" no "
                    "perfil ou \"Esqueci minha senha\" na tela de login."
        }), 400

    bloqueio = _protege_master(usuario_id)
    if bloqueio:
        return bloqueio

    resultado = usuario_service.reenviar_senha(usuario_id)

    if resultado is None:
        return jsonify({
            "erro": "Usuário não encontrado ou desativado."
        }), 404

    usuario, enviado, senha = resultado

    return jsonify(
        _resposta_senha_provisoria(
            "Nova senha provisória gerada.", usuario, enviado
        )
    ), 200


def _resposta_senha_provisoria(mensagem, usuario, enviado):
    # A senha provisória nunca vai na resposta: se o e-mail falhar, o
    # admin corrige o envio e usa "Reenviar instruções".
    return {
        "mensagem": mensagem + (
            " A senha provisória foi enviada por e-mail."
            if enviado
            else " Não foi possível enviar o e-mail. Confira o serviço "
                 "de e-mail e use \"Reenviar instruções\"."
        ),
        "email_enviado": enviado,
        "usuario": usuario,
    }


@usuarios_bp.route("/<uuid:usuario_id>/papel", methods=["PATCH"])
@requer_papeis("admin")
def alterar_papel(usuario_id):
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({"erro": "Envie os dados em formato JSON."}), 400

    try:
        resultado = usuario_service.alterar_papel(
            usuario_id, dados.get("papel"), g.usuario["id"]
        )
    except ValueError as erro:
        return jsonify({"erro": str(erro), "campo": "papel"}), 400
    except PerfilRecusado as erro:
        return jsonify({"erro": str(erro)}), erro.status

    if resultado is None:
        return jsonify({"erro": "Usuário não encontrado."}), 404

    usuario, anterior = resultado

    if anterior != usuario["papel"]:
        registro_acesso.perfil_alterado(g.usuario, usuario, anterior)

    return jsonify({
        "mensagem": "Perfil alterado com sucesso.",
        "usuario": usuario
    }), 200


@usuarios_bp.route("/<uuid:usuario_id>/reativar", methods=["PATCH"])
@requer_papeis("admin")
def reativar_usuario(usuario_id):
    try:
        usuario = usuario_service.reativar(usuario_id)
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    if usuario is None:
        return jsonify({"erro": "Usuário não encontrado."}), 404

    return jsonify({
        "mensagem": "Usuário reativado com sucesso.",
        "usuario": usuario
    }), 200


@usuarios_bp.route("/<uuid:usuario_id>/desativar", methods=["PATCH"])
@requer_papeis("admin")
def desativar_usuario(usuario_id):
    bloqueio = _protege_master(usuario_id)
    if bloqueio:
        return bloqueio

    try:
        usuario = usuario_service.desativar(usuario_id, g.usuario["id"])

        if usuario is None:
            return jsonify({"erro": "Usuário não encontrado."}), 404

        return jsonify({
            "mensagem": "Usuário desativado com sucesso.",
            "usuario": usuario
        }), 200
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400
