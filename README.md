# parsec_zayav — Парсер транспортных заявок с ГАР/ФИАС и 1С OpenAPI

Полностью контейнеризованный сервис для автоматического приёма заявок из почты (IMAP с SSL / STARTTLS / без шифрования) и через Web UI, приведения разнородных документов (`.xls` BIFF8 `TDSheet`, `.xlsx`, HTML/XML псевдо-`.xls`, `.csv`, текстовых и сканированных `.pdf` с CPU OCR) к эталонному 15-колоночному шаблону, гибридной нормализации адресов по ГАР/ФИАС в стандартных сокращениях 1С БСП и отдачи данных в **1С:Предприятие** по **OpenAPI 3.0.2**.

## Быстрая установка и обновление

### Установка в одну команду (Ubuntu / Debian / macOS)

```bash
curl -fsSL https://raw.githubusercontent.com/aligorov/parsec_zayav/main/install.sh | bash
```

Или из локального клона репозитория:

```bash
git clone https://github.com/aligorov/parsec_zayav.git
cd parsec_zayav
./install.sh
```

Дополнительные параметры `./install.sh`:
* `--dir /opt/parsec_zayav` — каталог установки
* `--bind 0.0.0.0 --port 8080` — адрес и порт публикации (пишутся в gitignored `docker-compose.override.yml`, не вызывая конфликтов при обновлении)
* `--sops secrets.enc.yaml` — расшифровка продакшен-секретов через Mozilla SOPS + age

### Безопасное обновление (с сохранением БД, файлов и секретов)

```bash
cd parsec_zayav
./update.sh
```

Что делает `./update.sh`:
1. Создаёт сжатый дамп PostgreSQL в `backups/db_YYYYMMDD_HHMMSS.sql.gz` перед обновлением (`--no-backup` отключает).
2. Подтягивает обновления из Git (`git pull --ff-only`, при наличии локальных правок можно использовать `--stash`).
3. Проверяет и досоздаёт недостающие файловые секреты в `secrets/` (существующие пароли и ключи **не перезаписываются**).
4. Пересобирает образы, применяет миграции `alembic upgrade head` и проверяет `/api/v1/health` и `/openapi.json` (`3.0.2`).
5. С флагом `--prune` очищает устаревшие неиспользуемые образы Docker.

## Ключевые возможности

* **100% Docker, без `.env` файлов:**
  * Инфраструктурные параметры задаются в [config.yaml](config.yaml).
  * Пароли и ключи читаются исключительно из `/run/secrets/*` ([scripts/bootstrap_secrets.sh](scripts/bootstrap_secrets.sh) поддерживает локальную генерацию и `SOPS + age`).
  * Рабочие настройки (IMAP, пороги `pg_trgm`, ФИАС/DaData, OCR, срок хранения заявок / Retention по умолчанию 14 дней, пользовательские Bearer/API-токены) управляются из Web UI без перезапуска.
* **Нормализация адресов (152-ФЗ + ФИАС/ГАР + 1С БСП):**
  * Предочистка вырезает телефоны, email, ФИО и комментарии до обращения во внешние API.
  * Обогащение недостающих городов/регионов, переворот постфиксов 1С (`Харовск г` → `г. Харовск`, `Кущёвская ст-ца` → `ст-ца Кущевская`) и подтверждение в публичном ГАР ФНС (`fias.nalog.ru`) + кэш PostgreSQL (`pg_trgm`).
  * Сокращения адресных элементов в стандарте 1С: `г.`, `пгт`, `п.`, `дп`, `с.`, `д.`, `ст-ца`, `х.`, `нп`, `ул.`, `пр-кт`, `пр-д`, `пер.`, `пл.`, `наб.`, `б-р`, `ш.`, `линия`, `мкр.`, `кв-л`, `к.`, `стр.`, `соор.`, `влд.`, `кв.`, `комн.`, `пом.`, `оф.`, `эт.` и справочник `МуниципальныеРайоны` (`г.о.`, `м.р-н`, `вн.тер.г.`, `м.о.`, `г.п.`, `вн.р-н`, `с.п.`, `меж.тер.`).
