"""Armazenamento de arquivos fora do PostgreSQL.

Fala o protocolo S3, então serve o MinIO e qualquer alternativa
compatível (Garage, SeaweedFS, Cloudflare R2, Backblaze B2...). Trocar de
ferramenta é mudar as variáveis STORAGE_*, não o código.

Só o endereço do arquivo (a "chave") fica no banco. Quem chama deve
comprimir o conteúdo antes de enviar.
"""
import hashlib
import io
import logging
import os
import threading
import uuid


logger = logging.getLogger(__name__)

_cliente = None
_trava = threading.Lock()


class ArmazenamentoIndisponivel(Exception):
    """O serviço de arquivos não respondeu ou não está configurado."""


def configurado():
    return all(
        os.getenv(nome)
        for nome in ("STORAGE_ENDPOINT", "STORAGE_ACCESS_KEY", "STORAGE_SECRET_KEY")
    )


def nome_do_bucket():
    return os.getenv("STORAGE_BUCKET", "elocampus")


def nova_chave(pasta, *partes):
    """Chave única: pasta/parte/.../uuid. Nunca reaproveitada, então o
    navegador e o CDN nunca servem uma versão antiga do arquivo."""
    return "/".join([pasta, *map(str, partes), uuid.uuid4().hex])


def sha256(conteudo):
    return hashlib.sha256(conteudo).hexdigest()


def _obter_cliente():
    global _cliente

    if not configurado():
        raise ArmazenamentoIndisponivel("Armazenamento de arquivos não configurado.")

    with _trava:
        if _cliente is None:
            import urllib3
            from minio import Minio

            # Espera curta: com o armazenamento fora do ar, o pedido falha em
            # segundos em vez de prender o servidor (limite de 60 s).
            conexao = urllib3.PoolManager(
                timeout=urllib3.Timeout(connect=3, read=15),
                retries=urllib3.Retry(total=2, backoff_factor=0.2),
            )

            cliente = Minio(
                os.environ["STORAGE_ENDPOINT"],
                access_key=os.environ["STORAGE_ACCESS_KEY"],
                secret_key=os.environ["STORAGE_SECRET_KEY"],
                secure=os.getenv("STORAGE_SECURE", "true").strip().lower() != "false",
                region=os.getenv("STORAGE_REGION") or None,
                http_client=conexao,
            )

            if not cliente.bucket_exists(nome_do_bucket()):
                cliente.make_bucket(nome_do_bucket())

            _cliente = cliente

    return _cliente


def _falha(operacao, erro):
    logger.exception("Falha ao %s no armazenamento de arquivos.", operacao)
    raise ArmazenamentoIndisponivel(
        "O armazenamento de arquivos não respondeu. Tente novamente."
    ) from erro


def enviar(chave, conteudo, tipo):
    try:
        _obter_cliente().put_object(
            nome_do_bucket(),
            chave,
            io.BytesIO(conteudo),
            length=len(conteudo),
            content_type=tipo,
        )
    except ArmazenamentoIndisponivel:
        raise
    except Exception as erro:
        _falha("enviar", erro)


def ler(chave):
    """Retorna (conteudo, tipo)."""
    try:
        resposta = _obter_cliente().get_object(nome_do_bucket(), chave)
        try:
            return resposta.read(), resposta.headers.get("Content-Type")
        finally:
            resposta.close()
            resposta.release_conn()
    except ArmazenamentoIndisponivel:
        raise
    except Exception as erro:
        _falha("ler", erro)


def remover(chave):
    """Apaga sem derrubar quem chama: arquivo sobrando é só espaço."""
    try:
        _obter_cliente().remove_object(nome_do_bucket(), chave)
    except Exception:
        logger.warning("Não foi possível apagar %s do armazenamento.", chave, exc_info=True)
