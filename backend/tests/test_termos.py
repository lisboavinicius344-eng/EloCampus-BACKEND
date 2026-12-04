"""Termo de responsabilidade: criação, assinatura por link, PDF e rotas."""
import hashlib
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app import app
from services import (
    armazenamento, limite_tentativas, registro_acesso, termo_pdf, termo_service,
)
from services.termo_service import TermoRecusado
from test_rotas import _cabecalho, autenticado, cliente, uid  # noqa: F401


AGORA = datetime.now(timezone.utc)
ID_TERMO = "11111111-1111-4111-8111-111111111111"


class Banco:
    """Banco simulado: termos, documentos e o que o serviço grava."""

    def __init__(self, matricula="2026001", email="ana@t.local"):
        self.termos = {}       # token_hash -> dict
        self.documentos = {}   # id -> dict
        self.historico = []
        self.pessoa = ("Ana Beatriz Lima", email)
        self.matricula = matricula
        self.tipo, self.setor = "aluno", "Engenharia Civil"
        self.emprestimos = {7: "30"}

    def termo(self, **campos):
        base = {
            "id": ID_TERMO, "emprestimo_id": 7, "status": "pendente",
            "expira_em": AGORA + timedelta(hours=10), "texto_versao": "v-teste",
            "solicitante_id": "30", "criado_em": AGORA - timedelta(hours=2),
            "enviado_em": None, "assinado_em": None, "assinado_nome": None,
            "documento_id": None,
        }
        base.update(campos)
        return base

    def com_termo(self, token, **campos):
        self.termos[termo_service._hash(token)] = self.termo(**campos)
        return self

    def cursor(self):
        return _Cursor(self)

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

    def _linha_do_termo(self, t):
        return (
            t["id"], t["emprestimo_id"], t["status"], t["expira_em"],
            t["texto_versao"], t["solicitante_id"], t["criado_em"],
            t["enviado_em"], t["assinado_em"], t["assinado_nome"],
            t["documento_id"], self.b.pessoa[0], self.b.matricula, self.b.pessoa[1],
            self.b.tipo, self.b.setor,
            AGORA - timedelta(hours=1), AGORA + timedelta(days=2),
        )

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        b = self.b
        self._um, self._todos = None, []

        if sql.startswith("SELECT t.id, t.emprestimo_id, t.status"):
            if "t.token_hash = %s" in sql:
                t = b.termos.get(params[0])
            elif "t.emprestimo_id = %s" in sql:
                t = next((x for x in b.termos.values() if x["emprestimo_id"] == params[0]), None)
            else:
                t = next((x for x in b.termos.values() if x["id"] == params[0]), None)
            self._um = self._linha_do_termo(t) if t else None
        elif sql.startswith("SELECT eq.id, eq.nome, eq.numero_patrimonio"):
            self._todos = [(1, "Mouse Logitech", "INF-001"), (2, "Cabo HDMI", None)]
        elif sql.startswith("SELECT e.solicitante_id, e.data_emprestimo"):
            if params[0] in b.emprestimos:
                self._um = (b.emprestimos[params[0]], AGORA - timedelta(minutes=1),
                            AGORA + timedelta(days=2), b.pessoa[0], b.matricula, b.pessoa[1],
                            b.tipo, b.setor)
        elif sql.startswith("INSERT INTO termos_responsabilidade") and "'assinado'" in sql:
            (termo_id, emprestimo_id, solicitante_id, token_hash, versao, expira,
             assinado_em, nome, ip, documento_id) = params
            b.termos[token_hash] = b.termo(
                id=str(termo_id), emprestimo_id=emprestimo_id, solicitante_id=solicitante_id,
                status="assinado", texto_versao=versao, expira_em=expira,
                assinado_em=assinado_em, assinado_nome=nome, documento_id=documento_id)
        elif sql.startswith("INSERT INTO termos_responsabilidade") and "ON CONFLICT" in sql:
            emprestimo_id, solicitante_id, token_hash, versao, expira = params
            if any(t["emprestimo_id"] == emprestimo_id for t in b.termos.values()):
                return
            b.termos[token_hash] = b.termo(
                emprestimo_id=emprestimo_id, solicitante_id=solicitante_id,
                texto_versao=versao, expira_em=expira)
            self._um = (ID_TERMO,)
        elif sql.startswith("INSERT INTO termos_responsabilidade"):
            emprestimo_id, solicitante_id, token_hash, versao, expira = params
            b.termos[token_hash] = b.termo(
                emprestimo_id=emprestimo_id, solicitante_id=solicitante_id,
                texto_versao=versao, expira_em=expira)
        elif sql.startswith("SELECT nome, email FROM solicitantes"):
            self._um = b.pessoa
        elif sql.startswith("SELECT email FROM solicitantes"):
            self._um = (b.pessoa[1],)
        elif sql.startswith("SELECT solicitante_id FROM emprestimos"):
            if params[0] in b.emprestimos:
                self._um = (b.emprestimos[params[0]],)
        elif sql.startswith("UPDATE termos_responsabilidade SET enviado_em"):
            for t in b.termos.values():
                if t["emprestimo_id"] == params[0]:
                    t["enviado_em"] = AGORA
        elif sql.startswith("UPDATE termos_responsabilidade SET token_hash"):
            novo_hash, expira, termo_id = params
            for antigo, t in list(b.termos.items()):
                if t["id"] == termo_id:
                    del b.termos[antigo]
                    t.update(expira_em=expira, status="pendente")
                    b.termos[novo_hash] = t
        elif sql.startswith("UPDATE termos_responsabilidade SET status = 'assinado'"):
            em, nome, ip, documento_id, termo_id = params
            for t in b.termos.values():
                if t["id"] == termo_id:
                    t.update(status="assinado", assinado_em=em, assinado_nome=nome,
                             documento_id=documento_id)
        elif sql.startswith("INSERT INTO documentos"):
            (tipo_registro, registro_id, tipo_documento, descricao, nome, content_type,
             tamanho, sha, chave, criado_por) = params
            documento_id = f"22222222-2222-4222-8222-{len(b.documentos):012d}"
            b.documentos[documento_id] = dict(
                tipo_registro=tipo_registro, registro_id=registro_id,
                tipo_documento=tipo_documento, nome=nome, content_type=content_type,
                tamanho=tamanho, sha256=sha, chave=chave, criado_por=criado_por)
            self._um = (documento_id,)
        elif sql.startswith("SELECT arquivo_chave FROM documentos WHERE id"):
            self._um = (b.documentos[params[0]]["chave"],)
        elif sql.startswith("INSERT INTO historico_movimentacoes"):
            b.historico.append(params)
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
    """Termos ligados, armazenamento e e-mail simulados, dentro de uma
    requisição (os links de arquivo usam o endereço dela)."""
    monkeypatch.setenv("TERMOS_ATIVOS", "true")
    monkeypatch.setenv("FLASK_SECRET_KEY", "chave-de-teste")
    banco, storage, emails = Banco(), Storage(), []

    with (
        patch.object(armazenamento, "configurado", return_value=True),
        patch.object(armazenamento, "enviar", storage.enviar),
        patch.object(armazenamento, "ler", storage.ler),
        patch("services.termo_service.Conexao.conectar", side_effect=banco.conectar),
        patch("services.documento_service.Conexao.conectar", side_effect=banco.conectar),
        # O workflow do PDF em anexo fica desligado por padrão: cai no e-mail com link.
        patch("services.termo_service.url_webhook",
              side_effect=lambda env: "" if env == termo_service.WEBHOOK_TERMO_ASSINADO else "http://n8n/enviar"),
        patch("services.termo_service._notificar",
              side_effect=lambda w, e, msg: emails.append(msg) or True),
        app.test_request_context(base_url="https://api.teste"),
    ):
        yield banco, storage, emails


