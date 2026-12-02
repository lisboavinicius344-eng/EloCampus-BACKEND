"""Registro de acessos e de logins no log do serviço."""
import logging
from unittest.mock import patch

from tests.test_rotas import (  # noqa: F401
    _cabecalho,
    autenticado,
    cliente,
    uid,
)


def _linhas(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "acesso"]


def test_acesso_registra_usuario_rota_e_origem(cliente, autenticado, caplog):
    cabecalhos = {
        **_cabecalho(1),
        "X-Forwarded-For": "203.0.113.7, 198.51.100.2",
        "CF-Connecting-IP": "203.0.113.7",
    }

    with (
        caplog.at_level(logging.INFO, logger="acesso"),
        patch("routes.usuarios.usuario_service.listar", return_value=[]),
    ):
        cliente.get("/api/usuarios/", headers=cabecalhos)

    [linha] = _linhas(caplog)
    assert "status=200" in linha
    assert "rota='/api/usuarios/'" in linha
    assert f"usuario={uid(1)}" in linha
    assert "ip='198.51.100.2'" in linha
    assert "cloudflare='203.0.113.7'" in linha
    assert cabecalhos["Authorization"].split()[1] not in linha


def test_acesso_sem_login_e_recusado_aparece(cliente, caplog):
    with caplog.at_level(logging.INFO, logger="acesso"):
        cliente.get("/api/usuarios/")

    [linha] = _linhas(caplog)
    assert "status=401" in linha
    assert "usuario=-" in linha


def test_parametros_do_endereco_nao_sao_registrados(cliente, caplog):
    with caplog.at_level(logging.INFO, logger="acesso"):
        cliente.get("/api/nao-existe?token=chave-secreta")

    [linha] = _linhas(caplog)
    assert "status=404" in linha
    assert "chave-secreta" not in linha


def test_rota_nao_consegue_forjar_linhas(cliente, caplog):
    with caplog.at_level(logging.INFO, logger="acesso"):
        cliente.get("/api/x%0Alogin%20aceito" + "a" * 500)

    [linha] = _linhas(caplog)
    assert "\n" not in linha
    assert "a" * 201 not in linha


def test_verificacao_de_saude_nao_enche_o_log(cliente, caplog):
    with caplog.at_level(logging.INFO, logger="acesso"):
        cliente.get("/api/health")

    assert _linhas(caplog) == []


def test_login_recusado_e_bloqueado_sem_a_senha(cliente, caplog):
    dados = {"email": "alguem@teste.local", "senha": "senha-digitada-123"}

    with (
        caplog.at_level(logging.INFO, logger="acesso"),
        patch(
            "routes.auth.AuthService.login",
            side_effect=ValueError("E-mail ou senha inválidos."),
        ),
    ):
        for _ in range(6):
            cliente.post("/api/auth/login", json=dados)

    linhas = _linhas(caplog)
    recusados = [x for x in linhas if x.startswith("login recusado")]
    bloqueados = [x for x in linhas if x.startswith("login bloqueado")]
    assert len(recusados) == 5
    assert len(bloqueados) == 1
    assert "email='alguem@teste.local'" in recusados[0]
    assert all(dados["senha"] not in x for x in linhas)


def test_login_aceito_sem_senha_nem_token(cliente, caplog):
    usuario = {
        "id": uid(1),
        "email": "admin@teste.local",
        "papel": "admin",
        "deve_trocar_senha": False,
    }

    with (
        caplog.at_level(logging.INFO, logger="acesso"),
        patch("routes.auth.AuthService.login", return_value=usuario),
        patch("routes.auth.gerar_token", return_value="token-do-login"),
    ):
        cliente.post(
            "/api/auth/login",
            json={"email": usuario["email"], "senha": "senha-digitada-123"},
        )

    linhas = _linhas(caplog)
    assert any(x.startswith("login aceito") for x in linhas)
    assert all("senha-digitada-123" not in x for x in linhas)
    assert all("token-do-login" not in x for x in linhas)
