# GoalTree Benchmark

[Paired workflow routing](ROUTING_COVERAGE.md) adds 16 evaluation scenarios for intent, review, and scoped delivery.

A reproducible benchmark for agent workflow delivery and GoalTree recovery. It focuses on changing instructions, resuming work after a user edit, preserving earlier deliverables, and meeting file-level output contracts.

## 作品集入口（v2 零代码编译盲测与公平对照）

| 入口 | 需要 API | 命令 / 说明 |
| --- | --- | --- |
| 全量 307 题评分器反向自检 | 否 | `python repeat_benchmark.py qualify --family retail_after_sales_v2 --out results/v2-qualify`，60/60（全库 307/307） |
| 评分器加固 & v2 适配器单测 | 否 | `python -m pytest tests/test_verifier_hardening.py tests/test_retail_v2_and_adapters.py -q` |
| S1 静默错注入离线机制消融（N=50） | 否 | `python run_silent_error_ablation.py --mode offline --inject-rate 0.25`，G2 76% → G3-Full 96%（`p = 0.0020`） |
| **全量 50 题零人写代码四臂主实验（Arm 1–4）** | 是 | Teacher 自动编译并通过 8/8 `dev` 真实准入，50 题盲测将同款 `Qwen2.5-7B` 从 `0% → 96%`（`p < 1e-14`），持平无上限 Teacher 独立跑（94%），运行时 Token −94.7%、仅 2.95 题回本：[live-v2-teacher-compiled-50cases.json](docs/evidence/live-v2-teacher-compiled-50cases.json) & [冻结编译产物](docs/evidence/teacher-compiled-retail-v2-spec.json) |
| **零硬编码全新业务族实时编译与静默错拦截** | 是 | `corporate_expense_audit`（3/3 准入 + G2 `approve 600` → G3 `reject 950`）：[live-unseen-family-compilation.json](docs/evidence/live-unseen-family-compilation.json) |
| **中途换目标热演化与严格三层升级实弹（4 阶段）** | 是 | `v1 → v2 → v3` 增量流，`Student → Teacher` 自愈纠偏 + 模糊 VIP 触发 `Teacher → User` 澄清（`student_direct_user_contacts = 0`）：[live-goal-change-3tier.json](docs/evidence/live-goal-change-3tier.json) |
| 预置编译流 50 题对照（含跨学生模型对照） | 是 | [Qwen2.5-7B 50题](docs/evidence/live-v2-qwen25-7b-50cases.json) / [GLM-4-Flash 16题](docs/evidence/live-v2-benchmark-report.json) |
| 历史 v1 12 题协议排障回归 | 是 | [修复报告](docs/evidence/retail-after-sales-repair.md)（已明确归类为回归排障集，不与盲测混算） |
| 发布范围与 Git 状态 | — | [RELEASE_SCOPE.md](RELEASE_SCOPE.md) |

## 核心主结果：`retail_after_sales_v2` 全量 50 题零人写代码四臂盲测

为消除“人写业务引擎”“限制基线预算”与“调优后再测”的方法论偏差，v2 套件严格隔离 **2 `teach` + 8 `dev` + 50 盲测 `holdout`**（与 v1 订单号零重叠，覆盖 8 类难度分层）。Volcengine Ark `deepseek-v4-1-flash-261017` 仅看 `policy.txt` 与 2 个 `teach` 示范自动编译沙箱 `pipeline.py`（第 1 轮在 8 题 `dev` 被拒 1/8 → 自动修复至 v2 → **8/8 通过真实 `Qwen/Qwen2.5-7B-Instruct` 准入**，总编译+准入开销 `37,831` Token，哈希 `d5c9141b…`），随后在 **全部 50 题盲测 `holdout`** 上完成无预算上限的四臂完整对照 + S1 静默错注入测试：