EQUIPE = {"id": uid(2), "papel": "operador", "solicitante_id": None}
DONO = {"id": uid(3), "papel": "aluno", "solicitante_id": "30"}
OUTRO = {"id": uid(4), "papel": "aluno", "solicitante_id": "99"}


def _assinar(token="TOKEN", concorda=True, ip="10.0.0.9", **extras):
    return termo_service.assinar(token, concorda, ip, **extras)


# ------------------------------------------------------------------ PDF
def _dados(assinatura):
    return {
        "id": "abc", "numero": "2026-00007", "texto_versao": "v1",
        "solicitante": {"nome": "Zoë Ćirić Lima", "email": "z@t.local",
                        "vinculo": "Discente", "setor": "Engenharia – Civil"},
        "emprestimo": {"id": 7, "retirada": AGORA, "prevista": AGORA + timedelta(days=2)},
        "itens": [("Mouse – sem fio", "INF-001"), ("Cabo", None)],
        "assinatura": assinatura,
    }


def test_pdf_assinado_e_pequeno_e_aceita_caracteres_fora_do_latin1():
    pdf = termo_pdf.gerar(_dados({"nome": "Zoë Ćirić Lima", "em": AGORA, "ip": None,
                                  "operador": "Carlos", "codigo": "AAAA-BBBB-CCCC-DDDD"}))
    assert pdf.startswith(b"%PDF") and len(pdf) < 80_000


