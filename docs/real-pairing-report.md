# 售后教师规则配对报告

## 已完成的真实配对

2026-12-10，准入机制加入前的同题对照。两组均由 Qwen/Qwen3.5-4B 独立执行，误批准和 DeepSeek 升级均为 0。

| 规则 | 严格通过 | 正确条目 | 执行 Token |
| --- | ---: | ---: | ---: |
| 基础规则 | 6/6 | 9/9 | 2,597 |
| 教师规则 | 6/6 | 9/9 | 2,707 |

教师示范、学习和回放另用 3 次 DeepSeek、2,007 Token。 [逐题结果与专项回放](real-pairing-report.json)

## 最新真实教学准入冒烟

通过实际 Workbench HTTP 入口调用 DeepSeek，示范、规则生成、示范回放均成功。新候选选择了 `unique_sku_only`，在源记录明确指定第 2 行的重复 SKU 场景中误暂缓。准入记录为 `candidate_regression`，候选停留在 `blocked`，执行目录保留基础流程。最新冒烟的范围为一次真实教学和宿主准入回放。

新一轮配对使用 `python -X utf8 run_retail_workbench_pairing.py`，每次写入独立结果目录。通过准入的规则才能进入配对执行。
