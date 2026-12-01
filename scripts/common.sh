#!/usr/bin/env bash
# Общие вспомогательные функции для install.sh и update.sh (parsec_zayav).
# Подключается только через source после перехода в корень проекта.

log() {
  printf '[%s] [INFO] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

warn() {
  printf '[%s] [WARN] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >&2
}

die() {
  printf '[%s] [ERROR] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >&2
  exit 1
}

DOCKER_CMD=()
COMPOSE_CMD=()

resolve_docker_cmd() {
  if ! command -v docker >/dev/null 2>&1; then
    die "Docker не найден. Установите Docker Engine / Docker Desktop и повторите запуск."
  fi

  if docker info >/dev/null 2>&1; then
    DOCKER_CMD=(docker)
  elif command -v sudo >/dev/null 2>&1 && sudo docker info >/dev/null 2>&1; then
    DOCKER_CMD=(sudo docker)
  else
    die "Демон Docker не запущен или нет прав доступа к Docker socket. Запустите Docker и проверьте права."
  fi

  if "${DOCKER_CMD[@]}" compose version >/dev/null 2>&1; then
    COMPOSE_CMD=("${DOCKER_CMD[@]}" compose)
  elif command -v docker-compose >/dev/null 2>&1; then
    if [[ "${DOCKER_CMD[0]}" == "sudo" ]]; then
      COMPOSE_CMD=(sudo docker-compose)
    else
      COMPOSE_CMD=(docker-compose)
    fi
  else
    die "Docker Compose v2 ('docker compose') не найден."
  fi
}

ensure_secrets() {
  local app_dir="$1"
  local sops_file="${2:-}"
  local bootstrap_script="$app_dir/scripts/bootstrap_secrets.sh"

  [[ -f "$bootstrap_script" ]] || die "Не найден скрипт $bootstrap_script"
  chmod +x "$bootstrap_script"

  if [[ -n "$sops_file" ]]; then
    log "Расшифровка файловых секретов через SOPS..."
    "$bootstrap_script" --sops "$sops_file"
  else
    log "Проверка/инициализация файловых секретов в ./secrets (существующие не перезаписываются)..."
    "$bootstrap_script"
  fi
}

write_port_override_if_needed() {
  local app_dir="$1"
  local bind_addr="${2:-}"
  local host_port="${3:-}"
  local override_file="$app_dir/docker-compose.override.yml"

  if [[ -z "$bind_addr" && -z "$host_port" ]]; then
    return 0
  fi

  local effective_bind="${bind_addr:-127.0.0.1}"
  local effective_port="${host_port:-8080}"

  if [[ ! "$effective_port" =~ ^[0-9]+$ ]] || (( effective_port < 1 || effective_port > 65535 )); then
    die "Некорректный порт: '$effective_port'"
  fi

  if [[ "$effective_bind" == "127.0.0.1" && "$effective_port" == "8080" ]]; then
    rm -f "$override_file"
    log "Используется стандартный порт 127.0.0.1:8080 (override не требуется)."
    return 0
  fi

  log "Запись $override_file -> ${effective_bind}:${effective_port}:80"
  cat >"$override_file" <<EOF
services:
  proxy:
    ports: !override
      - "${effective_bind}:${effective_port}:80"
EOF
}

effective_base_url() {
  local app_dir="$1"
  local fallback_port="${2:-8080}"
  local override_file="$app_dir/docker-compose.override.yml"

  if [[ -f "$override_file" ]]; then
    local mapped
    mapped="$(grep -Eo '[0-9.]+:[0-9]+:80' "$override_file" | head -n 1 || true)"
    if [[ -n "$mapped" ]]; then
      local port="${mapped#*:}"
      port="${port%:80}"
      printf 'http://127.0.0.1:%s' "$port"
      return 0
    fi
  fi
  printf 'http://127.0.0.1:%s' "$fallback_port"
}

wait_for_health() {
  local base_url="$1"
  local max_wait_sec="${2:-120}"
  local elapsed=0
  local interval=3

  log "Ожидание готовности API по адресу ${base_url}/api/v1/health (до ${max_wait_sec}с)..."
  while (( elapsed < max_wait_sec )); do
    local resp=""
    if command -v curl >/dev/null 2>&1; then
      resp="$(curl -fsS --max-time 3 "${base_url}/api/v1/health" 2>/dev/null || true)"
    elif command -v python3 >/dev/null 2>&1; then
      resp="$(python3 -c "import urllib.request; print(urllib.request.urlopen('${base_url}/api/v1/health', timeout=3).read().decode())" 2>/dev/null || true)"
    fi

    if [[ "$resp" == *'"status":"ok"'* || "$resp" == *'"status": "ok"'* ]]; then
      log "Сервис здоров (health OK)."
      verify_openapi "$base_url"
      return 0
    fi

    sleep "$interval"
    elapsed=$(( elapsed + interval ))
  done

  warn "API не ответил за ${max_wait_sec}с. Проверьте логи: ${COMPOSE_CMD[*]} logs --tail=80 api proxy postgres"
  return 1
}

verify_openapi() {
  local base_url="$1"
  if command -v python3 >/dev/null 2>&1; then
    local oapi_info=""
    oapi_info="$(python3 - "$base_url" <<'PY' 2>/dev/null || true
import json, sys, urllib.request
url = f"{sys.argv[1]}/openapi.json"
data = json.loads(urllib.request.urlopen(url, timeout=5).read().decode("utf-8"))
print(f"{data.get('openapi', '?')} (paths: {len(data.get('paths', {}))})")
PY
)"
    if [[ -n "$oapi_info" ]]; then
      log "OpenAPI доступен: $oapi_info"
    fi
  fi
}

build_and_start_stack() {
  local app_dir="$1"
  local do_build="${2:-1}"
  local skip_health="${3:-0}"
  local base_url="$4"

  pushd "$app_dir" >/dev/null
  if [[ "$do_build" == "1" ]]; then
    log "Сборка образов Docker Compose..."
    "${COMPOSE_CMD[@]}" build
  fi

  log "Запуск PostgreSQL..."
  "${COMPOSE_CMD[@]}" up -d postgres

  log "Запуск и обновление контейнеров (миграции Alembic выполняются автоматически в api)..."
  "${COMPOSE_CMD[@]}" up -d --remove-orphans

  if [[ "$skip_health" != "1" ]]; then
    wait_for_health "$base_url" 120
  fi

  log "Текущий статус сервисов:"
  "${COMPOSE_CMD[@]}" ps
  popd >/dev/null
}

print_connection_info() {
  local app_dir="$1"
  local base_url="$2"

  cat <<EOF

====================================================================
parsec_zayav готов к работе!
  Web UI:          ${base_url}
  Swagger UI:      ${base_url}/docs
  OpenAPI 3.0.2:   ${base_url}/openapi.json
  Логин Web UI:    admin
  Пароль Web UI:   файл ${app_dir}/secrets/ui_admin_password
  Стат. ключ 1С:   файл ${app_dir}/secrets/onec_api_key
  Bearer-токены:   создаются в Web UI -> "Настройки -> Bearer / API-токены"

Полезные команды:
  Обновление:      cd "${app_dir}" && ./update.sh
  Логи:            cd "${app_dir}" && docker compose logs -f --tail=100
====================================================================
EOF
}
