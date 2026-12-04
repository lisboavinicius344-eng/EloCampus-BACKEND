"""PDF do termo assinado: pequeno (alguns KB) e sem dependência de fontes."""
import io
import unicodedata
from zoneinfo import ZoneInfo

from fpdf import FPDF
from PIL import Image

from services import termo_texto


FUSO = ZoneInfo("America/Sao_Paulo")
LARGURA_DESENHO = 75  # mm


def _l1(texto):
    """A fonte embutida (Helvetica) só tem Latin-1: o que não couber vira
    a letra sem acento, ou "?"."""
    saida = []

    for letra in str(texto or ""):
        try:
            letra.encode("latin-1")
            saida.append(letra)
        except UnicodeEncodeError:
            base = unicodedata.normalize("NFKD", letra).encode("ascii", "ignore").decode()
            saida.append(base or "?")

    return "".join(saida)


def _data(valor):
    return valor.astimezone(FUSO).strftime("%d/%m/%Y %H:%M")


def gerar(termo):
    """Retorna os bytes do PDF.

    termo: {"id", "texto_versao", "solicitante": {"nome", "matricula",
    "email"}, "emprestimo": {"id", "retirada", "prevista"}, "itens":
    [(nome, patrimonio)], "assinatura": {"nome", "em", "ip", e opcionais
    "imagem" (PNG do desenho), "registrado_por"} ou None}
    Sem assinatura, gera o PDF de conferência, lido antes de assinar.
    """
    pdf = FPDF(format="A4")
    pdf.set_margins(20, 18, 20)
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_title(_l1(termo_texto.TITULO))
    pdf.set_author("ELO Campus")
    pdf.add_page()

    def linha(texto, tamanho=10, estilo="", espaco=5.2, depois=0):
        pdf.set_font("Helvetica", estilo, tamanho)
        pdf.multi_cell(0, espaco, _l1(texto), new_x="LMARGIN", new_y="NEXT")
        if depois:
            pdf.ln(depois)

    linha("ELO Campus", 10, "B", 5)
    linha(termo_texto.TITULO, 16, "B", 9, 3)

    solicitante = termo["solicitante"]
    emprestimo = termo["emprestimo"]
    linha(f"Termo n. {termo['id']}  |  Texto versao {termo['texto_versao']}", 8.5, "", 5, 3)

    linha("Dados do empréstimo", 12, "B", 7)
    linha(f"Solicitante: {solicitante['nome']}")
    if solicitante.get("matricula"):
        linha(f"Matrícula: {solicitante['matricula']}")
    if solicitante.get("email"):
        linha(f"E-mail: {solicitante['email']}")
    linha(f"Empréstimo n. {emprestimo['id']}")
    linha(f"Retirada: {_data(emprestimo['retirada'])}")
    linha(f"Devolução prevista: {_data(emprestimo['prevista'])}", depois=2)

    linha("Equipamentos", 12, "B", 7)
    for nome, patrimonio in termo["itens"]:
        linha(f"- {nome}" + (f" (patrimônio {patrimonio})" if patrimonio else ""))
    pdf.ln(3)

    linha("Condições", 12, "B", 7)
    for numero, clausula in enumerate(termo_texto.CLAUSULAS, start=1):
        linha(f"{numero}. {clausula}", espaco=5, depois=1)
    pdf.ln(2)

    linha(termo_texto.ACEITE, 10.5, "I", 5.5, 4)

    assinatura = termo["assinatura"]
    desenho = assinatura.get("imagem") if assinatura else None

    # Título e assinatura nunca ficam em páginas diferentes: se não couber
    # tudo, o bloco inteiro vai para a página seguinte.
    necessario = 8 + 5.2 * 5
    if desenho:
        largura_px, altura_px = Image.open(io.BytesIO(desenho)).size
        necessario += LARGURA_DESENHO * altura_px / largura_px + 8

    if pdf.get_y() + necessario > pdf.h - pdf.b_margin:
        pdf.add_page()

    linha("Assinatura eletrônica", 12, "B", 7)

    if assinatura is None:
        linha("Aguardando assinatura. Este documento serve para conferência: "
              "a versão assinada é gerada quando a pessoa manifesta a concordância.")
        return bytes(pdf.output())

    if desenho:
        pdf.ln(2)
        largura = LARGURA_DESENHO
        pdf.image(io.BytesIO(desenho), x=pdf.l_margin, w=largura)
        pdf.set_draw_color(110, 110, 110)
        pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.l_margin + largura + 15, pdf.get_y() + 1)
        pdf.ln(3)

    origem = "nome conforme o cadastro" if assinatura.get("conferido_pelo_cadastro") else "nome digitado pela pessoa"
    linha(f"Assinado por: {assinatura['nome']} ({origem})")
    linha(f"Data e hora: {_data(assinatura['em'])} (horário de Brasília)")
    linha(f"Endereço de acesso (IP): {assinatura['ip'] or 'não informado'}")

    if assinatura.get("registrado_por"):
        linha(f"Entrega registrada por: {assinatura['registrado_por']}")

    return bytes(pdf.output())
