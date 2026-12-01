#!/usr/bin/env bash
set -euo pipefail

# Безопасное обновление parsec_zayav без потери данных PostgreSQL, файлов и secrets/*:
#   1) Создаёт сжатый бэкап PostgreSQL в ./backups/ (отключается через --no-backup)
#   2) Обновляет код из Git (fast-forward или через --stash)
#   3) Досоздаёт недостающие файловые секреты (не перезаписывая существующие)
#   4) Пересобирает и плавно пересоздаёт контейнеры (alembic upgrade head выполняется в api)
#   5) Проверяет /api/v1/health и OpenAPI 3.0.2

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$SCRIPT_DIR"

# shellcheck source=scripts/common.sh
source "$APP_DIR/scripts/common.sh"

BRANCH=""
DO_BACKUP=1
DO_STASH=0
DO_PRUNE=0
NO_GIT=0
SKIP_HEALTH=0
SOPS_FILE=""
BIND_ADDR=""
HOST_PORT=""
BACKUP_PATH=""

usage() {
  cat <<EOF
Использование: $(basename -- "$0") [ПАРАМЕТРЫ]

Обновление развёрнутого сервиса parsec_zayav с сохранением БД и секретов.

Параметры:
  --branch NAME     Ветка для git pull (по умолчанию текущая ветка или main)
  --no-backup       Пропустить пред-обновительный дамп PostgreSQL
  --stash           Временно убрать локальные незакоммиченные правки (git stash) перед pull
  --no-git          Пропустить git pull (только пересборка и перезапуск текущих файлов)
  --prune           Удалить неиспользуемые старые Docker-образы (docker image prune -f)
  --sops FILE       Повторно синхронизировать секреты из SOPS YAML
  --bind IP         Обновить bind IP прослушивания proxy (через docker-compose.override.yml)
  --port PORT       Обновить порт прослушивания proxy (через docker-compose.override.yml)
  --skip-health     Не ждать ответа /api/v1/health
  -h, --help        Показать эту справку
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --branch)
      [[ $# -ge 2 ]] || die "Для --branch требуется имя ветки"
      BRANCH="$2"
      shift 2
      ;;
    --no-backup)
      DO_BACKUP=0
      shift
      ;;
    --stash)
      DO_STASH=1
      shift
      ;;
    --no-git)
      NO_GIT=1
      shift
      ;;
    --prune)
      DO_PRUNE=1
      shift
      ;;
    --sops)
      [[ $# -ge 2 ]] || die "Для --sops требуется путь к файлу"
      SOPS_FILE="$2"
      shift 2
      ;;
    --bind)
      [[ $# -ge 2 ]] || die "Для --bind требуется IP"
      BIND_ADDR="$2"
      shift 2
      ;;
    --port)
      [[ $# -ge 2 ]] || die "Для --port требуется номер порта"
      HOST_PORT="$2"
      shift 2
      ;;
    --skip-health)
      SKIP_HEALTH=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "Неизвестный параметр: $1 (см. --help)"
      ;;
  esac
done

backup_database() {
  [[ "$DO_BACKUP" == "1" ]] || return 0
  pushd "$APP_DIR" >/dev/null

  local pg_cid
  pg_cid="$("${COMPOSE_CMD[@]}" ps -q postgres 2>/dev/null || true)"
  if [[ -z "$pg_cid" ]]; then
    warn "Контейнер postgres сейчас не запущен — пропускаю резервную копию БД."
    popd >/dev/null
    return 0
  fi

  local running
  running="$("${DOCKER_CMD[@]}" inspect -f '{{.State.Running}}' "$pg_cid" 2>/dev/null || echo 'false')"
  if [[ "$running" != "true" ]]; then
    warn "Контейнер postgres не активен — пропускаю резервную копию БД."
    popd >/dev/null
    return 0
  fi

  local backup_dir="$APP_DIR/backups"
  mkdir -p "$backup_dir"
  chmod 700 "$backup_dir"
  local ts
  ts="$(date '+%Y%m%d_%H%M%S')"
  BACKUP_PATH="$backup_dir/db_${ts}.sql.gz"
  local tmp_backup="${BACKUP_PATH}.tmp"

  log "Создание резервной копии PostgreSQL -> $BACKUP_PATH ..."
  if "${COMPOSE_CMD[@]}" exec -T postgres sh -c 'PGPASSWORD="$(cat /run/secrets/db_password)" pg_dump -U gk_app -d gk_zayavka --clean --if-exists' | gzip > "$tmp_backup"; then
    chmod 600 "$tmp_backup"
    mv "$tmp_backup" "$BACKUP_PATH"
    log "Бэкап БД сохранён: $BACKUP_PATH"
  else
    rm -f "$tmp_backup"
    popd >/dev/null
    die "Не удалось создать резервную копию PostgreSQL перед обновлением (или запустите с --no-backup)."
  fi

  popd >/dev/null
}

update_git_sources() {
  [[ "$NO_GIT" == "1" ]] && { log "Шаг git pull пропущен (--no-git)."; return 0; }

  command -v git >/dev/null 2>&1 || die "git не найден"
  [[ -d "$APP_DIR/.git" ]] || die "Каталог $APP_DIR не является Git-репозиторием."

  if ! git -C "$APP_DIR" remote get-url origin >/dev/null 2>&1; then
    die "В репозитории не настроен remote 'origin'."
  fi

  local target_branch="$BRANCH"
  if [[ -z "$target_branch" ]]; then
    target_branch="$(git -C "$APP_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null || echo 'main')"
    [[ "$target_branch" == "HEAD" || -z "$target_branch" ]] && target_branch="main"
  fi

  local stashed=0
  if [[ -n "$(git -C "$APP_DIR" status --porcelain)" ]]; then
    if [[ "$DO_STASH" == "1" ]]; then
      log "Сохранение локальных изменений в git stash..."
      git -C "$APP_DIR" stash push -u -m "pre-update $(date '+%Y-%m-%d %H:%M:%S')"
      stashed=1
    else
      die "В рабочем каталоге есть незакоммиченные изменения. Зафиксируйте их, либо запустите ./update.sh --stash"
    fi
  fi

  log "Получение обновлений из origin/$target_branch ..."
  git -C "$APP_DIR" fetch --prune origin "$target_branch"
  git -C "$APP_DIR" pull --ff-only origin "$target_branch"

  if [[ "$stashed" == "1" ]]; then
    log "Восстановление изменений из git stash..."
    if ! git -C "$APP_DIR" stash pop; then
      warn "Возник конфликт при применении git stash pop. Разрешите его вручную и повторно запустите ./update.sh --no-git"
      exit 1
    fi
  fi
}

main() {
  [[ -f "$APP_DIR/docker-compose.yml" ]] || die "Запускайте update.sh из корня проекта parsec_zayav"

  resolve_docker_cmd
  backup_database
  update_git_sources
  ensure_secrets "$APP_DIR" "$SOPS_FILE"
  write_port_override_if_needed "$APP_DIR" "$BIND_ADDR" "$HOST_PORT"

  chmod +x "$APP_DIR/install.sh" "$APP_DIR/update.sh" "$APP_DIR/scripts/bootstrap_secrets.sh" "$APP_DIR/scripts/common.sh" 2>/dev/null || true

  local base_url
  base_url="$(effective_base_url "$APP_DIR" "${HOST_PORT:-8080}")"
  build_and_start_stack "$APP_DIR" 1 "$SKIP_HEALTH" "$base_url"

  if [[ "$DO_PRUNE" == "1" ]]; then
    log "Очистка неиспользуемых образов Docker..."
    "${DOCKER_CMD[@]}" image prune -f
  fi

  if [[ -n "$BACKUP_PATH" ]]; then
    log "Обновление завершено. Пред-обновительный дамп БД: $BACKUP_PATH"
  else
    log "Обновление завершено успешно."
  fi
}

main "$@"
EOF