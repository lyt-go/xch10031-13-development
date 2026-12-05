"""值守批量补班接口：队列、批次提交/回查、凭条与巡护队签到。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from app.services.duty_backfill import BackfillError, backfill_service

router = APIRouter(prefix="/api/duty-backfill", tags=["值守批量补班"])


def _failure(message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "message": message, **extra}


@router.get("/queue")
def queue() -> dict[str, Any]:
    """按塔台、日期、班段列出缺班，并标出当前能否领取值守凭条。"""
    items = backfill_service.queue()
    return {
        "ok": True,
        "items": items,
        "total": len(items),
        "可领取数": sum(1 for item in items if item["可领取"]),
    }


@router.get("/batches")
def list_batches() -> dict[str, Any]:
    items = backfill_service.list_batches()
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/batches/{batch_no}")
def get_batch(batch_no: str) -> dict[str, Any]:
    view = backfill_service.batch_view(batch_no)
    if view is None:
        return _failure(f"补班批次 {batch_no} 不存在")
    return {"ok": True, **view}


@router.post("/batches")
def submit_batch(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """提交一批缺班补班。批次号相同即视为重交，原样返回首次结果。"""
    try:
        return backfill_service.submit_batch(payload)
    except BackfillError as error:
        return _failure(str(error))


@router.get("/receipts")
def list_receipts(batch_no: str | None = Query(default=None)) -> dict[str, Any]:
    items = backfill_service.list_receipts(batch_no)
    return {"ok": True, "items": items, "total": len(items)}


@router.post("/check-in")
def check_in(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """巡护队员凭值守凭条班号签到，值班记录确认补位。"""
    try:
        return backfill_service.check_in(payload)
    except BackfillError as error:
        return _failure(str(error))
