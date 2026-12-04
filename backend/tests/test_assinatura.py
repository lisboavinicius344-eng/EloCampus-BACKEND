"""Assinatura desenhada: a imagem, o termo gravado junto com o empréstimo e as rotas."""
import base64
import io
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image, ImageDraw

from services import armazenamento, assinatura_imagem, termo_service
from services.emprestimo_service import EmprestimoService
from test_rotas import _cabecalho, autenticado, cliente, uid  # noqa: F401
from test_termos import Banco, ambiente  # noqa: F401


def _data_url(imagem):
    saida = io.BytesIO()
    imagem.save(saida, "PNG")
    return "data:image/png;base64," + base64.b64encode(saida.getvalue()).decode()


def desenho(cor=(10, 10, 10, 255), fundo=(0, 0, 0, 0), tamanho=(400, 150), traco=True):
    """Um rabisco de assinatura, como o quadro da tela enviaria."""
    imagem = Image.new("RGBA", tamanho, fundo)
    if traco:
        ImageDraw.Draw(imagem).line(
            [(20, 100), (90, 30), (150, 110), (230, 40), (330, 100)], fill=cor, width=6)
    return _data_url(imagem)


FUNCIONARIO = {"id": uid(2), "nome": "Carlos Operador", "papel": "operador", "solicitante_id": None}


# ------------------------------------------------------------------ a imagem
def test_desenho_valido_vira_png_pequeno_e_recortado():
    png = assinatura_imagem.preparar(desenho())
    imagem = Image.open(io.BytesIO(png))
    assert imagem.format == "PNG" and imagem.mode == "L"
    assert imagem.width < 400 and len(png) < 20_000  # recortou o branco em volta


def test_traco_colorido_tambem_vale():
    assert assinatura_imagem.preparar(desenho(cor=(20, 60, 200, 255)))


def test_imagem_grande_e_reduzida_a_600_de_largura():
    grande = Image.new("RGBA", (1800, 600), (0, 0, 0, 0))
    ImageDraw.Draw(grande).line([(50, 400), (500, 80), (900, 500), (1500, 100)], fill=(0, 0, 0, 255), width=24)
    assert Image.open(io.BytesIO(assinatura_imagem.preparar(_data_url(grande)))).width <= 600


@pytest.mark.parametrize("quadro", [
    desenho(traco=False),                                  # transparente, nada desenhado
    desenho(traco=False, fundo=(255, 255, 255, 255)),      # branco, nada desenhado
    desenho(cor=(255, 255, 255, 255)),                     # traço branco: some no fundo
])
def test_quadro_em_branco_e_recusado(quadro):
    with pytest.raises(ValueError, match="em branco"):
        assinatura_imagem.preparar(quadro)


def test_um_pontinho_nao_e_assinatura():
    pequeno = Image.new("RGBA", (400, 150), (0, 0, 0, 0))
    ImageDraw.Draw(pequeno).ellipse([100, 70, 106, 76], fill=(0, 0, 0, 255))
    with pytest.raises(ValueError, match="em branco"):
        assinatura_imagem.preparar(_data_url(pequeno))


@pytest.mark.parametrize("valor", [
    None, "", 123, "lixo", "data:image/jpeg;base64,/9j/4AAQ", "data:text/html;base64,PGI+",
    "data:image/png;base64,@@@", "data:image/png;base64," + base64.b64encode(b"nao e png").decode(),
])
def test_formatos_invalidos_sao_recusados(valor):
    with pytest.raises(ValueError):
        assinatura_imagem.preparar(valor)


def test_png_grande_demais_e_recusado():
    with pytest.raises(ValueError, match="grande demais"):
        assinatura_imagem.preparar(_data_url(Image.new("L", (4000, 4000), 255)))
    ruido = "data:image/png;base64," + base64.b64encode(b"A" * (assinatura_imagem.TAMANHO_MAXIMO_ENVIO * 2)).decode()
    with pytest.raises(ValueError, match="grande demais"):
        assinatura_imagem.preparar(ruido)