* **Интеграция с 1С по OpenAPI 3.0.2:**
  * Сквозные `order_guid` (заявка) и `row_guid` (строка), фильтры по `inn`, `departure_date*`, `address`, `origin_address`, `dest_address`, протокол Cursor Pull (`GET /api/v1/1c/orders`) + ACK (`POST /api/v1/1c/orders/ack`) и JSON `bsp_address` для `РаботаСАдресами`.
  * Подробная русскоязычная документация в Web UI (вкладка **«1С OpenAPI»**) и `/docs`.

## Доступ после запуска

* **Web UI:** `http://127.0.0.1:8080` (логин `admin`, пароль в `secrets/ui_admin_password`)
* **Swagger UI (русский OpenAPI 3.0.2):** `http://127.0.0.1:8080/docs`
* **Спецификация 1С:** `http://127.0.0.1:8080/openapi.json`
* **Авторизация API:** статический ключ из `secrets/onec_api_key` или управляемый Bearer / API-токен из **«Настройки → Bearer / API-токены»**.
* **Тест обмена с 1С:**
  ```bash
  python3 scripts/test_1c_sync.py --url http://127.0.0.1:8080 --key "$(cat secrets/onec_api_key)"
  ```

### Примеры запросов с фильтрами (API и 1С)

Заменить `http://10.10.21.8:8080` на адрес вашего сервера и `<TOKEN>` на Bearer-токен (из **«Настройки → Bearer / API-токены»**) или ключ из `secrets/onec_api_key`:

```bash
# 1. Все заявки для 1С (включая статус «На проверке» needs_review)
curl -H "X-API-Key: <TOKEN>" \
  "http://10.10.21.8:8080/api/v1/1c/orders?after_seq=0&limit=50&include_needs_review=true"

# 2. Фильтр по ИНН заказчика (по документам и построчно по строкам таблицы)
curl -H "Authorization: Bearer <TOKEN>" \
  "http://10.10.21.8:8080/api/v1/orders?inn=7718980630&limit=50&offset=0"
curl -H "Authorization: Bearer <TOKEN>" \
  "http://10.10.21.8:8080/api/v1/orders/items?limit=50&offset=0"

# 3. Фильтр по точной дате или диапазону дат отгрузки (ДД.ММ.ГГГГ или YYYY-MM-DD)
curl -H "X-API-Key: <TOKEN>" \
  "http://10.10.21.8:8080/api/v1/1c/orders?departure_date_from=01.12.2026&departure_date_to=31.12.2026&include_needs_review=true"

# 4. Фильтр по адресу (address — любая сторона; origin_address / dest_address — погрузка / выгрузка)
curl -G -H "X-API-Key: <TOKEN>" \
  --data-urlencode "origin_address=Москва" \
  --data-urlencode "dest_address=Санкт-Петербург" \
  --data-urlencode "include_needs_review=true" \
  "http://10.10.21.8:8080/api/v1/1c/orders"

# 5. По GUID документа (order_guid) или конкретной строки таблицы (row_guid)
curl -H "X-API-Key: <TOKEN>" \
  "http://10.10.21.8:8080/api/v1/1c/orders?order_guid=<UUID>&include_needs_review=true"

# 6. Выгрузка эталонного Excel (.xlsx) с колонками GUID по фильтру
curl -H "Authorization: Bearer <TOKEN>" -o canonical.xlsx \
  "http://10.10.21.8:8080/api/v1/orders/export-canonical.xlsx?inn=7718980630&include_guids=true"

# 7. Проверка очереди парсинга и ошибок/карантина (если видно меньше заявок, чем ожидалось)
curl -H "Authorization: Bearer <TOKEN>" \
  "http://10.10.21.8:8080/api/v1/orders/stats"
```

