"""Documentos: validação, compressão, permissões, links temporários e rotas."""
import io
import os
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from app import app
from services import armazenamento, documento_service
from services.documento_service import DocumentoRecusado
from test_rotas import _cabecalho, autenticado, cliente, uid  # noqa: F401


AGORA = datetime.now(timezone.utc)
ID_DOC = "22222222-2222-4222-8222-000000000000"

EQUIPE = {"id": uid(2), "papel": "operador", "solicitante_id": None}
DONO = {"id": uid(3), "papel": "aluno", "solicitante_id": "30"}
OUTRO = {"id": uid(4), "papel": "professor", "solicitante_id": "99"}
PDF = b"%PDF-1.4\n" + b"conteudo\n" * 50


def imagem(formato="JPEG", lado=3200, ruido=True):
    """Imagem grande e cheia de ruído, que não comprime fácil."""
    fonte = Image.frombytes("RGB", (lado, lado), os.urandom(lado * lado * 3)) if ruido \
        else Image.new("RGB", (lado, lado), (200, 30, 30))
    saida = io.BytesIO()
    fonte.save(saida, format=formato)
    return saida.getvalue()


class Banco:
    """Registros que existem e documentos gravados."""

    def __init__(self):
        self.documentos = {}
        self.emprestimos = {7: "30"}
        self.equipamentos = {5}
        self.solicitantes = {"30"}

    def conectar(self):
        conexao = MagicMock()
        conexao.__enter__.return_value = conexao
        conexao.cursor.return_value.__enter__.return_value = _Cursor(self)
        return conexao


class _Cursor:
    def __init__(self, banco):
        self.b = banco
        self._um = None
        self._todos = []

    def fetchone(self):
        return self._um

    def fetchall(self):
        return self._todos

    def _linha(self, d):
        return (d["id"], d["tipo_registro"], d["registro_id"], d["tipo_documento"],
                d["descricao"], d["nome"], d["content_type"], d["tamanho"], AGORA)

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        b = self.b
        self._um, self._todos = None, []

        if sql.startswith("SELECT solicitante_id FROM emprestimos"):
            if params[0] in b.emprestimos:
                self._um = (b.emprestimos[params[0]],)
        elif sql.startswith("SELECT NULL FROM equipamentos"):
            if params[0] in b.equipamentos:
                self._um = (None,)
        elif sql.startswith("SELECT id FROM solicitantes"):
            if params[0] in b.solicitantes:
                self._um = (params[0],)
        elif sql.startswith("INSERT INTO documentos"):
            (tipo_registro, registro_id, tipo_documento, descricao, nome, content_type,
             tamanho, sha, chave, criado_por) = params
            documento_id = f"22222222-2222-4222-8222-{len(b.documentos):012d}"
            b.documentos[documento_id] = dict(
                id=documento_id, tipo_registro=tipo_registro, registro_id=registro_id,
                tipo_documento=tipo_documento, descricao=descricao, nome=nome,
                content_type=content_type, tamanho=tamanho, chave=chave)
            self._um = (documento_id,)
        elif sql.startswith("SELECT id, tipo_registro, registro_id") and "WHERE tipo_registro" in sql:
            self._todos = [self._linha(d) for d in b.documentos.values()
                           if (d["tipo_registro"], d["registro_id"]) == params]
        elif sql.startswith("SELECT id, tipo_registro, registro_id"):
            d = b.documentos.get(params[0])
            self._um = self._linha(d) if d else None
        elif sql.startswith("SELECT arquivo_chave, content_type, nome_arquivo"):
            d = b.documentos.get(params[0])
            self._um = (d["chave"], d["content_type"], d["nome"]) if d else None
        else:
            raise AssertionError(f"SQL não previsto no teste: {sql}")


class Storage:
    def __init__(self):
        self.arquivos = {}

    def enviar(self, chave, conteudo, tipo):
        self.arquivos[chave] = (conteudo, tipo)

    def ler(self, chave):
        return self.arquivos[chave]