# ------------------------------------------------------------------ termo gravado na retirada
def _presencial(assinatura=None):
    return termo_service.preparar_assinatura_presencial(
        desenho() if assinatura is None else assinatura, FUNCIONARIO, "10.0.0.5")


def test_retirada_assinada_grava_termo_documento_e_manda_a_copia(ambiente):
    banco, storage, emails = ambiente
    durante, depois = _presencial()

    durante(banco.cursor(), 7)
    depois({"solicitante_id": "30"})

    (token_hash, termo), = banco.termos.items()
    (documento_id, documento), = banco.documentos.items()
    pdf, tipo = storage.arquivos[documento["chave"]]
    assert termo["status"] == "assinado" and termo["documento_id"] == documento_id
    assert termo["assinado_nome"] == "Ana Beatriz Lima"
    assert documento["criado_por"] == FUNCIONARIO["id"]          # quem registrou a entrega
    assert tipo == "application/pdf" and b"/Subtype /Image" in pdf  # o desenho está no PDF
    assert len(banco.historico) == 2 and FUNCIONARIO["id"] in banco.historico[0]
    link = emails[-1]["mensagem_html"].split("termo-assinatura.html?token=")[1].split('"')[0]
    assert termo_service._hash(link) == token_hash and "Termo assinado" in emails[-1]["mensagem_html"]
    assert termo_service.obter_publico(link)["status"] == "assinado"


@pytest.mark.parametrize("assinatura", [None, "", desenho(traco=False)])
def test_com_os_termos_ligados_a_assinatura_e_obrigatoria(ambiente, assinatura):
    banco, storage, _ = ambiente
    with pytest.raises(ValueError):
        termo_service.preparar_assinatura_presencial(assinatura, FUNCIONARIO, "10.0.0.5")
    assert not banco.termos and not storage.arquivos


def test_termos_desligados_ignoram_a_assinatura(monkeypatch):
    monkeypatch.delenv("TERMOS_ATIVOS", raising=False)
    assert termo_service.preparar_assinatura_presencial("lixo", FUNCIONARIO, "x") == (None, None)
    assert termo_service.preparar_assinatura_presencial(None, FUNCIONARIO, "x") == (None, None)


def test_falha_do_armazenamento_nao_grava_termo_nem_documento(ambiente):
    banco, _, _ = ambiente
    durante, _ = _presencial()
    with patch.object(armazenamento, "enviar", side_effect=armazenamento.ArmazenamentoIndisponivel("fora")):
        with pytest.raises(armazenamento.ArmazenamentoIndisponivel):
            durante(banco.cursor(), 7)
    assert not banco.termos and not banco.documentos


def test_nada_a_enviar_se_o_termo_nao_foi_gravado(ambiente):
    _, _, emails = ambiente
    _, depois = _presencial()
    depois({"solicitante_id": "30"})
    assert not emails


def test_assinatura_pelo_link_tambem_aceita_o_desenho(ambiente):
    banco, storage, _ = ambiente
    banco.com_termo("TOKEN")
    termo_service.assinar("TOKEN", True, "10.0.0.9", assinatura=desenho())
    pdf, _ = next(iter(storage.arquivos.values()))
    assert b"/Subtype /Image" in pdf


def test_assinatura_pelo_link_recusa_desenho_invalido(ambiente):
    banco, storage, _ = ambiente
    banco.com_termo("TOKEN")
    with pytest.raises(ValueError):
        termo_service.assinar("TOKEN", True, "10.0.0.9", assinatura="lixo")
    assert next(iter(banco.termos.values()))["status"] == "pendente" and not storage.arquivos


