# Hook 接入说明

本文档说明如何把 `subagent-watchdog` 接到你自己的事件流里。

## 目标

在以下事件发生时，向一份 JSONL **事件台账** 各追加一行：

- `subagent_spawned`
- `subagent_ended`

巡检脚本只依赖这份事件台账，不强绑定某个具体平台。

## 最低字段建议

### spawned

```json
{
  "timestamp": "2026-03-18T10:00:00Z",
  "event": "subagent_spawned",
  "runId": "run-123",
  "childSessionKey": "agent:dev:subagent:123",
  "label": "实现 PR 修复",
  "agentId": "dev",
  "status": "spawned",
  "startedAt": 1773828000000,
  "summary": "用户要求修复某个 GitHub issue"
}
```

### ended

```json
{
  "timestamp": "2026-03-18T10:05:00Z",
  "event": "subagent_ended",
  "runId": "run-123",
  "childSessionKey": "agent:dev:subagent:123",
  "label": "实现 PR 修复",
  "agentId": "dev",
  "status": "ok",
  "startedAt": 1773828000000,
  "endedAt": 1773828300000,
  "summary": "已完成修复并提交 PR",
  "error": null
}
```

## 字段说明

优先级较高的字段：

- `event`
- `runId`
- `childSessionKey`
- `startedAt`
- `endedAt`
- `status`

可选增强字段：

- `label`
- `agentId`
- `summary`
- `error`

## 接入建议

1. **优先用环境变量指定台账路径**

例如：

```bash
export SUBAGENT_WATCHDOG_LEDGER_FILE="$PWD/.tmp/subagent-watchdog.jsonl"
```

2. **一行一个 JSON 对象，不要写成数组**

这是 JSONL，不是普通 JSON。

3. **避免直接写入敏感原文**

建议对以下内容脱敏或截断：

- token
- 邮箱
- 本机私有路径
- 原始完整报错堆栈
- 真实业务数据

4. **不要把提醒状态文件也公开提交**

例如 `subagent-watchdog-alert-state.json` 应该进入 `.gitignore`。

## 最小流程

```text
事件系统 -> hook 追加事件台账 -> check.sh 巡检 -> notify.sh 判断是否提醒 -> 你的外部消息通道发送
```
