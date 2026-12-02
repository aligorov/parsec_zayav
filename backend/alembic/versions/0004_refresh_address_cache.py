"""Clean hallucinated/redundant fias_public entries from address_cache

Revision ID: 0004_refresh_address_cache
Revises: 0003_api_tokens
Create Date: 2026-12-02 11:30:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_refresh_address_cache"
down_revision: Union[str, None] = "0003_api_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            DELETE FROM address_cache
            WHERE source != 'manual'
              AND (
                   normalized_address LIKE '%Агропарк Виктория%'
                OR normalized_address LIKE '%ООА "Сигнал"%'
                OR normalized_address LIKE '%тер. Перекресток%'
                OR normalized_address LIKE '%х. Ивлев%'
                OR normalized_address LIKE '%д. Романцево%'
                OR normalized_address LIKE '%вн.тер.г. п.%'
                OR normalized_address LIKE '%г.о. Долгопрудный, г. Долгопрудный%'
                OR normalized_address LIKE '%г.о. г.%'
                OR normalized_address LIKE '%г.п. Фёдоровское, г%'
                OR normalized_address LIKE '%д. 45, д. 45%'
                OR canonical_key LIKE '%ооо%'
                OR canonical_key LIKE '%тд перекресток%'
                OR canonical_key LIKE '%ял мск%'
                OR canonical_key LIKE '%технология питания%'
                OR canonical_key LIKE '%макрон%'
                OR canonical_key LIKE '%джи эф%'
                OR canonical_key LIKE 'ивл|%'
                OR (building_norm != '' AND normalized_address NOT LIKE '%стр.%' AND normalized_address NOT LIKE '%соор.%')
              )
            """
        )
    )


def downgrade() -> None:
    # Очистка кэша необратима и безопасна: записи восстановятся при следующем обращении к ГАР/ФИАС.
    pass
