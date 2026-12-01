#!/usr/bin/env bash
set -euo pipefail

# Установщик parsec_zayav:
# 1) Может запускаться локально из склонированного репозитория: ./install.sh
# 2) Или одной командой с GitHub:
#    curl -fsSL https://raw.githubusercontent.com/aligorov/parsec_zayav/main/install.sh | bash

DEFAULT_REPO_URL="https://github.com/aligorov/parsec_zayav.git"
DEFAULT_BRANCH="main"

REPO_URL="${PARSEC_REPO_URL:-$DEFAULT_REPO_URL}"
BRANCH="${PARSEC_BRANCH:-$DEFAULT_BRANCH}"
TARGET_DIR="${PARSEC_DIR:-}"
BIND_ADDR=""
HOST_PORT=""
SOPS_FILE=""
DO_BUILD=1
SKIP_HEALTH=0
ASSUME_YES=0

SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" && -e "${BASH_SOURCE[0]:-}" ]]; then
  SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
else
  SCRIPT_DIR="$(pwd)"
fi

usage() {
  cat <<EOF
Использование: $(basename -- "$0") [ПАРАМЕТРЫ]

Первичная установка и запуск parsec_zayav в Docker Compose (без .env файлов).

Параметры:
  --dir PATH        Каталог установки (по умолчанию: текущий клон или ~/parsec_zayav / /opt/parsec_zayav)
  --repo URL        URL Git-репозитория (по умолчанию: ${DEFAULT_REPO_URL})
  --branch NAME     Ветка Git (по умолчанию: ${DEFAULT_BRANCH})
  --bind IP         IP-адрес прослушивания proxy (например, 0.0.0.0; по умолчанию 127.0.0.1)
  --port PORT       Порт Web UI / OpenAPI (по умолчанию 8080)
  --sops FILE       Расшифровать секреты из файла SOPS YAML вместо генерации локальных
  --no-build        Не пересобирать образы (только если уже собраны)
  --skip-health     Не ждать ответа /api/v1/health после запуска
  -y, --yes         Неинтерактивный режим
  -h, --help        Показать эту справку
EOF
}

