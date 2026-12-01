from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import addresses, auth, health, onec, orders, profiles, settings

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(orders.router)
api_router.include_router(addresses.router)
api_router.include_router(profiles.router)
api_router.include_router(settings.router)
api_router.include_router(onec.router)
