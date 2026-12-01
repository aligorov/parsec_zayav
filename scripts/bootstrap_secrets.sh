#!/usr/bin/env bash
set -euo pipefail

# Инициализация файловых секретов для Docker Compose (БЕЗ .env файлов).
# В режиме --sops расшифровывает secrets.enc.yaml в каталог секретов (на Linux рекомендуется tmpfs /run/gk_secrets).
# Без флагов создаёт безопасные локальные секреты в ./secrets/ (gitignored, chmod 600), если они ещё не существуют.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SECRETS_DIR="${GK_SECRETS_DIR:-$ROOT_DIR/secrets}"
SOPS_FILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --sops)
      SOPS_FILE="$2"
      shift 2
      ;;
    --dir)
      SECRETS_DIR="$2"
      shift 2
      ;;
    *)
      echo "Unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"

if [[ -n "$SOPS_FILE" ]]; then
  if ! command -v sops >/dev/null 2>&1; then
    echo "Error: sops CLI is not installed" >&2
    exit 1
  fi
  echo "Decrypting secrets from $SOPS_FILE into $SECRETS_DIR ..."
  python3 - "$SOPS_FILE" "$SECRETS_DIR" <<'PY'
import os, subprocess, sys, yaml

sops_file, out_dir = sys.argv[1], sys.argv[2]
decrypted = subprocess.check_output(["sops", "--decrypt", sops_file], text=True)
data = yaml.safe_load(decrypted) or {}
expected = [
    "db_password",
    "imap_password",
    "dadata_api_key",
    "dadata_secret_key",
    "onec_api_key",
    "ui_secret_key",
    "ui_admin_password",
]
for key in expected:
    val = "" if data.get(key) is None else str(data[key])
    path = os.path.join(out_dir, key)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(val)
print(f"Wrote {len(expected)} secrets into {out_dir}")
PY
  exit 0
fi

gen_random() {
  python3 -c "import secrets; print(secrets.token_urlsafe($1), end='')"
}

write_if_missing() {
  local name="$1"
  local value="$2"
  local target="$SECRETS_DIR/$name"
  if [[ ! -f "$target" ]]; then
    umask 0177
    printf '%s' "$value" > "$target"
    chmod 600 "$target"
    echo "Created secret: $name"
  else
    chmod 600 "$target"
  fi
}

write_if_missing "db_password" "$(gen_random 24)"
write_if_missing "imap_password" ""
write_if_missing "dadata_api_key" ""
write_if_missing "dadata_secret_key" ""
write_if_missing "onec_api_key" "1c_$(gen_random 24)"
write_if_missing "ui_secret_key" "$(gen_random 32)"
write_if_missing "ui_admin_password" "admin123"

echo "Secrets ready in $SECRETS_DIR (chmod 600). Change secrets/ui_admin_password before production!"