def test_letras_que_a_fonte_nao_tem_viram_parecidas():
    assert termo_pdf._l1("a – b “c” …") == 'a - b "c" ...'
    assert termo_pdf._l1("Ćirić") == "Ciric" and termo_pdf._l1(None) == ""


def test_numero_e_codigo_do_termo():
    assert termo_service.numero_do_termo(2026, 42) == "2026-00042"
    codigo = termo_service.codigo_de_verificacao(ID_TERMO, 7, AGORA)
    assert len(codigo) == 19 and codigo.count("-") == 3 and codigo == codigo.upper()
    assert codigo == termo_service.codigo_de_verificacao(ID_TERMO, 7, AGORA)           # recalculável
    assert codigo != termo_service.codigo_de_verificacao(ID_TERMO, 8, AGORA)           # outro empréstimo
    assert codigo != termo_service.codigo_de_verificacao(ID_TERMO, 7, AGORA + timedelta(seconds=1))
    assert codigo != termo_service.codigo_de_verificacao("33333333-3333-4333-8333-333333333333", 7, AGORA)


def test_texto_do_modelo_ufob_para_a_tela():
    modelo = termo_service.modelo()
    assert len(modelo["clausulas"]) == 6 and modelo["clausulas"][0].startswith("Guarda e conservação.")
    assert "UFOB" in modelo["clausulas"][1] and modelo["introducao"] and modelo["aceite"]


def test_vinculo_como_no_modelo():
    assert [termo_service._vinculo(t) for t in ("aluno", "professor", "servidor")] == ["Discente", "Docente", "Servidor"]


def test_pdf_de_conferencia_sai_sem_assinatura():
    assert termo_pdf.gerar(_dados(None)).startswith(b"%PDF")


# ------------------------------------------------------------------ ligar/desligar
def test_so_liga_com_a_variavel_e_o_armazenamento(monkeypatch):
    monkeypatch.delenv("TERMOS_ATIVOS", raising=False)
    with patch.object(armazenamento, "configurado", return_value=True):
        assert not termo_service.ativos()
        monkeypatch.setenv("TERMOS_ATIVOS", "true")
        assert termo_service.ativos()
    with patch.object(armazenamento, "configurado", return_value=False):
        assert not termo_service.ativos()


def test_gerar_nao_envia_nada_e_enviar_assinatura_envia(ambiente):
    banco, _, emails = ambiente
    termo_service.gerar(EQUIPE, 7)
    assert len(banco.termos) == 1 and not emails

    termo, enviado = termo_service.enviar_assinatura(EQUIPE, 7)
    token = termo["link_assinatura"].split("token=")[1]
    assert enviado and len(emails) == 1 and "termo-assinatura.html?token=" in emails[0]["mensagem_html"]
    assert termo_service._hash(token) in banco.termos and token not in str(banco.termos)


