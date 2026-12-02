from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ImapSettingsSchema(BaseModel):
    enabled: bool = Field(default=False, description="Включить автоматический опрос почтового ящика")
    host: str = Field(default="", description="IMAP-сервер (например, imap.yandex.ru, imap.mail.ru)")
    port: int = Field(default=993, ge=1, le=65535, description="Порт IMAP (993 для SSL, 143 для STARTTLS/без шифрования)")
    security_mode: str = Field(
        default="ssl",
        pattern="^(ssl|starttls|tls|none)$",
        description="Режим шифрования: ssl (порт 993), starttls/tls (порт 143), none (без шифрования)",
    )
    use_ssl: bool = Field(default=True, description="Устаревший флаг SSL (синхронизируется с security_mode)")
    username: str = Field(default="", description="Логин / email почтового ящика")
    password: str | None = Field(
        default=None,
        description="Новый пароль ящика (передаётся только при сохранении; в GET всегда пусто)",
    )
    password_configured: bool = Field(
        default=False,
        description="Признак того, что пароль уже задан в БД или /run/secrets/imap_password",
    )
    folder: str = Field(default="INBOX", description="Папка IMAP для загрузки заявок")
    mark_seen: bool = Field(default=False, description="Помечать обработанные письма прочитанными (без галочки — read-only BODY.PEEK)")
    poll_interval_sec: int = Field(default=30, ge=5, le=3600, description="Интервал опроса почты в секундах")
    allowed_senders: list[str] = Field(
        default_factory=list,
        description="Белый список email-адресов или доменов отправителей (пусто — принимать от всех)",
    )


class AddressSettingsSchema(BaseModel):
    dadata_mode: str = Field(
        default="suggest_ui_only",
        pattern="^(disabled|clean_auto|suggest_ui_only|suggest_hybrid)$",
        description="Режим работы DaData: suggest_ui_only | clean_auto | suggest_hybrid | disabled",
    )
    dadata_daily_limit: int = Field(default=10000, ge=0, le=1000000, description="Суточный лимит запросов в DaData")
    prefer_dadata: bool = Field(
        default=True,
        description="Приоритетно использовать DaData до обращения к ФИАС/ГАР ФНС (с fallback на ФИАС и кэш)",
    )
    dadata_api_key: str | None = Field(
        default=None,
        description="Новый API-ключ DaData (передаётся только при сохранении; в GET всегда пусто)",
    )
    dadata_secret_key: str | None = Field(
        default=None,
        description="Новый Секретный ключ DaData для /clean (передаётся только при сохранении; в GET всегда пусто)",
    )
    clear_dadata_keys: bool = Field(
        default=False,
        description="Очистить сохранённые в БД ключи DaData",
    )
    dadata_api_key_configured: bool = Field(
        default=False,
        description="Признак того, что API-ключ DaData уже задан в БД или /run/secrets/dadata_api_key",
    )
    dadata_secret_key_configured: bool = Field(
        default=False,
        description="Признак того, что Secret-ключ DaData уже задан в БД или /run/secrets/dadata_secret_key",
    )
    pg_trgm_threshold: float = Field(default=0.72, ge=0.3, le=1.0, description="Порог триграммного поиска по улице в PostgreSQL")
    auto_approve_threshold: float = Field(default=0.85, ge=0.5, le=1.0, description="Минимальная уверенность для автоперевода в ready_for_1c")
    use_local_gar: bool = Field(default=True, description="Использовать локальную таблицу ГАР/ФИАС")
    use_fias_public_api: bool = Field(default=True, description="Проверять адреса через бесплатный публичный ФИАС/ГАР ФНС")
    auto_enrich_city: bool = Field(default=True, description="Дополнять город и регион по словарю и контексту файла/темы")
    default_city_hint: str = Field(default="", description="Город по умолчанию, если он не указан в заявке")
    default_region_hint: str = Field(default="", description="Регион по умолчанию, если он не указан в заявке")
    require_house_fias_for_auto: bool = Field(default=False, description="Требовать подтверждение GUID дома для автовыпуска в 1С")
    auto_send_to_1c: bool = Field(
        default=False,
        description="Сразу отдавать все разобранные заявки в статус ready_for_1c (минуя ручной статус «На проверке»)",
    )


class OcrSettingsSchema(BaseModel):
    engine: str = "auto"
    dpi: int = 200
    min_text_chars_per_page: int = 30
    min_order_date: str = Field(
        default="01.12.2026",
        description="Минимальная дата отправления заявки после парсинга (ДД.ММ.ГГГГ; пусто — без ограничения)",
    )


class RetentionSettingsSchema(BaseModel):
    enabled: bool = True
    retention_days: int = Field(default=14, ge=1, le=3650)
    delete_statuses: list[str] = Field(
        default_factory=lambda: [
            "synced_to_1c",
            "rejected",
            "needs_review",
            "ready_for_1c",
            "error_1c",
        ]
    )


class AllSettingsOut(BaseModel):
    imap: ImapSettingsSchema
    address: AddressSettingsSchema
    ocr: OcrSettingsSchema
    retention: RetentionSettingsSchema
    secrets_status: dict[str, bool] = Field(default_factory=dict)


class ApiTokenCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128, description="Название токена (например: 1С Основная)")
    scope: str = Field(
        default="all",
        pattern="^(all|1c|ui)$",
        description="Права доступа: all (1С + все методы API), 1c (только забор/ACK 1С), ui (только API Web UI/Swagger)",
    )
    expires_days: int | None = Field(
        default=None,
        ge=1,
        le=3650,
        description="Срок действия в днях (пусто — бессрочный токен)",
    )


class ApiTokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    scope: str
    token_prefix: str
    is_active: bool
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class ApiTokenCreatedOut(ApiTokenOut):
    token: str = Field(..., description="Секретный Bearer-токен (отображается только 1 раз при создании)")
