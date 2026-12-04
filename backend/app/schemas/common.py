from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str = "admin"


class AuthMeResponse(BaseModel):
    username: str
    role: str = "admin"


class ChangeCredentialsRequest(BaseModel):
    current_password: str = Field(..., min_length=1, description="Текущий пароль")
    new_username: str = Field(default="", max_length=64, description="Новый логин (оставьте пустым, чтобы не менять)")
    new_password: str = Field(default="", max_length=128, description="Новый пароль (оставьте пустым, чтобы не менять)")


class UIUserOut(BaseModel):
    id: str
    username: str
    role: str = Field(description="Роль: admin (полный доступ) или users (только просмотр)")
    is_active: bool = True
    created_at: str = ""


class UIUserCreateIn(BaseModel):
    username: str = Field(..., min_length=2, max_length=64, description="Логин пользователя")
    password: str = Field(..., min_length=4, max_length=128, description="Пароль пользователя")
    role: str = Field(default="users", description="Роль: admin | users (только просмотр)")


class UIUserUpdateIn(BaseModel):
    username: str | None = Field(default=None, max_length=64, description="Новый логин")
    password: str | None = Field(default=None, max_length=128, description="Новый пароль")
    role: str | None = Field(default=None, description="Роль: admin | users")
    is_active: bool | None = Field(default=None, description="Активна ли учётная запись")


class HealthResponse(BaseModel):
    status: str
    database: str
    workers: list[dict[str, Any]] = Field(default_factory=list)
    dadata_usage: dict[str, int] = Field(default_factory=dict)


class BSPAddressApartment(BaseModel):
    type: str = "Квартира"
    number: str


class BSPAddressDTO(BaseModel):
    value: str = Field(default="", description="Представление адреса в формате 1С БСП (г.о., м.р-н, вн.тер.г., ул., д.)")
    type: str = Field(default="Адрес", description="Тип контактной информации БСП")
    country: str = Field(default="Россия", description="Страна")
    addressType: str = Field(default="Муниципальный", description="Вид деления в ФИАС/ГАР: Муниципальный | Административный")
    ZIPcode: str = Field(default="", description="Почтовый индекс")
    region: str = Field(default="", description="Субъект РФ (регион)")
    regionType: str = Field(default="", description="Сокращение типа региона")
    regionId: str = Field(default="", description="ФИАС GUID региона")
    area: str = Field(default="", description="Район (адм.)")
    areaType: str = Field(default="", description="Сокращение типа района")
    areaId: str = Field(default="", description="ФИАС GUID района")
    munDistrict: str = Field(default="", description="Муниципальный район / округ / поселение")
    munDistrictType: str = Field(default="", description="Сокращение из 1С МуниципальныеРайоны (г.о., м.р-н, вн.тер.г., м.о., г.п., с.п.)")
    munDistrictId: str = Field(default="", description="ФИАС GUID муниципального образования")
    city: str = Field(default="", description="Город / населённый пункт")
    cityType: str = Field(default="", description="Тип города/НП (г., п., пгт, д.)")
    cityId: str = Field(default="", description="ФИАС GUID города / НП")
    street: str = Field(default="", description="Наименование улицы")
    streetType: str = Field(default="", description="Тип улицы (ул., пр-кт, пр-д, ш.)")
    streetId: str = Field(default="", description="ФИАС GUID улицы")
    houseType: str = Field(default="Дом", description="Тип здания (Дом, Здание)")
    houseNumber: str = Field(default="", description="Номер дома, корпуса и строения")
    houseId: str = Field(default="", description="ФИАС GUID дома")
    apartments: list[BSPAddressApartment] = Field(default_factory=list, description="Квартиры / офисы / помещения")
    oktmo: str = Field(default="", description="Код ОКТМО")
    okato: str = Field(default="", description="Код ОКАТО")
