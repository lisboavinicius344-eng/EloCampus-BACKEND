"""PDF do termo, no layout do modelo da UFOB: pequeno (poucos KB) e sem
depender de fontes instaladas no servidor."""
import io
import pathlib
import unicodedata
from zoneinfo import ZoneInfo

from fpdf import FPDF
from fpdf.fonts import FontFace
from PIL import Image

from services import termo_texto


FUSO = ZoneInfo("America/Sao_Paulo")
LOGO = pathlib.Path(__file__).resolve().parent.parent / "assets" / "logo-elocampus.png"

ROXO = (109, 40, 217)
ROSA = (192, 38, 211)
TEXTO = (30, 27, 46)
CINZA = (105, 105, 120)
BORDA = (222, 220, 235)
FUNDO_ROTULO = (244, 240, 253)
BRANCO = (255, 255, 255)

ESQUERDA = 20
LARGURA = 170

# O que a fonte embutida (Latin-1) não tem, trocado pelo parecido.
PARECIDOS = {"–": "-", "—": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "...", "•": "-"}


def _l1(texto):
    """A fonte embutida só tem Latin-1: o que não couber vira a letra sem
    acento, ou "?"."""
    saida = []

    for letra in str(texto if texto is not None else ""):
        letra = PARECIDOS.get(letra, letra)
        try:
            letra.encode("latin-1")
            saida.append(letra)
        except UnicodeEncodeError:
            base = unicodedata.normalize("NFKD", letra).encode("ascii", "ignore").decode()
            saida.append(base or "?")

    return "".join(saida)


def _data(valor, com_hora=True):
    formato = "%d/%m/%Y às %H:%M" if com_hora else "%d/%m/%Y"
    return valor.astimezone(FUSO).strftime(formato)


class _Documento(FPDF):
    def footer(self):
        self.set_y(-14)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*CINZA)
        self.cell(0, 5, _l1(termo_texto.RODAPE))


