"""值守批量补班端到端演练：队列 → 双组冲突 → 部分办理 → 重交 → 签到补位。

运行：backend/.venv/bin/python -m app.tests_duty_backfill
（在 backend 目录下，使用临时数据库，不污染 runtime/workbench.sqlite3）
"""
from __future__ import annotations

import json
import os
import tempfile

os.environ["WORKBENCH_DB"] = os.path.join(tempfile.mkdtemp(), "test.sqlite3")

from app.services.duty_backfill import DutyBackfillService  # noqa: E402
from app.store import store  # noqa: E402


def show(title, payload):
    print(f"\n=== {title} ===")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main():
    service = DutyBackfillService()
    queue = service.queue()
    assert [item["值班日志编号"] for item in queue] == [4, 5, 6, 7], queue
    slots = {(q["塔台编号"], q["值班日期"], q["班次时段"]) for q in queue}
    assert len(slots) == 4, "塔台+日期+班段必须分别核对"
    show("缺班队列", queue)

    # 另一组班长先领走北山周二晚班（日志 5）。
    other = service.submit_batch({
        "batch_no": "BF-OTHER",
        "提交班组": "北山二班",
        "items": [{"duty_id": 5, "替补队伍": "PATR-0001 北山巡护队",
                   "替补人员": "刘巡山"}],
    })
    assert other["ok"] and other["已办理数"] == 1, other

    # 本组同时提交松岭、北山、河滩三处，北山周二晚班应冲突且不覆盖先到者。
    main_batch = service.submit_batch({
        "batch_no": "BF-MAIN",
        "提交班组": "松岭一班",
        "items": [
            {"duty_id": 4, "替补队伍": "PATR-0003 松岭巡护队", "替补人员": "孙救火"},
            {"duty_id": 5, "替补队伍": "PATR-0003 松岭巡护队", "替补人员": "孙救火",
             "塔台编号": "WATC-0001", "值班日期": "2026-12-08", "班次时段": "14:00-22:00"},
            {"duty_id": 6, "替补队伍": "PATR-0003 松岭巡护队", "替补人员": "孙救火"},
        ],
    })
    assert main_batch["status"] == "部分办理", main_batch
    assert main_batch["已办理数"] == 2 and main_batch["冲突数"] == 1, main_batch
    conflict = [i for i in main_batch["items"] if i["结果"] == "冲突"][0]
    assert conflict["冲突方"] == "PATR-0001 北山巡护队", conflict
    assert conflict["冲突凭条"].startswith("PZ-"), conflict

    duty5 = store.find("duty_watch", 5)
    assert duty5["替补队伍"] == "PATR-0001 北山巡护队", "冲突不得覆盖先到队伍"
    duty4 = store.find("duty_watch", 4)
    assert duty4["替补队伍"] == "PATR-0003 松岭巡护队"
    assert duty5["status"] == "待补位" and duty4["status"] == "待补位"

    # 重交同一批次：结果不变、不新增凭条、已领塔台队伍不变。
    replay = service.submit_batch({
        "batch_no": "BF-MAIN",
        "提交班组": "松岭一班",
        "items": [{"duty_id": 4, "替补队伍": "PATR-0002 河滩巡护队"}],
    })
    assert replay["replayed"] is True, replay
    assert replay["已办理数"] == 2 and replay["冲突数"] == 1, replay
    duty4_after = store.find("duty_watch", 4)
    assert duty4_after["替补队伍"] == "PATR-0003 松岭巡护队", "重交不能改变已领塔台的队伍"
    receipt_count = len(service.list_receipts("BF-MAIN"))
    assert receipt_count == 2, receipt_count

    # 另一组重复提交同一处也只能拿到首次结果。
    again = service.submit_batch({"batch_no": "BF-OTHER", "提交班组": "北山二班",
                                  "items": [{"duty_id": 5,
                                             "替补队伍": "PATR-0002 河滩巡护队"}]})
    assert again["replayed"] is True and again["已办理数"] == 1, again
    assert store.find("duty_watch", 5)["替补队伍"] == "PATR-0001 北山巡护队"

    # 北山周三同班段没被改动（日期不同，仍可继续领取）。
    queue_now = service.queue()
    by_id = {item["值班日志编号"]: item for item in queue_now}
    assert by_id[7]["可领取"] is True and by_id[7]["补班状态"] == "未安排", by_id[7]
    assert by_id[5]["可领取"] is False, by_id[5]
    assert len([i for i in queue_now if i["塔台编号"] == "WATC-0001"]) == 2

    # 巡护队员签到：按凭条班号确认补位。
    main_view = service.batch_view("BF-MAIN")
    receipt4 = next(r for r in main_view["receipts"]
                    if r["值班日志编号"] == 4)
    other_view = service.batch_view("BF-OTHER")
    receipt5 = other_view["receipts"][0]
    check = service.check_in({"凭条号": receipt4["凭条号"], "班号": receipt4["班号"],
                              "队员": "周护松"})
    assert check["ok"] is True and check["entry"]["status"] == "值班中", check
    assert check["entry"]["值班人员"] == "周护松"
    duty4_final = store.find("duty_watch", 4)
    assert duty4_final["补班状态"] == "已补位" and duty4_final["值班人员"] == "周护松"

    # 错误班组 / 错误班号 / 重复签到都被拒绝。
    for payload, reason in [
        ({"凭条号": receipt5["凭条号"], "队员": "周护松",
         "替补队伍": "PATR-0003 松岭巡护队"}, "错队领条"),
        ({"凭条号": receipt5["凭条号"], "班号": receipt4["班号"],
         "队员": "张守山"}, "班号不符"),
        ({"凭条号": receipt4["凭条号"], "队员": "李望林"}, "重复签到"),
    ]:
        try:
            service.check_in(payload)
        except Exception as error:  # noqa: BLE001
            print(f"拒绝（{reason}）：{error}")
        else:
            raise AssertionError(f"{reason} 应被拒绝")

    # 断网后从原单重开：凭条仍在，可领取状态可判断。
    rebuilt = service.batch_view("BF-MAIN")
    assert rebuilt["receipts"][0]["凭条号"] == receipt4["凭条号"]
    assert rebuilt["items"][0]["凭条状态"] == "已签到"
    assert rebuilt["items"][1]["凭条状态"] == "无有效凭条"

    # 先到先得：北山周二晚班现在仍归另一组，本组无法再领。
    late = service.submit_batch({"batch_no": "BF-LATE", "提交班组": "松岭一班",
                                 "items": [{"duty_id": 5,
                                            "替补队伍": "PATR-0002 河滩护巡队"}]})
    assert late["冲突数"] == 1 and late["已办理数"] == 0, late
    print("\n全部场景通过")


if __name__ == "__main__":
    main()
