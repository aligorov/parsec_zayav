from __future__ import annotations

from pathlib import Path

from app.core.config import load_bootstrap_config


def test_load_config_from_yaml_and_secrets_without_env(tmp_path: Path):
    sec = tmp_path / "secrets"
    sec.mkdir()
    (sec / "db_password").write_text("p@ss/word+123\n", encoding="utf-8")
    (sec / "onec_api_key").write_text("key_1c_xyz", encoding="utf-8")
    (sec / "ui_admin_password").write_text("admin_pw", encoding="utf-8")

    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        """
app:
  name: "TestApp"
  storage_dir: "/tmp/test_store"
database:
  host: "db_host"
  port: 5433
  name: "orders_db"
  user: "svc_user"
""",
        encoding="utf-8",
    )

    cfg = load_bootstrap_config(config_path=cfg_path, secrets_dir=sec)
    assert cfg.app.name == "TestApp"
    assert cfg.secrets.db_password == "p@ss/word+123"
    assert cfg.secrets.onec_api_key == "key_1c_xyz"
    assert "p%40ss%2Fword%2B123" in cfg.database_url
    assert "@db_host:5433/orders_db" in cfg.database_url
