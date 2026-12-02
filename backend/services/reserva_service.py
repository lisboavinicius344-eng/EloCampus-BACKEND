
import logging
from datetime import datetime

from database.conexao import Conexao
from models.reserva import Reserva
from services import identificadores, regras
from services.elegibilidade import verificar_elegibilidade
from services.n8n_service import notificar_reserva


logger = logging.getLogger(__name__)

# Status que permitem reservar o equipamento para um período futuro.
STATUS_RESERVAVEIS = ("disponivel", "emprestado")


class ReservaService:

    EVENTOS_POR_OPERACAO = {
        "aprovar": "reserva_aprovada",
        "rejeitar": "reserva_rejeitada",
        "cancelar": "reserva_cancelada",
    }

    @staticmethod
    def _notificar_com_seguranca(reserva, evento):
        if reserva is None:
            return

        try:
            notificar_reserva(
                reserva,
                evento,
                ReservaService._email_do_solicitante(reserva["solicitante_id"]),
            )
        except Exception:
            logger.exception(
                "Falha ao notificar o n8n sobre o evento %s.",
                evento,
            )

    @staticmethod
    def _email_do_solicitante(solicitante_id):
        # Só para o aviso do n8n: não faz parte das respostas da API.
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute(
                    "SELECT email FROM solicitantes WHERE id = %s",
                    (solicitante_id,)
                )
                registro = cursor.fetchone()

        return registro[0] if registro else None

    @staticmethod
    def _incluir_itens(cursor, reservas):
        """Preenche "itens" de cada reserva da listagem."""
        por_reserva = {reserva["id"]: [] for reserva in reservas}

        if por_reserva:
            cursor.execute("""
                SELECT ir.reserva_id, ir.equipamento_id, e.nome, e.status
                FROM itens_reserva ir
                JOIN equipamentos e ON e.id = ir.equipamento_id
                WHERE ir.reserva_id = ANY(%s)
                ORDER BY ir.id
            """, (list(por_reserva),))

            for item in cursor.fetchall():
                por_reserva[item[0]].append({
                    "equipamento_id": item[1],
                    "equipamento": item[2],
                    "status_equipamento": item[3]
                })

        for reserva in reservas:
            reserva["itens"] = por_reserva[reserva["id"]]

    def listar(self):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                regras.expirar_reservas(cursor)

                cursor.execute("""
                    SELECT r.id, r.solicitante_id, s.nome,
                           r.usuario_responsavel_id, u.nome,
                           r.data_inicio, r.data_fim,
                           r.status, r.observacoes, r.criado_em
                    FROM reservas r
                    JOIN solicitantes s ON s.id = r.solicitante_id
                    LEFT JOIN usuarios u ON u.id = r.usuario_responsavel_id
                    ORDER BY r.id DESC
                """)
                reservas = [
                    self._para_dict(registro)
                    for registro in cursor.fetchall()
                ]
                self._incluir_itens(cursor, reservas)

        return reservas

    def listar_por_solicitante(self, solicitante_id):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                regras.expirar_reservas(cursor)

                cursor.execute("""
                    SELECT r.id, r.solicitante_id, s.nome,
                           r.usuario_responsavel_id, u.nome,
                           r.data_inicio, r.data_fim,
                           r.status, r.observacoes, r.criado_em
                    FROM reservas r
                    JOIN solicitantes s ON s.id = r.solicitante_id
                    LEFT JOIN usuarios u ON u.id = r.usuario_responsavel_id
                    WHERE r.solicitante_id = %s
                    ORDER BY r.id DESC
                """, (solicitante_id,))
                reservas = [
                    self._para_dict(registro)
                    for registro in cursor.fetchall()
                ]
                self._incluir_itens(cursor, reservas)

        return reservas

    def obter_por_id(self, reserva_id):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                regras.expirar_reservas(cursor)

                cursor.execute("""
                    SELECT r.id, r.solicitante_id, s.nome,
                           r.usuario_responsavel_id, u.nome,
                           r.data_inicio, r.data_fim,
                           r.status, r.observacoes, r.criado_em
                    FROM reservas r
                    JOIN solicitantes s ON s.id = r.solicitante_id
                    LEFT JOIN usuarios u ON u.id = r.usuario_responsavel_id
                    WHERE r.id = %s
                """, (reserva_id,))

                registro = cursor.fetchone()

                if registro is None:
                    return None

                reserva = self._para_dict(registro)

                cursor.execute("""
                    SELECT ir.equipamento_id, e.nome, e.status
                    FROM itens_reserva ir
                    JOIN equipamentos e ON e.id = ir.equipamento_id
                    WHERE ir.reserva_id = %s
                    ORDER BY ir.id
                """, (reserva_id,))

                itens = cursor.fetchall()

        reserva["itens"] = [
            {
                "equipamento_id": item[0],
                "equipamento": item[1],
                "status_equipamento": item[2]
            }
            for item in itens
        ]

        return reserva

    def cadastrar(self, dados, confirmada=False):
        """Cria a reserva; confirmada=True já nasce aprovada (equipe).

        As verificações abaixo são as mesmas da aprovação.
        """
        ids = dados.get("equipamentos")

        if not isinstance(ids, list) or not ids:
            raise ValueError(
                "Informe uma lista de IDs de equipamentos."
            )

        if any(
            not isinstance(equipamento_id, int)
            or isinstance(equipamento_id, bool)
            or equipamento_id <= 0
            for equipamento_id in ids
        ):
            raise ValueError(
                "Os IDs dos equipamentos devem ser inteiros positivos."
            )

        if len(ids) != len(set(ids)):
            raise ValueError(
                "Não repita equipamentos na mesma reserva."
            )

        solicitante_id = identificadores.solicitante_id(
            dados.get("solicitante_id")
        )
        responsavel_id = identificadores.usuario_id_opcional(
            dados.get("usuario_responsavel_id"), "responsável"
        )

        inicio_texto = dados.get("data_inicio")
        fim_texto = dados.get("data_fim")

        if (
            not isinstance(inicio_texto, str)
            or not isinstance(fim_texto, str)
        ):
            raise ValueError(
                "Informe data_inicio e data_fim em formato ISO 8601."
            )

        try:
            inicio = datetime.fromisoformat(
                inicio_texto.replace("Z", "+00:00")
            )
            fim = datetime.fromisoformat(
                fim_texto.replace("Z", "+00:00")
            )
        except ValueError:
            raise ValueError(
                "As datas são inválidas. Use o formato ISO 8601."
            )

        if inicio.tzinfo is None or fim.tzinfo is None:
            raise ValueError(
                "As datas devem incluir o fuso horário, "
                "por exemplo -03:00."
            )

        if inicio.utcoffset() != fim.utcoffset():
            # Evita comparações ambíguas entre datas com fusos diferentes.
            inicio_utc = inicio.astimezone()
            fim_utc = fim.astimezone()
            if fim_utc <= inicio_utc:
                raise ValueError(
                    "A data final deve ser posterior à data inicial."
                )
        elif fim <= inicio:
            raise ValueError(
                "A data final deve ser posterior à data inicial."
            )

        regras.validar_periodo_reserva(inicio, fim)

        Reserva(
            solicitante_id=solicitante_id,
            data_inicio=inicio,
            data_fim=fim,
            usuario_responsavel_id=responsavel_id,
            observacoes=dados.get("observacoes")
        )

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
                regras.expirar_reservas(cursor)
                regras.verificar_limite_itens(cursor, solicitante_id, len(ids))

                if responsavel_id is not None:
                    cursor.execute("""
                        SELECT id
                        FROM usuarios
                        WHERE id = %s AND ativo = TRUE
                    """, (responsavel_id,))

                    if cursor.fetchone() is None:
                        raise ValueError(
                            "Responsável não encontrado ou inativo."
                        )

                # Bloqueia os equipamentos durante a validação.
                cursor.execute("""
                    SELECT id, status
                    FROM equipamentos
                    WHERE id = ANY(%s)
                    ORDER BY id
                    FOR UPDATE
                """, (ids,))

                equipamentos = cursor.fetchall()

                if len(equipamentos) != len(ids):
                    raise ValueError(
                        "Um ou mais equipamentos não foram encontrados."
                    )

                # Emprestado pode ser reservado: o conflito de datas com
                # o empréstimo é verificado abaixo. Manutenção e baixa
                # não têm previsão de retorno.
                indisponiveis = [
                    equipamento_id
                    for equipamento_id, status in equipamentos
                    if status not in STATUS_RESERVAVEIS
                ]

                if indisponiveis:
                    raise ValueError(
                        "Equipamentos indisponíveis: "
                        f"{regras.nomes_dos_equipamentos(cursor, indisponiveis)}."
                    )

                verificar_elegibilidade(cursor, solicitante[0], ids)

                # Verifica conflitos com reservas pendentes ou aprovadas.
                cursor.execute("""
                    SELECT DISTINCT ir.equipamento_id
                    FROM itens_reserva ir
                    JOIN reservas r ON r.id = ir.reserva_id
                    WHERE ir.equipamento_id = ANY(%s)
                      AND r.status IN ('pendente', 'aprovada')
                      AND r.data_inicio < %s
                      AND r.data_fim > %s
                """, (ids, fim, inicio))

                conflitos = [
                    registro[0] for registro in cursor.fetchall()
                ]

                if conflitos:
                    raise ValueError(
                        "Já existe reserva nesse período para: "
                        f"{regras.nomes_dos_equipamentos(cursor, conflitos)}."
                    )

                # Verifica conflitos com empréstimos em andamento.
                cursor.execute("""
                    SELECT DISTINCT ie.equipamento_id
                    FROM itens_emprestimo ie
                    JOIN emprestimos em ON em.id = ie.emprestimo_id
                    WHERE ie.equipamento_id = ANY(%s)
                      AND ie.data_devolucao IS NULL
                      AND em.status = 'em_andamento'
                      AND em.data_emprestimo < %s
                      -- Atrasado: sem previsão de volta, bloqueia qualquer período.
                      AND (
                          em.data_prevista_devolucao > %s
                          OR em.data_prevista_devolucao < NOW()
                      )
                """, (ids, fim, inicio))

                conflitos_emprestimos = [
                    registro[0] for registro in cursor.fetchall()
                ]

                if conflitos_emprestimos:
                    raise ValueError(
                        "Estes equipamentos estarão emprestados nesse período: "
                        f"{regras.nomes_dos_equipamentos(cursor, conflitos_emprestimos)}."
                    )

                cursor.execute("""
                    INSERT INTO reservas (
                        solicitante_id,
                        usuario_responsavel_id,
                        data_inicio,
                        data_fim,
                        observacoes,
                        status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                """, (
                    solicitante_id,
                    responsavel_id,
                    inicio,
                    fim,
                    dados.get("observacoes"),
                    "aprovada" if confirmada else "pendente"
                ))

                reserva_id = cursor.fetchone()[0]

                for equipamento_id in ids:
                    cursor.execute("""
                        INSERT INTO itens_reserva (
                            reserva_id,
                            equipamento_id
                        )
                        VALUES (%s, %s)
                    """, (reserva_id, equipamento_id))

        reserva = self.obter_por_id(reserva_id)
        self._notificar_com_seguranca(
            reserva,
            "reserva_aprovada" if confirmada else "nova_reserva",
        )

        return reserva

    def alterar_status(
        self,
        reserva_id,
        operacao,
        solicitante_id=None
    ):
        transicoes = {
            "aprovar": (("pendente",), "aprovada"),
            "rejeitar": (("pendente",), "rejeitada"),
            "cancelar": (("pendente", "aprovada"), "cancelada")
        }

        if operacao not in transicoes:
            raise ValueError("Operação de reserva inválida.")

        status_permitidos, status_novo = transicoes[operacao]

        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                regras.expirar_reservas(cursor)

                cursor.execute("""
                    SELECT status, data_inicio, data_fim, solicitante_id
                    FROM reservas
                    WHERE id = %s
                    FOR UPDATE
                """, (reserva_id,))

                reserva = cursor.fetchone()

                if reserva is None:
                    return None

                (
                    status_atual,
                    inicio,
                    fim,
                    dono_reserva_id
                ) = reserva

                # Quando informado, garante que o aluno cancele
                # somente uma reserva vinculada ao seu solicitante.
                if (
                    operacao == "cancelar"
                    and solicitante_id is not None
                    and dono_reserva_id != solicitante_id
                ):
                    raise ValueError("Permissão insuficiente.")

                if status_atual not in status_permitidos:
                    raise ValueError(
                        f"Não é possível {operacao} uma reserva com "
                        f"status '{status_atual}'."
                    )

                if operacao == "aprovar":
                    # A pessoa pode ter atrasado uma devolução ou mudado
                    # de tipo desde o pedido.
                    regras.verificar_pendencias(cursor, dono_reserva_id)

                    cursor.execute("""
                        SELECT s.tipo, array_agg(ir.equipamento_id)
                        FROM solicitantes s
                        JOIN itens_reserva ir ON ir.reserva_id = %s
                        WHERE s.id = %s
                        GROUP BY s.tipo
                    """, (reserva_id, dono_reserva_id))
                    tipo, itens = cursor.fetchone()
                    verificar_elegibilidade(cursor, tipo, list(itens))

                    # Confere se os equipamentos continuam disponíveis.
                    cursor.execute("""
                        SELECT ir.equipamento_id
                        FROM itens_reserva ir
                        JOIN equipamentos e ON e.id = ir.equipamento_id
                        WHERE ir.reserva_id = %s
                          AND e.status <> ALL(%s)
                    """, (reserva_id, list(STATUS_RESERVAVEIS)))

                    indisponiveis = [
                        registro[0] for registro in cursor.fetchall()
                    ]

                    if indisponiveis:
                        raise ValueError(
                            "Equipamentos indisponíveis: "
                            f"{regras.nomes_dos_equipamentos(cursor, indisponiveis)}."
                        )

                    # Confere conflitos com outras reservas.
                    cursor.execute("""
                        SELECT DISTINCT ir.equipamento_id
                        FROM itens_reserva ir
                        JOIN itens_reserva outro
                          ON outro.equipamento_id = ir.equipamento_id
                         AND outro.reserva_id <> ir.reserva_id
                        JOIN reservas r ON r.id = outro.reserva_id
                        WHERE ir.reserva_id = %s
                          AND r.status IN ('pendente', 'aprovada')
                          AND r.data_inicio < %s
                          AND r.data_fim > %s
                    """, (reserva_id, fim, inicio))

                    conflitos = [
                        registro[0] for registro in cursor.fetchall()
                    ]

                    if conflitos:
                        raise ValueError(
                            "Já existe reserva nesse período para: "
                            f"{regras.nomes_dos_equipamentos(cursor, conflitos)}."
                        )

                    # Confere conflitos com empréstimos em andamento.
                    cursor.execute("""
                        SELECT DISTINCT ie.equipamento_id
                        FROM itens_reserva ir
                        JOIN itens_emprestimo ie
                          ON ie.equipamento_id = ir.equipamento_id
                        JOIN emprestimos em
                          ON em.id = ie.emprestimo_id
                        WHERE ir.reserva_id = %s
                          AND ie.data_devolucao IS NULL
                          AND em.status = 'em_andamento'
                          AND em.data_emprestimo < %s
                          -- Atrasado: sem previsão de volta, bloqueia qualquer período.
                          AND (
                              em.data_prevista_devolucao > %s
                              OR em.data_prevista_devolucao < NOW()
                          )
                    """, (reserva_id, fim, inicio))

                    conflitos_emprestimos = [
                        registro[0] for registro in cursor.fetchall()
                    ]

                    if conflitos_emprestimos:
                        raise ValueError(
                            "Estes equipamentos estarão emprestados nesse período: "
                            f"{regras.nomes_dos_equipamentos(cursor, conflitos_emprestimos)}."
                        )

                cursor.execute("""
                    UPDATE reservas
                    SET status = %s
                    WHERE id = %s
                """, (status_novo, reserva_id))

        reserva_atualizada = self.obter_por_id(reserva_id)
        self._notificar_com_seguranca(
            reserva_atualizada,
            self.EVENTOS_POR_OPERACAO[operacao],
        )

        return reserva_atualizada

    @staticmethod
    def _para_dict(registro):
        return {
            "id": registro[0],
            "solicitante_id": registro[1],
            "solicitante": registro[2],
            "usuario_responsavel_id": registro[3],
            "usuario_responsavel": registro[4],
            "data_inicio": (
                registro[5].isoformat() if registro[5] else None
            ),
            "data_fim": (
                registro[6].isoformat() if registro[6] else None
            ),
            "status": registro[7],
            "observacoes": registro[8],
            "criado_em": (
                registro[9].isoformat() if registro[9] else None
            )
        }
