const fs = require('fs');
const path = require('path');

function normalizeText(value, maxChars = 320) {
  if (value == null) return undefined;
  const text = String(value).replace(/\s+/g, ' ').trim();
  if (!text) return undefined;
  if (text.length <= maxChars) return text;
  return text.slice(0, Math.max(0, maxChars - 3)) + '...';
}

function obfuscateSecrets(text) {
  if (!text) return text;
  let value = text.replace(/(password\s*[:=]\s*)(\S+)/gi, '$1***');
  value = value.replace(/(pwd\s*[:=]\s*)(\S+)/gi, '$1***');
  value = value.replace(/(token\s*[:=]\s*)(\S+)/gi, '$1***');
  value = value.replace(/(apikey\s*[:=]\s*)(\S+)/gi, '$1***');
  value = value.replace(/(api_key\s*[:=]\s*)(\S+)/gi, '$1***');
  value = value.replace(/[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/g, '***');
  return value;
}

function ensureParentDir(filePath) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
}

function appendLedger(record) {
  const ledgerFile = process.env.SUBAGENT_WATCHDOG_LEDGER_FILE;
  if (!ledgerFile) {
    throw new Error('SUBAGENT_WATCHDOG_LEDGER_FILE is required');
  }
  ensureParentDir(ledgerFile);
  fs.appendFileSync(ledgerFile, JSON.stringify(record) + '\n');
}

function resolveAgentId(event) {
  if (!event || typeof event !== 'object') return undefined;
  if (event.agentId) return event.agentId;
  const sessionKey = event.childSessionKey || event.targetSessionKey;
  if (typeof sessionKey === 'string' && sessionKey.startsWith('agent:')) {
    const parts = sessionKey.split(':');
    if (parts.length >= 2) return parts[1];
  }
  return undefined;
}

function normalizeNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

function buildSpawnRecord(event) {
  return {
    timestamp: new Date().toISOString(),
    event: 'subagent_spawned',
    runId: event?.runId,
    childSessionKey: event?.childSessionKey,
    label: normalizeText(event?.label, 160),
    agentId: resolveAgentId(event),
    status: 'spawned',
    startedAt: normalizeNumber(event?.startedAt) || Date.now(),
    summary: obfuscateSecrets(normalizeText(event?.task || event?.summary || event?.label)),
  };
}

function buildEndedRecord(event) {
  return {
    timestamp: new Date().toISOString(),
    event: 'subagent_ended',
    runId: event?.runId,
    childSessionKey: event?.targetSessionKey || event?.childSessionKey,
    label: normalizeText(event?.label, 160),
    agentId: resolveAgentId(event),
    status: normalizeText(event?.outcome?.status || event?.outcome || event?.reason || 'ended', 64),
    startedAt: normalizeNumber(event?.startedAt),
    endedAt: normalizeNumber(event?.endedAt) || Date.now(),
    summary: obfuscateSecrets(normalizeText(event?.summary || event?.result || event?.label)),
    error: obfuscateSecrets(normalizeText(event?.error, 500)),
  };
}

const handler = async (event) => {
  if (!event || typeof event !== 'object') return;

  const isSpawnedEvent = event.action === 'spawned' || (event.childSessionKey && event.agentId);
  const isEndedEvent = event.action === 'ended' || event.targetSessionKey;

  if (isSpawnedEvent) {
    appendLedger(buildSpawnRecord(event));
    return;
  }

  if (isEndedEvent) {
    appendLedger(buildEndedRecord(event));
  }
};

module.exports = handler;
module.exports.default = handler;
