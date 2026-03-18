# openclaw-sub-agent-watchdog

一个面向 OpenClaw / 类似多 agent 编排场景的 **subagent 生命周期巡检工具**。

它的目标很简单：

1. 从 `subagent_spawned` / `subagent_ended` 事件写入 **事件台账**
2. 聚合每个 run 的生命周期
3. 快速发现：
   - 已启动但长时间未结束
   - 生命周期不完整
   - 最近失败 / 超时 / error 的 run
4. 可选做轻量提醒，减少“子任务失联但没人发现”的情况

> 这是一个最小可发布版本，重点是先把“事件台账 + 巡检 + 可选提醒”这条链路跑通。

## 仓库结构

```text
.
├── README.md
├── LICENSE
├── .gitignore
├── docs/
│   └── hook-integration.md
├── hooks/
│   └── subagent-watchdog-ledger/
│       ├── HOOK.md
│       └── handler.js
├── skills/
│   └── subagent-watchdog/
│       ├── SKILL.md
│       └── scripts/
│           ├── audit.py
│           ├── check.sh
│           ├── notify_once.py
│           └── notify.sh
└── examples/
    ├── sample-ledger.jsonl
    └── workspace-skill-wrapper/
        └── scripts/
            ├── check.sh
            └── notify.sh
```

## 适用场景

适合下面这类问题：

- 主脑拉起了很多 subagent，但没有统一观察 run 是否闭合
- 某个子任务卡住了，只看到 spawned，看不到 ended
- 某些 run 结束了，但结束事件字段残缺，不方便排查
- 想做低打扰定时巡检，而不是人工翻日志

## 能识别什么

当前最小版本默认识别：

- **runningTooLong**
  - 有 `spawned`
  - 长时间没有 `ended`
  - 默认阈值：30 分钟

- **incomplete**
  - 只有 `spawned` 没有 `ended`
  - 只有 `ended` 没有 `spawned`
  - `spawned/ended` 数量不匹配
  - `ended` 事件缺 `endedAt/status`

- **recentAbnormal**
  - 最近异常 / 可疑 run
  - 包含运行过久、生命周期不完整、失败、超时、error 等

- **summary**
  - 总事件数
  - 总 run 数
  - 闭合 run 数
  - 异常 run 数
  - 终态分布
  - 解析错误数

## 快速开始

### 1）准备一份事件台账

事件台账是 JSONL 文件，每行一个事件，例如：

```json
{"timestamp":"2026-03-18T10:00:00Z","event":"subagent_spawned","runId":"run-demo-1","childSessionKey":"agent:dev:subagent:demo-1","label":"demo","agentId":"dev","status":"spawned","startedAt":1773828000000}
{"timestamp":"2026-03-18T10:05:00Z","event":"subagent_ended","runId":"run-demo-1","childSessionKey":"agent:dev:subagent:demo-1","label":"demo","agentId":"dev","status":"ok","startedAt":1773828000000,"endedAt":1773828300000,"summary":"demo finished"}
```

仓库内有一份脱敏示例：

```bash
examples/sample-ledger.jsonl
```

### 2）执行巡检

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger ./examples/sample-ledger.jsonl
```

输出 JSON：

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger ./examples/sample-ledger.jsonl --json
```

调整“运行过久”阈值：

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger ./examples/sample-ledger.jsonl --threshold-minutes 45
```

### 3）执行轻量提醒

```bash
./skills/subagent-watchdog/scripts/notify.sh \
  --check-script ./skills/subagent-watchdog/scripts/check.sh \
  --state-file ./.tmp/subagent-watchdog-alert-state.json
```

如果当前没有异常，输出：

```text
SKIP
```

如果存在异常，输出中文摘要，可由你的 cron / 调度层继续发送到 Telegram、Discord、Slack 等。

## 如何接入 hook

见：

- `docs/hook-integration.md`
- `hooks/subagent-watchdog-ledger/HOOK.md`

仓库提供了一个最小 hook 示例：

- 监听 `subagent_spawned`
- 监听 `subagent_ended`
- 追加写入事件台账

默认通过环境变量指定台账文件：

- `SUBAGENT_WATCHDOG_LEDGER_FILE`

例如：

```bash
export SUBAGENT_WATCHDOG_LEDGER_FILE="$PWD/.tmp/subagent-watchdog.jsonl"
```

## OpenClaw 中的最小接法

如果你已经有自己的事件系统，只需要做两件事：

1. 在 spawned / ended 时各写一条 JSONL 记录
2. 定期跑：

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger /your/path/subagent-watchdog.jsonl --json
```

如果你想做低打扰提醒，再定期跑：

```bash
./skills/subagent-watchdog/scripts/notify.sh \
  --check-script ./skills/subagent-watchdog/scripts/check.sh \
  --state-file /your/path/subagent-watchdog-alert-state.json
```

## 已知限制

当前版本刻意保持最小，不做过度设计，因此有这些限制：

1. **依赖事件台账质量**
   - 如果 spawned / ended 事件本身缺字段，巡检只能尽量推断

2. **默认按 `runId` 聚合**
   - 如果没有 `runId`，会退化为 `childSessionKey`
   - 若你的系统存在更复杂的多层嵌套关系，建议自行扩展聚合键

3. **提醒层只负责判断，不负责投递**
   - `notify.sh` / `notify_once.py` 只输出消息或 `SKIP`
   - 实际发送到哪个平台，交给外部 cron / bot / workflow

4. **不是分布式追踪系统**
   - 它更像一个“轻量巡检层”，不是完整 observability 平台

## 安全与公开发布注意事项

如果你要公开这个方案，建议至少做到：

- 不公开真实事件台账内容
- 不公开个人状态文件、私有缓存、token、会话文件
- 不在文档里硬编码本机绝对路径
- 用环境变量或参数传入台账路径
- 对 `summary/error` 做脱敏截断

## License

MIT