_log() { printf '[%s] [INFO] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
_err() { printf '[%s] [ERROR] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)
      [[ $# -ge 2 ]] || _err "Для --dir требуется путь"
      TARGET_DIR="$2"
      shift 2
      ;;
    --repo)
      [[ $# -ge 2 ]] || _err "Для --repo требуется URL"
      REPO_URL="$2"
      shift 2
      ;;
    --branch)
      [[ $# -ge 2 ]] || _err "Для --branch требуется имя ветки"
      BRANCH="$2"
      shift 2
      ;;
    --bind)
      [[ $# -ge 2 ]] || _err "Для --bind требуется IP"
      BIND_ADDR="$2"
      shift 2
      ;;
    --port)
      [[ $# -ge 2 ]] || _err "Для --port требуется номер порта"
      HOST_PORT="$2"
      shift 2
      ;;
    --sops)
      [[ $# -ge 2 ]] || _err "Для --sops требуется путь к файлу"
      SOPS_FILE="$2"
      shift 2
      ;;
    --no-build)
      DO_BUILD=0
      shift
      ;;
    --skip-health)
      SKIP_HEALTH=1
      shift
      ;;
    -y|--yes)
      ASSUME_YES=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      _err "Неизвестный параметр: $1 (см. --help)"
      ;;
  esac
done

install_linux_prereqs_if_missing() {
  local need_pkg=()
  command -v git >/dev/null 2>&1 || need_pkg+=(git)
  command -v curl >/dev/null 2>&1 || need_pkg+=(curl)
  command -v python3 >/dev/null 2>&1 || need_pkg+=(python3)

  if (( ${#need_pkg[@]} > 0 )); then
    _log "Установка базовых пакетов (${need_pkg[*]})..."
    local sudo_cmd=""
    [[ "$(id -u)" -ne 0 ]] && command -v sudo >/dev/null 2>&1 && sudo_cmd="sudo"
    if command -v apt-get >/dev/null 2>&1; then
      $sudo_cmd apt-get update -y
      $sudo_cmd apt-get install -y "${need_pkg[@]}" ca-certificates
    elif command -v dnf >/dev/null 2>&1; then
      $sudo_cmd dnf install -y "${need_pkg[@]}" ca-certificates
    elif command -v yum >/dev/null 2>&1; then
      $sudo_cmd yum install -y "${need_pkg[@]}" ca-certificates
    else
      _err "Установите вручную: ${need_pkg[*]}"
    fi
  fi

  if ! command -v docker >/dev/null 2>&1; then
    _log "Docker не найден — установка Docker Engine и Docker Compose v2 через get.docker.com..."
    local sudo_cmd=""
    [[ "$(id -u)" -ne 0 ]] && command -v sudo >/dev/null 2>&1 && sudo_cmd="sudo"
    curl -fsSL https://get.docker.com | $sudo_cmd sh
    if command -v systemctl >/dev/null 2>&1; then
      $sudo_cmd systemctl enable --now docker || true
    fi
    if [[ "$(id -u)" -ne 0 && -n "${USER:-}" ]]; then
      $sudo_cmd usermod -aG docker "$USER" || true
    fi
  fi
}

check_platform_dependencies() {
  local os_name
  os_name="$(uname -s)"
  case "$os_name" in
    Linux)
      install_linux_prereqs_if_missing
      ;;
    Darwin)
      command -v git >/dev/null 2>&1 || _err "Не найден git (установите Xcode CLI Tools: xcode-select --install)"
      command -v python3 >/dev/null 2>&1 || _err "Не найден python3"
      command -v docker >/dev/null 2>&1 || _err "Не найден Docker Desktop для macOS: https://www.docker.com/products/docker-desktop/"
      ;;
    *)
      _err "Неподдерживаемая ОС: $os_name"
      ;;
  esac
}

resolve_install_dir() {
  if [[ -n "$TARGET_DIR" ]]; then
    mkdir -p "$TARGET_DIR"
    APP_DIR="$(cd "$TARGET_DIR" && pwd)"
    return 0
  fi

  if [[ -f "$SCRIPT_DIR/docker-compose.yml" && -f "$SCRIPT_DIR/config.yaml" ]]; then
    APP_DIR="$SCRIPT_DIR"
    return 0
  fi

  if [[ "$(uname -s)" == "Linux" && "$(id -u)" -eq 0 ]]; then
    APP_DIR="/opt/parsec_zayav"
  else
    APP_DIR="$HOME/parsec_zayav"
  fi
}

sync_repo_if_needed() {
  if [[ -f "$APP_DIR/docker-compose.yml" && -f "$APP_DIR/config.yaml" ]]; then
    _log "Используется каталог проекта: $APP_DIR"
    return 0
  fi

  _log "Клонирование репозитория $REPO_URL (ветка $BRANCH) в $APP_DIR..."
  mkdir -p "$(dirname "$APP_DIR")"
  if [[ -d "$APP_DIR/.git" ]]; then
    git -C "$APP_DIR" fetch origin "$BRANCH"
    git -C "$APP_DIR" checkout "$BRANCH"
    git -C "$APP_DIR" pull --ff-only origin "$BRANCH"
  else
    git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
  fi
}

main() {
  _log "Запуск установки parsec_zayav..."
  check_platform_dependencies
  resolve_install_dir
  sync_repo_if_needed

  # shellcheck source=scripts/common.sh
  source "$APP_DIR/scripts/common.sh"

  resolve_docker_cmd
  ensure_secrets "$APP_DIR" "$SOPS_FILE"
  write_port_override_if_needed "$APP_DIR" "$BIND_ADDR" "$HOST_PORT"

  chmod +x "$APP_DIR/install.sh" "$APP_DIR/update.sh" "$APP_DIR/scripts/bootstrap_secrets.sh" "$APP_DIR/scripts/common.sh" 2>/dev/null || true

  local base_url
  base_url="$(effective_base_url "$APP_DIR" "${HOST_PORT:-8080}")"
  build_and_start_stack "$APP_DIR" "$DO_BUILD" "$SKIP_HEALTH" "$base_url"
  print_connection_info "$APP_DIR" "$base_url"
}

main "$@"
EOF