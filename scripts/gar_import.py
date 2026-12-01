#!/usr/bin/env python3
"""
Утилита загрузки CSV/NDJSON-выгрузки объектов ГАР по выбранным регионам в таблицу `gar_objects` PostgreSQL.
Позволяет полностью отказаться от облачного API для заданных субъектов РФ.

Ожидаемый формат входного CSV (разделитель `;` или `,`):
  object_id,object_guid,region_code,full_address,street_norm,house_norm,corpus_norm,building_norm,postal_code,oktmo,okato
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys


def main() -> None:
    p = argparse.ArgumentParser(description="Импорт подготовленной витрины ГАР CSV в PostgreSQL")
    p.add_argument("--csv", required=True, help="Путь к CSV-файлу с объектами ГАР")
    p.add_argument("--service", default="postgres", help="Имя сервиса Postgres в docker compose")
    args = p.parse_args()

    rows_sql: list[str] = []
    with open(args.csv, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            vals = [
                str(int(r["object_id"])),
                "'" + r["object_guid"].replace("'", "''") + "'",
                "'" + r["region_code"].replace("'", "''") + "'",
                "'" + r["full_address"].replace("'", "''") + "'",
                "'" + r["street_norm"].lower().replace("'", "''") + "'",
                "'" + (r.get("house_norm") or "").upper().replace("'", "''") + "'",
                "'" + (r.get("corpus_norm") or "").upper().replace("'", "''") + "'",
                "'" + (r.get("building_norm") or "").upper().replace("'", "''") + "'",
                "'" + (r.get("postal_code") or "").replace("'", "''") + "'",
                "'" + (r.get("oktmo") or "").replace("'", "''") + "'",
                "'" + (r.get("okato") or "").replace("'", "''") + "'",
                "'" + json.dumps({"fias_id": r["object_guid"]}).replace("'", "''") + "'::jsonb",
            ]
            rows_sql.append(
                f"INSERT INTO gar_objects (object_id, object_guid, region_code, full_address, street_norm, house_norm, corpus_norm, building_norm, postal_code, oktmo, okato, hierarchy_ids) VALUES ({', '.join(vals)});"
            )

    sql_blob = "BEGIN;\n" + "\n".join(rows_sql) + "\nCOMMIT;\n"
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", args.service, "psql", "-U", "gk_app", "-d", "gk_zayavka"],
        input=sql_blob,
        text=True,
    )
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
