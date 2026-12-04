"""Assinatura desenhada na tela: confere e enxuga a imagem enviada.

O navegador manda o desenho como imagem PNG (data URL). Aqui ela é
conferida (nada é aceito só porque o cliente diz que é uma assinatura),
colocada sobre fundo branco, recortada nas bordas vazias e comprimida.
"""
import base64
import binascii
import io
import re

from PIL import Image, ImageOps


# Um desenho de assinatura pesa de 5 a 80 KB; mais que isso é suspeito.
TAMANHO_MAXIMO_ENVIO = 600 * 1024
PIXELS_MAXIMOS = 12_000_000
LARGURA_FINAL = 600

# Pixels escuros que um desenho precisa ter (depois de reduzir a 600 px de
# largura). Um pontinho ou um risco curto não é assinatura.
TINTA_MINIMA = 150
LIMIAR_DA_TINTA = 160
MARGEM = 12

DATA_URL = re.compile(
    r"^data:image/png;base64,(?P<dados>[A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)

ERRO_FORMATO = "A assinatura deve ser enviada como imagem PNG (data URL)."
ERRO_EM_BRANCO = (
    "A assinatura está em branco ou pequena demais. Peça para desenhar de novo."
)


def preparar(valor):
    """Retorna os bytes de um PNG em tons de cinza, recortado e comprimido.

    Levanta ValueError com a mensagem para a pessoa.
    """
    if not isinstance(valor, str):
        raise ValueError(ERRO_FORMATO)

    correspondencia = DATA_URL.match(valor.strip())

    if correspondencia is None:
        raise ValueError(ERRO_FORMATO)

    texto = re.sub(r"\s+", "", correspondencia.group("dados"))

    # Confere o tamanho antes de decodificar (base64 ocupa 4/3 do original).
    if len(texto) * 3 // 4 > TAMANHO_MAXIMO_ENVIO + 3:
        raise ValueError("A assinatura enviada é grande demais.")

    try:
        conteudo = base64.b64decode(texto, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("A assinatura enviada está corrompida.") from None

    try:
        imagem = Image.open(io.BytesIO(conteudo))

        if imagem.format != "PNG":
            raise ValueError(ERRO_FORMATO)

        if imagem.width * imagem.height > PIXELS_MAXIMOS:
            raise ValueError("A assinatura enviada é grande demais.")

        imagem.load()
    except ValueError:
        raise
    except Exception:
        raise ValueError("A assinatura enviada está corrompida.") from None

    # Fundo branco: o quadro costuma mandar traço escuro sobre transparente.
    # Traço claro sobre transparente some aqui e cai no "em branco".
    imagem = imagem.convert("RGBA")
    fundo = Image.new("RGBA", imagem.size, (255, 255, 255, 255))
    fundo.alpha_composite(imagem)
    cinza = fundo.convert("L")

    if cinza.width > LARGURA_FINAL:
        altura = max(1, round(cinza.height * LARGURA_FINAL / cinza.width))
        cinza = cinza.resize((LARGURA_FINAL, altura), Image.Resampling.LANCZOS)

    if sum(cinza.histogram()[:LIMIAR_DA_TINTA]) < TINTA_MINIMA:
        raise ValueError(ERRO_EM_BRANCO)

    # Recorta o branco em volta, deixando uma margem.
    tinta = ImageOps.invert(cinza).point(lambda p: 255 if p > 255 - LIMIAR_DA_TINTA else 0)
    esquerda, cima, direita, baixo = tinta.getbbox()
    cinza = cinza.crop((
        max(0, esquerda - MARGEM), max(0, cima - MARGEM),
        min(cinza.width, direita + MARGEM), min(cinza.height, baixo + MARGEM),
    ))

    saida = io.BytesIO()
    cinza.save(saida, format="PNG", optimize=True)
    return saida.getvalue()