# ------------------------------------------------------------------ dentro da gravação do empréstimo
class _CursorEmprestimo:
    def __init__(self, ordem):
        self.ordem, self._um, self._todos = ordem, None, []

    def fetchone(self):
        return self._um

    def fetchall(self):
        return self._todos

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        self.ordem.append("INSERT_EMPRESTIMO" if sql.startswith("INSERT INTO emprestimos") else sql[:34])
        self._um, self._todos = None, []
        if sql.startswith("SELECT tipo FROM solicitantes"):
            self._um = ("aluno",)
        elif sql.startswith("SELECT (SELECT COUNT(*)"):
            self._um = (0, 0)
        elif sql.startswith("SELECT id FROM usuarios"):
            self._um = (1,)
        elif sql.startswith("SELECT id, status, estado_conservacao"):
            self._todos = [(5, "disponivel", "bom")]
        elif sql.startswith("INSERT INTO emprestimos"):
            self._um = (99,)


def _cadastrar(durante=None, depois=None):
    ordem = []
    conexao = MagicMock()
    conexao.__enter__.return_value = conexao
    conexao.__exit__.side_effect = lambda *a: ordem.append("GRAVOU") or False
    cursor = _CursorEmprestimo(ordem)
    conexao.cursor.return_value.__enter__.return_value = cursor
    previsto = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()

    with (
        patch("services.emprestimo_service.Conexao.conectar", return_value=conexao),
        patch("services.emprestimo_service.notificar_novo_emprestimo"),
        patch.object(EmprestimoService, "obter_por_id", return_value={"id": 99, "solicitante_id": "30"}),
    ):
        EmprestimoService().cadastrar({
            "solicitante_id": "30", "usuario_responsavel_id": uid(2), "equipamentos": [5],
            "data_prevista_devolucao": previsto,
        }, durante=durante, depois=depois)

    return ordem, cursor


def test_o_termo_recebe_o_id_do_emprestimo_e_o_aviso_vem_depois():
    chamadas = []

    ordem_sql, _ = _cadastrar(
        durante=lambda cursor, emprestimo_id: chamadas.append(("durante", emprestimo_id)),
        depois=lambda emprestimo: chamadas.append(("depois", emprestimo["id"])),
    )

    assert chamadas == [("durante", 99), ("depois", 99)]
    assert ordem_sql[-1] == "GRAVOU"


def test_termo_vai_depois_do_emprestimo_e_antes_de_gravar():
    def durante(cursor, emprestimo_id):
        cursor.ordem.append("TERMO")

    ordem_sql, _ = _cadastrar(durante)

    posicao = {nome: i for i, nome in enumerate(ordem_sql)}
    assert posicao["INSERT_EMPRESTIMO"] < posicao["TERMO"] < posicao["GRAVOU"]


def test_se_o_termo_falhar_o_emprestimo_nao_e_gravado():
    avisos = []

    def durante(cursor, emprestimo_id):
        raise armazenamento.ArmazenamentoIndisponivel("fora")

    with pytest.raises(armazenamento.ArmazenamentoIndisponivel):
        _cadastrar(durante, depois=lambda e: avisos.append(e))

    assert not avisos  # o aviso só sai com tudo salvo


def test_sem_termo_o_emprestimo_funciona_como_sempre():
    ordem_sql, _ = _cadastrar()
    assert ordem_sql[-1] == "GRAVOU"


# ------------------------------------------------------------------ rotas
def _corpo(**extras):
    return {"solicitante_id": "30", "equipamentos": [5],
            "data_prevista_devolucao": "2030-01-01T10:00:00-03:00", **extras}


def test_rota_do_emprestimo_exige_a_assinatura_quando_os_termos_estao_ligados(cliente, autenticado):
    with (
        patch("services.termo_service.ativos", return_value=True),
        patch("routes.emprestimos.emprestimo_service.cadastrar") as cadastrar,
    ):
        resposta = cliente.post("/api/emprestimos/", json=_corpo(), headers=_cabecalho(2))

    assert resposta.status_code == 422 and resposta.get_json()["campo"] == "assinatura"
    cadastrar.assert_not_called()


