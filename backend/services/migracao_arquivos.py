"""Move as fotos que estão dentro do PostgreSQL para o armazenamento.

Dois passos, de propósito separados, para dar tempo de conferir e de fazer
backup entre eles:

1. copiar: envia cada foto, lê de volta e compara o conteúdo. A foto
   continua no banco.
2. apagar_do_banco: só apaga a foto do banco se o arquivo guardado for
   idêntico ao que está lá.
"""
from services import armazenamento


def copiar(cursor, executar):
    """Copia as fotos que ainda só existem no banco.

    Retorna {"para_copiar", "copiadas", "falhas": [(id, motivo)]}.
    Sem executar, só conta.
    """
    cursor.execute("""
        SELECT id, imagem, imagem_tipo
        FROM equipamentos
        WHERE imagem IS NOT NULL AND imagem_chave IS NULL
        ORDER BY id
    """)
    pendentes = cursor.fetchall()
    resultado = {"para_copiar": len(pendentes), "copiadas": 0, "falhas": []}

    if not executar:
        return resultado

    for equipamento_id, imagem, tipo in pendentes:
        conteudo = bytes(imagem)
        chave = armazenamento.nova_chave("equipamentos", equipamento_id)

        try:
            armazenamento.enviar(chave, conteudo, tipo)
            guardado, _ = armazenamento.ler(chave)

            if armazenamento.sha256(guardado) != armazenamento.sha256(conteudo):
                raise ValueError("o arquivo guardado difere do original")
        except Exception as erro:
            armazenamento.remover(chave)
            resultado["falhas"].append((equipamento_id, str(erro)))
            continue

        cursor.execute(
            "UPDATE equipamentos SET imagem_chave = %s "
            "WHERE id = %s AND imagem_chave IS NULL",
            (chave, equipamento_id),
        )
        resultado["copiadas"] += 1

    return resultado


def apagar_do_banco(cursor, executar):
    """Esvazia "imagem" das fotos que já estão guardadas e conferidas.

    Retorna {"para_apagar", "apagadas", "bytes_liberados", "falhas"}.
    """
    cursor.execute("""
        SELECT id, imagem, imagem_chave
        FROM equipamentos
        WHERE imagem IS NOT NULL AND imagem_chave IS NOT NULL
        ORDER BY id
    """)
    candidatas = cursor.fetchall()
    resultado = {
        "para_apagar": len(candidatas),
        "apagadas": 0,
        "bytes_liberados": 0,
        "falhas": [],
    }

    if not executar:
        return resultado

    for equipamento_id, imagem, chave in candidatas:
        conteudo = bytes(imagem)

        try:
            guardado, _ = armazenamento.ler(chave)
        except Exception as erro:
            resultado["falhas"].append((equipamento_id, str(erro)))
            continue

        # Nunca apaga sem o arquivo guardado estar idêntico ao do banco.
        if armazenamento.sha256(guardado) != armazenamento.sha256(conteudo):
            resultado["falhas"].append(
                (equipamento_id, "o arquivo guardado difere do que está no banco")
            )
            continue

        cursor.execute(
            "UPDATE equipamentos SET imagem = NULL WHERE id = %s", (equipamento_id,)
        )
        resultado["apagadas"] += 1
        resultado["bytes_liberados"] += len(conteudo)

    return resultado
