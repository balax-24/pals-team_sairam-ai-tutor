from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import PluginRegistry
from app.schemas import PluginPatchIn
from app.services.rust_client import rust_client
from app.services.telemetry import telemetry

router = APIRouter(prefix="/api/v1", tags=["Plugins & Telemetry"])


@router.get("/plugins")
async def list_plugins(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(PluginRegistry))).scalars().all()
    return {
        "plugins": [
            {
                "plugin_slot": r.plugin_slot,
                "active_plugin_id": r.active_plugin_id,
                "fallback_plugin_id": r.fallback_plugin_id,
                "circuit_state": rust_client.circuit_state if r.plugin_slot == "KnowledgeTracerPlugin" else r.circuit_state,
                "kill_switch_enabled": r.kill_switch_enabled,
            }
            for r in rows
        ]
    }


@router.patch("/plugins/{plugin_slot}")
async def patch_plugin(plugin_slot: str, payload: PluginPatchIn, db: AsyncSession = Depends(get_db)):
    row = await db.get(PluginRegistry, plugin_slot)
    if not row:
        raise HTTPException(status_code=404, detail=f"Plugin slot {plugin_slot} not found")
    if payload.active_plugin_id is not None:
        row.active_plugin_id = payload.active_plugin_id
    if payload.kill_switch_enabled is not None:
        row.kill_switch_enabled = payload.kill_switch_enabled
    if payload.simulate_failure is not None and plugin_slot == "KnowledgeTracerPlugin":
        rust_client.simulate_dkt_failure = payload.simulate_failure
        if not payload.simulate_failure:
            rust_client.circuit_state = "CLOSED"
            rust_client.failures = 0
        row.circuit_state = rust_client.circuit_state
    await db.commit()
    return {
        "plugin_slot": row.plugin_slot,
        "active_plugin_id": row.active_plugin_id,
        "kill_switch_enabled": row.kill_switch_enabled,
        "simulate_dkt_failure": rust_client.simulate_dkt_failure,
        "circuit_state": rust_client.circuit_state,
    }


@router.get("/telemetry/logs")
async def query_telemetry_logs(trace_id: str | None = None, limit: int = 50):
    return {"logs": telemetry.query(trace_id=trace_id, limit=limit)}
