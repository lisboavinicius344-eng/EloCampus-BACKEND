import os

import psycopg
from dotenv import load_dotenv
from psycopg.types.string import TextLoader


load_dotenv()


class Conexao:
    @staticmethod
    def conectar():
        conexao = psycopg.connect(
            os.getenv("DB_URL"),
            connect_timeout=10
        )
        return conexao

        # Ids de usuário são UUID: devolve como texto, para irem prontos
        # ao JSON das respostas, ao token e ao n8n.
        conexao.adapters.register_loader("uuid", TextLoader)

        return conexao
