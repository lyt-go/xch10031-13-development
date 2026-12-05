# 林火防控指挥调度系统

瞭望员、巡护队员和指挥长共同管理森林火险监测预警和扑救调度，记录火情信息和队伍部署，核验火险等级后发布禁火令并启动扑救响应。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 瞭望塔登记 | `watchtower_reg` | 塔台档案 | 塔台编号、所在林区、经纬坐标 |
| 火险等级 | `fire_risk` | 等级评估 | 评估区域、气象因素、植被干燥度 |
| 巡护队伍 | `patrol_team` | 队伍档案 | 队伍编号、所属林区、队伍人数 |
| 值守记录 | `duty_watch` | 值班日志 | 值班人员、值守塔台、班次时段 |
| 火情报告 | `fire_report` | 火情档案 | 发现时间、火点位置、火势描述 |
| 扑救调度 | `dispatch_order` | 调度指令 | 关联火情、调度队伍、调度人数 |
| 隔离带开设 | `fireline_build` | 开设记录 | 关联火情、开设位置、隔离带宽度 |
| 装备使用 | `equipment_use` | 装备档案 | 装备名称、装备类型、存放地点 |
| 航空巡护 | `aerial_patrol` | 飞行任务 | 任务编号、巡护区域、飞行路线 |
| 禁火令发布 | `fireban_issue` | 禁火令 | 令号、发布区域、禁止行为 |
| 培训演练 | `training_exercise` | 演练记录 | 演练名称、演练类型、参与单位 |
| 气象站监测 | `weather_station` | 气象数据 | 监测站点、气温、风速 |
| 过火评估 | `burn_area` | 评估档案 | 关联火情、过火面积、林木损失 |
| 灾后恢复 | `rehab_plan` | 恢复方案 | 关联火情、恢复区域、恢复措施 |
| 宣传行动 | `propaganda_camp` | 宣传活动 | 活动主题、宣传方式、覆盖村组 |
| 违规记录 | `violate_record` | 查处档案 | 违规行为、违规地点、违规人员 |
| 志愿者队伍 | `volunteer_team` | 志愿档案 | 队伍名称、负责人、队伍人数 |
| 经费支出 | `fund_expend` | 经费台账 | 支出项目、资金来源、预算金额 |

## 值守批量补班

值守记录里的缺班（状态「缺班」）可以批量补班，入口在工作台「值班日志」页的
「批量补班」按钮，以及侧栏 `#/duty-backfill`（`frontend/src/views/DutyBackfillView.vue`）。

业务规则（实现见 `backend/app/services/duty_backfill.py`）：

- 缺班以「塔台编号 + 值班日期 + 班次时段」三元组核对；同名塔台不同日期的晚班是两处缺班，
  不会互相覆盖。提交时客户端带的核对键和缺班记录逐项比对，不一致按无效处理。
- 同一三元组同时只允许一张有效值守凭条；后到的替补组返回「冲突」，先到组的凭条和值班记录不变。
- 批次按批次号幂等：重交同一批次原样返回首次逐塔结果，不新增凭条、不改动已领塔台的队伍；
  部分办理时可按批次号查回每一处结果，再对未办理的塔台换组提交。
- 巡护队从逐塔回执领取凭条（凭条号 + 班号），队员签到后值守记录按实际领到的班号确认补位；
  错队、错班号、重复签到都会被拒绝。
- 前端把选中的缺班和批次号存本机草稿，断网后可从原批次号重开，查看哪处还能领取凭条，
  以及同塔台另一日期同班段有没有被改动。

接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/duty-backfill/queue` | 缺班队列与凭条占用 |
| POST | `/api/duty-backfill/batches` | 提交批量补班（`batch_no`、`提交班组`、`items`） |
| GET | `/api/duty-backfill/batches` | 最近批次 |
| GET | `/api/duty-backfill/batches/{批次号}` | 批次逐塔结果与凭条 |
| GET | `/api/duty-backfill/receipts` | 凭条列表（可按批次号过滤） |
| POST | `/api/duty-backfill/check-in` | 队员按凭条班号签到补位 |

端到端演练：`cd backend && .venv/bin/python -m app.tests_duty_backfill`（用临时库，不写 runtime）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
