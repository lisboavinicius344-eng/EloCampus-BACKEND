
from datetime import datetime

import psycopg

from database.conexao import Conexao
from models.emprestimo import Emprestimo
from services import identificadores, regras
from services.elegibilidade import verificar_elegibilidade
from services.manutencao_service import abrir_automatica
from services.n8n_service import (
    notificar_novo_emprestimo,
    notificar_devolucao_equipamento,
)


class EmprestimoService:

    def listar(self):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        e.id, e.solicitante_id, s.nome,
                        e.usuario_responsavel_id, u.nome,
                        e.data_emprestimo, e.data_prevista_devolucao,
                        e.status, e.observacoes
                    FROM emprestimos e
                    JOIN solicitantes s ON s.id = e.solicitante_id
                    JOIN usuarios u ON u.id = e.usuario_responsavel_id
                    ORDER BY e.id DESC
                """)
                registros = cursor.fetchall()
                return self._com_itens(cursor, registros)

    def listar_por_solicitante(self, solicitante_id):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        e.id, e.solicitante_id, s.nome,
                        e.usuario_responsavel_id, u.nome,
                        e.data_emprestimo, e.data_prevista_devolucao,
                        e.status, e.observacoes
                    FROM emprestimos e
                    JOIN solicitantes s ON s.id = e.solicitante_id
                    JOIN usuarios u ON u.id = e.usuario_responsavel_id
                    WHERE e.solicitante_id = %s
                    ORDER BY e.id DESC
                """, (solicitante_id,))
                registros = cursor.fetchall()
                return self._com_itens(cursor, registros)

    def obter_por_id(self, emprestimo_id):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        e.id, e.solicitante_id, s.nome,
                        e.usuario_responsavel_id, u.nome,
                        e.data_emprestimo, e.data_prevista_devolucao,
                        e.status, e.observacoes
                    FROM emprestimos e
                    JOIN solicitantes s ON s.id = e.solicitante_id
                    JOIN usuarios u ON u.id = e.usuario_responsavel_id
                    WHERE e.id = %s
                """, (emprestimo_id,))
                registro = cursor.fetchone()

                if registro is None:
                    return None

                return self._com_itens(cursor, [registro])[0]

    def cadastrar(self, dados, reserva_id=None, durante=None, depois=None):
        """Registra a retirada de equipamentos.

        durante(cursor, emprestimo_id) roda na mesma transação (o termo
        assinado entra aqui: se falhar, o empréstimo não é gravado);
        depois(emprestimo) roda com tudo já salvo.

        Com reserva_id, a retirada atende a uma reserva aprovada: os
        dados precisam corresponder a ela, e a reserva é concluída na
        mesma transação.
        """
        itens = dados.get("equipamentos")

        if not isinstance(itens, list) or not itens:
            raise ValueError(
                "Informe uma lista de equipamentos para o empréstimo."
            )

        if any(
            not isinstance(i, int) or isinstance(i, bool) or i <= 0
            for i in itens
        ):
            raise ValueError(
                "Os IDs dos equipamentos devem ser números inteiros positivos."
            )

        if len(itens) != len(set(itens)):
            raise ValueError("Não repita equipamentos no mesmo empréstimo.")

        solicitante_id = identificadores.solicitante_id(
            dados.get("solicitante_id")
        )
        usuario_id = identificadores.usuario_id(
            dados.get("usuario_responsavel_id"), "usuário responsável"
        )

        previsto = dados.get("data_prevista_devolucao")

        if not isinstance(previsto, str):
            raise ValueError(
                "Informe data_prevista_devolucao em formato ISO 8601."
            )

        try:
            data_prevista = datetime.fromisoformat(
                previsto.replace("Z", "+00:00")
            )
        except ValueError:
            raise ValueError(
                "Data inválida. Use o formato ISO 8601."
            ) from None

        agora = (
            datetime.now(data_prevista.tzinfo)
            if data_prevista.tzinfo
            else datetime.now()
        )

        if data_prevista <= agora:
            raise ValueError(
                "A data prevista de devolução deve ser no futuro."
            )

        regras.validar_prazo_emprestimo(data_prevista, agora)

        Emprestimo(
            solicitante_id,
            usuario_id,
            data_prevista,
        )

        try:
            with Conexao.conectar() as conexao:
                with conexao.cursor() as cursor:
                    cursor.execute("""
                        SELECT tipo
                        FROM solicitantes
                        WHERE id = %s AND ativo = TRUE
                    """, (solicitante_id,))

                    solicitante = cursor.fetchone()

                    if solicitante is None:
                        raise ValueError(
                            "Solicitante não encontrado ou inativo."
                        )

                    regras.verificar_pendencias(cursor, solicitante_id)

                    # Na retirada de uma reserva, os itens já foram
                    # contados quando ela foi feita.
                    if reserva_id is None:
                        regras.expirar_reservas(cursor)
                        regras.verificar_limite_itens(
                            cursor, solicitante_id, len(itens)
                        )

                    cursor.execute("""
                        SELECT id
                        FROM usuarios
                        WHERE id = %s AND ativo = TRUE
                    """, (usuario_id,))

                    if cursor.fetchone() is None:
                        raise ValueError(
                            "Usuário responsável não encontrado ou inativo."
                        )

                    if reserva_id is not None:
                        regras.expirar_reservas(cursor)
                        self._validar_reserva(
                            cursor, reserva_id, solicitante_id, itens
                        )

                    cursor.execute("""
                        SELECT id, status, estado_conservacao
                        FROM equipamentos
                        WHERE id = ANY(%s)
                        ORDER BY id
                        FOR UPDATE
                    """, (itens,))
                    equipamentos = cursor.fetchall()

                    if len(equipamentos) != len(itens):
                        raise ValueError(
                            "Um ou mais equipamentos não foram encontrados."
                        )

                    for equipamento in equipamentos:
                        if equipamento[1] != "disponivel":
                            raise ValueError(
                                "Equipamento não está disponível: "
                                f"{regras.nomes_dos_equipamentos(cursor, [equipamento[0]])}."
                            )

                        if equipamento[2] == "danificado":
                            raise ValueError(
                                "Equipamento danificado: "
                                f"{regras.nomes_dos_equipamentos(cursor, [equipamento[0]])}."
                            )

                    verificar_elegibilidade(cursor, solicitante[0], itens)

                    # Não empresta um equipamento que outra pessoa
                    # reservou (reserva aprovada) dentro do período do
                    # empréstimo. Reservas do próprio solicitante não
                    # bloqueiam: ele está retirando o que reservou.
                    cursor.execute("""
                        SELECT DISTINCT ir.equipamento_id
                        FROM itens_reserva ir
                        JOIN reservas r ON r.id = ir.reserva_id
                        WHERE ir.equipamento_id = ANY(%s)
                          AND r.status = 'aprovada'
                          AND r.solicitante_id <> %s
                          AND r.data_inicio < %s
                          AND r.data_fim > NOW()
                        ORDER BY ir.equipamento_id
                    """, (itens, solicitante_id, data_prevista))

                    reservados = [
                        registro[0] for registro in cursor.fetchall()
                    ]

                    if reservados:
                        raise ValueError(
                            "Equipamentos reservados por outra pessoa nesse período: "
                            f"{regras.nomes_dos_equipamentos(cursor, reservados)}. Ajuste a data "
                            "de devolução ou escolha outro equipamento."
                        )

                    cursor.execute("""
                        INSERT INTO emprestimos (
                            solicitante_id,
                            usuario_responsavel_id,
                            data_prevista_devolucao,
                            observacoes
                        )
                        VALUES (%s, %s, %s, %s)
                        RETURNING id
                    """, (
                        solicitante_id,
                        usuario_id,
                        data_prevista,
                        dados.get("observacoes"),
                    ))
                    emprestimo_id = cursor.fetchone()[0]

                    for equipamento_id in itens:
                        cursor.execute("""
                            INSERT INTO itens_emprestimo (
                                emprestimo_id,
                                equipamento_id,
                                estado_na_retirada
                            )
                            SELECT %s, id, estado_conservacao
                            FROM equipamentos
                            WHERE id = %s
                        """, (emprestimo_id, equipamento_id))

                        cursor.execute("""
                            UPDATE equipamentos
                            SET status = 'emprestado'
                            WHERE id = %s
                        """, (equipamento_id,))

                        cursor.execute("""
                            INSERT INTO historico_movimentacoes (
                                equipamento_id,
                                usuario_id,
                                emprestimo_id,
                                tipo_movimentacao,
                                descricao
                            )
                            VALUES (%s, %s, %s, %s, %s)
                        """, (
                            equipamento_id,
                            usuario_id,
                            emprestimo_id,
                            "emprestimo",
                            "Equipamento emprestado.",
                        ))

                    if reserva_id is not None:
                        cursor.execute("""
                            UPDATE reservas
                            SET status = 'concluida'
                            WHERE id = %s
                        """, (reserva_id,))

                    if durante is not None:
                        durante(cursor, emprestimo_id)

        except ValueError:
            raise
        except Exception as erro:
            if isinstance(erro, psycopg.errors.ForeignKeyViolation):
                raise ValueError(
                    "Solicitante ou usuário responsável inválido."
                ) from None
            raise

        emprestimo = self.obter_por_id(emprestimo_id)

        if emprestimo is not None:
            notificar_novo_emprestimo(emprestimo)

            if depois is not None:
                depois(emprestimo)

        return emprestimo

    def devolver_equipamento(
        self,
        emprestimo_id,
        equipamento_id,
        estado_na_devolucao,
        usuario_id,
        observacoes=None,
    ):
        # Um item não volta "novo": esse estado é só do cadastro.
        estados_validos = ("bom", "regular", "danificado")

        if estado_na_devolucao not in estados_validos:
            raise ValueError(
                "Estado na devolução inválido. Use: bom, regular ou "
                "danificado."
            )

        usuario_id = identificadores.usuario_id(
            usuario_id, "usuário responsável"
        )

        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT status
                    FROM emprestimos
                    WHERE id = %s
                    FOR UPDATE
                """, (emprestimo_id,))
                emprestimo = cursor.fetchone()

                if emprestimo is None:
                    raise ValueError("Empréstimo não encontrado.")

                if emprestimo[0] != "em_andamento":
                    raise ValueError("O empréstimo não está em andamento.")

                cursor.execute("""
                    SELECT id
                    FROM usuarios
                    WHERE id = %s AND ativo = TRUE
                """, (usuario_id,))

                if cursor.fetchone() is None:
                    raise ValueError(
                        "Usuário responsável não encontrado ou inativo."
                    )

                cursor.execute("""
                    SELECT ie.id, e.status
                    FROM itens_emprestimo ie
                    JOIN equipamentos e ON e.id = ie.equipamento_id
                    WHERE ie.emprestimo_id = %s
                      AND ie.equipamento_id = %s
                      AND ie.data_devolucao IS NULL
                    FOR UPDATE OF ie, e
                """, (emprestimo_id, equipamento_id))
                item = cursor.fetchone()

                if item is None:
                    raise ValueError(
                        "Item não encontrado ou já devolvido."
                    )

                cursor.execute("""
                    UPDATE itens_emprestimo
                    SET data_devolucao = NOW(),
                        estado_na_devolucao = %s,
                        observacoes = %s
                    WHERE id = %s
                """, (
                    estado_na_devolucao,
                    observacoes,
                    item[0],
                ))

                novo_status = (
                    "manutencao"
                    if estado_na_devolucao == "danificado"
                    else "disponivel"
                )

                cursor.execute("""
                    UPDATE equipamentos
                    SET status = %s,
                        estado_conservacao = %s
                    WHERE id = %s
                """, (
                    novo_status,
                    estado_na_devolucao,
                    equipamento_id,
                ))

                cursor.execute("""
                    INSERT INTO historico_movimentacoes (
                        equipamento_id,
                        usuario_id,
                        emprestimo_id,
                        tipo_movimentacao,
                        descricao
                    )
                    VALUES (%s, %s, %s, %s, %s)
                """, (
                    equipamento_id,
                    usuario_id,
                    emprestimo_id,
                    "devolucao",
                    "Equipamento devolvido.",
                ))

                # Depois da devolução, para o histórico ficar em ordem.
                if estado_na_devolucao == "danificado":
                    abrir_automatica(
                        cursor,
                        equipamento_id,
                        usuario_id,
                        f"Devolvido danificado (empréstimo #{emprestimo_id}).",
                        observacoes,
                    )

                cursor.execute("""
                    SELECT COUNT(*)
                    FROM itens_emprestimo
                    WHERE emprestimo_id = %s
                      AND data_devolucao IS NULL
                """, (emprestimo_id,))
                itens_pendentes = cursor.fetchone()[0]

                if itens_pendentes == 0:
                    cursor.execute("""
                        UPDATE emprestimos
                        SET status = 'concluido'
                        WHERE id = %s
                    """, (emprestimo_id,))

        emprestimo_atualizado = self.obter_por_id(emprestimo_id)

        if emprestimo_atualizado is not None:
            notificar_devolucao_equipamento(
                emprestimo_atualizado,
                equipamento_id,
                estado_na_devolucao,
                usuario_id,
            )

        return emprestimo_atualizado

    @staticmethod
    def _validar_reserva(cursor, reserva_id, solicitante_id, itens):
        cursor.execute("""
            SELECT status, solicitante_id, data_inicio, data_fim
            FROM reservas
            WHERE id = %s
            FOR UPDATE
        """, (reserva_id,))
        reserva = cursor.fetchone()

        if reserva is None:
            raise ValueError("Reserva não encontrada.")

        status, dono_id, inicio, fim = reserva

        if status != "aprovada":
            raise ValueError(
                "Só é possível registrar a retirada de uma reserva "
                f"aprovada. Status atual: '{status}'."
            )

        if dono_id != solicitante_id:
            raise ValueError(
                "O solicitante não corresponde ao da reserva."
            )

        regras.validar_janela_retirada(inicio, fim)

        cursor.execute("""
            SELECT equipamento_id
            FROM itens_reserva
            WHERE reserva_id = %s
        """, (reserva_id,))

        reservados = {registro[0] for registro in cursor.fetchall()}

        if reservados != set(itens):
            raise ValueError(
                "Os equipamentos não correspondem aos da reserva."
            )

    @staticmethod
    def _com_itens(cursor, registros):
        """Converte os empréstimos e anexa os itens de todos numa consulta só."""
        emprestimos = [EmprestimoService._para_dict(r) for r in registros]

        if not emprestimos:
            return emprestimos

        cursor.execute("""
            SELECT
                ie.emprestimo_id, ie.equipamento_id, eq.nome,
                eq.numero_patrimonio, ie.estado_na_retirada,
                ie.data_devolucao, ie.estado_na_devolucao, ie.observacoes,
                recebimento.usuario_id, recebimento.nome
            FROM itens_emprestimo ie
            JOIN equipamentos eq ON eq.id = ie.equipamento_id
            -- Quem recebeu fica no histórico, gravado na mesma transação
            -- (e com o mesmo horário) da devolução.
            LEFT JOIN LATERAL (
                SELECT h.usuario_id, u.nome
                FROM historico_movimentacoes h
                JOIN usuarios u ON u.id = h.usuario_id
                WHERE h.emprestimo_id = ie.emprestimo_id
                  AND h.equipamento_id = ie.equipamento_id
                  AND h.tipo_movimentacao = 'devolucao'
                  AND h.data_movimentacao = ie.data_devolucao
                ORDER BY h.id
                LIMIT 1
            ) recebimento ON TRUE
            WHERE ie.emprestimo_id = ANY(%s)
            ORDER BY ie.id
        """, ([e["id"] for e in emprestimos],))

        itens = {e["id"]: [] for e in emprestimos}

        for item in cursor.fetchall():
            itens[item[0]].append({
                "equipamento_id": item[1],
                "equipamento": item[2],
                "numero_patrimonio": item[3],
                "estado_na_retirada": item[4],
                "data_devolucao": (
                    item[5].isoformat() if item[5] else None
                ),
                "estado_na_devolucao": item[6],
                "observacoes": item[7],
                "recebido_por_id": str(item[8]) if item[8] else None,
                "recebido_por": item[9],
            })

        for emprestimo in emprestimos:
            emprestimo["itens"] = itens[emprestimo["id"]]

        return emprestimos

    @staticmethod
    def _para_dict(r):
        return {
            "id": r[0],
            "solicitante_id": r[1],
            "solicitante": r[2],
            "usuario_responsavel_id": r[3],
            "usuario_responsavel": r[4],
            "data_emprestimo": r[5].isoformat() if r[5] else None,
            "data_prevista_devolucao": (
                r[6].isoformat() if r[6] else None
            ),
            "status": r[7],
            "observacoes": r[8],
        }