def test_sem_email_o_link_fica_para_a_equipe(ambiente):
    banco, _, emails = ambiente
    banco.pessoa = ("Ana Beatriz Lima", None)
    termo, enviado = termo_service.enviar_assinatura(EQUIPE, 7)
    assert not enviado and not emails and termo["link_assinatura"]


# ------------------------------------------------------------------ assinatura
def test_assinatura_guarda_o_pdf_como_documento_do_emprestimo(ambiente):
    banco, storage, emails = ambiente
    banco.com_termo("TOKEN", enviado_em=AGORA)

    resposta = _assinar()

    termo = next(iter(banco.termos.values()))
    (documento_id, documento), = banco.documentos.items()
    pdf, tipo = storage.arquivos[documento["chave"]]
    assert resposta["status"] == "assinado" and termo["documento_id"] == documento_id
    assert (documento["tipo_registro"], documento["tipo_documento"]) == ("emprestimo", "termo_responsabilidade")
    assert tipo == "application/pdf" and documento["sha256"] == hashlib.sha256(pdf).hexdigest()
    # O termo assinado fica na pasta própria do armazenamento, não em "documentos".
    assert documento["chave"].startswith("termos/emprestimo/")
    assert termo["assinado_nome"] == "Ana Beatriz Lima"  # só "concorda": usa o cadastro
    assert len(banco.historico) == 2 and "termo_assinado" in banco.historico[0]
    assert emails and "Termo assinado" in emails[-1]["mensagem_html"]
    assert "termo-assinatura.html?token=TOKEN" in emails[-1]["mensagem_html"]


def test_nome_e_matricula_opcionais_ficam_registrados(ambiente):
    banco, _, _ = ambiente
    banco.com_termo("TOKEN")
    _assinar(nome="Ana B. Lima", matricula=" 2026001 ")
    assert next(iter(banco.termos.values()))["assinado_nome"] == "Ana B. Lima"


def test_nao_assina_duas_vezes(ambiente):
    ambiente[0].com_termo("TOKEN")
    _assinar()
    with pytest.raises(TermoRecusado) as erro:
        _assinar()
    assert erro.value.status == 409


@pytest.mark.parametrize("mudanca", [
    {"concorda": False}, {"concorda": None}, {"concorda": "true"},
    {"nome": "Ana"}, {"matricula": "999"},
])
def test_dados_invalidos_nao_assinam(ambiente, mudanca):
    banco, storage, _ = ambiente
    banco.com_termo("TOKEN")
    with pytest.raises(ValueError):
        _assinar(**mudanca)
    assert next(iter(banco.termos.values()))["status"] == "pendente" and not storage.arquivos


def test_link_expirado_e_desconhecido(ambiente):
    banco, _, _ = ambiente
    banco.com_termo("VELHO", expira_em=AGORA - timedelta(minutes=1))
    with pytest.raises(TermoRecusado) as expirado:
        _assinar("VELHO")
    with pytest.raises(TermoRecusado) as desconhecido:
        _assinar("NADA")
    assert (expirado.value.status, desconhecido.value.status) == (409, 404)
    assert termo_service.obter_publico("VELHO")["status"] == "expirado"


def test_armazenamento_fora_do_ar_nao_deixa_assinar(ambiente):
    banco, _, _ = ambiente
    banco.com_termo("TOKEN")
    with patch.object(armazenamento, "enviar", side_effect=armazenamento.ArmazenamentoIndisponivel("fora")):
        with pytest.raises(armazenamento.ArmazenamentoIndisponivel):
            _assinar()
    assert next(iter(banco.termos.values()))["status"] == "pendente"


def test_pagina_publica_traz_o_contrato_e_nao_revela_dados_pessoais(ambiente):
    banco, _, _ = ambiente
    banco.com_termo("TOKEN", enviado_em=AGORA)

    termo = termo_service.obter_publico("TOKEN")

    assert termo["status"] == "aguardando_assinatura"
    assert termo["solicitante_nome"] == "Ana Beatriz Lima" and termo["emprestimo_id"] == 7
    assert "Mouse Logitech" in termo["equipamento_nome"] and termo["gerado_em"]
    assert termo["url"] == "https://api.teste/api/termos/assinatura/TOKEN/documento"
    assert "2026001" not in str(termo) and "ana@t.local" not in str(termo)


