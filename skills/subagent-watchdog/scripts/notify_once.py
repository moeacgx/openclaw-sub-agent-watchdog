#!/usr/bin/env python3
import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_COOLDOWN_MINUTES = 360
FAILISH_STATUSES = {'failed', 'failure', 'error', 'timeout', 'timed_out'}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Emit a lightweight subagent-watchdog alert only when needed.')
    parser.add_argument('--check-script', required=True, help='check.sh path')
    parser.add_argument('--state-file', required=True, help='state json path for dedupe/cooldown')
    parser.add_argument('--cooldown-minutes', type=int, default=DEFAULT_COOLDOWN_MINUTES, help='minimum minutes between repeated same-fingerprint alerts')
    parser.add_argument('--ledger', required=False, help='ledger path passed through to check.sh')
    return parser.parse_args()


def run_check(check_script: Path, ledger: str | None) -> Dict[str, Any]:
    cmd = [str(check_script), '--json']
    if ledger:
        cmd.extend(['--ledger', ledger])
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f'check script failed: {check_script}')
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f'check script returned invalid json: {exc}') from exc


def normalize_status(value: Any) -> str:
    if value is None:
        return ''
    return str(value).strip().lower()


def collect_signal(report: Dict[str, Any]) -> Dict[str, Any]:
    summary = report.get('summary') or {}
    running_too_long = int(summary.get('runningTooLong') or 0)
    incomplete = int(summary.get('incomplete') or 0)
    failish_items: List[Dict[str, Any]] = []
    for item in report.get('recentAbnormal') or []:
        if normalize_status(item.get('status')) in FAILISH_STATUSES:
            failish_items.append(item)

    signal_parts = []
    if running_too_long > 0:
        signal_parts.append(f'运行过久 {running_too_long}')
    if incomplete > 0:
        signal_parts.append(f'生命周期不完整 {incomplete}')
    if failish_items:
        signal_parts.append(f'最近失败/超时 {len(failish_items)}')

    relevant_runs = []
    for item in (report.get('runningTooLong') or []):
        relevant_runs.append({'kind': 'runningTooLong', 'runId': item.get('runId'), 'childSessionKey': item.get('childSessionKey')})
    for item in (report.get('incomplete') or []):
        relevant_runs.append({'kind': 'incomplete', 'runId': item.get('runId'), 'childSessionKey': item.get('childSessionKey')})
    for item in failish_items:
        relevant_runs.append({'kind': normalize_status(item.get('status')) or 'abnormal', 'runId': item.get('runId'), 'childSessionKey': item.get('childSessionKey')})

    canonical_runs = sorted({json.dumps(item, ensure_ascii=False, sort_keys=True) for item in relevant_runs})
    fingerprint_payload = {
        'runningTooLong': running_too_long,
        'incomplete': incomplete,
        'failish': len(failish_items),
        'runs': [json.loads(item) for item in canonical_runs],
    }
    fingerprint = hashlib.sha1(json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()

    return {
        'active': bool(signal_parts),
        'parts': signal_parts,
        'fingerprint': fingerprint,
        'fingerprintPayload': fingerprint_payload,
    }


def load_state(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return {}


def save_state(path: Path, state: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def build_message(signal: Dict[str, Any]) -> str:
    return '⚠️ subagent 巡检异常：' + '，'.join(signal['parts']) + '。建议人工查看事件台账或执行 check.sh --json 复核。'


def main() -> int:
    args = parse_args()
    check_script = Path(args.check_script)
    state_file = Path(args.state_file)
    cooldown_seconds = max(0, int(args.cooldown_minutes)) * 60
    now = int(time.time())

    report = run_check(check_script, args.ledger)
    signal = collect_signal(report)
    state = load_state(state_file)

    if not signal['active']:
        save_state(state_file, {
            'active': False,
            'lastOkAt': now,
            'lastSeenAt': now,
            'cooldownMinutes': args.cooldown_minutes,
        })
        print('SKIP')
        return 0

    last_fingerprint = state.get('lastFingerprint')
    last_alert_at = int(state.get('lastAlertAt') or 0)
    fingerprint_changed = signal['fingerprint'] != last_fingerprint
    cooldown_elapsed = (now - last_alert_at) >= cooldown_seconds
    should_alert = (not state.get('active')) or fingerprint_changed or cooldown_elapsed

    next_state = {
        'active': True,
        'lastSeenAt': now,
        'lastFingerprint': signal['fingerprint'],
        'fingerprintPayload': signal['fingerprintPayload'],
        'cooldownMinutes': args.cooldown_minutes,
    }

    if should_alert:
        next_state['lastAlertAt'] = now
        save_state(state_file, next_state)
        print(build_message(signal))
        return 0

    next_state['lastAlertAt'] = last_alert_at
    save_state(state_file, next_state)
    print('SKIP')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f'subagent-watchdog 提醒执行失败：{exc}', file=sys.stderr)
        raise
