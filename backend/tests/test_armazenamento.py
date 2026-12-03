"""Fotos fora do PostgreSQL: gravação, leitura e migração conferida."""
import hashlib
from unittest.mock import MagicMock, patch

import pytest

from services import armazenamento, migracao_arquivos
from services.equipamento_service import EquipamentoService


class ArmazenamentoFalso:
    """Guarda os arquivos em memória no lugar do MinIO."""

    def __init__(self):
        self.arquivos = {}

    def enviar(self, chave, conteudo, tipo):
        self.arquivos[chave] = (conteudo, tipo)

    def ler(self, chave):
        return self.arquivos[chave]

    def remover(self, chave):
        self.arquivos.pop(chave, None)


@pytest.fixture
def storage():
    falso = ArmazenamentoFalso()
    with (
        patch.object(armazenamento, "configurado", return_value=True),
        patch.object(armazenamento, "enviar", falso.enviar),
        patch.object(armazenamento, "ler", falso.ler),
        patch.object(armazenamento, "remover", falso.remover),
    ):
        yield falso


class TabelaFalsa:
    """Cursor que simula a tabela equipamentos (id, imagem, tipo, chave)."""

    def __init__(self, linhas):
        self.linhas = {l[0]: list(l) for l in linhas}
        self._resultado = []

    def execute(self, sql, parametros=()):
        sql = " ".join(sql.split())

        if sql.startswith("SELECT id, imagem, imagem_tipo"):
            self._resultado = [
                (l[0], l[1], l[2]) for l in self.linhas.values()
                if l[1] is not None and l[3] is None
            ]
        elif sql.startswith("SELECT id, imagem, imagem_chave"):
            self._resultado = [
                (l[0], l[1], l[3]) for l in self.linhas.values()
                if l[1] is not None and l[3] is not None
            ]
        elif sql.startswith("UPDATE equipamentos SET imagem_chave"):
            chave, equipamento_id = parametros
            self.linhas[equipamento_id][3] = chave
        elif sql.startswith("UPDATE equipamentos SET imagem = NULL"):
            self.linhas[parametros[0]][1] = None
        else:
            raise AssertionError(sql)

    def fetchall(self):
        return self._resultado


def test_chaves_nunca_se_repetem():
    assert armazenamento.nova_chave("equipamentos", 7) != armazenamento.nova_chave("equipamentos", 7)
    assert armazenamento.nova_chave("equipamentos", 7).startswith("equipamentos/7/")


def test_sem_variaveis_o_armazenamento_nao_esta_configurado(monkeypatch):
    for nome in ("STORAGE_ENDPOINT", "STORAGE_ACCESS_KEY", "STORAGE_SECRET_KEY"):
        monkeypatch.delenv(nome, raising=False)

    assert not armazenamento.configurado()

    with pytest.raises(armazenamento.ArmazenamentoIndisponivel):
        armazenamento.enviar("x", b"1", "image/png")


def test_foto_guardada_fora_e_servida_pelo_back(storage):
    storage.arquivos["equipamentos/5/abc"] = (b"foto", "image/png")
    cursor = MagicMock()
    cursor.fetchone.return_value = (None, "image/png", "equipamentos/5/abc")
    conexao = MagicMock()
    conexao.__enter__.return_value = conexao
    conexao.cursor.return_value.__enter__.return_value = cursor

    with patch("services.equipamento_service.Conexao.conectar", return_value=conexao):
        assert EquipamentoService().obter_imagem(5) == (b"foto", "image/png")


def test_foto_antiga_no_banco_continua_funcionando(storage):
    cursor = MagicMock()
    cursor.fetchone.return_value = (memoryview(b"velha"), "image/jpeg", None)
    conexao = MagicMock()
    conexao.__enter__.return_value = conexao
    conexao.cursor.return_value.__enter__.return_value = cursor

    with patch("services.equipamento_service.Conexao.conectar", return_value=conexao):
        assert EquipamentoService().obter_imagem(5) == (b"velha", "image/jpeg")


def test_copia_confere_e_mantem_a_foto_no_banco(storage):
    tabela = TabelaFalsa([(1, b"aaa", "image/png", None), (2, b"bbb", "image/png", None)])

    resultado = migracao_arquivos.copiar(tabela, executar=True)

    assert resultado["copiadas"] == 2 and not resultado["falhas"]
    assert all(l[3] and l[1] for l in tabela.linhas.values())
    assert {c: v[0] for c, v in storage.arquivos.items()}[tabela.linhas[1][3]] == b"aaa"


def test_sem_executar_nada_e_alterado(storage):
    tabela = TabelaFalsa([(1, b"aaa", "image/png", None)])

    resultado = migracao_arquivos.copiar(tabela, executar=False)

    assert resultado["para_copiar"] == 1 and resultado["copiadas"] == 0
    assert not storage.arquivos and tabela.linhas[1][3] is None


def test_copia_corrompida_nao_e_registrada(storage):
    tabela = TabelaFalsa([(1, b"aaa", "image/png", None)])
    original = storage.enviar
    storage.enviar = lambda chave, conteudo, tipo: original(chave, b"corrompido", tipo)

    with patch.object(armazenamento, "enviar", storage.enviar):
        resultado = migracao_arquivos.copiar(tabela, executar=True)

    assert resultado["falhas"] and tabela.linhas[1][3] is None
    assert not storage.arquivos  # o arquivo ruim foi removido


def test_so_apaga_do_banco_o_que_esta_identico_no_armazenamento(storage):
    storage.arquivos["k1"] = (b"aaa", "image/png")
    storage.arquivos["k2"] = (b"DIFERENTE", "image/png")
    tabela = TabelaFalsa([(1, b"aaa", "image/png", "k1"), (2, b"bbb", "image/png", "k2")])

    resultado = migracao_arquivos.apagar_do_banco(tabela, executar=True)

    assert resultado["apagadas"] == 1 and resultado["bytes_liberados"] == 3
    assert tabela.linhas[1][1] is None
    assert tabela.linhas[2][1] == b"bbb"  # diferente: fica no banco
    assert [f[0] for f in resultado["falhas"]] == [2]
