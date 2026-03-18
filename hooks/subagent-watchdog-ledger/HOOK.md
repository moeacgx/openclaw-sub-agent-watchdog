---
name: subagent-watchdog-ledger
description: "Append subagent lifecycle events into a JSONL ledger for watchdog auditing"
metadata:
  {
    "openclaw": {
      "emoji": "🧭",
      "events": ["subagent_spawned", "subagent_ended"]
    }
  }
---

# Subagent Watchdog Ledger Hook

这是一个最小 hook 示例：

- 监听 `subagent_spawned`
- 监听 `subagent_ended`
- 追加写入 JSONL **事件台账**

## 环境变量

- `SUBAGENT_WATCHDOG_LEDGER_FILE`
  - 必填
  - 指向你的事件台账文件路径

例如：

```bash
export SUBAGENT_WATCHDOG_LEDGER_FILE="$PWD/.tmp/subagent-watchdog.jsonl"
```

## 启用后做什么

每次子任务启动 / 结束时，都会追加一行 JSON 到事件台账，供：

```bash
./skills/subagent-watchdog/scripts/check.sh --ledger "$SUBAGENT_WATCHDOG_LEDGER_FILE"
```

后续巡检使用。

## 注意

- 本示例不会写团队记忆、不会改 agent 状态文件
- 本示例不会依赖任何本机私有目录
- 如果你要接自己的平台，请按需扩展字段，但建议保留 `runId`、`childSessionKey`、`startedAt`、`endedAt`、`status`