def _cabecalho(pdf):
    if LOGO.exists():
        pdf.image(str(LOGO), x=ESQUERDA, y=12, h=16)

    # "EloCampus" em duas cores, como no modelo.
    pdf.set_xy(ESQUERDA + 21, 13)
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_text_color(*ROXO)
    pdf.cell(pdf.get_string_width("Elo"), 9, "Elo")
    pdf.set_text_color(*ROSA)
    pdf.cell(pdf.get_string_width("Campus"), 9, "Campus")

    pdf.set_xy(ESQUERDA + 21, 22)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(*CINZA)
    pdf.cell(0, 5, _l1(termo_texto.SISTEMA))

    pdf.set_xy(100, 15)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_text_color(*TEXTO)
    pdf.multi_cell(90, 4.2, _l1(termo_texto.INSTITUICAO), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(100)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(*CINZA)
    pdf.multi_cell(90, 4.2, _l1(termo_texto.UNIDADE), align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.set_draw_color(*ROXO)
    pdf.set_line_width(0.5)
    pdf.line(ESQUERDA, 32, ESQUERDA + LARGURA, 32)
    pdf.set_y(36)


def _centralizado(pdf, partes, altura=5):
    """Uma linha centralizada feita de pedaços [(texto, fonte, estilo, tamanho, cor)]."""
    larguras = []

    for texto, fonte, estilo, tamanho, _ in partes:
        pdf.set_font(fonte, estilo, tamanho)
        larguras.append(pdf.get_string_width(_l1(texto)))

    pdf.set_x((210 - sum(larguras)) / 2)

    for (texto, fonte, estilo, tamanho, cor), largura in zip(partes, larguras):
        pdf.set_font(fonte, estilo, tamanho)
        pdf.set_text_color(*cor)
        pdf.cell(largura + 0.2, altura, _l1(texto))

    pdf.ln(altura)


def _secao(pdf, texto):
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(*ROXO)
    pdf.cell(0, 5.5, _l1(texto), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(0.5)


def _rotulo():
    return FontFace(emphasis="BOLD", color=CINZA, fill_color=FUNDO_ROTULO)


def _valor():
    return FontFace(emphasis="BOLD", color=TEXTO)


def _tabela_de_dados(pdf, linhas):
    """Linhas de (rótulo, valor): rótulo sombreado à esquerda."""
    pdf.set_draw_color(*BORDA)
    pdf.set_font("Helvetica", "", 9.5)

    with pdf.table(
        col_widths=(38, LARGURA - 38), width=LARGURA, first_row_as_headings=False,
        line_height=5, padding=1.6, borders_layout="ALL", text_align="LEFT",
    ) as tabela:
        for rotulo, valor in linhas:
            linha = tabela.row()
            linha.cell(_l1(rotulo), style=_rotulo())
            linha.cell(_l1(valor), style=_valor())


def _tabela_de_equipamentos(pdf, itens):
    pdf.set_draw_color(*BORDA)
    pdf.set_font("Helvetica", "", 9.5)
    cabecalho = FontFace(emphasis="BOLD", color=BRANCO, fill_color=ROXO)

    with pdf.table(
        col_widths=(80, 45, 45), width=LARGURA, line_height=5, padding=1.6,
        borders_layout="ALL", text_align="LEFT", headings_style=cabecalho,
    ) as tabela:
        linha = tabela.row()
        for titulo in ("Equipamento", "Nº de patrimônio", "Acessórios"):
            linha.cell(_l1(titulo))

        for nome, patrimonio, acessorios in itens:
            linha = tabela.row()
            linha.cell(_l1(nome), style=_valor())
            linha.cell(_l1(patrimonio or "—"), style=_valor())
            linha.cell(_l1(acessorios or "—"), style=_valor())


def _datas(pdf, retirada, prevista):
    pdf.set_draw_color(*BORDA)
    pdf.set_font("Helvetica", "", 9.5)

    with pdf.table(
        col_widths=(26, 59, 40, 45), width=LARGURA, first_row_as_headings=False,
        line_height=5, padding=1.6, borders_layout="ALL", text_align="LEFT",
    ) as tabela:
        linha = tabela.row()
        linha.cell("Retirada", style=_rotulo())
        linha.cell(_l1(_data(retirada)), style=_valor())
        linha.cell("Devolução prevista", style=_rotulo())
        linha.cell(_l1(_data(prevista)), style=_valor())


def _clausulas(pdf):
    pdf.set_font("Times", "", 11)
    pdf.set_text_color(*TEXTO)
    pdf.multi_cell(0, 5, _l1(termo_texto.INTRODUCAO), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)

    for numero, (titulo, texto) in enumerate(termo_texto.CLAUSULAS, start=1):
        y = pdf.get_y()
        pdf.set_x(ESQUERDA)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(*ROXO)
        pdf.cell(8, 5, f"{numero}.")

        pdf.set_xy(ESQUERDA + 8, y)
        pdf.set_font("Times", "", 10.5)
        pdf.set_text_color(*TEXTO)
        pdf.multi_cell(
            LARGURA - 8, 4.9, f"**{_l1(titulo)}** {_l1(texto)}",
            markdown=True, align="J", new_x="LMARGIN", new_y="NEXT",
        )
        pdf.ln(1)


def _desenho_dentro_da_caixa(pdf, desenho, x, y, largura, altura):
    """Centraliza o desenho na caixa, sem deformar."""
    larg_px, alt_px = Image.open(io.BytesIO(desenho)).size
    escala = min((largura - 8) / larg_px, (altura - 6) / alt_px)
    w, h = larg_px * escala, alt_px * escala
    pdf.image(io.BytesIO(desenho), x=x + (largura - w) / 2, y=y + (altura - h) / 2 - 1, w=w, h=h)


def _assinatura(pdf, termo):
    assinatura = termo["assinatura"]
    caixa_x, caixa_larg, caixa_alt = ESQUERDA, 88, 24

    pdf.ln(1)
    pdf.set_font("Times", "I", 10.5)
    pdf.set_text_color(*TEXTO)
    pdf.cell(0, 5.5, _l1(termo_texto.ACEITE), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    # Caixa, assinatura e rodapé nunca ficam em páginas diferentes.
    if pdf.get_y() + caixa_alt + 30 > pdf.h - pdf.b_margin:
        pdf.add_page()

    y = pdf.get_y()
    pdf.set_draw_color(*BORDA)
    pdf.set_line_width(0.3)
    pdf.rect(caixa_x, y, caixa_larg, caixa_alt)

    if assinatura and assinatura.get("imagem"):
        _desenho_dentro_da_caixa(pdf, assinatura["imagem"], caixa_x, y, caixa_larg, caixa_alt)
    elif assinatura is None:
        pdf.set_xy(caixa_x, y + caixa_alt / 2 - 3)
        pdf.set_font("Helvetica", "I", 9)
        pdf.set_text_color(*CINZA)
        pdf.cell(caixa_larg, 6, "(aguardando assinatura)", align="C")

    pdf.set_draw_color(*TEXTO)
    pdf.set_line_width(0.4)
    pdf.line(caixa_x, y + caixa_alt, caixa_x + caixa_larg, y + caixa_alt)

    nome = (assinatura or {}).get("nome") or termo["solicitante"]["nome"]
    pdf.set_xy(caixa_x, y + caixa_alt + 1.5)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(*TEXTO)
    pdf.cell(caixa_larg, 5, _l1(nome), align="C", new_x="LEFT", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*CINZA)
    pdf.cell(caixa_larg, 5, "Assinatura do responsável", align="C")

    if assinatura:
        direita_x, direita_larg = 118, 72
        pdf.set_xy(direita_x, y + 9)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.set_text_color(*CINZA)

        if assinatura.get("operador"):
            pdf.cell(direita_larg, 5.5, _l1(f"Entregue por: {assinatura['operador']}"),
                     align="C", new_x="LEFT", new_y="NEXT")
        else:
            pdf.cell(direita_larg, 5.5, "Assinado pelo link enviado por e-mail",
                     align="C", new_x="LEFT", new_y="NEXT")

        pdf.set_x(direita_x)
        pdf.cell(direita_larg, 5.5, _l1(f"Local e data: {termo_texto.LOCAL}, {_data(assinatura['em'])}"), align="C")

    pdf.set_xy(ESQUERDA, y + caixa_alt + 13)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(*CINZA)

    if assinatura:
        como = (
            "na presença do funcionário responsável pela entrega"
            if assinatura.get("operador")
            else "por link enviado ao e-mail do responsável"
        )
        pdf.write(4, _l1(f"Documento assinado eletronicamente no sistema EloCampus, {como}. Código de verificação: "))
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_text_color(*ROXO)
        pdf.write(4, _l1(assinatura.get("codigo") or "—"))
    else:
        pdf.write(4, "Documento para conferência. A versão assinada é gerada quando o responsável assina e traz "
                     "o código de verificação.")


def gerar(termo):
    """Retorna os bytes do PDF.

    termo: {"id", "numero", "texto_versao",
            "solicitante": {"nome", "email", "vinculo", "setor"},
            "emprestimo": {"id", "retirada", "prevista"},
            "itens": [(nome, patrimonio, acessorios)],
            "assinatura": None ou {"nome", "em", "ip", "imagem" (PNG, opcional),
                                   "operador" (quem entregou, opcional),
                                   "codigo"}}
    Sem assinatura, gera o PDF de conferência, lido antes de assinar.
    """
    pdf = _Documento(format="A4")
    pdf.set_margins(ESQUERDA, 12, ESQUERDA)
    pdf.set_auto_page_break(True, margin=17)
    pdf.set_title(_l1(termo_texto.TITULO))
    pdf.set_author("ELO Campus")
    pdf.add_page()
    _cabecalho(pdf)

    pdf.set_font("Times", "B", 18)
    pdf.set_text_color(*TEXTO)
    pdf.cell(0, 8.5, "TERMO DE RESPONSABILIDADE", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Times", "", 12)
    pdf.set_text_color(*CINZA)
    pdf.cell(0, 5.5, "pelo empréstimo de equipamentos", align="C", new_x="LMARGIN", new_y="NEXT")
    _centralizado(pdf, [
        ("Termo nº ", "Helvetica", "", 9, CINZA),
        (str(termo["numero"]), "Helvetica", "B", 9, ROXO),
        ("  ·  Empréstimo nº ", "Helvetica", "", 9, CINZA),
        (str(termo["emprestimo"]["id"]), "Helvetica", "B", 9, ROXO),
    ])

    pessoa = termo["solicitante"]
    _secao(pdf, "1. IDENTIFICAÇÃO DO RESPONSÁVEL")
    vinculo = " - ".join(p for p in (pessoa.get("vinculo"), pessoa.get("setor")) if p) or "—"
    _tabela_de_dados(pdf, [
        ("Nome", pessoa["nome"]),
        ("Vínculo / Setor", vinculo),
        ("E-mail", pessoa.get("email") or "—"),
    ])

    _secao(pdf, "2. EQUIPAMENTOS EMPRESTADOS")
    _tabela_de_equipamentos(pdf, termo["itens"])
    pdf.ln(2)
    _datas(pdf, termo["emprestimo"]["retirada"], termo["emprestimo"]["prevista"])

    _secao(pdf, "3. CLÁUSULAS")
    _clausulas(pdf)
    _assinatura(pdf, termo)

    return bytes(pdf.output())