def test_rota_do_emprestimo_passa_o_termo_para_a_gravacao(cliente, autenticado):
    with (
        patch("services.termo_service.ativos", return_value=True),
        patch("routes.emprestimos.emprestimo_service.cadastrar", return_value={"id": 99}) as cadastrar,
    ):
        resposta = cliente.post("/api/emprestimos/", json=_corpo(assinatura=desenho()), headers=_cabecalho(2))

    assert resposta.status_code == 201
    dados = cadastrar.call_args.args[0]
    assert "assinatura" not in dados  # o desenho não segue adiante como dado do empréstimo
    assert callable(cadastrar.call_args.kwargs["durante"]) and callable(cadastrar.call_args.kwargs["depois"])


def test_rota_do_emprestimo_recusa_desenho_em_branco(cliente, autenticado):
    with patch("services.termo_service.ativos", return_value=True):
        resposta = cliente.post("/api/emprestimos/", json=_corpo(assinatura=desenho(traco=False)),
                                headers=_cabecalho(2))
    assert resposta.status_code == 422 and "em branco" in resposta.get_json()["erro"]


def test_rota_do_emprestimo_com_termos_desligados_nao_pede_assinatura(cliente, autenticado, monkeypatch):
    monkeypatch.delenv("TERMOS_ATIVOS", raising=False)
    with patch("routes.emprestimos.emprestimo_service.cadastrar", return_value={"id": 99}) as cadastrar:
        resposta = cliente.post("/api/emprestimos/", json=_corpo(), headers=_cabecalho(2))
    assert resposta.status_code == 201
    assert cadastrar.call_args.kwargs == {"durante": None, "depois": None}


RESERVA = {"id": 4, "solicitante_id": "30", "data_fim": "2030-01-01T10:00:00-03:00",
           "observacoes": None, "itens": [{"equipamento_id": 5}]}


def test_entregar_agora_exige_e_aceita_a_assinatura(cliente, autenticado):
    with (
        patch("services.termo_service.ativos", return_value=True),
        patch("routes.reservas.reserva_service.obter_por_id", return_value=RESERVA),
        patch("routes.reservas.emprestimo_service.cadastrar", return_value={"id": 99}) as cadastrar,
    ):
        sem = cliente.post("/api/reservas/4/retirar", json={}, headers=_cabecalho(2))
        assert sem.status_code == 422 and sem.get_json()["campo"] == "assinatura"
        cadastrar.assert_not_called()

        com = cliente.post("/api/reservas/4/retirar", json={"assinatura": desenho()}, headers=_cabecalho(2))

    assert com.status_code == 201
    assert cadastrar.call_args.kwargs["reserva_id"] == 4 and callable(cadastrar.call_args.kwargs["durante"])


def test_entregar_agora_sem_termos_funciona_como_antes(cliente, autenticado, monkeypatch):
    monkeypatch.delenv("TERMOS_ATIVOS", raising=False)
    with (
        patch("routes.reservas.reserva_service.obter_por_id", return_value=RESERVA),
        patch("routes.reservas.emprestimo_service.cadastrar", return_value={"id": 99}) as cadastrar,
    ):
        assert cliente.post("/api/reservas/4/retirar", json={}, headers=_cabecalho(2)).status_code == 201
    assert cadastrar.call_args.kwargs["durante"] is None


# ------------------------------------------------------------------ texto do termo para a tela
def test_modelo_do_termo_traz_o_texto_e_se_esta_ligado(cliente, autenticado, monkeypatch):
    assert cliente.get("/api/termos/modelo").status_code == 401

    monkeypatch.delenv("TERMOS_ATIVOS", raising=False)
    desligado = cliente.get("/api/termos/modelo", headers=_cabecalho(3)).get_json()  # aluno também lê
    assert desligado["ativos"] is False and len(desligado["clausulas"]) >= 5

    with patch("services.termo_service.ativos", return_value=True):
        ligado = cliente.get("/api/termos/modelo", headers=_cabecalho(2)).get_json()
    assert ligado["ativos"] is True and ligado["titulo"] and ligado["aceite"] and ligado["versao"]