def test_status_pendente_sem_envio_e_assinado(ambiente):
    banco, _, _ = ambiente
    banco.com_termo("A")
    assert termo_service.obter_publico("A")["status"] == "pendente"
    _assinar("A")
    assert termo_service.obter_publico("A")["status"] == "assinado"


def test_pdf_publico_antes_e_depois_de_assinar(ambiente):
    banco, storage, _ = ambiente
    banco.com_termo("TOKEN")
    conferencia, _ = termo_service.pdf_publico("TOKEN")
    _assinar()
    assinado, nome = termo_service.pdf_publico("TOKEN")
    guardado = next(iter(storage.arquivos.values()))[0]
    assert conferencia.startswith(b"%PDF") and assinado == guardado and nome == "termo-emprestimo-7.pdf"


# ------------------------------------------------------------------ gerar / enviar
def test_enviar_assinatura_troca_o_link_antigo(ambiente):
    banco, _, emails = ambiente
    banco.com_termo("ANTIGO")

    termo, enviado = termo_service.enviar_assinatura(EQUIPE, 7)

    novo = termo["link_assinatura"].split("token=")[1]
    assert enviado and emails and termo["status"] == "aguardando_assinatura"
    assert termo_service._hash("ANTIGO") not in banco.termos
    assert termo_service._hash(novo) in banco.termos
    with pytest.raises(TermoRecusado):
        _assinar("ANTIGO")


def test_enviar_assinatura_reabre_o_termo_expirado(ambiente):
    banco, _, _ = ambiente
    banco.com_termo("VELHO", expira_em=AGORA - timedelta(hours=1))
    termo, _ = termo_service.enviar_assinatura(EQUIPE, 7)
    assert termo["status"] in ("pendente", "aguardando_assinatura")
    assert _assinar(termo["link_assinatura"].split("token=")[1])["status"] == "assinado"


def test_enviar_assinatura_cria_termo_de_emprestimo_antigo(ambiente):
    banco, _, _ = ambiente
    termo, _ = termo_service.enviar_assinatura(EQUIPE, 7)
    assert len(banco.termos) == 1 and termo["link_assinatura"]
    with pytest.raises(TermoRecusado) as erro:
        termo_service.enviar_assinatura(EQUIPE, 999)
    assert erro.value.status == 404


def test_enviar_assinatura_de_termo_assinado_e_recusado(ambiente):
    ambiente[0].com_termo("TOKEN")
    _assinar()
    with pytest.raises(TermoRecusado) as erro:
        termo_service.enviar_assinatura(EQUIPE, 7)
    assert erro.value.status == 409


def test_gerar_e_idempotente_e_nao_devolve_link(ambiente):
    banco, _, emails = ambiente
    primeiro = termo_service.gerar(EQUIPE, 7)
    segundo = termo_service.gerar(EQUIPE, 7)
    assert len(banco.termos) == 1 and primeiro["id"] == segundo["id"] and not emails
    assert "link_assinatura" not in primeiro and primeiro["url"]


def test_gerar_e_enviar_exigem_termos_ligados(monkeypatch):
    monkeypatch.delenv("TERMOS_ATIVOS", raising=False)
    for funcao in (termo_service.gerar, termo_service.enviar_assinatura):
        with pytest.raises(TermoRecusado) as erro:
            funcao(EQUIPE, 7)
        assert erro.value.status == 409


# ------------------------------------------------------------------ leitura por empréstimo
def test_equipe_e_dono_veem_o_termo_outros_nao(ambiente):
    ambiente[0].com_termo("TOKEN")
    assert termo_service.do_emprestimo(EQUIPE, 7)["emprestimo_id"] == 7
    assert termo_service.do_emprestimo(DONO, 7)["id"] == ID_TERMO
    with pytest.raises(TermoRecusado) as erro:
        termo_service.do_emprestimo(OUTRO, 7)
    assert erro.value.status == 403


