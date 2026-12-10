# 教师规则准入证据

来源：`results/retail-workbench-p2-1796833422661/` 真实模型批次（本地原始结果不进入 Git）。
脱敏摘要见 `retail-workbench-p2-paired-summary.json`，专项诊断见 `duplicate-sku-rule-diagnostic.json`。

## 真实 6 题配对

- 教师规则与基础规则在 6 个公开 holdout 样本上均为 6/6。
- 配对使用同一输入、同一解析器、同一业务守卫和同一升级策略；逐题模型、Token 和严格通过记录在摘要中。

## 负向规则

上一轮真实冻结规则 `20d856d3…` 使用 `unique_sku_only`。

专项诊断 `duplicate_sku_explicit_line_2`：

- 输入：订单 573325 中 SKU `84968A` 有两行，单价分别为 1,275 与 1,095 便士；源记录明确指定第 2 行。
- 基础规则：选中第 2 行，退款 1,095 便士。
- 教师规则：误暂缓，行号 0，退款 0，原因 `ambiguous_order_line`。
- 结论：候选退化，宿主准入拦截，不进入可运行流程列表。

## 正向规则

`source_order_line_for_duplicate_sku`（哈希 `1f9960a4…`）在两道同 SKU 订单行题上均通过：

- 无源行号：两组都暂缓，退款 0。
- 明确第 2 行：两组都选第 2 行，生成 1,095 便士退款草案。

宿主回放、候选哈希、验收哈希和发布后运行证据见 GoalTree：

- `docs/workbench-fix-evidence.json`
- `docs/retail-workflow-fixes.md`
