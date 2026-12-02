import psycopg

from database.conexao import Conexao
from services import senha_provisoria
from services.auth_token import eh_master


class PerfilRecusado(Exception):
    """Troca de perfil não permitida; status é o código HTTP da resposta."""

    def __init__(self, mensagem, status):
        super().__init__(mensagem)
        self.status = status


class UsuarioService:

    # Perfis que o admin pode atribuir (no cadastro e na troca de perfil).
    # Um perfil novo também precisa entrar na restrição usuarios_papel_valido
    # do banco e nas permissões das rotas.
    # Contas de alunos são criadas pelo autocadastro (/api/auth/cadastro-aluno).
    PAPEIS_DA_EQUIPE = ("admin", "operador")

    def listar(self):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT id, nome, email, papel, ativo,
                           solicitante_id, criado_em, deve_trocar_senha
                    FROM usuarios
                    ORDER BY nome
                """)
                registros = cursor.fetchall()

        return [self._para_dict(r) for r in registros]

    def obter_por_id(self, usuario_id):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT id, nome, email, papel, ativo,
                           solicitante_id, criado_em, deve_trocar_senha
                    FROM usuarios
                    WHERE id = %s
                """, (usuario_id,))
                registro = cursor.fetchone()

        return self._para_dict(registro) if registro else None

    def cadastrar(self, dados):
        """Cria uma conta da equipe com senha provisória enviada por e-mail.

        Retorna (usuario, email_enviado, senha). A senha só é devolvida
        quando o e-mail falhou, para o admin repassá-la pessoalmente.
        """
        nome = dados.get("nome")
        email = dados.get("email")
        papel = dados.get("papel", "operador")

        if not isinstance(nome, str) or not nome.strip():
            raise ValueError("Informe o nome.")

        if not isinstance(email, str) or "@" not in email:
            raise ValueError("Informe um e-mail válido.")

        self._validar_papel(papel)

        senha, senha_hash, expira_em = senha_provisoria.gerar()

        try:
            with Conexao.conectar() as conexao:
                with conexao.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO usuarios (
                            nome, email, senha_hash, papel,
                            deve_trocar_senha, senha_provisoria_expira_em
                        )
                        VALUES (%s, %s, %s, %s, TRUE, %s)
                        RETURNING id
                    """, (
                        nome.strip(),
                        email.strip(),
                        senha_hash,
                        papel,
                        expira_em,
                    ))
                    usuario_id = cursor.fetchone()[0]

        except psycopg.errors.UniqueViolation:
            raise ValueError("Já existe uma conta com esse e-mail.") from None

        usuario = self.obter_por_id(usuario_id)
        enviado = senha_provisoria.enviar(
            usuario, senha, expira_em, "cadastro_usuario"
        )

        return usuario, enviado, None if enviado else senha

    def reenviar_senha(self, usuario_id):
        """Gera e envia uma nova senha provisória.

        A senha atual deixa de valer, e a pessoa precisará criar uma
        nova no próximo acesso. Retorna None se o usuário não existir.
        """
        senha, senha_hash, expira_em = senha_provisoria.gerar()

        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    UPDATE usuarios
                    SET senha_hash = %s,
                        deve_trocar_senha = TRUE,
                        senha_provisoria_expira_em = %s,
                        reset_senha_hash = NULL,
                        reset_senha_expira_em = NULL
                    WHERE id = %s AND ativo = TRUE
                    RETURNING id
                """, (senha_hash, expira_em, usuario_id))

                if cursor.fetchone() is None:
                    return None

        usuario = self.obter_por_id(usuario_id)
        enviado = senha_provisoria.enviar(
            usuario, senha, expira_em, "senha_provisoria"
        )

        return usuario, enviado, None if enviado else senha

    def alterar_papel(self, usuario_id, papel, usuario_logado_id):
        """Troca o perfil de uma conta da equipe.

        Retorna (usuario, papel_anterior), ou None se a conta não existir.
        """
        self._validar_papel(papel)

        if str(usuario_id) == str(usuario_logado_id):
            raise PerfilRecusado(
                "Você não pode alterar o próprio perfil.", 403
            )

        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                # Bloqueia os administradores antes de tudo, para que duas
                # trocas simultâneas não rebaixem o último.
                cursor.execute("""
                    SELECT id
                    FROM usuarios
                    WHERE papel = 'admin' AND ativo = TRUE
                    ORDER BY id
                    FOR UPDATE
                """)
                admins_ativos = len(cursor.fetchall())

                cursor.execute("""
                    SELECT papel, ativo, email
                    FROM usuarios
                    WHERE id = %s
                    FOR UPDATE
                """, (usuario_id,))
                registro = cursor.fetchone()

                if registro is None:
                    return None

                anterior, ativo, email = registro

                if eh_master(anterior, email):
                    raise PerfilRecusado(
                        "O perfil da conta master não pode ser alterado.", 403
                    )

                if not ativo:
                    raise PerfilRecusado(
                        "Reative a conta antes de alterar o perfil.", 409
                    )

                if anterior not in self.PAPEIS_DA_EQUIPE:
                    raise PerfilRecusado(
                        "Só é possível alterar o perfil de contas da equipe.",
                        409
                    )

                if (
                    anterior == "admin"
                    and papel != "admin"
                    and admins_ativos <= 1
                ):
                    raise PerfilRecusado(
                        "Não é possível rebaixar o último administrador.", 409
                    )

                cursor.execute("""
                    UPDATE usuarios
                    SET papel = %s
                    WHERE id = %s
                """, (papel, usuario_id))

        return self.obter_por_id(usuario_id), anterior

    def _validar_papel(self, papel):
        if papel not in self.PAPEIS_DA_EQUIPE:
            *outros, ultimo = self.PAPEIS_DA_EQUIPE
            raise ValueError(
                f"O papel deve ser {', '.join(outros)} ou {ultimo}."
            )

    def reativar(self, usuario_id):
        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT u.ativo, s.ativo
                    FROM usuarios u
                    LEFT JOIN solicitantes s ON s.id = u.solicitante_id
                    WHERE u.id = %s
                    FOR UPDATE OF u
                """, (usuario_id,))
                registro = cursor.fetchone()

                if registro is None:
                    return None

                if registro[0]:
                    raise ValueError("A conta já está ativa.")

                if registro[1] is False:
                    raise ValueError(
                        "O solicitante desta conta está desativado. "
                        "Reative o solicitante: a conta volta junto."
                    )

                cursor.execute("""
                    UPDATE usuarios
                    SET ativo = TRUE
                    WHERE id = %s
                """, (usuario_id,))

        return self.obter_por_id(usuario_id)

    def desativar(self, usuario_id, usuario_logado_id):
        # Os ids chegam como UUID (rota) ou texto (token): compara em texto.
        if str(usuario_id) == str(usuario_logado_id):
            raise ValueError("Você não pode desativar a própria conta.")

        with Conexao.conectar() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("""
                    SELECT papel, ativo
                    FROM usuarios
                    WHERE id = %s
                    FOR UPDATE
                """, (usuario_id,))
                registro = cursor.fetchone()

                if registro is None:
                    return None

                papel, ativo = registro

                if not ativo:
                    raise ValueError("A conta já está desativada.")

                if papel == "admin":
                    # Bloqueia os administradores para que duas
                    # desativações simultâneas não removam o último.
                    cursor.execute("""
                        SELECT id
                        FROM usuarios
                        WHERE papel = 'admin' AND ativo = TRUE
                        FOR UPDATE
                    """)

                    if len(cursor.fetchall()) <= 1:
                        raise ValueError(
                            "Não é possível desativar o último administrador."
                        )

                cursor.execute("""
                    UPDATE usuarios
                    SET ativo = FALSE
                    WHERE id = %s
                """, (usuario_id,))

        return self.obter_por_id(usuario_id)

    @staticmethod
    def _para_dict(registro):
        return {
            "id": str(registro[0]),
            "nome": registro[1],
            "email": registro[2],
            "papel": registro[3],
            "ativo": registro[4],
            "solicitante_id": registro[5],
            "criado_em": (
                registro[6].isoformat() if registro[6] else None
            ),
            "deve_trocar_senha": registro[7],
            "master": eh_master(registro[3], registro[2]),
        }