@pytest.fixture
def ambiente(monkeypatch):
    monkeypatch.setenv("FLASK_SECRET_KEY", "chave-de-teste")
    banco, storage = Banco(), Storage()

    with (
        patch.object(armazenamento, "configurado", return_value=True),
        patch.object(armazenamento, "enviar", storage.enviar),
        patch.object(armazenamento, "ler", storage.ler),
        patch("services.documento_service.Conexao.conectar", side_effect=banco.conectar),
        app.test_request_context(base_url="https://api.teste"),
    ):
        yield banco, storage


def _enviar(usuario=EQUIPE, tipo="emprestimo", registro="7", conteudo=PDF,
            tipo_documento="comprovante", nome="comprovante.pdf"):
    return documento_service.enviar(
        usuario, tipo, registro, tipo_documento, "descrição", nome, conteudo)


# ------------------------------------------------------------------ arquivo
def test_pdf_passa_como_veio():
    assert documento_service.preparar_arquivo(PDF) == (PDF, "application/pdf")


def test_imagem_grande_e_comprimida():
    original = imagem()
    conteudo, tipo = documento_service.preparar_arquivo(original)
    assert tipo == "image/jpeg" and len(conteudo) <= documento_service.IMAGEM_TAMANHO_MAXIMO
    assert len(conteudo) < len(original)


def test_imagem_pequena_nao_e_mexida():
    pequena = imagem("PNG", lado=40, ruido=False)
    assert documento_service.preparar_arquivo(pequena) == (pequena, "image/png")


@pytest.mark.parametrize("conteudo", [b"", b"so texto, nao e arquivo", b"<svg></svg>", b"MZ\x90\x00 executavel"])
def test_arquivos_invalidos_sao_recusados(conteudo):
    with pytest.raises(ValueError):
        documento_service.preparar_arquivo(conteudo)


def test_gif_nao_e_aceito():
    saida = io.BytesIO()
    Image.new("RGB", (20, 20), (1, 2, 3)).save(saida, format="GIF")
    with pytest.raises(ValueError):
        documento_service.preparar_arquivo(saida.getvalue())


def test_limite_de_tamanho(monkeypatch):
    monkeypatch.setenv("DOCUMENTO_MAX_BYTES", "1000")
    with pytest.raises(ValueError, match="limite"):
        documento_service.preparar_arquivo(PDF + b"x" * 2000)


def test_nome_do_arquivo_sem_pasta_nem_aspas():
    assert documento_service.nome_seguro('..\\..\\etc/passwd"x.pdf') == "passwdx.pdf"
    assert documento_service.nome_seguro("") == "documento"
    assert len(documento_service.nome_seguro("a" * 500)) == 200


# ------------------------------------------------------------------ links temporários
def test_link_vale_so_para_o_proprio_documento(monkeypatch):
    monkeypatch.setenv("FLASK_SECRET_KEY", "chave-de-teste")
    codigo = documento_service.assinar_link(ID_DOC)
    assert documento_service.verificar_link(ID_DOC, codigo)
    assert not documento_service.verificar_link("33333333-3333-4333-8333-333333333333", codigo)
    assert not documento_service.verificar_link(ID_DOC, codigo + "x")
    assert not documento_service.verificar_link(ID_DOC, "")


def test_link_vencido_nao_abre(monkeypatch):
    monkeypatch.setenv("FLASK_SECRET_KEY", "chave-de-teste")
    codigo = documento_service.assinar_link(ID_DOC)
    monkeypatch.setattr(documento_service, "VALIDADE_DO_LINK", -1)
    assert not documento_service.verificar_link(ID_DOC, codigo)


# ------------------------------------------------------------------ envio
def test_equipe_envia_e_o_arquivo_vai_para_o_armazenamento(ambiente):
    banco, storage = ambiente

    documento = _enviar()

    (chave, (conteudo, tipo)), = storage.arquivos.items()
    assert chave.startswith("documentos/emprestimo/7/") and conteudo == PDF and tipo == "application/pdf"
    assert documento["nome"] == "comprovante.pdf" and documento["tamanho_formatado"].endswith("KB")
    assert documento["url"].startswith("https://api.teste/api/documentos/") and "baixar=1" in documento["download_url"]
    assert len(banco.documentos) == 1


