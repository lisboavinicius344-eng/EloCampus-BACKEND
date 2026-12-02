"""Troca de perfil da equipe: PATCH /api/usuarios/<id>/papel."""
import logging
from unittest.mock import MagicMock, patch

import pytest

from services.auth_token import gerar_token
from test_rotas import (
    SENHA_HASH, USUARIOS, _cabecalho, autenticado, cliente, uid,
)


ROTA = f"/api/usuarios/{uid(9)}/papel"


def _alterar(cliente, alvo, papel="operador", admins=2, rota=ROTA):
    """Chama a rota; alvo é (papel, ativo, email) da conta no banco."""
    cursor = MagicMock()
    cursor.fetchall.return_value = [(uid(n),) for n in range(admins)]

    def consultar(sql, parametros=()):
        # A mesma conexão atende o login (conta de quem chama) e a troca.
        cursor.fetchone.return_value = (
            USUARIOS[uid(1)] if "senha_hash" in sql else alvo
        )

    cursor.execute.side_effect = consultar
    conexao = MagicMock()
    conexao.__enter__.return_value = conexao
    conexao.cursor.return_value.__enter__.return_value = cursor
    usuario = {"id": uid(9), "nome": "Bia", "email": "bia@t.local",
               "papel": papel}

    with (
        patch("services.usuario_service.Conexao.conectar",
              return_value=conexao),
        patch("routes.usuarios.usuario_service.obter_por_id",
              return_value=usuario),
    ):
        resposta = cliente.patch(
            rota, json={"papel": papel}, headers=_cabecalho(1)
        )

    gravou = any("UPDATE usuarios" in chamada.args[0]
                 for chamada in cursor.execute.call_args_list)
    return resposta, gravou


def test_troca_o_perfil_e_registra_no_log(cliente, autenticado, caplog):
    with caplog.at_level(logging.INFO, logger="acesso"):
        resposta, gravou = _alterar(cliente, ("admin", True, "bia@t.local"))

    assert resposta.status_code == 200
    assert resposta.get_json()["usuario"]["papel"] == "operador"
    assert gravou
    assert "de=admin para=operador" in caplog.text
    assert f"por={uid(1)}" in caplog.text


@pytest.mark.parametrize(
    ("alvo", "papel", "admins", "status"),
    [
        (("operador", True, "b@t.local"), "aluno", 2, 400),
        (("operador", True, "b@t.local"), None, 2, 400),
        (None, "admin", 2, 404),
        (("operador", False, "b@t.local"), "admin", 2, 409),
        (("aluno", True, "b@t.local"), "admin", 2, 409),
        (("admin", True, "b@t.local"), "operador", 1, 409),
        (("admin", True, "chefe@t.local"), "operador", 2, 403),
    ],
)
def test_trocas_recusadas(
    cliente, autenticado, monkeypatch, alvo, papel, admins, status
):
    monkeypatch.setenv("ADMIN_MASTER_EMAILS", "chefe@t.local")

    resposta, gravou = _alterar(cliente, alvo, papel, admins)

    assert resposta.status_code == status
    assert resposta.get_json()["erro"]
    assert not gravou


def test_nao_altera_o_proprio_perfil(cliente, autenticado):
    resposta, gravou = _alterar(
        cliente, ("admin", True, "a@t.local"),
        rota=f"/api/usuarios/{uid(1)}/papel",
    )

    assert resposta.status_code == 403
    assert not gravou


def test_operador_nao_troca_perfil(cliente, autenticado):
    resposta = cliente.patch(
        ROTA, json={"papel": "admin"}, headers=_cabecalho(2)
    )

    assert resposta.status_code == 403


def test_token_do_perfil_antigo_deixa_de_valer(cliente, autenticado):
    token = gerar_token(uid(2), SENHA_HASH, "admin")

    resposta = cliente.get(
        "/api/usuarios/", headers={"Authorization": f"Bearer {token}"}
    )

    assert resposta.status_code == 401
    assert "perfil" in resposta.get_json()["erro"]