def test_emprestimo_sem_termo_nao_e_erro(ambiente):
    assert termo_service.do_emprestimo(EQUIPE, 7) is None


def test_link_de_leitura_da_equipe_vale_so_para_o_proprio_termo(ambiente):
    ambiente[0].com_termo("TOKEN")
    url = termo_service.do_emprestimo(EQUIPE, 7)["url"]
    codigo = url.split("?t=")[1]
    assert termo_service.pdf_da_equipe(ID_TERMO, codigo)[0].startswith(b"%PDF")
    assert termo_service.pdf_da_equipe("33333333-3333-4333-8333-333333333333", codigo) is None
    assert termo_service.pdf_da_equipe(ID_TERMO, codigo + "x") is None


def test_termo_assinado_aponta_para_o_documento_do_armazenamento(ambiente):
    ambiente[0].com_termo("TOKEN")
    _assinar()
    termo = termo_service.do_emprestimo(EQUIPE, 7)
    assert "/documentos/" in termo["url"]
    assert termo["codigo_verificacao"] == termo_service.codigo_de_verificacao(
        ID_TERMO, 7, next(iter(ambiente[0].termos.values()))["assinado_em"])


def test_termo_pendente_nao_tem_codigo(ambiente):
    ambiente[0].com_termo("TOKEN")
    assert "codigo_verificacao" not in termo_service.do_emprestimo(EQUIPE, 7)


# ------------------------------------------------------------------ rotas
def test_rota_publica_de_termo_inexistente(cliente):
    with patch("services.termo_service.Conexao.conectar", side_effect=Banco().conectar):
        resposta = cliente.get("/api/termos/assinatura/NADA")
    assert resposta.status_code == 404 and resposta.get_json()["erro"]


def test_rota_assinar_traduz_os_erros(cliente):
    for efeito, status in [
        (ValueError("Marque que leu o termo."), 422),
        (TermoRecusado("já assinado", 409), 409),
        (TermoRecusado("link inválido", 404), 404),
    ]:
        with patch("routes.termos.termo_service.assinar", side_effect=efeito):
            resposta = cliente.post("/api/termos/assinatura/abc/assinar", json={"concorda": True})
        assert resposta.status_code == status and resposta.get_json()["erro"]


def test_rota_assinar_ok(cliente):
    with patch("routes.termos.termo_service.assinar", return_value={"status": "assinado"}) as assinar:
        resposta = cliente.post("/api/termos/assinatura/abc/assinar", json={"concorda": True})
    assert resposta.status_code == 200 and resposta.get_json()["termo"]["status"] == "assinado"
    assert assinar.call_args.args[:2] == ("abc", True)


def test_tentativas_erradas_de_assinar_sao_limitadas(cliente):
    with patch("routes.termos.termo_service.assinar", side_effect=TermoRecusado("x", 404)):
        codigos = [
            cliente.post("/api/termos/assinatura/x/assinar", json={"concorda": True}).status_code
            for _ in range(limite_tentativas.TERMO_ASSINAR_POR_IP.maximo + 1)
        ]
    assert codigos[-1] == 429 and set(codigos[:-1]) == {404}


def test_o_log_de_acessos_esconde_o_codigo_do_link():
    assert registro_acesso._caminho_seguro("/api/termos/assinatura/SEGREDO/assinar") == "/api/termos/assinatura/***/assinar"
    assert registro_acesso._caminho_seguro("/api/termos/assinatura/SEGREDO") == "/api/termos/assinatura/***"
    assert registro_acesso._caminho_seguro("/api/equipamentos/3") == "/api/equipamentos/3"


def test_rotas_da_equipe_exigem_login_e_perfil(cliente, autenticado):
    assert cliente.get("/api/emprestimos/7/termo").status_code == 401
    assert cliente.post("/api/emprestimos/7/termo/gerar").status_code == 401
    assert cliente.post("/api/emprestimos/7/termo/gerar", headers=_cabecalho(3)).status_code == 403
    assert cliente.post("/api/emprestimos/7/termo/enviar-assinatura", headers=_cabecalho(3)).status_code == 403


