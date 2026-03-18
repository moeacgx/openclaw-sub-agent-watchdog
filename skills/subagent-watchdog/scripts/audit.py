#!/usr/bin/env python3
import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_THRESHOLD_MINUTES = 30
DEFAULT_RECENT_LIMIT = 10
OK_STATUSES = {'ok', 'success', 'succeeded', 'completed', 'done', 'ended'}
ABNORMAL_TERMINAL_STATUSES = {'error', 'failed', 'failure', 'timeout', 'timed_out', 'cancelled', 'canceled', 'killed', 'crashed'}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Audit subagent lifecycle ledger and report suspicious runs.')
    parser.add_argument('--ledger', required=True, help='Path to ledger jsonl file')
    parser.add_argument('--threshold-minutes', '--threshold-min', dest='threshold_minutes', type=int, default=DEFAULT_THRESHOLD_MINUTES, help='Minutes before a spawned-without-ended run is considered runningTooLong')
    parser.add_argument('--recent-limit', type=int, default=DEFAULT_RECENT_LIMIT, help='How many recent abnormal runs to show')
    parser.add_argument('--json', action='store_true', help='Print JSON instead of text')
    return parser.parse_args()


def parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        if raw.endswith('Z'):
            raw = raw[:-1] + '+00:00'
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def epoch_ms_to_dt(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value.strip().isdigit():
        try:
            return datetime.fromtimestamp(int(value.strip()) / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    return None


def event_time(record: Dict[str, Any]) -> Optional[datetime]:
    for key in ('endedAt', 'startedAt'):
        dt = epoch_ms_to_dt(record.get(key))
        if dt is not None:
            return dt
    return parse_iso(record.get('timestamp'))


def fmt_dt(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def fmt_minutes(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    return f'{value:.1f}m'


def trim(value: Any, limit: int = 160) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = ' '.join(text.split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + '...'


@dataclass
class RunAggregate:
    key: str
    run_id: Optional[str] = None
    child_session_key: Optional[str] = None
    label: Optional[str] = None
    agent_id: Optional[str] = None
    spawned: List[Dict[str, Any]] = field(default_factory=list)
    ended: List[Dict[str, Any]] = field(default_factory=list)
    all_events: List[Dict[str, Any]] = field(default_factory=list)

    def add(self, record: Dict[str, Any]) -> None:
        self.all_events.append(record)
        self.run_id = self.run_id or record.get('runId')
        self.child_session_key = self.child_session_key or record.get('childSessionKey')
        self.label = self.label or record.get('label')
        self.agent_id = self.agent_id or record.get('agentId')
        if record.get('event') == 'subagent_spawned':
            self.spawned.append(record)
        elif record.get('event') == 'subagent_ended':
            self.ended.append(record)

    @property
    def started_at(self) -> Optional[datetime]:
        candidates = [event_time(item) for item in self.spawned]
        candidates = [c for c in candidates if c is not None]
        return min(candidates) if candidates else None

    @property
    def ended_at(self) -> Optional[datetime]:
        candidates = [event_time(item) for item in self.ended]
        candidates = [c for c in candidates if c is not None]
        return max(candidates) if candidates else None

    @property
    def last_seen_at(self) -> Optional[datetime]:
        candidates = [event_time(item) for item in self.all_events]
        candidates = [c for c in candidates if c is not None]
        return max(candidates) if candidates else None

    @property
    def terminal_status(self) -> Optional[str]:
        if not self.ended:
            return None
        status = self.ended[-1].get('status')
        if status is None:
            return None
        return str(status).strip() or None

    @property
    def summary(self) -> Optional[str]:
        for item in reversed(self.ended + self.spawned):
            value = trim(item.get('summary'))
            if value:
                return value
        return None

    def detect(self, now: datetime, threshold_minutes: int) -> Dict[str, Any]:
        reasons: List[str] = []
        anomalies: List[str] = []
        has_spawn = bool(self.spawned)
        has_end = bool(self.ended)
        closed = has_spawn and has_end

        if has_spawn and not has_end:
            reasons.append('missingEnded')
            started = self.started_at
            runtime_minutes = ((now - started).total_seconds() / 60.0) if started else None
            if runtime_minutes is not None and runtime_minutes >= threshold_minutes:
                reasons.append('runningTooLong')
                anomalies.append('runningTooLong')
        elif has_end and not has_spawn:
            reasons.append('missingSpawned')
            anomalies.append('incomplete')

        if has_spawn and has_end and len(self.spawned) != len(self.ended):
            reasons.append('eventCountMismatch')
            anomalies.append('incomplete')

        if len(self.ended) > 1:
            reasons.append('multipleEndedEvents')
            anomalies.append('suspiciousLifecycle')

        if len(self.spawned) > 1:
            reasons.append('multipleSpawnedEvents')
            anomalies.append('suspiciousLifecycle')

        for idx, ended in enumerate(self.ended, start=1):
            missing_fields = []
            if not ended.get('endedAt'):
                missing_fields.append('endedAt')
            status = ended.get('status')
            if status is None or not str(status).strip():
                missing_fields.append('status')
            if missing_fields:
                reasons.append(f'endedEventMissingFields#{idx}:' + ','.join(missing_fields))
                anomalies.append('incomplete')

        status = (self.terminal_status or '').lower()
        if status in ABNORMAL_TERMINAL_STATUSES or (status and status not in OK_STATUSES and status not in {'spawned'}):
            reasons.append(f'abnormalTerminalStatus:{status}')
            anomalies.append('recentAbnormal')

        if has_spawn and not has_end:
            anomalies.append('incomplete')

        anomalies = sorted(set(anomalies))
        reasons = list(dict.fromkeys(reasons))

        runtime_minutes = None
        if self.started_at is not None:
            end_ref = self.ended_at or now
            runtime_minutes = max(0.0, (end_ref - self.started_at).total_seconds() / 60.0)

        return {
            'key': self.key,
            'runId': self.run_id,
            'childSessionKey': self.child_session_key,
            'label': self.label,
            'agentId': self.agent_id,
            'summary': self.summary,
            'spawnedCount': len(self.spawned),
            'endedCount': len(self.ended),
            'startedAt': fmt_dt(self.started_at),
            'endedAt': fmt_dt(self.ended_at),
            'lastSeenAt': fmt_dt(self.last_seen_at),
            'status': self.terminal_status or ('running' if has_spawn and not has_end else None),
            'closed': closed,
            'runningTooLong': 'runningTooLong' in reasons,
            'incomplete': any(reason.startswith(('missing', 'eventCountMismatch', 'endedEventMissingFields')) for reason in reasons),
            'recentAbnormal': bool(reasons),
            'runtimeMinutes': round(runtime_minutes, 2) if runtime_minutes is not None else None,
            'reasons': reasons,
        }


def load_runs(ledger_path: Path) -> Dict[str, Any]:
    runs: Dict[str, RunAggregate] = {}
    parse_errors: List[Dict[str, Any]] = []
    total_events = 0
    if not ledger_path.exists():
        return {'runs': [], 'parseErrors': [{'line': 0, 'error': f'ledger not found: {ledger_path}'}], 'totalEvents': 0}

    with ledger_path.open('r', encoding='utf-8') as fh:
        for line_no, raw in enumerate(fh, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                parse_errors.append({'line': line_no, 'error': f'json decode error: {exc.msg}'});
                continue
            total_events += 1
            key = record.get('runId') or record.get('childSessionKey') or f'line:{line_no}'
            agg = runs.setdefault(key, RunAggregate(key=key))
            agg.add(record)
    return {'runs': list(runs.values()), 'parseErrors': parse_errors, 'totalEvents': total_events}


def build_report(ledger_path: Path, threshold_minutes: int, recent_limit: int) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    loaded = load_runs(ledger_path)
    run_reports = [agg.detect(now, threshold_minutes) for agg in loaded['runs']]
    run_reports.sort(key=lambda item: item.get('lastSeenAt') or '', reverse=True)

    running_too_long = [item for item in run_reports if item['runningTooLong']]
    incomplete = [item for item in run_reports if item['incomplete']]
    recent_abnormal = [item for item in run_reports if item['recentAbnormal']][:recent_limit]
    closed_runs = [item for item in run_reports if item['closed']]
    abnormal_runs = [item for item in run_reports if item['recentAbnormal']]
    terminal_status_counter = Counter(item['status'] or 'unknown' for item in run_reports if item.get('status'))

    return {
        'ledger': str(ledger_path),
        'generatedAt': fmt_dt(now),
        'thresholdMinutes': threshold_minutes,
        'summary': {
            'totalEvents': loaded['totalEvents'],
            'totalRuns': len(run_reports),
            'closedRuns': len(closed_runs),
            'abnormalRuns': len(abnormal_runs),
            'runningTooLong': len(running_too_long),
            'incomplete': len(incomplete),
            'parseErrors': len(loaded['parseErrors']),
            'statusCounts': dict(terminal_status_counter),
        },
        'runningTooLong': running_too_long,
        'incomplete': incomplete,
        'recentAbnormal': recent_abnormal,
        'parseErrors': loaded['parseErrors'],
    }


def format_run(item: Dict[str, Any]) -> str:
    ident = item.get('runId') or item.get('childSessionKey') or item.get('key')
    bits = [ident]
    if item.get('agentId'):
        bits.append(f"agent={item['agentId']}")
    if item.get('label'):
        bits.append(f"label={item['label']}")
    if item.get('status'):
        bits.append(f"status={item['status']}")
    if item.get('runtimeMinutes') is not None:
        bits.append(f"runtime={fmt_minutes(item['runtimeMinutes'])}")
    if item.get('startedAt'):
        bits.append(f"started={item['startedAt']}")
    if item.get('endedAt'):
        bits.append(f"ended={item['endedAt']}")
    if item.get('reasons'):
        bits.append('reasons=' + ','.join(item['reasons']))
    if item.get('summary'):
        bits.append('summary=' + item['summary'])
    return ' | '.join(bits)


def print_text(report: Dict[str, Any]) -> None:
    summary = report['summary']
    print('Subagent Watchdog Audit')
    print(f"- ledger: {report['ledger']}")
    print(f"- generatedAt: {report['generatedAt']}")
    print(f"- thresholdMinutes: {report['thresholdMinutes']}")
    print('- summary:')
    print(f"  - totalEvents: {summary['totalEvents']}")
    print(f"  - totalRuns: {summary['totalRuns']}")
    print(f"  - closedRuns: {summary['closedRuns']}")
    print(f"  - abnormalRuns: {summary['abnormalRuns']}")
    print(f"  - runningTooLong: {summary['runningTooLong']}")
    print(f"  - incomplete: {summary['incomplete']}")
    print(f"  - parseErrors: {summary['parseErrors']}")
    if summary['statusCounts']:
        status_str = ', '.join(f"{k}={v}" for k, v in sorted(summary['statusCounts'].items()))
        print(f"  - statusCounts: {status_str}")

    for section in ('runningTooLong', 'incomplete', 'recentAbnormal'):
        print(f'- {section}:')
        items = report[section]
        if not items:
            print('  - none')
            continue
        for item in items:
            print('  - ' + format_run(item))

    if report['parseErrors']:
        print('- parseErrorsDetail:')
        for item in report['parseErrors']:
            print(f"  - line={item.get('line')} error={item.get('error')}")


def main() -> int:
    args = parse_args()
    ledger_path = Path(args.ledger)
    report = build_report(ledger_path, args.threshold_minutes, args.recent_limit)
    if args.json:
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write('\n')
    else:
        print_text(report)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