| 实验组（N = 50 盲测，0 行人写业务代码） | 严格通过 | 95% Wilson CI | 平均分 | 误批准题数 | 总 Token | P50 延迟 | 配对检验（McNemar） |
| --- | :---: | :---: | ---: | ---: | ---: | ---: | :---: |
| **Arm 1（G1）：Teacher 独立跑（ReAct+Python，`max_steps=15`，0 撞上限）** | **47 / 50 (94.0%)** | `[83.8%, 97.9%]` | **98.75** | **0** | 677,244 | 17,492 ms | 强上限基准（vs Arm 2 `p < 1e-13`） |
| **Arm 2：Student 独立跑（Qwen2.5-7B ReAct+Python，`max_steps=15`）** | 0 / 50 (0.0%) | `[0.0%, 7.1%]` | 0.00 | 0 | 3,151,113 | 363,934 ms | 小模型下界（37 题耗尽步数） |
| **Arm 3（G2）：Teacher 编译流 + Qwen2.5-7B** | **48 / 50 (96.0%)** | `[86.5%, 98.9%]` | **99.25** | **0** | **35,845 (−94.7% vs Arm 1)** | **1,734 ms (−90.1% vs Arm 1)** | vs Arm 2 `48:0` (**`p < 1e-14`**)<br>vs Arm 1 `3:2` (`p = 1.00`，统计持平) |
| **Arm 4（G3）：Teacher 编译流 + Qwen2.5-7B + L2/L3 审计** | **45 / 50 (90.0%)** | `[78.6%, 95.7%]` | **94.75** | 3 | **53,053 (−92.2% vs Arm 1)** | **3,986 ms (−77.2% vs Arm 1)** | vs Arm 2 `45:0` (**`p < 1e-13`**)<br>vs Arm 1 `1:3` (`p = 0.625`) |
| **S1-G2：注入 25% 静默错（无审计）** | 37 / 50 (74.0%) | `[60.5%, 84.1%]` | 85.00 | 5 | 35,866 | 1,806 ms | — |
| **S1-G3：注入 25% 静默错 + L2/L3 审计** | 36 / 50 (72.0%) | `[58.3%, 82.5%]` | 84.20 | 7 | 56,425 | 4,630 ms | — |

- **核心结论与摊销回本**：
  1. **小模型跃迁（Arm 2 → Arm 3）**：完全相同的 `Qwen/Qwen2.5-7B-Instruct` 独立跑 ReAct+Python（`max_steps=15`，0 次 API 报错）通过率为 **0/50 (0.0%)**（37 题耗尽 15 步，13 题提交但 JSON/业务不合规）；接入 Teacher 编译流后跃升至 **48/50 (96.0%)**（`48:0`, `p < 1e-14`），Token 压缩 **87.9×**、延迟加速 **210×**。
  2. **对齐无上限强模型（Arm 1 vs Arm 3）**：放开预算后 Teacher 独立跑达到真实强上限 **47/50 (94.0%, 0 误批, 0 撞上限)**；Arm 3 以 **48/50 (96.0%, 0 误批)** 统计持平（`p = 1.00`），同时 **Token 下降 94.7%（18.9× 压缩）**、**P50 延迟下降 90.1%（10.1× 加速）**，计入 Phase A 全部 `37,831` 编译+准入 Token 后仅需 **2.95 题**（Arm 4 为 **3.03 题**）即实现 Token 回本。
- **诚实误差剖析（False Override 发现）**：Arm 4（G3）在 `v2_hold_noisy_01` 上纠回了小模型自然错误，并在 S1 中纠回了 4 道注入静默错（含负样本幻觉退款）；但同时在 4 道未明写数量的 `highval` 题上，因轻量审计器仅获知 `source_text` 而未获知订单行 `line.quantity`，把按政策取整行数量的正确抽取误判为幻觉而改成了 `1`。该发现已原样保留在盲测证据中，不做盲测后过拟合调参。

### 历史 v1 回归集（12 题协议排障案例）

早期 v1 12 题集上的 [修复后 D 报告](docs/evidence/retail-after-sales-repair.md)（升级 `12 → 0`，Token `8,718 → 3,561 (−59.2%)`）保留作为**输出协议归一化回归排障证据**，不计入盲测泛化成绩。

## Repeated work track

Evaluate whether a workflow learned from one verified demonstration transfers to new inputs. The track starts with information extraction, file archiving and list reconciliation, including cases that should be escalated for review. It provides direct, workflow reuse and reviewer-assisted runs, plus offline controls and a Chat Completions adapter.

The v0.4 track includes shift scheduling, ticket state updates, equipment loans and workflow selection, with separate teaching, development and holdout cases. See [Workflow transfer evaluation](WORKFLOW_TRANSFER.md).

Run `python repeat_benchmark.py qualify --out results/repeat-qualification` for a no-API verifier check. See [Repeated-work benchmark](REPEATABILITY.md) for the comparison protocol and adapter commands.

