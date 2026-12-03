#!/bin/sh
# Backup do ELO Campus: banco e arquivos, criptografados, no Google Drive.
#
#  1. pg_dump do banco, conferido com pg_restore --list.
#  2. Criptografa com AES-256 (gpg) antes de sair do servidor.
#  3. Envia para o Drive e apaga os dumps com mais de BACKUP_DIAS_BANCO dias.
#  4. Copia o bucket de arquivos para o Drive, criptografado (rclone crypt).
#  5. Avisa o Uptime Kuma (BACKUP_PING_URL) se tudo deu certo; sem aviso no
#     prazo, o próprio Uptime Kuma alerta que o backup falhou.
#
# Variáveis: veja backup/README.md.
set -eu

: "${DB_HOST:?Defina DB_HOST}"
: "${DB_NAME:?Defina DB_NAME}"
: "${DB_USER:?Defina DB_USER}"
: "${DB_PASSWORD:?Defina DB_PASSWORD}"
: "${BACKUP_PASSPHRASE:?Defina BACKUP_PASSPHRASE (guarde em outro lugar também)}"
: "${BACKUP_DESTINO:?Defina BACKUP_DESTINO, ex.: gdrive:ElocampusBackups}"

DATA=$(date +%Y-%m-%d_%H%M)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

echo "[$DATA] Banco: gerando dump..."
PGPASSWORD="$DB_PASSWORD" pg_dump \
  -h "$DB_HOST" -p "${DB_PORT:-5432}" -U "$DB_USER" -d "$DB_NAME" \
  --format=custom --compress=9 --file="$TMP/banco.dump"

# Dump vazio ou ilegível não conta como backup.
pg_restore --list "$TMP/banco.dump" > /dev/null
[ "$(wc -c < "$TMP/banco.dump")" -gt 1024 ] || { echo "Dump pequeno demais."; exit 1; }

gpg --batch --yes --pinentry-mode loopback --passphrase "$BACKUP_PASSPHRASE" \
  --symmetric --cipher-algo AES256 \
  --output "$TMP/banco-$DATA.dump.gpg" "$TMP/banco.dump"

rclone copyto "$TMP/banco-$DATA.dump.gpg" "$BACKUP_DESTINO/banco/banco-$DATA.dump.gpg"
rclone delete "$BACKUP_DESTINO/banco" --min-age "${BACKUP_DIAS_BANCO:-30}d"
echo "Banco: enviado ($(wc -c < "$TMP/banco-$DATA.dump.gpg") bytes criptografados)."

if [ -n "${STORAGE_ENDPOINT:-}" ]; then
  echo "Arquivos: copiando o bucket..."
  case "${STORAGE_SECURE:-true}" in false|FALSE|False) ESQUEMA=http ;; *) ESQUEMA=https ;; esac

  export RCLONE_CONFIG_ORIGEM_TYPE=s3
  export RCLONE_CONFIG_ORIGEM_PROVIDER=Other
  export RCLONE_CONFIG_ORIGEM_ENDPOINT="$ESQUEMA://$STORAGE_ENDPOINT"
  export RCLONE_CONFIG_ORIGEM_ACCESS_KEY_ID="$STORAGE_ACCESS_KEY"
  export RCLONE_CONFIG_ORIGEM_SECRET_ACCESS_KEY="$STORAGE_SECRET_KEY"

  export RCLONE_CONFIG_CRIPTO_TYPE=crypt
  export RCLONE_CONFIG_CRIPTO_REMOTE="$BACKUP_DESTINO/arquivos"
  RCLONE_CONFIG_CRIPTO_PASSWORD=$(rclone obscure "$BACKUP_PASSPHRASE")
  export RCLONE_CONFIG_CRIPTO_PASSWORD

  # "copy" nunca apaga no Drive: um arquivo removido por engano continua lá.
  rclone copy "ORIGEM:${STORAGE_BUCKET:-elocampus}" "CRIPTO:" --transfers 4
  echo "Arquivos: copiados."
fi

if [ -n "${BACKUP_PING_URL:-}" ]; then
  curl -fsS -m 15 --retry 3 "$BACKUP_PING_URL" > /dev/null || echo "Aviso: não consegui avisar o monitor."
fi

echo "Backup concluído."