@pytest.mark.parametrize("usuario", [DONO, OUTRO])
def test_aluno_e_professor_nao_enviam(ambiente, usuario):
    with pytest.raises(DocumentoRecusado) as erro:
        _enviar(usuario)
    assert erro.value.status == 403 and not ambiente[1].arquivos


def test_registro_inexistente_e_tipos_invalidos(ambiente):
    with pytest.raises(DocumentoRecusado) as erro:
        _enviar(registro="999")
    assert erro.value.status == 404
    for kwargs in ({"tipo": "usuario"}, {"registro": "abc"}, {"tipo_documento": "virus"}):
        with pytest.raises(ValueError):
            _enviar(**kwargs)
    assert not ambiente[1].arquivos


def test_sem_armazenamento_configurado_nao_envia(ambiente):
    with patch.object(armazenamento, "configurado", return_value=False):
        with pytest.raises(armazenamento.ArmazenamentoIndisponivel):
            _enviar()


def test_falha_do_armazenamento_nao_grava_a_linha(ambiente):
    banco, _ = ambiente
    with patch.object(armazenamento, "enviar", side_effect=armazenamento.ArmazenamentoIndisponivel("fora")):
        with pytest.raises(armazenamento.ArmazenamentoIndisponivel):
            _enviar()
    assert not banco.documentos


@pytest.mark.parametrize(("tipo", "registro"), [("equipamento", "5"), ("solicitante", "30")])
def test_envia_para_equipamento_e_solicitante(ambiente, tipo, registro):
    assert _enviar(tipo=tipo, registro=registro)["tipo_registro"] == tipo


# ------------------------------------------------------------------ leitura
def test_equipe_ve_tudo(ambiente):
    _enviar()
    assert len(documento_service.listar(EQUIPE, "emprestimo", "7")) == 1


def test_aluno_ve_so_o_que_e_dele(ambiente):
    _enviar()
    _enviar(tipo="solicitante", registro="30")
    _enviar(tipo="equipamento", registro="5")

    assert len(documento_service.listar(DONO, "emprestimo", "7")) == 1
    assert len(documento_service.listar(DONO, "solicitante", "30")) == 1
    for usuario, tipo, registro in [(OUTRO, "emprestimo", "7"), (DONO, "equipamento", "5")]:
        with pytest.raises(DocumentoRecusado) as erro:
            documento_service.listar(usuario, tipo, registro)
        assert erro.value.status == 403


def test_listar_registro_inexistente_responde_404(ambiente):
    with pytest.raises(DocumentoRecusado) as erro:
        documento_service.listar(EQUIPE, "emprestimo", "999")
    assert erro.value.status == 404


def test_obter_um_documento_respeita_o_dono(ambiente):
    documento_id = _enviar()["id"]
    assert documento_service.obter(DONO, documento_id)["id"] == documento_id
    with pytest.raises(DocumentoRecusado) as erro:
        documento_service.obter(OUTRO, documento_id)
    assert erro.value.status == 403
    with pytest.raises(DocumentoRecusado) as inexistente:
        documento_service.obter(EQUIPE, "99999999-9999-4999-8999-999999999999")
    assert inexistente.value.status == 404


# ------------------------------------------------------------------ rotas
def test_rotas_exigem_login(cliente):
    assert cliente.get("/api/documentos/?tipo_registro=emprestimo&registro_id=7").status_code == 401
    assert cliente.post("/api/documentos/").status_code == 401


def test_rota_de_envio_multipart(cliente, autenticado):
    with patch("routes.documentos.documento_service.enviar", return_value={"id": "x"}) as enviar:
        resposta = cliente.post("/api/documentos/", headers=_cabecalho(2), data={
            "tipo_registro": "emprestimo", "registro_id": "7", "tipo_documento": "comprovante",
            "descricao": "foto", "arquivo": (io.BytesIO(PDF), "recibo.pdf"),
        }, content_type="multipart/form-data")

    assert resposta.status_code == 201 and resposta.get_json()["documento"]["id"] == "x"
    argumentos = enviar.call_args.args
    assert argumentos[1:4] == ("emprestimo", "7", "comprovante") and argumentos[-1] == PDF


