# GoalTree Benchmark

**简体中文** · [English](#english)

面向 **Agent-to-Workflow 编译验证、小模型 1→N 迁移、动态目标热演化、静默错鲁棒性与 GoalTree 宿主恢复** 的可复现评测基准库。包含全盲测数据集、防作弊硬评分器、无预算上限强/弱基线适配器与完整逐题实弹证据。

---

## 核心评测入口与证据索引

| 评测轨道 / 证据 | 需要 API | 命令 / 产物说明 |
| --- | :---: | --- |
| **v2 评分器反向自检（60 题 / 全库 307 题）** | 否 | `python repeat_benchmark.py qualify --family retail_after_sales_v2 --out results/v2-qualify`（60/60，全库 307/307） |
| **评分器加固 & 多 Agent / Skill 适配器单测** | 否 | `python -m pytest -q`（17 个测试文件，0 失败） |
| **S1 静默错注入离线机制消融（N = 50）** | 否 | `python run_silent_error_ablation.py --mode offline --inject-rate 0.25`（G2 76% → G3-Full 96%, `p = 0.0020`） |
| **主实验：`retail_after_sales_v2` 50 题五臂消融（A / E / B / C / F）** | 是 | Student 0% · Skill 0% · Teacher 94% · 多 Agent 96% (`196s`) · GoalTree **96% (`1.7s`, −97.8% Token vs C, 1.16 题回本)**：[live-v2-teacher-compiled-50cases.json](docs/evidence/live-v2-teacher-compiled-50cases.json) · [冻结代码](docs/evidence/teacher-compiled-retail-v2-spec.json) · [对比 Skill](docs/evidence/teacher-synthesized-retail-v2-skill.md) |
| **跨领域零硬编码实时编译与 L3 拦截** | 是 | `corporate_expense_audit`（3/3 真实准入 + G2 `approve 600` → G3 `reject 950`）：[live-unseen-family-compilation.json](docs/evidence/live-unseen-family-compilation.json) |
| **中途换目标热演化与严格三层升级（4 阶段）** | 是 | `v1 → v2 → v3` 跨 Schema 热演化，`Student → Teacher` 纠偏 + 模糊规则 `Teacher → User` 澄清：[live-goal-change-3tier.json](docs/evidence/live-goal-change-3tier.json) |
| **预置编译流跨学生模型对照** | 是 | [Qwen2.5-7B 50 题](docs/evidence/live-v2-qwen25-7b-50cases.json) · [GLM-4-Flash 16 题](docs/evidence/live-v2-benchmark-report.json) |
| **历史 v1 12 题协议排障案例（非盲测）** | — | [修复对比报告](docs/evidence/retail-after-sales-repair.md)（严格隔离于盲测泛化成绩之外） |
| **配对路由 / 通用多阶段 / 宿主回放** | 否/选 | [ROUTING_COVERAGE.md](ROUTING_COVERAGE.md) · [WORKFLOW_TRANSFER.md](WORKFLOW_TRANSFER.md) · [REPEATABILITY.md](REPEATABILITY.md) · [RELEASE_SCOPE.md](RELEASE_SCOPE.md) |

---

## Track 1：`retail_after_sales_v2` 全量 N = 50 零代码五臂消融（vs 常规多 Agent & Skill 复用）

为彻底消除“人写业务引擎”“截断基线步数”“调参后再测”的方法论偏差，[`retail_after_sales_v2`](repeat_data/retail_after_sales_v2/build_cases_v2.py) 严格划分 **2 `teach` + 8 `dev` + 50 盲测 `holdout`**（与 v1 订单号零重叠，覆盖同 SKU 歧义、多请求混合、金额临界、边界日期与 3 道无请求负样本）。

- **Teacher**：Volcengine Ark `deepseek-v4-1-flash-261017`（仅看 `policy.txt` 与 2 题 `teach`，第 1 轮在 `dev` 真实准入 `1/8` 被拒后自动修复至 v2，**8/8 通过真实 `Qwen/Qwen2.5-7B-Instruct` 准入**，总编译+准入开销 `37,831` Token）。
- **新增两条严格非稻草人对照**：
  - **Arm C（常规 Supervisor + Worker 多 Agent，[`adapters/supervisor_worker_baseline.py`](adapters/supervisor_worker_baseline.py)）**：强模型 Supervisor 每题拆解委派给 7B Worker（配 Python REPL），审校或兜底提交；
  - **Arm E（Teacher 合成 `SKILL.md` + 7B Agent，[`adapters/skill_agent_baseline.py`](adapters/skill_agent_baseline.py)）**：Teacher 基于完全相同的 `teach + dev` 合成 6,251 字符 [SOP 手册](docs/evidence/teacher-synthesized-retail-v2-skill.md)（`13,366` Token）注入给 7B ReAct+Python。
- **公平配齐**：A / E / B / C 均使用隔离 Python REPL、5× 退避重试与无截断上限（`max_steps=15` / `sup=8, wrk=4×2`），全程 **0 API 报错**。

| 实验组（N = 50 盲测，0 行人写业务代码） | 严格通过 | 95% Wilson CI | 平均分 | 误批 | 总 Token | P50 延迟 | 配对检验（McNemar） |
| --- | :---: | :---: | ---: | ---: | ---: | ---: | --- |
| **Arm A：Student ReAct+Python**（`Qwen2.5-7B`, `max_steps=15`） | 0 / 50 (0.0%) | `[0.0%, 7.1%]` | 0.00 | 0 | 3,151,113 | 363,934 ms | 37 题耗尽 15 步 |
| **Arm E：Teacher `SKILL.md` + Student**（`Qwen2.5-7B`, `max_steps=15`） | 0 / 50 (0.0%) | `[0.0%, 7.1%]` | 0.00 | 0 | 3,939,025 | 582,067 ms | 40 题耗尽 15 步 |
| **Arm B：Teacher ReAct+Python**（`deepseek-v4-1-flash`, `max_steps=15`） | **47 / 50 (94.0%)** | `[83.8%, 97.9%]` | **98.75** | **0** | 677,244 | 17,492 ms | 强单兵上限（0 撞上限） |
| **Arm C：Supervisor + Worker 多 Agent**（Ark Sup + 7B Wrk） | **48 / 50 (96.0%)** | `[86.5%, 98.9%]` | 96.00 | **0** | 1,665,029 | 196,054 ms | 463 次调用（255 sup + 208 wrk） |
| **Arm F（G2）：GoalTree 编译流 + Qwen2.5-7B** | **48 / 50 (96.0%)** | `[86.5%, 98.9%]` | **99.25** | **0** | **35,845** | **1,734 ms** | vs E/A：`48:0` (**`p < 1e-14`**)<br>vs B：`3:2` (`p=1.00`) · vs C：`2:2` (`p=1.00`) |
| **Arm F（G3）：GoalTree 编译流 + 7B + L2/L3 审计** | **45 / 50 (90.0%)** | `[78.6%, 95.7%]` | **94.75** | 3 | **53,053** | **3,986 ms** | vs E/A：`45:0` (**`p < 1e-13`**)<br>vs C：`2:5` (`p=0.453`) |
| **S1-G2 / S1-G3：注入 25% 静默错** | 37 / 36 | `[60.5%, 84.1%]` | 85.0 / 84.2 | 5 / 7 | 35,866 / 56,425 | 1,806 / 4,630 ms | — |

- **结论与摊销回本**：
  1. **剥离代码编译的独立价值（Arm E → Arm F）**：自然语言 `SKILL.md` 并不能让 7B 小模型稳定跑通多步 ReAct+Python（Arm E `0/50`, P50 `582.1 s`）；编译为 AST 沙箱代码 + 窄槽位抽取使同款 7B 模型跃迁至 **`48/50 (96.0%)`**（`p < 1e-14`）。
  2. **对比常规多 Agent（Arm C vs Arm F）**：Supervisor+Worker 虽同达 `48/50`，但每题需耗 **33,301 Token / 196.1 s** 且成本永不摊薄；GoalTree 在同样 **96.0%** 准确率下 **运行时 Token 降低 97.8%（46.5×）**、**P50 延迟快 113×**，计入全部 `37,831` 编译+准入开销后仅 **1.16 题**即回本（vs Arm B 为 **2.95 题**回本）。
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

- **Verifier Self-Check (No API)**: `python repeat_benchmark.py qualify --family retail_after_sales_v2 --out results/v2-qualify` (`60/60`; full catalog `307/307`), plus `python -m pytest -q` (**17** test files).
- **Offline Silent-Error Ablation (N = 50, No API)**: `python run_silent_error_ablation.py --mode offline --inject-rate 0.25` (`G2 76% → G3-Full 96%`, McNemar `p = 0.0020`).
- **Headline 5-Arm Blind Holdout (`retail_after_sales_v2`, N = 50, 0 human business code)**:
  - **Teacher**: Ark `deepseek-v4-1-flash-261017` · **Student**: SiliconFlow `Qwen/Qwen2.5-7B-Instruct` · **Equalized Tools & Budget**: isolated Python REPL, 5× retry, uncapped steps, zero API errors across all 250 trials (`50 × 5`).
  - **Arm A (Student ReAct)**: `0/50 (0.0%)`, `3,151,113` tokens, P50 `363.9s` (`37` hit 15-step cap).
  - **Arm E (Teacher [`SKILL.md`](docs/evidence/teacher-synthesized-retail-v2-skill.md) + Student ReAct, [`skill_agent_baseline.py`](adapters/skill_agent_baseline.py))**: `0/50 (0.0%)`, `3,939,025` tokens (+ `13,366` synthesis), P50 `582.1s` (`40` hit 15-step cap).
  - **Arm B (Teacher ReAct)**: `47/50 (94.0%)`, `677,244` tokens, P50 `17.5s` (0 cap hits, 0 FA).
  - **Arm C (Supervisor + Worker Multi-Agent, [`supervisor_worker_baseline.py`](adapters/supervisor_worker_baseline.py))**: `48/50 (96.0%)`, `1,665,029` tokens (`463` calls: `255` sup + `208` wrk), P50 `196.1s` (0 FA).
  - **Arm F (`G2`, GoalTree Compiled + Student)**: **`48/50 (96.0%)`**, **`35,845` tokens**, P50 **`1.7s`** (0 FA) — beats Arm A & Arm E `48:0` (`p < 1e-14`), matches Arm B & Arm C (`p = 1.00`), **−97.8% tokens (46.5×) & 113× faster vs. Arm C**, **1.16-case break-even vs. Arm C** (**2.95-case vs. Arm B**) including `37,831` Phase A compile + dev admission tokens.
  - **Arm F (`G3`, + L2/L3 Audit)**: `45/50 (90.0%)` (`53,053` tokens, P50 `4.0s`, `1.17-case` break-even vs. Arm C); caught live & injected errors while surfacing 4 implicit-quantity False Overrides on `highval` cases (kept unedited per blind discipline).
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
