"""Move as fotos do PostgreSQL para o armazenamento de arquivos (MinIO/S3).

Uso (na pasta backend, com DB_* e STORAGE_* configuradas):

    python migrar_arquivos_para_storage.py copiar               # só conta
    python migrar_arquivos_para_storage.py copiar --executar    # copia e confere
    python migrar_arquivos_para_storage.py apagar               # só conta
    python migrar_arquivos_para_storage.py apagar --executar    # apaga do banco

Ordem recomendada: rodar a migração 003, copiar, fazer backup do banco e
do armazenamento, conferir as fotos no site e só então apagar. Depois de
apagar, rode VACUUM FULL equipamentos; (fora do horário de uso) para o
PostgreSQL devolver o espaço.
"""
import sys

from database.conexao import Conexao
from services import armazenamento, migracao_arquivos


USO = __doc__
ACOES = {"copiar": migracao_arquivos.copiar, "apagar": migracao_arquivos.apagar_do_banco}

acao = sys.argv[1] if len(sys.argv) > 1 else ""
executar = "--executar" in sys.argv[2:]

if acao not in ACOES:
    raise SystemExit(USO)

if not armazenamento.configurado():
    raise SystemExit("Defina STORAGE_ENDPOINT, STORAGE_ACCESS_KEY e STORAGE_SECRET_KEY.")

if acao == "apagar" and executar:
    print("Isto apaga as fotos de dentro do banco. Só continue com backup feito.")
    if input("Digite APAGAR para continuar: ").strip() != "APAGAR":
        raise SystemExit("Cancelado.")

with Conexao.conectar() as conexao:
    with conexao.cursor() as cursor:
        resultado = ACOES[acao](cursor, executar)

for nome, valor in resultado.items():
    if nome != "falhas":
        print(f"{nome}: {valor}")

for equipamento_id, motivo in resultado["falhas"]:
    print(f"FALHA no equipamento {equipamento_id}: {motivo}")

if not executar:
    print("Nada foi alterado. Acrescente --executar para valer.")

raise SystemExit(1 if resultado["falhas"] else 0)
