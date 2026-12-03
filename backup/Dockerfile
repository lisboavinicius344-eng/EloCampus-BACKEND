# Serviço de backup: banco (pg_dump) + arquivos (MinIO/S3) para o Google Drive.
# Use a MESMA versão principal do PostgreSQL do servidor (o pg_dump recusa
# servidor mais novo que ele):  docker build --build-arg PG_VERSION=18 ...
ARG PG_VERSION=18
FROM postgres:${PG_VERSION}-alpine

RUN apk add --no-cache rclone gnupg curl

COPY backup.sh /backup.sh
RUN chmod +x /backup.sh

# Roda uma vez e termina: quem agenda é o Easypanel (Cron Job do serviço).
ENTRYPOINT []
CMD ["sh", "/backup.sh"]