def test_rota_de_leitura_do_termo(cliente, autenticado):
    with patch("routes.termos.termo_service.do_emprestimo", return_value={"id": "x", "status": "assinado"}):
        resposta = cliente.get("/api/emprestimos/7/termo", headers=_cabecalho(3))
    assert resposta.status_code == 200 and resposta.get_json()["termo"]["status"] == "assinado"
    with patch("routes.termos.termo_service.do_emprestimo", side_effect=TermoRecusado("não tem", 404)):
        assert cliente.get("/api/emprestimos/7/termo", headers=_cabecalho(2)).status_code == 404


def test_enviar_assinatura_desligado_responde_409(cliente, autenticado, monkeypatch):
    monkeypatch.delenv("TERMOS_ATIVOS", raising=False)
    resposta = cliente.post("/api/emprestimos/7/termo/enviar-assinatura", headers=_cabecalho(2))
    assert resposta.status_code == 409 and resposta.get_json()["erro"]


def test_enviar_assinatura_informa_quando_o_email_nao_saiu(cliente, autenticado):
    with patch("routes.termos.termo_service.enviar_assinatura",
               return_value=({"status": "pendente", "link_assinatura": "https://x/y"}, False)):
        resposta = cliente.post("/api/emprestimos/7/termo/enviar-assinatura", headers=_cabecalho(2))
    corpo = resposta.get_json()
    assert resposta.status_code == 200 and corpo["email_enviado"] is False
    assert corpo["termo"]["link_assinatura"] == "https://x/y" and "Entregue o link" in corpo["mensagem"]


def test_rota_responde_termo_nulo_quando_nao_ha_termo(cliente, autenticado):
    with patch("services.termo_service._por_emprestimo", return_value=None):
        resposta = cliente.get("/api/emprestimos/7/termo", headers=_cabecalho(2))
    assert resposta.status_code == 200 and resposta.get_json() == {"termo": None}


def test_com_o_workflow_do_pdf_o_n8n_recebe_o_link_do_arquivo(ambiente):
    banco, storage, emails = ambiente
    banco.com_termo("TOKEN", enviado_em=AGORA)
    chamadas = []

    def notificar(webhook, evento, corpo):
        chamadas.append((webhook, evento, corpo))
        return True

    with (
        patch("services.termo_service.url_webhook", return_value="http://n8n/termo-assinado"),
        patch("services.termo_service._notificar", side_effect=notificar),
    ):
        _assinar()

    (webhook, evento, corpo), = chamadas
    assert (webhook, evento) == (termo_service.WEBHOOK_TERMO_ASSINADO, "termo_assinado")
    assert set(corpo) == {"emprestimo_id", "nome", "email", "assinado_em", "arquivo_url"}
    assert corpo["emprestimo_id"] == 7 and "@" in corpo["email"]
    assert corpo["assinado_em"].endswith("-03:00")
    assert "/documentos/" in corpo["arquivo_url"] and "baixar=1" in corpo["arquivo_url"]
    assert not emails  # sem e-mail duplicado quando o n8n aceitou


def test_se_o_workflow_do_pdf_falhar_sai_o_email_com_link(ambiente):
    banco, _, emails = ambiente
    banco.com_termo("TOKEN", enviado_em=AGORA)
    enviados = []

    def notificar(webhook, evento, corpo):
        enviados.append(webhook)
        if webhook == termo_service.WEBHOOK_TERMO_ASSINADO:
            return False
        emails.append(corpo)
        return True

    with (
        patch("services.termo_service.url_webhook", return_value="http://n8n/x"),
        patch("services.termo_service._notificar", side_effect=notificar),
    ):
        _assinar()

    assert enviados == [termo_service.WEBHOOK_TERMO_ASSINADO, termo_service.WEBHOOK]
    assert emails and "Termo assinado" in emails[-1]["mensagem_html"]
