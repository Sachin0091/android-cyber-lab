"""Attack Simulation Center endpoints (synthetic data only)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_any_user, require_operator
from app.core.database import get_db
from app.core.ratelimit import client_ip
from app.core.redis import get_redis
from app.models import Device, User
from app.schemas.api import ShellCommand, SimulationRun
from app.services import simulations as sim
from app.services.audit import audit

router = APIRouter(prefix="/simulations", tags=["simulations"])


@router.get("")
async def scenarios(_: User = Depends(require_any_user)):
    return {"scenarios": sim.list_scenarios(), "disclaimer": "All scenarios use synthetic data."}


@router.get("/mitre")
async def mitre(_: User = Depends(require_any_user)):
    return {"techniques": sim.MITRE_MAPPING, "matrix": "MITRE ATT&CK for Mobile",
            "note": "Mappings are educational; a simulated event never proves a real compromise."}


@router.get("/cookies")
async def cookies(_: User = Depends(require_any_user)):
    return {"cookies": sim.synthetic_cookie_jar(), "synthetic": True}


@router.post("/{scenario_id}/run")
async def run(scenario_id: str, body: SimulationRun, request: Request, user: User = Depends(require_operator),
              db: AsyncSession = Depends(get_db)):
    if scenario_id not in sim.SCENARIOS:
        raise HTTPException(404, "Unknown scenario")
    if body.device_id and not await db.get(Device, body.device_id):
        raise HTTPException(404, "Device not found")
    result = await sim.run_scenario(db, scenario_id, body.device_id, user.username)
    await audit(db, action="simulation.run", actor_type="user", actor_id=user.username, target_type="scenario",
                target_id=scenario_id, details={"run_id": result["run_id"], "device_id": body.device_id}, ip=client_ip(request))
    return result


@router.post("/shell")
async def shell(body: ShellCommand, request: Request, user: User = Depends(require_operator), db: AsyncSession = Depends(get_db)):
    """Isolated mock terminal. Input is matched against a fixed table - never executed."""
    r = get_redis()
    cwd_key = f"simshell:cwd:{user.id}"
    cwd = await r.get(cwd_key) or "/sdcard"
    result = sim.simulate_shell(body.command, cwd)
    await r.set(cwd_key, result["cwd"], ex=3600)
    await sim.record_shell(db, body.command, result, body.device_id, user.username)
    if body.command.strip():
        await audit(db, action="simulation.shell", actor_type="user", actor_id=user.username,
                    details={"command": body.command[:200]}, ip=client_ip(request))
    return {**result, "simulated": True, "prompt": f"u0_a312@sim:{result['cwd']} $"}
