# 矿样化验封批台（oreassay）

## 领域

- **所属领域**：其它垂类行业
- **子方向**：扣湿吨账交割
- **产品名**：矿样化验封批台
- **案号**：oreassay-05
- **主链路**：化验台资源锁互斥占用

## 主链路（oreassay-05）

同一化验台同时只允一会话正式占台，两班化验员不得双占同台、跑次不得串线。

- **甲路径（整笔拒写）**：第二路占台整笔拒写，正式占台册零增并回滚；败方只留争用痕。
- **乙路径（影子升正）**：争用意图只落影子占台草案，正式占台区零改，待锁胜后原子升正。
- 并发争用占位键：`化验台占锁`；互斥败阵只记争用痕，正式册不写占台。
- 台位锁与跑次须联查影子对账互斥痕；交班附锁事件列表。

本卷只核台位锁与跑次占线，邻线叙事不入本卷。

## 业务骨架（一句话）

矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位；未封样则正式品位证与交割吨位零增；扣湿锁定后才能发运放行。

## H3 写路径备择（出题用）

1. **封样→品位证**：未封样整笔拒写正式证 vs 只落影子品位草案待封样后原子升正  
2. **扣湿→交割吨**：缺扣湿锁整笔拒写交割吨 vs 影子吨位草案  
3. **退样复检**：同事务作废正式证并开复检 vs 影子作废草案  

## 技术栈

FastAPI + Vue3 CDN SPA + SQLite，单服务 Docker 交付。

## 本地开发

```powershell
cd projects/21-oreassay
pip install -r requirements.txt
$env:PYTHONPATH="backend"
python -m uvicorn app:app --app-dir backend --reload --port 8000
```

浏览器打开 `http://127.0.0.1:12215/`。

## 测试

```powershell
cd projects/21-oreassay
$env:PYTHONPATH="backend"
python -m pytest
```

## Docker 一键起

```powershell
cd projects/21-oreassay
docker compose up -d --build
```

- 服务名：`oreassay`
- 端口：`12240:8000`
- 健康检查：`GET /api/health`

## 登录账号

| 用户 | 密码 | 角色 |
|------|------|------|
| admin | admin123 | 主任 |
| assayer | assay123 | 化验员 |
| viewer | viewer123 | 只读 |

## 后端模块

`auth`, `db`, `models`, `locks`, `policies`, `mine_svc`, `lots_svc`, `samples_svc`, `assays_svc`, `grades_svc`, `moisture_svc`, `settle_svc`, `rejects_svc`, `ship_svc`, `labs_svc`, `dashboard_svc`, `history_svc`, `audit_svc`, `stubs_svc`

## 前端视图

总览、矿山、矿批、封样、化验、品位证、扣湿、交割吨、退样复检、发运、化验台、沿革、空桩

## 主表

mines, ore_lots, sample_seals, assay_runs, grade_certs, moisture_cuts, settle_tonnes, reject_reasays, ship_releases, lab_benches, bench_occupancy_intents, audit_logs, lock_events, change_history

## 台位占锁接口

| 方法 | 路径 | 口径 |
|------|------|------|
| GET | `/api/labs/{id}/occupation` | 正式占台区 / 影子草案 / 争用痕三栏 |
| POST | `/api/labs/{id}/acquire` | 正式占台；第二路 409 整笔拒写 |
| POST | `/api/labs/{id}/acquire-intent` | 争用意图只落影子草案（202） |
| POST | `/api/labs/{id}/promote` | 锁胜后影子草案原子升正 |
| POST | `/api/labs/{id}/release` | 交班释放并附锁事件列表 |
| GET | `/api/audit/bench-reconcile` | 台位锁与跑次联查 |

## 复现夹具（三红灯）

- `tests/feat_lab_acquire_write.py` 双路都写 acquired 正式占台
- `tests/feat_lab_acquire_mirage.py` 总览把双占当齐套可用假绿
- `tests/feat_lab_acquire_race.py` 双路对打「化验台占锁」无锁双成（`race_lab_bench_acquire`）

三灯齐红后方可救绿；`python -m pytest` 默认采集 `test_*.py` 与 `feat_*.py`。

## 空桩（501）

- `satellite_grade_bridge` 卫星快检品位桥
- `customs_manifest_bridge` 海关舱单桥

## 行数自检

```powershell
python scripts/count_loc.py
```

业务源码（py+js+html+css，不含 scripts/vendor）须 ≥3000 行。