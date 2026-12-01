from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_config  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
import app.models  # noqa: F401, E402


@pytest.fixture()
def tmp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sec_dir = tmp_path / "secrets"
    sec_dir.mkdir()
    (sec_dir / "db_password").write_text("test_db_pw", encoding="utf-8")
    (sec_dir / "imap_password").write_text("test_imap_pw", encoding="utf-8")
    (sec_dir / "dadata_api_key").write_text("", encoding="utf-8")
    (sec_dir / "dadata_secret_key").write_text("", encoding="utf-8")
    (sec_dir / "onec_api_key").write_text("test_1c_secret_key", encoding="utf-8")
    (sec_dir / "ui_secret_key").write_text("super-secret-jwt-key-for-tests-1234567890", encoding="utf-8")
    (sec_dir / "ui_admin_password").write_text("test_admin_pw", encoding="utf-8")

    cfg_file = tmp_path / "config.yaml"
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir()
    cfg_file.write_text(
        f"""
app:
  name: "GK Test"
  secrets_dir: "{sec_dir}"
  storage_dir: "{storage_dir}"
database:
  host: "localhost"
  port: 5432
  name: "test"
  user: "test"
security:
  ui_username: "admin"
  cors_origins: ["http://localhost"]
""",
        encoding="utf-8",
    )

    monkeypatch.setenv("CONFIG_PATH", str(cfg_file))
    monkeypatch.setenv("APP_SECRETS_DIR", str(sec_dir))
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    get_config.cache_clear()
    yield tmp_path
    get_config.cache_clear()


@pytest_asyncio.fixture()
async def db_session(tmp_env: Path):
    cfg = get_config()
    engine = create_async_engine(cfg.database_url, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture()
async def api_client(db_session: AsyncSession):
    application = create_app()

    async def override_get_db():
        yield db_session

    application.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as client:
        yield client
    application.dependency_overrides.clear()
