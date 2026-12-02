from flask import Blueprint, g, jsonify, request

from services import limite_tentativas as limites
from services import registro_acesso
from services.auth_service import AuthService
from services.perfil_service import PerfilService
from services.solicitacao_acesso_service import SolicitacaoAcessoService
from services.auth_token import (
    eh_master,
    gerar_token,
    requer_autenticacao,
    requer_autenticacao_para_trocar_senha,
)

auth_bp = Blueprint(
    "auth",
    __name__,
    url_prefix="/api/auth"
)


def _muitas_tentativas(segundos):
    resposta = jsonify({"erro": limites.mensagem_de_espera(segundos)})
    resposta.headers["Retry-After"] = str(segundos)
    return resposta, 429


@auth_bp.route("/login", methods=["POST"])
def login():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    # Contra quem tenta muitas senhas: por conta e por endereço.
    email = str(dados.get("email") or "").strip().lower()
    ip = limites.ip_do_cliente()
    espera = max(
        limites.LOGIN_POR_EMAIL.espera(email) if email else 0,
        limites.LOGIN_POR_IP.espera(ip),
    )

    if espera:
        registro_acesso.login_bloqueado(email, espera)
        return _muitas_tentativas(espera)

    try:
        usuario = AuthService.login(dados)
    except ValueError as erro:
        if email:
            limites.LOGIN_POR_EMAIL.registrar(email)
        limites.LOGIN_POR_IP.registrar(ip)
        registro_acesso.login_recusado(email, erro)
        return jsonify({"erro": str(erro)}), 401

    limites.LOGIN_POR_EMAIL.zerar(email)
    registro_acesso.login_aceito(usuario)

    mensagem = (
        "Crie sua nova senha para continuar."
        if usuario["deve_trocar_senha"]
        else "Login realizado com sucesso."
    )

    usuario["master"] = eh_master(usuario.get("papel"), usuario.get("email"))

    return jsonify({
        "mensagem": mensagem,
        "token": gerar_token(usuario["id"]),
        "usuario": usuario
    }), 200


@auth_bp.route("/solicitar-acesso", methods=["POST"])
# Endereço antigo da tela de cadastro, mantido para o frontend atual.
@auth_bp.route("/cadastro-aluno", methods=["POST"])
def solicitar_acesso():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    ip = limites.ip_do_cliente()
    espera = limites.SOLICITAR_ACESSO_POR_IP.espera(ip)

    if espera:
        return _muitas_tentativas(espera)

    try:
        SolicitacaoAcessoService().solicitar(dados)
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    # Só os pedidos aceitos contam: um erro de digitação não gasta a vez.
    limites.SOLICITAR_ACESSO_POR_IP.registrar(ip)

    # A mesma resposta em todos os casos (pedido novo, pedido repetido ou
    # e-mail que já tem conta): a tela não revela quem tem acesso.
    return jsonify({
        "mensagem": (
            "Solicitação enviada. Quando a administração aprovar, você "
            "receberá no e-mail uma senha provisória para o primeiro "
            "acesso. Se você já tem conta, use \"Esqueci minha senha\"."
        )
    }), 200


@auth_bp.route("/esqueci-senha", methods=["POST"])
def esqueci_senha():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    ip = limites.ip_do_cliente()
    espera = limites.ESQUECI_SENHA_POR_IP.espera(ip)

    if espera:
        return _muitas_tentativas(espera)

    try:
        AuthService.esqueci_senha(dados)
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    limites.ESQUECI_SENHA_POR_IP.registrar(ip)

    # A mesma resposta para e-mails cadastrados ou não: assim a tela não
    # serve para descobrir quem tem conta no sistema.
    return jsonify({
        "mensagem": (
            "Se o e-mail estiver cadastrado, você receberá em instantes "
            "uma senha provisória. Ela vale por pouco tempo; sua senha "
            "atual continua funcionando até você usá-la."
        )
    }), 200


@auth_bp.route("/trocar-senha", methods=["POST"])
@requer_autenticacao_para_trocar_senha
def trocar_senha():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    try:
        AuthService.trocar_senha(g.usuario["id"], dados)
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    # A troca invalida os logins anteriores, inclusive o token usado aqui.
    return jsonify({
        "mensagem": "Senha alterada com sucesso.",
        "token": gerar_token(g.usuario["id"]),
    }), 200


@auth_bp.route("/perfil", methods=["GET"])
@requer_autenticacao
def obter_perfil():
    perfil = PerfilService().obter(g.usuario["id"])

    if perfil is None:
        return jsonify({"erro": "Usuário não encontrado."}), 404

    perfil["master"] = g.usuario["master"]
    return jsonify({"perfil": perfil}), 200


@auth_bp.route("/perfil", methods=["PUT"])
@requer_autenticacao
def atualizar_perfil():
    dados = request.get_json(silent=True)

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Envie os dados em formato JSON."
        }), 400

    try:
        perfil = PerfilService().atualizar(g.usuario["id"], dados)
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    if perfil is None:
        return jsonify({"erro": "Usuário não encontrado."}), 404

    return jsonify({
        "mensagem": "Perfil atualizado com sucesso.",
        "perfil": perfil
    }), 200
