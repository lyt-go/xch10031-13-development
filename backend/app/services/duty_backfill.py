"""值守记录批量补班：选多处缺班、逐塔分派、唯一凭条与签到补位。

业务约束：

* 缺班以「塔台编号 + 值班日期 + 班次时段」三元组为准；同名塔台不同日期
  的晚班是两处缺班，不能跨日覆盖。
* 同一三元组只能有一张有效值守凭条；后到的替补指派返回冲突，不改动先到
  队伍的凭条和值班记录。
* 批次按批次号幂等；重交同一批次原样返回首次结果，已领塔台的队伍不变。
* 巡护队拿到逐塔凭条后，队员凭凭条班号签到，值班记录才按实际班号确认补位。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from app.store import store

BATCH_MODULE = "duty_backfill_batch"
RECEIPT_MODULE = "duty_backfill_receipt"

VALID_RECEIPT_STATUSES = ("待签到", "已签到")
OPEN_DUTY_STATUSES = ("缺班", "待补位")


class BackfillError(Exception):
    """业务校验失败：消息直接返回给调用方。"""


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _pick(payload: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in payload and payload[name] not in (None, ""):
            return payload[name]
    return None


def _slot_of(row: dict[str, Any]) -> tuple[str, str, str]:
    """缺班三元组：塔台编号、值班日期、实际班段（各自规范化后比较）。

    值班记录用「值守塔台」，凭条用「塔台编号」，两种台账都按同一套键比较。
    """
    tower = row.get("值守塔台") or row.get("塔台编号")
    tower = " ".join(_text(tower).split()).casefold()
    date = " ".join(_text(row.get("值班日期")).split())
    shift = " ".join(_text(row.get("班次时段")).split())
    return tower, date, shift


def _key_label(tower: str, date: str, shift: str) -> str:
    return f"{tower or '—'} / {date or '—'} / {shift or '—'}"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class DutyBackfillService:
    """批量补班的领域服务；路由层只做参数透传。"""

    # ---- 查询 ---------------------------------------------------------

    def queue(self) -> list[dict[str, Any]]:
        """可补班队列：所有缺班/待补位记录，附带当前凭条占用情况。"""
        receipts = store.rows(RECEIPT_MODULE)
        result = []
        for row in sorted(
            (r for r in store.rows("duty_watch")
             if r.get("status") in OPEN_DUTY_STATUSES),
            key=lambda r: (str(r.get("值班日期") or ""), str(r.get("班次时段") or ""),
                           int(r.get("id") or 0)),
        ):
            tower, date, shift = _slot_of(row)
            receipt = self._valid_receipt(receipts, tower, date, shift)
            result.append({
                "值班日志编号": row.get("id"),
                "塔台编号": row.get("值守塔台"),
                "值班日期": row.get("值班日期"),
                "班次时段": row.get("班次时段"),
                "异常情况": row.get("异常情况"),
                "status": row.get("status"),
                "补班状态": row.get("补班状态") or "未安排",
                "可领取": receipt is None,
                "持条班组": (receipt or {}).get("提交班组", ""),
                "凭条号": (receipt or {}).get("凭条号", ""),
                "班号": (receipt or {}).get("班号", ""),
                "替补队伍": (receipt or {}).get("替补队伍", ""),
                "slot": _key_label(tower, date, shift),
            })
        return result

    def list_batches(self) -> list[dict[str, Any]]:
        return sorted(
            store.rows(BATCH_MODULE),
            key=lambda row: int(row.get("id") or 0),
            reverse=True,
        )

    def get_batch(self, batch_no: str) -> dict[str, Any] | None:
        batch_no = _text(batch_no)
        return next(
            (row for row in store.rows(BATCH_MODULE) if row.get("批次号") == batch_no),
            None,
        )

    def list_receipts(self, batch_no: str | None = None) -> list[dict[str, Any]]:
        receipts = list(store.rows(RECEIPT_MODULE))
        if batch_no:
            receipts = [r for r in receipts if r.get("批次号") == _text(batch_no)]
        return sorted(receipts, key=lambda row: int(row.get("id") or 0))

    def batch_view(self, batch_no: str) -> dict[str, Any] | None:
        """批次详情：逐塔结果 + 巡护队可领凭条/签到状态。"""
        batch = self.get_batch(batch_no)
        if batch is None:
            return None
        receipts = self.list_receipts(batch["批次号"])
        by_duty = {
            receipt["值班日志编号"]: receipt for receipt in receipts
        }
        items = []
        for item in batch.get("items", []):
            receipt = by_duty.get(item.get("值班日志编号"))
            can_sign = bool(receipt and receipt.get("status") == "待签到")
            items.append({
                **item,
                "凭条状态": (
                    "可签到" if can_sign else
                    "已签到" if receipt and receipt.get("status") == "已签到" else
                    "无有效凭条"
                ),
                "可领取凭条": can_sign,
                "凭条": receipt,
            })
        return {
            **batch,
            "items": items,
            "results": items,
            "receipts": receipts,
        }

    # ---- 提交批次 -----------------------------------------------------

    def submit_batch(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_items = _pick(payload, "items", "补班项", "缺班列表", "selections", "entries")
        if not raw_items or not isinstance(raw_items, list):
            raise BackfillError("请选择至少一处塔台缺班再提交批量补班")
        squad = _text(_pick(payload, "squad", "提交班组", "班组", "班长"))
        if not squad:
            raise BackfillError("缺少提交班组，无法分派补班")
        batch_no = _text(
            _pick(payload, "batch_no", "批次号", "batchId", "batch")
        )
        batch_no = batch_no or self._next_batch_no()

        with store.edit("duty_watch", BATCH_MODULE, RECEIPT_MODULE):
            batches = store.rows(BATCH_MODULE)
            existing = next(
                (row for row in batches if row.get("批次号") == batch_no), None
            )
            if existing is not None:
                if existing.get("提交班组") != squad:
                    raise BackfillError(
                        f"批次号 {batch_no} 已由「{existing.get('提交班组')}」提交，"
                        "其他班组不能复用该批次号"
                    )
                # 重交：原样返回首次结果，不新增凭条、不改动已领塔台的队伍。
                return self._decorate(existing, replayed=True)

            items = self._normalise_items(raw_items)
            records = store.rows("duty_watch")
            receipts = store.rows(RECEIPT_MODULE)
            seen_slots: dict[tuple[str, str, str], dict[str, Any]] = {}
            results: list[dict[str, Any]] = []

            for spec in items:
                duty_id = spec["duty_id"]
                duty = next((row for row in records if row.get("id") == duty_id), None)
                if duty is None:
                    results.append(self._result(
                        spec, "无效", "该值班记录不存在或已归档"
                    ))
                    continue

                tower, date, shift = _slot_of(duty)
                if not all((tower, date, shift)):
                    results.append(self._result(
                        spec, "无效", "缺班记录缺少塔台编号、值班日期或班次时段，无法核对",
                        duty=duty,
                    ))
                    continue

                # 客户端若带了塔台/日期/班段，必须和缺班记录逐项一致，防止跨日错配。
                declared = spec.get("declared", {})
                mismatch = self._declared_mismatch(declared, duty)
                if mismatch:
                    results.append(self._result(
                        spec, "无效", mismatch, duty=duty
                    ))
                    continue

                key = (tower, date, shift)
                if key in seen_slots:
                    results.append(self._result(
                        spec, "重复", "同一批次重复选择了同一塔台、同一日期、同一班段，只办理首项",
                        duty=duty,
                    ))
                    continue
                seen_slots[key] = duty

                if duty.get("status") not in OPEN_DUTY_STATUSES:
                    results.append(self._result(
                        spec, "无效",
                        "该缺班已补位，不需要重复办理", duty=duty,
                    ))
                    continue

                holder = self._valid_receipt(receipts, tower, date, shift)
                if holder is not None:
                    results.append(self._result(
                        spec, "冲突",
                        f"该塔台该日期该班段已由「{holder.get('提交班组')}」的"
                        f"「{holder.get('替补队伍')}」领取值守凭条 "
                        f"{holder.get('凭条号')}，本组指派未生效，原队伍不变",
                        duty=duty,
                        conflict_team=holder.get("替补队伍", ""),
                        conflict_slip=holder.get("凭条号", ""),
                    ))
                    continue

                team = spec["team"]
                if not team:
                    results.append(self._result(
                        spec, "无效", "缺少替补队伍，无法安排补班", duty=duty,
                    ))
                    continue

                receipt = self._issue_receipt(
                    receipts, batch_no=batch_no, squad=squad, duty=duty,
                    team=team, person=spec["person"], tower=tower, date=date, shift=shift,
                )
                # 值班记录先挂上补班安排，等队员签到后再按班号确认补位。
                duty["替补队伍"] = team
                duty["班号"] = receipt["班号"]
                duty["补班凭条"] = receipt["凭条号"]
                duty["补班批次"] = batch_no
                duty["补班状态"] = "待签到"
                if duty.get("status") == "缺班":
                    duty["status"] = "待补位"
                duty["pending"] = True

                results.append(self._result(
                    spec, "已办理", "已分派巡护队并生成值守凭条", duty=duty,
                    receipt=receipt,
                ))

            successes = sum(1 for item in results if item["结果"] == "已办理")
            conflicts = sum(1 for item in results if item["结果"] == "冲突")
            others = len(results) - successes - conflicts
            if successes == len(results):
                state = "已办理"
            elif successes:
                state = "部分办理"
            elif conflicts:
                state = "冲突"
            else:
                state = "未受理"
            batch = {
                "id": max((int(row.get("id", 0)) for row in batches), default=0) + 1,
                "批次号": batch_no,
                "提交班组": squad,
                "提交时间": _now(),
                "status": state,
                "pending": True,
                "abnormal": conflicts > 0 or others > 0,
                "项数": len(results),
                "已办理数": successes,
                "冲突数": conflicts,
                "未办理数": others,
                "items": results,
                "备注说明": f"批量补班：{successes} 处已办理，{conflicts} 处冲突",
            }
            batches.append(batch)
            return self._decorate(batch, replayed=False)

    # ---- 巡护队签到 ---------------------------------------------------

    def check_in(self, payload: dict[str, Any]) -> dict[str, Any]:
        receipt_no = _text(
            _pick(payload, "凭条号", "receipt_no", "receipt", "slip_no")
        )
        shift_no = _text(_pick(payload, "班号", "shift_no", "shift"))
        duty_id = _pick(payload, "值班日志编号", "duty_id", "entry_id")
        member = _text(_pick(payload, "队员", "签到队员", "member", "值班人员"))
        team = _text(_pick(payload, "替补队伍", "队伍", "team"))
        if not member:
            raise BackfillError("缺少签到队员，无法确认补位")

        with store.edit("duty_watch", RECEIPT_MODULE):
            receipts = store.rows(RECEIPT_MODULE)
            if receipt_no:
                receipt = next(
                    (r for r in receipts if r.get("凭条号") == receipt_no), None
                )
            elif shift_no:
                receipt = next(
                    (r for r in receipts if r.get("班号") == shift_no), None
                )
            elif duty_id is not None and team:
                try:
                    wanted_id = int(duty_id)
                except (TypeError, ValueError):
                    raise BackfillError("值班记录编号不是有效数字")
                receipt = next(
                    (r for r in receipts
                     if r.get("值班日志编号") == wanted_id
                     and r.get("替补队伍") == team),
                    None,
                )
            else:
                raise BackfillError("请提供值守凭条号或凭条上的班号")
            if receipt is None:
                raise BackfillError("没有找到对应的有效值守凭条，无法确认补位")
            if receipt.get("status") == "已签到":
                raise BackfillError(
                    f"凭条 {receipt.get('凭条号')} 已由 {receipt.get('签到队员')} 签到，不能重复签到"
                )
            if receipt.get("status") != "待签到":
                raise BackfillError("凭条已失效，无法签到")
            if shift_no and shift_no != receipt.get("班号"):
                raise BackfillError(
                    f"班号 {shift_no} 与凭条班号 {receipt.get('班号')} 不符，无法确认补位"
                )
            if team and team != receipt.get("替补队伍"):
                raise BackfillError(
                    f"该凭条属于「{receipt.get('替补队伍')}」，"
                    f"「{team}」不能领取补位"
                )
            duty = store.find("duty_watch", receipt.get("值班日志编号"))
            if duty is None:
                raise BackfillError("凭条对应的值班记录不存在或已归档")

            receipt["status"] = "已签到"
            receipt["签到队员"] = member
            receipt["签到时间"] = _now()
            receipt["pending"] = False

            # 按凭条上实际领到的班号确认补位。
            duty["值班人员"] = member
            duty["班号"] = receipt.get("班号")
            duty["替补队伍"] = receipt.get("替补队伍")
            duty["补班凭条"] = receipt.get("凭条号")
            duty["补班状态"] = "已补位"
            duty["status"] = "值班中"
            duty["pending"] = True
            return {
                "ok": True,
                "message": f"{member} 已按班号 {receipt.get('班号')} 签到，值守记录确认补位",
                "receipt": receipt,
                "entry": duty,
                "凭条号": receipt.get("凭条号"),
                "班号": receipt.get("班号"),
            }

    # ---- 内部工具 -----------------------------------------------------

    def _normalise_items(self, raw_items: Iterable[Any]) -> list[dict[str, Any]]:
        specs = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                raise BackfillError("补班项格式不正确，需要包含值班记录编号和替补队伍")
            duty_id = _pick(raw, "duty_id", "值班日志编号", "缺班编号", "id", "entry_id")
            try:
                duty_id = int(duty_id)
            except (TypeError, ValueError):
                raise BackfillError("补班项缺少有效的值班记录编号")
            declared = {}
            for canonical, names in (
                ("塔台", ("塔台编号", "tower", "watchtower")),
                ("日期", ("值班日期", "date", "duty_date")),
                ("班段", ("班次时段", "班段", "shift", "班次")),
            ):
                value = _pick(raw, *names)
                if value is not None:
                    declared[canonical] = _text(value)
            specs.append({
                "duty_id": duty_id,
                "team": _text(_pick(raw, "替补队伍", "队伍", "team", "patrol_team",
                                    "substitute_team")),
                "person": _text(_pick(raw, "替补人员", "队员", "person", "substitute",
                                      "member")),
                "declared": declared,
                "raw": raw,
            })
        return specs

    @staticmethod
    def _declared_mismatch(declared: dict[str, str], duty: dict[str, Any]) -> str:
        if not declared:
            return ""
        expected = {
            "塔台": " ".join(_text(duty.get("值守塔台")).split()),
            "日期": " ".join(_text(duty.get("值班日期")).split()),
            "班段": " ".join(_text(duty.get("班次时段")).split()),
        }
        labels = {"塔台": "塔台编号", "日期": "值班日期", "班段": "班次时段"}
        for field, value in declared.items():
            normalized = " ".join(value.split())
            if normalized != expected[field]:
                return (
                    f"补班项声明的{labels[field]}「{value}」与缺班记录的"
                    f"「{expected[field]}」不一致，不能跨塔台或跨日期错配"
                )
        return ""

    @staticmethod
    def _valid_receipt(
        receipts: Iterable[dict[str, Any]], tower: str, date: str, shift: str
    ) -> dict[str, Any] | None:
        return next(
            (
                receipt for receipt in receipts
                if receipt.get("status") in VALID_RECEIPT_STATUSES
                and _slot_of(receipt) == (tower, date, shift)
            ),
            None,
        )

    def _issue_receipt(
        self,
        receipts: list[dict[str, Any]],
        *,
        batch_no: str,
        squad: str,
        duty: dict[str, Any],
        team: str,
        person: str,
        tower: str,
        date: str,
        shift: str,
    ) -> dict[str, Any]:
        receipt_id = max((int(row.get("id", 0)) for row in receipts), default=0) + 1
        date_code = "".join(ch for ch in date if ch.isdigit()) or "00000000"
        tower_code = "".join(ch for ch in tower.upper() if ch.isalnum()) or "TOWER"
        shift_code = "".join(ch for ch in shift if ch.isdigit()) or "ALL"
        receipt = {
            "id": receipt_id,
            "凭条号": f"PZ-{date_code}-{tower_code}-{receipt_id:04d}",
            "班号": f"BB-{date_code}-{tower_code}-{shift_code}",
            "批次号": batch_no,
            "提交班组": squad,
            "值班日志编号": duty.get("id"),
            "塔台编号": duty.get("值守塔台"),
            "值班日期": duty.get("值班日期"),
            "班次时段": duty.get("班次时段"),
            "替补队伍": team,
            "替补人员": person or "待签到队员",
            "status": "待签到",
            "pending": True,
            "abnormal": False,
            "签到队员": "",
            "签到时间": "",
        }
        receipts.append(receipt)
        return receipt

    @staticmethod
    def _result(
        spec: dict[str, Any],
        state: str,
        message: str,
        *,
        duty: dict[str, Any] | None = None,
        receipt: dict[str, Any] | None = None,
        conflict_team: str = "",
        conflict_slip: str = "",
    ) -> dict[str, Any]:
        duty = duty or {}
        return {
            "值班日志编号": spec["duty_id"],
            "塔台编号": duty.get("值守塔台", spec.get("declared", {}).get("塔台", "")),
            "值班日期": duty.get("值班日期", spec.get("declared", {}).get("日期", "")),
            "班次时段": duty.get("班次时段", spec.get("declared", {}).get("班段", "")),
            "替补队伍": spec.get("team", ""),
            "替补人员": spec.get("person", ""),
            "结果": state,
            "说明": message,
            "凭条号": (receipt or {}).get("凭条号", ""),
            "班号": (receipt or {}).get("班号", ""),
            "冲突方": conflict_team,
            "冲突凭条": conflict_slip,
        }

    @staticmethod
    def _next_batch_no() -> str:
        batches = store.rows(BATCH_MODULE)
        number = max((int(row.get("id", 0)) for row in batches), default=0) + 1
        return f"BF-{number:04d}"

    def _decorate(self, batch: dict[str, Any], *, replayed: bool) -> dict[str, Any]:
        view = self.batch_view(batch["批次号"]) or {**batch, "items": []}
        view.update({
            "ok": True,
            "replayed": replayed,
            "message": (
                "该批次已提交过，按首次结果返回，未新增凭条、未改动已领塔台的队伍"
                if replayed else
                f"批量补班已提交：{batch.get('已办理数', 0)} 处办理，"
                f"{batch.get('冲突数', 0)} 处冲突"
            ),
        })
        return view


backfill_service = DutyBackfillService()
