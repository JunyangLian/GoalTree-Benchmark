# GoalTree Benchmark

[Paired workflow routing](ROUTING_COVERAGE.md) adds 16 evaluation scenarios for intent, review, and scoped delivery.

A reproducible benchmark for agent workflow delivery and GoalTree recovery. It focuses on changing instructions, resuming work after a user edit, preserving earlier deliverables, and meeting file-level output contracts.

## Repeated work track

Evaluate whether a workflow learned from one verified demonstration transfers to new inputs. The track starts with information extraction, file archiving and list reconciliation, including cases that should be escalated for review. It provides direct, workflow reuse and reviewer-assisted runs, plus offline controls and a Chat Completions adapter.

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
