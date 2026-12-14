# GoalTree Benchmark

**简体中文** · [English](#english)

面向 **Agent-to-Workflow 编译验证、小模型 1→N 迁移、动态目标热演化、静默错鲁棒性与 GoalTree 宿主恢复** 的可复现评测基准库。包含全盲测数据集、防作弊硬评分器、无预算上限强/弱基线适配器与完整逐题实弹证据。

---

## 核心评测入口与证据索引

| 评测轨道 / 证据 | 需要 API | 命令 / 产物说明 |
| --- | :---: | --- |
| **v2 评分器反向自检（60 题 / 全库 307 题）** | 否 | `python repeat_benchmark.py qualify --family retail_after_sales_v2 --out results/v2-qualify`（60/60，全库 307/307） |
| **评分器加固 & v2 适配器单测** | 否 | `python -m pytest -q`（16 个测试文件：75 passed, 2 skipped, 44 subtests passed） |
| **S1 静默错注入离线机制消融（N = 50）** | 否 | `python run_silent_error_ablation.py --mode offline --inject-rate 0.25`（G2 76% → G3-Full 96%, `p = 0.0020`） |
| **主实验：`retail_after_sales_v2` 50 题零代码四臂盲测** | 是 | 无上限 Teacher 94% vs Student 0% vs Teacher 编译流+Student **96%**（Token −94.7%, 2.95 题回本）：[live-v2-teacher-compiled-50cases.json](docs/evidence/live-v2-teacher-compiled-50cases.json) · [冻结产物](docs/evidence/teacher-compiled-retail-v2-spec.json) |
| **跨领域零硬编码实时编译与 L3 拦截** | 是 | `corporate_expense_audit`（3/3 真实准入 + G2 `approve 600` → G3 `reject 950`）：[live-unseen-family-compilation.json](docs/evidence/live-unseen-family-compilation.json) |
| **中途换目标热演化与严格三层升级（4 阶段）** | 是 | `v1 → v2 → v3` 跨 Schema 热演化，`Student → Teacher` 纠偏 + 模糊规则 `Teacher → User` 澄清：[live-goal-change-3tier.json](docs/evidence/live-goal-change-3tier.json) |
| **预置编译流跨学生模型对照** | 是 | [Qwen2.5-7B 50 题](docs/evidence/live-v2-qwen25-7b-50cases.json) · [GLM-4-Flash 16 题](docs/evidence/live-v2-benchmark-report.json) |
| **历史 v1 12 题协议排障案例（非盲测）** | — | [修复对比报告](docs/evidence/retail-after-sales-repair.md)（严格隔离于盲测泛化成绩之外） |
| **配对路由 / 通用多阶段 / 宿主回放** | 否/选 | [ROUTING_COVERAGE.md](ROUTING_COVERAGE.md) · [WORKFLOW_TRANSFER.md](WORKFLOW_TRANSFER.md) · [REPEATABILITY.md](REPEATABILITY.md) · [RELEASE_SCOPE.md](RELEASE_SCOPE.md) |

---

## Track 1：`retail_after_sales_v2` 全量 N = 50 零代码四臂盲测

为彻底消除“人写业务引擎”“截断基线步数”“调参后再测”的方法论偏差，[`retail_after_sales_v2`](repeat_data/retail_after_sales_v2/build_cases_v2.py) 严格划分 **2 `teach` + 8 `dev` + 50 盲测 `holdout`**（与 v1 订单号零重叠，覆盖同 SKU 歧义、多请求混合、金额临界、边界日期与 3 道无请求负样本）。

- **Teacher**：Volcengine Ark `deepseek-v4-1-flash-261017`（仅看 `policy.txt` 与 2 题 `teach`，第 1 轮在 `dev` 真实准入 `1/8` 被拒后自动修复至 v2，**8/8 通过真实 `Qwen/Qwen2.5-7B-Instruct` 准入**，总编译+准入开销 `37,831` Token）。
- **公平强/弱基线（`adapters/react_python_baseline.py`）**：赋予独立模型与编译流完全对等的**隔离 Python REPL 计算工具**、**`5×` 指数退避重试**与 **无截断 `max_steps=15`** 上限（全程 0 API 报错）。

| 实验组（N = 50 盲测，0 行人写业务代码） | 严格通过 | 95% Wilson CI | 平均分 | 误批准 | 总 Token | P50 延迟 | 配对检验（McNemar） |
| --- | :---: | :---: | ---: | ---: | ---: | ---: | --- |
| **Arm 1（G1）：Teacher 独立跑**（`ReAct+Python`, `max_steps=15`, 0 撞上限） | **47 / 50 (94.0%)** | `[83.8%, 97.9%]` | **98.75** | **0** | 677,244 | 17,492 ms | 强上限基准（vs Arm 2 `p < 1e-13`） |
| **Arm 2：Student 独立跑**（`Qwen2.5-7B ReAct+Python`, `max_steps=15`） | 0 / 50 (0.0%) | `[0.0%, 7.1%]` | 0.00 | 0 | 3,151,113 | 363,934 ms | 小模型下界（37 题耗尽步数） |
| **Arm 3（G2）：Teacher 编译流 + Qwen2.5-7B** | **48 / 50 (96.0%)** | `[86.5%, 98.9%]` | **99.25** | **0** | **35,845 (−94.7%)** | **1,734 ms (−90.1%)** | vs Arm 2：`48:0` (**`p < 1e-14`**)<br>vs Arm 1：`3:2` (`p = 1.00`，持平) |
| **Arm 4（G3）：Teacher 编译流 + Qwen2.5-7B + L2/L3 审计** | **45 / 50 (90.0%)** | `[78.6%, 95.7%]` | **94.75** | 3 | **53,053 (−92.2%)** | **3,986 ms (−77.2%)** | vs Arm 2：`45:0` (**`p < 1e-13`**)<br>vs Arm 1：`1:3` (`p = 0.625`) |
| **S1-G2：注入 25% 合法格式静默错（无审计）** | 37 / 50 (74.0%) | `[60.5%, 84.1%]` | 85.00 | 5 | 35,866 | 1,806 ms | — |
| **S1-G3：注入 25% 静默错 + L2/L3 审计** | 36 / 50 (72.0%) | `[58.3%, 82.5%]` | 84.20 | 7 | 56,425 | 4,630 ms | — |

- **结论与摊销回本**：同款 `Qwen/Qwen2.5-7B-Instruct` 独立跑为 **0%**，进入 Teacher 自动编译流后跃升至 **96.0%**（`p < 1e-14`），统计持平无上限 Teacher 上限（94.0%），同时 **Token 节省 94.7%（18.9×）**、**P50 延迟加快 90.1%（10.1×）**；计入 `37,831` 编译+准入总开销后仅 **2.95 题**（Arm 4 为 **3.03 题**）回本。
- **诚实误差剖析**：Arm 4 实时纠回了 `v2_hold_noisy_01` 与 4 题注入错，同时因轻量审计器缺少订单行 `line.quantity` 而在 4 道未明写数量的 `highval` 题上发生 False Override。证据原样保留，反向催生了 GoalTree 框架级 `audit_context` 透传能力。

---

## Track 2：跨领域零代码编译 & 4 阶段中途换 Goal 实弹

| 实验阶段（`corporate_expense_audit` · `deepseek-v4-1-flash-261017` + `Qwen/Qwen2.5-7B-Instruct`） | 核心动作与准入 | 执行层级 / 关键指标 |
| --- | --- | --- |
| **跨领域零代码编译 + L3 实弹**（[报告](docs/evidence/live-unseen-family-compilation.json)） | 编译 4,169 字符 AST 安全沙箱脚本，3/3 真小模型准入 | 注入 `950→600` 静默低报后，G2 误批准 `600` → **G3 纠偏为 `reject / 950 / exceeds_cap`** |
| **Goal 演进 Phase 1：`v1` 建流**（[报告](docs/evidence/live-goal-change-3tier.json)） | Round 1 失败自愈至 Round 2 **2/2 准入** | `batch_1` & `batch_2` 均走 **`student_autonomous`**（0 打扰用户） |
| **Goal 演进 Phase 2：`v1 → v2` 热升级** | 中途追加 `risk_tier` + `cost_center` 抽取与 `missing_cost_center` 规则，**3/3 双门禁准入** | `batch_3` 走 **`student_autonomous`**（旧规则 0 退化，0 打扰用户） |
| **Goal 演进 Phase 3：静默错兜底** | `batch_4` 注入 `950 → 600` 合法格式低报 | 触发 **`student_to_teacher`** 实时 `OVERRIDE` 为 `reject / 950`（`user_interrupts = 0`） |
| **Goal 演进 Phase 4：歧义边界 → `v3`** | 故意发送无具体限额的 VIP 需求 → 用户澄清 `VIP=1200` 后 **3/3 准入** | Teacher 拒猜保持 `v2` 在线并触发 **`teacher_to_user`**（`user_interrupts = 1`, `student_direct_user_contacts = 0`），总开销 `29,547` Token |

---

## Track 3：其余可复现轨道与快速命令

1. **评分器加固与统计规范**：[retail_scoring.py](retail_scoring.py) 严审 `set(actual) == set(wanted)` 与重复 JSON 键拒收；[material_scoring.py](material_scoring.py) 收紧归档路径与最小引用长度；[compare_repeat.py](compare_repeat.py) 计算 95% Wilson CI 与精确双边 McNemar `p` 值。
2. **Repeated-Work 全库（307 题）**：覆盖物料归档、台账、售后、排班、工单流转、设备借还与工作流选择，执行 `python repeat_benchmark.py qualify --out results/repeat-qualification` 验证全部评分器。
3. **通用工作流 & GoalTree 宿主回放**：
   ```sh
   python benchmark.py list
   python benchmark.py qualify --out results/qualification
   python benchmark.py run --baseline reference --out results/reference
   python benchmark.py run --baseline noop --out results/noop
   python host_replay.py --goaltree /absolute/path/to/GoalTree --out results/goaltree-host
   ```
   接入外部 Agent 请遵循子进程契约 [PROTOCOL.md](PROTOCOL.md)；多阶段与宿主基准设计借鉴了 [Harbor](https://docs.harborframework.com/tasks/overview)、[Terminal-Bench](https://www.tbench.ai/) 与 [SWE-bench](https://www.swebench.com/SWE-bench/guides/evaluation/) 的职责分离范式。

---

## English

[简体中文](#简体中文) · **English**

A reproducible benchmark suite for **verifiable Agent-to-Workflow compilation, small-model 1→N transfer, mid-flight goal evolution, silent-error resilience, and GoalTree host recovery**.

### Quick Navigation & Live Evidence

- **Verifier Self-Check (No API)**: `python repeat_benchmark.py qualify --family retail_after_sales_v2 --out results/v2-qualify` (`60/60`; full catalog `307/307`), plus `python -m pytest -q` (**16** test files: `75 passed, 2 skipped, 44 subtests passed`).
- **Offline Silent-Error Ablation (N = 50, No API)**: `python run_silent_error_ablation.py --mode offline --inject-rate 0.25` (`G2 76% → G3-Full 96%`, McNemar `p = 0.0020`).
- **Headline 4-Arm Blind Holdout (`retail_after_sales_v2`, N = 50, 0 human business code)**:
  - **Teacher**: Ark `deepseek-v4-1-flash-261017` · **Student**: SiliconFlow `Qwen/Qwen2.5-7B-Instruct` · **Baseline**: [`adapters/react_python_baseline.py`](adapters/react_python_baseline.py) (isolated Python REPL, 5× retry, uncapped `max_steps=15`, zero API errors).
  - **Arm 1 (`G1`, Teacher Standalone)**: `47/50 (94.0%)`, 95% CI `[83.8%, 97.9%]`, 0 FA, `677,244` tokens, P50 `17.5s` (0 `max_steps` hits).
  - **Arm 2 (Student Standalone)**: `0/50 (0.0%)`, 95% CI `[0.0%, 7.1%]`, `3,151,113` tokens, P50 `363.9s` (`37/50` hit 15-step ceiling).
  - **Arm 3 (`G2`, Teacher-Compiled + Student)**: **`48/50 (96.0%)`**, 95% CI `[86.5%, 98.9%]`, 0 FA, **`35,845` tokens (−94.7% vs Arm 1)**, P50 **`1.7s` (−90.1%)** — lifts `Qwen2.5-7B` from `0% → 96%` (`p < 1e-14`), matches uncapped Teacher (`p = 1.00`), **2.95-case amortized break-even** including `37,831` Phase A compile + 8/8 dev admission tokens.
  - **Arm 4 (`G3`, + L2/L3 Audit)**: `45/50 (90.0%)` (`53,053` tokens, P50 `4.0s`, `3.03-case` break-even); caught live & injected errors while surfacing 4 implicit-quantity False Overrides on `highval` cases (kept unedited per blind discipline).
- **Zero-Code Cross-Domain & 4-Phase Mid-Flight Goal Evolution**:
  - `corporate_expense_audit`: compiled 4,169-char AST-safe pipeline, **3/3 real `Qwen2.5-7B` admission**, L3 override `approve 600 → reject 950 / exceeds_cap` ([live-unseen-family-compilation.json](docs/evidence/live-unseen-family-compilation.json)).
  - 4-Phase `v1 → v2 → v3` evolution with strict `User ↔ Teacher Only` & `Student → Teacher → User` escalation (`29,547` total tokens, `student_direct_user_contacts = 0`, `user_interrupts = 1` on ambiguous VIP request only): [live-goal-change-3tier.json](docs/evidence/live-goal-change-3tier.json).
- **Evidence Artifacts**: [live-v2-teacher-compiled-50cases.json](docs/evidence/live-v2-teacher-compiled-50cases.json) · [teacher-compiled-retail-v2-spec.json](docs/evidence/teacher-compiled-retail-v2-spec.json) · [Qwen2.5-7B 50-case preset](docs/evidence/live-v2-qwen25-7b-50cases.json) · [GLM-4-Flash 16-case](docs/evidence/live-v2-benchmark-report.json) · [v1 repair regression (non-blind)](docs/evidence/retail-after-sales-repair.md).

### Public Workflow & Host Replay Commands

```sh
python benchmark.py list
python benchmark.py qualify --out results/qualification
python benchmark.py run --baseline reference --out results/reference
python benchmark.py run --baseline noop --out results/noop
python host_replay.py --goaltree /absolute/path/to/GoalTree --out results/goaltree-host
```

See [PROTOCOL.md](PROTOCOL.md) for custom adapter integration and [VALIDATION.md](VALIDATION.md) / [RELEASE_SCOPE.md](RELEASE_SCOPE.md) for release scope and validation history.