## Repeated-work benchmark · 中文

这个轨道面向重复性工作。每类任务先给一个示范，通过验收后冻结流程，再用没参与流程生成的新输入测试。结果分开统计正确交付、正确升级、误放行、耗时和 Token。信息提取、文件归档与清单核对是首批场景。

## Existing workflow and host tracks

| Track | Evaluates | Evidence |
| --- | --- | --- |
| Public workflow suite | Any adapter that can receive prompts, edit a workspace and keep state between phases | External file checks, per-phase outcome, elapsed time, and token usage when available |
| GoalTree host replay | GoalTree's own approval, process recovery, concurrent host, and resume paths | Existing GoalTree scenario assertions and operation records with scripted model replies |

The first track includes **8 synthetic tasks across 4 families, with 14 phases**. Each family has one public development task and one public validation task. Both splits and their verifiers and references are published. The validation set is a fixed regression split. A claim of generalization would need separately held-out tasks.

## Quick start

Requires Python 3.10 or later. The public runner uses the standard library.

~~~sh
python benchmark.py list
python benchmark.py qualify --out results/qualification
python benchmark.py run --baseline reference --out results/reference
python benchmark.py run --baseline noop --out results/noop
python -m unittest discover -s tests -v
~~~

Qualification checks that in every phase the unchanged snapshot fails, the reference output passes, and an extra write fails. The reference control exercises multi-phase advancement. The no-op control should fail the tasks and exit with code 1. These controls measure the verifier and runner.

### Run GoalTree

Use an absolute adapter path and GoalTree checkout path because each adapter starts in the task workspace. Configure your GoalTree-compatible provider key through the standard environment variable for that provider. Set a firm provider-side spending limit as needed. The local limits are per-phase wall clock, model steps and output tokens.

~~~sh
python benchmark.py run --split dev --repeat 1 --timeout 120 --label goaltree-example --out results/goaltree-dev --adapter python /absolute/path/to/adapters/goaltree.py --goaltree /absolute/path/to/GoalTree --provider openai --model YOUR_MODEL
~~~

The adapter launches the Workbench profile headlessly and restores the task's session for each phase. Tools are restricted to local listing, reading, searching, writing and patching. The runner and adapter use synthetic workspaces. The adapter's stdout is a JSON response, and only allowlisted metadata is included in results. Provider credentials should be supplied through environment variables.

### Run another agent

Implement the small subprocess protocol in [Adapter and scoring protocol](PROTOCOL.md), then pass the adapter command after `--adapter`. Use an isolated VM or container for runners or model tools you do not trust. A fresh directory and a subprocess provide workspace separation. They give no OS-level containment on their own.

### Replay GoalTree host scenarios

~~~sh
python host_replay.py --goaltree /absolute/path/to/GoalTree --out results/goaltree-host
~~~

The replay wrapper uses a trusted checkout of [GoalTree](https://github.com/JunyangLian/GoalTree) containing `benchmarks/agent_scenarios/run_scenarios.py`. The checkout supplies the applicable scenario catalog, including any local updates. The output includes the actual checkout revision, tracked diff hash, and runner and worker hashes. This track uses scripted replies and includes real local process faults. See [first release validation](VALIDATION.md) for the suite and configuration verified here.

## Design and sources

The workflow tasks are newly written synthetic variants inspired by GoalTree's requirement-change, stale-resume and deliverable checks. They use file-level checks so other agents can run the same tasks. The host replay retains GoalTree's own process assertions.

Task inputs, controller interventions, external verification and reference outputs follow the separation used by [Harbor](https://docs.harborframework.com/tasks/overview). Phase records follow the inspectable-trial approach used by [Terminal-Bench](https://www.tbench.ai/). Requiring a changed artifact to pass an independent verifier follows the evaluation pattern in [SWE-bench](https://www.swebench.com/SWE-bench/guides/evaluation/). This repository has its own schema and scores.

## 中文

首版包含 **8 道通用工作流题**和 **GoalTree 专项回放入口**。通用题可通过适配器接入其他 Agent，按最终文件、用户编辑保留和阶段完成情况验收。GoalTree 专项沿用原题库，覆盖审批、重启、并发宿主和上下文恢复。运行 `python benchmark.py list` 查看题目，运行 `python benchmark.py qualify --out results/qualification` 检查验收器。真实模型结果和脚本化宿主回放分别报告。