def test_rota_de_envio_sem_arquivo_e_validacao_respondem_422(cliente, autenticado):
    assert cliente.post("/api/documentos/", headers=_cabecalho(2), data={}).status_code == 422
    with patch("routes.documentos.documento_service.enviar", side_effect=ValueError("Formato não aceito.")):
        resposta = cliente.post("/api/documentos/", headers=_cabecalho(2), data={
            "tipo_registro": "emprestimo", "registro_id": "7", "arquivo": (io.BytesIO(b"x"), "a.exe"),
        }, content_type="multipart/form-data")
    assert resposta.status_code == 422 and resposta.get_json()["erro"] == "Formato não aceito."


def test_rota_de_listagem_traduz_erros(cliente, autenticado):
    with patch("routes.documentos.documento_service.listar", return_value=[{"id": "a"}]):
        resposta = cliente.get("/api/documentos/?tipo_registro=emprestimo&registro_id=7", headers=_cabecalho(3))
    assert resposta.status_code == 200 and resposta.get_json() == {"documentos": [{"id": "a"}]}
    for efeito, status in [(DocumentoRecusado("não", 403), 403), (ValueError("ruim"), 422)]:
        with patch("routes.documentos.documento_service.listar", side_effect=efeito):
            assert cliente.get("/api/documentos/?tipo_registro=x&registro_id=1",
                               headers=_cabecalho(3)).status_code == status


def test_arquivo_abre_pelo_link_temporario_sem_login(cliente, monkeypatch, ambiente):
    banco, storage = ambiente
    documento = _enviar()
    caminho = documento["url"].replace("https://api.teste", "")

    resposta = cliente.get(caminho)

    assert resposta.status_code == 200 and resposta.data == PDF
    assert resposta.mimetype == "application/pdf" and "inline" in resposta.headers["Content-Disposition"]
    assert resposta.headers["Cache-Control"] == "private, no-store"
    baixar = cliente.get(documento["download_url"].replace("https://api.teste", ""))
    assert "attachment" in baixar.headers["Content-Disposition"]


def test_arquivo_sem_link_valido_nao_abre(cliente, ambiente):
    documento = _enviar()
    base = f"/api/documentos/{documento['id']}/arquivo"
    assert cliente.get(base).status_code == 404
    assert cliente.get(base + "?t=adulterado").status_code == 404


# ------------------------------------------------------------------ zerar dados
def test_zerar_dados_apaga_termos_e_os_arquivos_de_emprestimos_e_equipamentos():
    from services import administracao_service

    executados, ordem = [], []
    cursor = MagicMock()
    cursor.execute.side_effect = lambda sql, params=(): executados.append(" ".join(sql.split()))
    cursor.fetchone.return_value = (4,)
    cursor.fetchall.return_value = [("documentos/emprestimo/7/a",), ("documentos/equipamento/5/b",)]
    conexao = MagicMock()
    conexao.__enter__.return_value = conexao
    conexao.__exit__.side_effect = lambda *a: ordem.append("gravou") or False
    conexao.cursor.return_value.__enter__.return_value = cursor

    with (
        patch("services.administracao_service.Conexao.conectar", return_value=conexao),
        patch("services.administracao_service.documento_service.remover_do_armazenamento",
              side_effect=lambda chaves: ordem.append(("removeu", list(chaves)))) as remover,
    ):
        apagados = administracao_service.zerar_dados(
            "ZERAR DADOS", {"nome": "Chefe", "email": "c@t.local"})

    truncate = next(s for s in executados if s.startswith("TRUNCATE"))
    assert "termos_responsabilidade" in truncate and "documentos" not in truncate
    apagar = next(s for s in executados if s.startswith("DELETE FROM documentos"))
    assert "'emprestimo', 'equipamento'" in apagar and "solicitante" not in apagar
    assert apagados["documentos"] == 2
    # Os arquivos só saem do armazenamento depois que o banco gravou.
    assert ordem[0] == "gravou" and ordem[1][0] == "removeu"
    remover.assert_called_once()
