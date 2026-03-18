---
name: subagent-watchdog
description: 巡检 subagent 生命周期事件台账，快速发现 spawned 后长期无 ended、ended 事件不完整、以及最近异常 run。适合人工排查，也可被后续 cron / heartbeat 调用。
---

# Subagent Watchdog

`subagent-watchdog` 是一个最小可用的 subagent 巡检层。

它从 JSONL **事件台账** 读取 `subagent_spawned / subagent_ended` 事件并聚合 run 生命周期，输出文本巡检结果；也支持 `--json`，方便后续调度系统直接消费。

## 能识别什么

当前至少识别这几类情况：

- `runningTooLong`
  - 有 `spawned`
  - 长时间没有 `ended`
  - 默认阈值：30 分钟

- `incomplete`
  - 只有 `spawned` 没有 `ended`
  - 只有 `ended` 没有 `spawned`
  - `spawned/ended` 数量不匹配
  - `ended` 事件缺 `endedAt/status`

- `recentAbnormal`
  - 最近的异常 / 可疑 run 列表
  - 包含：生命周期不闭合、运行过久、终态异常（如 failed/timeout/error）等

- `summary`
  - 总事件数
  - 总 run 数
  - 闭合 run 数
  - 异常 run 数
  - `runningTooLong` 数
  - `incomplete` 数
  - 终态分布
  - 事件台账解析错误数

## 最简用法

### 文本巡检

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger ./examples/sample-ledger.jsonl
```

### 指定超时阈值（例如 45 分钟）

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger ./examples/sample-ledger.jsonl --threshold-minutes 45
```

### 输出 JSON（适合 cron / heartbeat / 其他脚本）

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger ./examples/sample-ledger.jsonl --json
```

### 只看最近 20 条异常 run

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger ./examples/sample-ledger.jsonl --recent-limit 20
```

## 输出怎么看

### runningTooLong
优先看：
- `runId`
- `childSessionKey`
- `agentId`
- `label`
- `runtime`
- `started`

### incomplete
优先看 `reasons=`：
- `missingEnded`
- `missingSpawned`
- `eventCountMismatch`
- `endedEventMissingFields#N:...`

### recentAbnormal
它是最近异常 run 的集合视图，便于快速看近况。

## 提醒入口

```bash
./skills/subagent-watchdog/scripts/notify.sh \
  --check-script ./skills/subagent-watchdog/scripts/check.sh \
  --state-file ./.tmp/subagent-watchdog-alert-state.json
```

它内部会调用：

```bash
./skills/subagent-watchdog/scripts/check.sh --json
```

默认只在以下情况触发提醒：

- `summary.runningTooLong > 0`
- `summary.incomplete > 0`
- `recentAbnormal` 中出现 `failed/error/timeout`

提醒脚本只输出中文摘要，不直接发送消息，便于你接到自己的通知系统里。

## 事件台账字段

推荐字段：

- `timestamp`
- `event`
- `runId`
- `childSessionKey`
- `label`
- `agentId`
- `status`
- `startedAt`
- `endedAt`
- `summary`
- `error`

更多接入细节见：

- `docs/hook-integration.md`
- `hooks/subagent-watchdog-ledger/HOOK.md`
