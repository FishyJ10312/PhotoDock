"""Shooting-batch reconciliation reports: bounded projections of recorded facts.

A report says what PhotoDock recorded about one fixed scope (a receipt day,
one import task, or explicitly selected assets). Every archive and NAS field
is a database record, never proof that a disk is online at export time.

Content linkage uses the full SHA-256 and byte length. Receipts written by
older versions carry no content fingerprint; those are linked only by the
exact archive name and receipt time, and labelled as an inference.

The optional re-verification is a separate, bounded background job. It reads
archived originals read-only in a child process, yields to queued receipts,
can be cancelled, and never changes an asset, receipt, setting or rating.
"""
import csv
import datetime
import io
import json
import re
import threading
import time
import uuid
from pathlib import Path, PurePath

import import_ledger
import xmp_backup
from version import APP_VERSION

SCHEMA = 'photodock-batch-report-v1'
MANIFEST_SCHEMA = 1
MAX_ROWS = 20000
MAX_SELECTED = 5000
MAX_MANIFEST = 20000
MAX_LIST = 200          # names listed per reconciliation finding in summaries
VERIFY_TIMEOUT = 1800   # seconds for one archived original
RECEIVE_YIELD = 10      # seconds a check waits for queued receipts first
HEX32 = re.compile(r'[0-9a-f]{32}')
SHA256 = re.compile(r'[0-9a-f]{64}')
DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
CONTROL = re.compile('[\x00-\x1f\x7f\u0085  ]')
FORMULA_START = tuple('=+-@\t\r') + tuple('＝＋－＠')

STATUS_LABELS = {
    'archived': '已归档',
    'duplicate': '内容已存在，未重复归档',
    'pending': '等待归档',
    'failed': '需重试',
    'excluded': '未选入本次导入',
    'missing_record': '照片库中没有此资产记录',
}
NAS_LABELS = {
    'disabled': '未设置 NAS',
    'pending': '等待复制',
    'done': '已复制并完整校验（记录）',
    'error': '复制失败',
}
XMP_LABELS = {
    'unsupported': '不适用',
    'disabled': '未设置 NAS',
    'pending': '等待复制或核对',
    'done': '已备份（记录）',
    'error': '备份失败',
}
LINK_LABELS = {
    'content': '完整 SHA-256 与大小',
    'name_time': '旧记录：按归档文件名与接收时间推断',
    'none': '无法关联',
}
CHECK_LABELS = {
    'verified': '一致：大小与完整 SHA-256 均匹配',
    'size_mismatch': '不一致：大小与记录不同',
    'content_mismatch': '不一致：内容 SHA-256 与记录不同',
    'unreadable': '无法读取：磁盘离线、文件已移动或不在当前原片目录',
    'record_changed': '核验期间记录已变化，未判定',
}
CLASS_LABELS = {'match': '与拍摄日期和类型一致', 'differs': '与拍摄日期或类型分类不同', 'unknown': '日期未知，无法判断'}
SOURCE_LABELS = {'card': '拷卡导入', 'sony': '索尼 SDK 导入'}

COLUMNS = [
    ('row', '序号'),
    ('source_method', '来源方式'),
    ('original_name', '原始文件名'),
    ('source_ref', '来源记录编号'),
    ('status', '状态代码'),
    ('status_label', '状态'),
    ('error', '错误信息'),
    ('declared_bytes', '来源大小(字节)'),
    ('sha256', '完整SHA-256'),
    ('link_basis', '归档关联依据'),
    ('archive_name', '归档文件名'),
    ('archive_path', '归档路径(记录)'),
    ('archive_bytes', '归档大小(字节)'),
    ('asset_id', '资产编号'),
    ('media_kind', '类型'),
    ('captured', '拍摄时间'),
    ('captured_date', '拍摄日期'),
    ('received', '接收时间'),
    ('received_date', '接收日期'),
    ('classification', '归档分类核对'),
    ('nas_original', 'NAS原片(记录)'),
    ('nas_original_path', 'NAS原片路径(记录)'),
    ('nas_original_error', 'NAS原片错误'),
    ('xmp_backup', 'XMP副本(记录)'),
    ('xmp_sha256', 'XMP内容SHA-256'),
    ('xmp_adjacent_path', 'NAS相邻XMP路径'),
    ('xmp_history_path', 'XMP历史版本路径'),
    ('xmp_message', 'XMP说明'),
    ('xmp_checked_at', 'XMP核对时间'),
    ('raw_verified_at', 'NAS RAW完整校验时间'),
    ('reverify', '重新核验结果'),
    ('reverify_at', '重新核验时间'),
    ('next_step', '建议下一步'),
]
COLUMN_KEYS = [key for key, _ in COLUMNS]

EVIDENCE = ('本报告列出 Photo Quay 数据库中的记录：归档、NAS 与 XMP 状态是记录时的核对结果，'
            '不代表导出此刻磁盘或 NAS 在线。只有“重新核验”一列是本次实际读取原片得到的结果。')


def initialize(db):
    """Additive schema only; existing receipt and asset rows are untouched."""
    db.execute('''CREATE TABLE IF NOT EXISTS receipt_links (
      receipt_id TEXT PRIMARY KEY, sha TEXT NOT NULL DEFAULT '',
      bytes INTEGER, asset_id TEXT NOT NULL DEFAULT '')''')
    db.execute('''CREATE TABLE IF NOT EXISTS batch_check_jobs (
      id TEXT PRIMARY KEY, scope TEXT NOT NULL, status TEXT NOT NULL,
      total INTEGER NOT NULL DEFAULT 0, checked INTEGER NOT NULL DEFAULT 0,
      created TEXT NOT NULL, finished TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '')''')
    db.execute('''CREATE TABLE IF NOT EXISTS batch_checks (
      job_id TEXT NOT NULL, asset_id TEXT NOT NULL, path TEXT NOT NULL,
      expected_bytes INTEGER, expected_sha TEXT NOT NULL, result TEXT NOT NULL,
      actual_bytes INTEGER, actual_sha TEXT, checked_at TEXT NOT NULL,
      PRIMARY KEY(job_id, asset_id))''')
    db.execute("UPDATE batch_check_jobs SET status='interrupted',error='应用上次退出时核验中断，可重新开始；原片未改动' "
               "WHERE status IN ('running','cancelling')")


def record_receipt(lib, rid, sha, size, asset_id=''):
    """Persist the receipt's content identity; failure never loses the file."""
    lib.execute('''INSERT INTO receipt_links(receipt_id,sha,bytes,asset_id) VALUES(?,?,?,?)
        ON CONFLICT(receipt_id) DO UPDATE SET sha=excluded.sha,bytes=excluded.bytes,
        asset_id=CASE WHEN excluded.asset_id!='' THEN excluded.asset_id ELSE receipt_links.asset_id END''',
                (rid, sha, size, asset_id))


# ---------------------------------------------------------------- requests

def _day(value, message='接收日期无效'):
    if not isinstance(value, str) or not DAY.fullmatch(value):
        raise ValueError(message)
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        raise ValueError(message) from None
    return value


def _cursor(value):
    if value is None:
        return None
    if not isinstance(value, str) or re.fullmatch(r'0|[1-9][0-9]{0,18}', value) is None or int(value) > 9223372036854775807:
        raise ValueError('报告范围位置无效，请重新生成报告')
    return int(value)


def parse_scope(request):
    if not isinstance(request, dict):
        raise ValueError('报告范围无效')
    scope = request.get('scope')
    if scope == 'receipt_day':
        return {'scope': scope, 'day': _day(request.get('day')), 'upper': _cursor(request.get('upper'))}
    if scope == 'import_task':
        task = request.get('task_id')
        if not isinstance(task, str) or not HEX32.fullmatch(task):
            raise ValueError('导入任务编号无效')
        return {'scope': scope, 'task_id': task}
    if scope == 'assets':
        ids = request.get('ids')
        if (not isinstance(ids, list) or not 1 <= len(ids) <= MAX_SELECTED
                or any(not isinstance(i, str) or not HEX32.fullmatch(i) for i in ids)):
            raise ValueError('请选择 1 至 %d 个照片库文件' % MAX_SELECTED)
        if len(set(ids)) != len(ids):
            raise ValueError('选中的文件重复，请刷新后重试')
        return {'scope': scope, 'ids': list(ids)}
    raise ValueError('请选择接收日期、导入任务或选中的文件')


def parse_manifest(value):
    """Schema-1 source manifest (packaging/verify_capture_batch.py capture)."""
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('schema') != MANIFEST_SCHEMA or not isinstance(value.get('files'), list):
        raise ValueError('源卡清单格式无效：需要 verify_capture_batch.py 生成的 schema 1 清单')
    files = value['files']
    if not 1 <= len(files) <= MAX_MANIFEST:
        raise ValueError('源卡清单需包含 1 至 %d 个文件' % MAX_MANIFEST)
    result, seen = [], set()
    for row in files:
        if not isinstance(row, dict):
            raise ValueError('源卡清单条目无效')
        source, size, sha = row.get('source'), row.get('bytes'), row.get('sha256')
        if not isinstance(source, str) or not source or len(source) > 1024 or CONTROL.search(source):
            raise ValueError('源卡清单文件名无效')
        if type(size) is not int or not 0 < size <= 1 << 50:
            raise ValueError('源卡清单大小无效：' + source)
        if not isinstance(sha, str) or not SHA256.fullmatch(sha):
            raise ValueError('源卡清单 SHA-256 无效：' + source)
        if source in seen:
            raise ValueError('源卡清单文件重复：' + source)
        seen.add(source)
        group = row.get('group')
        if group not in (None, 'Photos', 'Videos'):
            raise ValueError('源卡清单分类无效：' + source)
        day = row.get('day')
        if day is not None:
            _day(day, '源卡清单日期无效：' + source)
        result.append({'source': source, 'bytes': size, 'sha256': sha, 'group': group, 'day': day})
    return result


# ---------------------------------------------------------------- collection

def _assets_by(lib, column, values):
    found = {}
    values = [v for v in dict.fromkeys(values) if v]
    for start in range(0, len(values), 500):
        chunk = values[start:start + 500]
        for row in lib.rows('SELECT * FROM assets WHERE ' + column + ' IN (' + ','.join('?' * len(chunk)) + ')', chunk):
            found[row[column]] = row
    return found


def _metadata_captured(text):
    try:
        value = json.loads(text or '{}').get('captured')
    except (ValueError, AttributeError):
        return ''
    return value if isinstance(value, str) and len(value) <= 80 else ''


def _receipt_rows(lib, spec):
    with lib.lock:
        upper = spec['upper']
        if upper is None:
            upper = lib.db.execute('SELECT coalesce(max(rowid),0) FROM receipts').fetchone()[0]
        rows = lib.rows('''SELECT r.rowid AS cursor,r.id,r.name,r.source,r.status,r.error,r.created,r.metadata,
              l.sha AS link_sha,l.bytes AS link_bytes,l.asset_id AS link_asset
            FROM receipts AS r LEFT JOIN receipt_links AS l ON l.receipt_id=r.id
            WHERE substr(r.created,1,10)=? AND r.rowid<=? ORDER BY r.rowid LIMIT ?''',
                        (spec['day'], upper, MAX_ROWS + 1))
    if len(rows) > MAX_ROWS:
        raise ValueError('这一天超过 %d 条接收记录，请按导入任务或选中文件分别导出' % MAX_ROWS)
    by_id = _assets_by(lib, 'id', [r['link_asset'] for r in rows if r['link_asset']])
    by_sha = _assets_by(lib, 'sha', [r['link_sha'] for r in rows if r['link_sha']])
    legacy = {}
    unlinked = [r for r in rows if r['status'] == 'done' and not r['link_sha']]
    for start in range(0, len(unlinked), 400):
        chunk = unlinked[start:start + 400]
        clause = ' OR '.join('(name=? AND created=?)' for _ in chunk)
        args = [value for r in chunk for value in (r['name'], r['created'])]
        for asset in lib.rows('SELECT * FROM assets WHERE ' + clause, args):
            legacy.setdefault((asset['name'], asset['created']), []).append(asset)
    result = []
    for r in rows:
        status = {'done': 'archived', 'duplicate': 'duplicate', 'error': 'failed'}.get(r['status'], 'pending')
        asset, basis = None, 'none'
        if status in ('archived', 'duplicate') and r['link_sha']:
            candidate = by_id.get(r['link_asset']) or by_sha.get(r['link_sha'])
            if candidate and candidate['sha'] == r['link_sha'] and candidate['bytes'] == r['link_bytes']:
                asset, basis = candidate, 'content'
        elif status == 'archived':
            matches = legacy.get((r['name'], r['created']), [])
            if len(matches) == 1:
                asset, basis = matches[0], 'name_time'
        result.append(dict(
            source_method=r['source'] or '', original_name=r['name'] or '', source_ref=r['id'],
            status=status, error=r['error'] or '',
            declared_bytes=r['link_bytes'], sha256=r['link_sha'] or (asset['sha'] if asset else ''),
            received=r['created'] or '', captured_hint=_metadata_captured(r['metadata']),
            asset=asset, link_basis=basis, failure_origin='receipt'))
    return result, {'upper': str(upper)}


def _entry(text):
    try:
        entry = json.loads(text or '{}')
    except ValueError:
        entry = {}
    if not isinstance(entry, dict):
        entry = {}
    def field(name, limit=1024):
        value = entry.get(name)
        return value[:limit] if isinstance(value, str) else ''
    size = entry.get('bytes')
    return {'name': field('name'), 'kind': field('kind', 32), 'captured': field('captured', 128),
            'bytes': size if type(size) is int and size >= 0 else None}


def _task_rows(lib, spec):
    if not lib.rows("SELECT name FROM sqlite_master WHERE type='table' AND name='import_items'"):
        raise ValueError('导入任务不存在，请刷新任务列表')
    tasks = import_ledger.tasks(lib, spec['task_id'])
    if not tasks:
        raise ValueError('导入任务不存在，请刷新任务列表')
    task = tasks[0]
    rows = lib.rows('''SELECT i.rowid AS cursor,i.source_key,i.entry,i.status,i.receipt_id,i.sha,i.error,
          r.status AS receipt_status,r.error AS receipt_error,r.created AS receipt_created
        FROM import_items AS i LEFT JOIN receipts AS r ON r.id=i.receipt_id
        WHERE i.task_id=? ORDER BY i.rowid LIMIT ?''', (spec['task_id'], MAX_ROWS + 1))
    if len(rows) > MAX_ROWS:
        raise ValueError('这项导入任务超过 %d 条记录，暂不能导出一份报告' % MAX_ROWS)
    valid = [r['sha'] for r in rows if isinstance(r['sha'], str) and SHA256.fullmatch(r['sha'])]
    by_sha = _assets_by(lib, 'sha', valid)
    method = SOURCE_LABELS.get(task['backend'], task['backend'] or '导入')
    result = []
    for r in rows:
        entry = _entry(r['entry'])
        state = r['status']
        if state in ('done', 'duplicate'):
            status = 'archived' if state == 'done' else 'duplicate'
        elif state == 'excluded':
            status = 'excluded'
        elif state == 'error' or (state == 'archiving' and r['receipt_status'] == 'error'):
            status = 'failed'
        else:
            status = 'pending'
        asset = None
        sha = r['sha'] if isinstance(r['sha'], str) and SHA256.fullmatch(r['sha']) else ''
        if status in ('archived', 'duplicate') and sha:
            candidate = by_sha.get(sha)
            # Same rule as the ledger page: completed, well-formed, equal bytes.
            if candidate and entry['bytes'] and candidate['bytes'] == entry['bytes']:
                asset = candidate
        error = r['error'] or (r['receipt_error'] if status == 'failed' else '') or ''
        result.append(dict(
            source_method=method, original_name=entry['name'], source_ref=r['source_key'] or '',
            status=status, error=error, declared_bytes=entry['bytes'], sha256=sha,
            received=r['receipt_created'] or '', captured_hint=entry['captured'],
            asset=asset, link_basis='content' if asset else 'none', failure_origin='import'))
    meta = {'task': {k: task[k] for k in ('id', 'backend', 'source', 'status', 'created', 'destination',
                                          'scope', 'day', 'media', 'selection_mode', 'excluded_count')}}
    return result, meta


def _selected_rows(lib, spec):
    by_id = _assets_by(lib, 'id', spec['ids'])
    result = []
    for aid in spec['ids']:
        asset = by_id.get(aid)
        result.append(dict(
            source_method=(asset['source'] if asset else '') or '', original_name=asset['name'] if asset else '',
            source_ref=aid, status='archived' if asset else 'missing_record', error='',
            declared_bytes=asset['bytes'] if asset else None, sha256=asset['sha'] if asset else '',
            received=asset['created'] if asset else '', captured_hint='',
            asset=asset, link_basis='content' if asset else 'none', failure_origin='asset'))
    return result, {}


# ---------------------------------------------------------------- projection

def _date(value):
    if isinstance(value, str) and len(value) >= 10 and DAY.fullmatch(value[:10]):
        try:
            datetime.date.fromisoformat(value[:10])
            return value[:10]
        except ValueError:
            pass
    return ''


def classify(asset):
    """Compare the recorded archive folder with the import layout rules."""
    day = _date(asset.get('captured') or asset.get('created') or '')
    if not day:
        return 'unknown'
    group = asset.get('archive_group') or ''
    if group and group != ('Videos' if asset.get('kind') == 'video' else 'Photos'):
        return 'differs'
    expected = [day[:4], day] + ([group] if group else [])
    parts = PurePath(asset.get('path') or '').parts
    actual = list(parts[-1 - len(expected):-1]) if len(parts) > len(expected) else []
    return 'match' if actual == expected else 'differs'


def _iso(timestamp):
    if not timestamp:
        return ''
    return datetime.datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec='seconds')


def _next_step(row):
    status = row['status']
    if status == 'failed':
        if row['failure_origin'] == 'import':
            return '在“拷卡导入”中继续或重试这项任务；源卡文件保持只读未改动'
        return '在“无线收件箱”点重试；完整上传文件仍保留在暂存区'
    if status == 'pending':
        return '仍在处理，完成后重新导出报告'
    if status == 'missing_record':
        return '资产记录已不在照片库，请确认是否选错'
    if status == 'excluded':
        return ''
    check = row.get('reverify')
    if check in ('size_mismatch', 'content_mismatch'):
        return '归档原片与记录不一致：保留源卡，不要格式化；从源卡重新导入这一文件'
    if check == 'unreadable':
        return '连接原片磁盘或用“重新关联原片”找回后再核验'
    if row['link_basis'] == 'none':
        return '旧版本收件记录无法关联归档，请在照片库按文件名核对'
    if row['nas_original'] == 'error':
        return '检查 NAS 已在 Finder 挂载且可写，然后在收件箱点重试'
    if row['nas_original'] == 'pending':
        return '等待 NAS 副本完成后重新导出'
    if row['xmp_backup'] == 'error':
        return 'XMP 副本未完成：' + (row['xmp_message'] or '请检查 NAS 后重试')
    if row['classification'] == 'differs':
        return '核对归档位置；若是手动重新关联到的位置可忽略'
    return ''


def _project(lib, raw, checks):
    rows = []
    for index, item in enumerate(raw, 1):
        asset = item['asset']
        row = {key: '' for key in COLUMN_KEYS}
        row.update(row=index, source_method=item['source_method'], original_name=item['original_name'],
                   source_ref=item['source_ref'], status=item['status'],
                   status_label=STATUS_LABELS[item['status']], error=item['error'],
                   declared_bytes=item['declared_bytes'], sha256=item['sha256'],
                   link_basis=item['link_basis'], received=item['received'],
                   received_date=_date(item['received']), failure_origin=item['failure_origin'],
                   archive_bytes=None)
        captured = item['captured_hint']
        if asset:
            captured = asset['captured'] or captured
            row.update(archive_name=PurePath(asset['path'] or '').name, archive_path=asset['path'] or '',
                       archive_bytes=asset['bytes'], asset_id=asset['id'], media_kind=asset['kind'] or '',
                       classification=classify(asset), nas_original=asset['backup'] or '',
                       nas_original_path=asset['backup_path'] or '',
                       nas_original_error=asset['error'] if asset['backup'] == 'error' else '')
            xmp = xmp_backup.status(lib, asset)
            row.update(xmp_backup=xmp.get('status', ''), xmp_sha256=xmp.get('source_sha', ''),
                       xmp_adjacent_path=xmp.get('adjacent_path', ''),
                       xmp_history_path=xmp.get('snapshot_path', ''), xmp_message=xmp.get('message', ''),
                       xmp_checked_at=_iso(xmp.get('checked_at')), raw_verified_at=_iso(xmp.get('raw_verified_at')))
            check = checks.get(asset['id'])
            if check:
                result = check['result']
                if check['path'] != asset['path'] or check['expected_sha'] != asset['sha']:
                    result = 'record_changed'
                row.update(reverify=result, reverify_at=check['checked_at'])
        row.update(captured=captured, captured_date=_date(captured))
        row['next_step'] = _next_step(row)
        rows.append(row)
    return rows


def _names(rows, limit=MAX_LIST):
    return [r['original_name'] or r['archive_name'] or r['source_ref'] for r in rows][:limit]


def _content_key(row):
    size = row['archive_bytes'] if row['archive_bytes'] is not None else row['declared_bytes']
    return (size, row['sha256']) if row['sha256'] and size else None


def _reconcile(spec, rows, manifest):
    completed = [r for r in rows if r['status'] in ('archived', 'duplicate')]
    misclassified = [r for r in completed if r['classification'] == 'differs']
    result = {'misclassified': len(misclassified), 'misclassified_files': _names(misclassified)}
    if manifest is not None:
        expected = {}
        for entry in manifest:
            expected.setdefault((entry['bytes'], entry['sha256']), []).append(entry)
        archived = {}
        for r in completed:
            key = _content_key(r)
            if key and r['asset_id']:
                archived.setdefault(key, []).append(r)
        missing = [e for key, entries in expected.items() if key not in archived for e in entries]
        extra = [r for key, group in archived.items() if key not in expected for r in group]
        duplicate_sources = [[e['source'] for e in entries] for entries in expected.values() if len(entries) > 1]
        misplaced = []
        for key, entries in expected.items():
            for r in archived.get(key, []):
                folder = PurePath(r['archive_path']).parent
                for e in entries:
                    day_folder = folder.parent.name if e['group'] else folder.name
                    if (e['group'] and folder.name != e['group']) or (e['day'] and day_folder != e['day']):
                        misplaced.append(r['archive_path'])
                        break
        result.update(
            basis='source_manifest',
            statement='按源卡清单的大小与完整 SHA-256 对账；同内容只归档一份，清单内重复内容单列。',
            manifest_files=len(manifest), unique_contents=len(expected),
            matched_contents=sum(1 for key in expected if key in archived),
            missing=len(missing), missing_files=[e['source'] for e in missing][:MAX_LIST],
            extra=len(extra), extra_files=_names(extra),
            duplicate_sources=len(duplicate_sources), duplicate_source_files=duplicate_sources[:MAX_LIST],
            misplaced=len(misplaced), misplaced_files=sorted(set(misplaced))[:MAX_LIST],
            passed=not (missing or misplaced))
        return result
    if spec['scope'] == 'import_task':
        selected = [r for r in rows if r['status'] != 'excluded']
        unfinished = [r for r in selected if r['status'] in ('pending', 'failed')]
        by_sha = {}
        for r in completed:
            if r['sha256']:
                by_sha.setdefault(r['sha256'], []).append(r)
        duplicate_sources = [_names(group) for group in by_sha.values() if len(group) > 1]
        result.update(
            basis='import_ledger',
            statement='按本次导入任务开始时固定的源卡清单对账；每个文件在归档时已核对大小与完整 SHA-256。'
                      '未选入本次导入的文件不计为缺失。',
            selected_files=len(selected), completed_files=len(completed),
            missing=len(unfinished), missing_files=_names(unfinished),
            failed=sum(r['status'] == 'failed' for r in selected),
            excluded=sum(r['status'] == 'excluded' for r in rows),
            extra=0, extra_files=[],
            duplicate_sources=len(duplicate_sources), duplicate_source_files=duplicate_sources[:MAX_LIST],
            passed=not unfinished and not misclassified)
        return result
    # Without a source list nothing proves a whole card arrived. Never claim 0 missing.
    result.update(
        basis='received_only',
        statement='只有接收记录：仅说明已收到的范围，不证明整张卡已收齐。缺失数量未知；'
                  '如需对账，请载入 verify_capture_batch.py 生成的源卡清单。',
        missing=None, missing_files=None, extra=None, extra_files=None,
        duplicate_sources=None, duplicate_source_files=None, passed=None)
    return result


def _summary(rows):
    count = lambda field, value: sum(1 for r in rows if r[field] == value)
    archived = list({r['asset_id']: r for r in rows if r['asset_id']}.values())
    return {
        'rows': len(rows),
        'archived': count('status', 'archived'), 'duplicate': count('status', 'duplicate'),
        'pending': count('status', 'pending'), 'failed': count('status', 'failed'),
        'excluded': count('status', 'excluded'), 'missing_record': count('status', 'missing_record'),
        'unlinked': sum(1 for r in rows if r['status'] in ('archived', 'duplicate') and not r['asset_id']),
        'inferred_links': count('link_basis', 'name_time'),
        'unique_assets': len(archived),
        'archived_bytes': sum(r['archive_bytes'] or 0 for r in archived),
        'nas': {k: sum(1 for r in archived if r['nas_original'] == k) for k in NAS_LABELS},
        'xmp': {k: sum(1 for r in archived if r['xmp_backup'] == k) for k in XMP_LABELS},
        'reverify': {k: sum(1 for r in archived if r['reverify'] == k) for k in CHECK_LABELS},
        'needs_action': sum(1 for r in rows if r['next_step']),
    }


def _checks(lib, job_id):
    if job_id is None:
        return None, {}
    if not isinstance(job_id, str) or not HEX32.fullmatch(job_id):
        raise ValueError('核验任务编号无效')
    jobs = lib.rows('SELECT * FROM batch_check_jobs WHERE id=?', (job_id,))
    if not jobs:
        raise ValueError('核验任务不存在，请重新开始核验')
    checks = {r['asset_id']: r for r in lib.rows('SELECT * FROM batch_checks WHERE job_id=?', (job_id,))}
    job = jobs[0]
    counts = {}
    for check in checks.values():
        counts[check['result']] = counts.get(check['result'], 0) + 1
    return {'id': job['id'], 'status': job['status'], 'total': job['total'], 'checked': job['checked'],
            'created': job['created'], 'finished': job['finished'], 'error': job['error'], 'counts': counts}, checks


def build(lib, request):
    if not isinstance(request, dict) or set(request) - {'scope', 'day', 'upper', 'task_id', 'ids', 'manifest', 'verification', 'format'}:
        raise ValueError('报告参数无效')
    spec = parse_scope(request)
    manifest = parse_manifest(request.get('manifest'))
    with import_ledger.snapshot(lib):
        collect = {'receipt_day': _receipt_rows, 'import_task': _task_rows, 'assets': _selected_rows}[spec['scope']]
        raw, meta = collect(lib, spec)
        verification, checks = _checks(lib, request.get('verification'))
        settings = {'library': lib.config.get('library', ''), 'nas': lib.config.get('nas', '')}
        rows = _project(lib, raw, checks)
    upper = meta.pop('upper', None)
    scope = {k: v for k, v in spec.items() if v is not None}
    if upper is not None:
        scope['upper'] = upper
    return {
        'schema': SCHEMA, 'app_version': APP_VERSION,
        'generated_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'scope': scope, 'scope_label': scope_label(scope, meta),
        'date_basis': {'received_date': '文件被 Photo Quay 接收的日期', 'captured_date': '相机记录的拍摄日期（未知时留空，不以今天代替）'},
        'evidence': EVIDENCE, 'storage': settings, **meta,
        'summary': _summary(rows), 'reconciliation': _reconcile(spec, rows, manifest),
        'verification': verification,
        'columns': [{'key': k, 'label': label} for k, label in COLUMNS],
        'rows': [{k: r[k] for k in COLUMN_KEYS} for r in rows],
    }


def scope_label(scope, meta):
    if scope['scope'] == 'receipt_day':
        return '接收日期 ' + scope['day']
    if scope['scope'] == 'import_task':
        task = meta.get('task', {})
        return '导入任务 ' + (task.get('created') or '')[:16].replace('T', ' ') + ' · ' + SOURCE_LABELS.get(task.get('backend'), '导入')
    return '选中的 %d 个文件' % len(scope['ids'])


# ---------------------------------------------------------------- export

def safe_cell(value):
    """Spreadsheet-safe text: no control characters and no formula start."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return '是' if value else '否'
    if isinstance(value, int):
        return str(value)
    text = CONTROL.sub(' ', str(value))
    if text.lstrip(' ').startswith(FORMULA_START) or text.startswith(FORMULA_START):
        text = "'" + text
    return text


DISPLAY = {'status': None, 'link_basis': LINK_LABELS, 'classification': CLASS_LABELS,
           'nas_original': NAS_LABELS, 'xmp_backup': XMP_LABELS, 'reverify': CHECK_LABELS}


def to_csv(report):
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator='\r\n')
    writer.writerow([safe_cell(label) for _, label in COLUMNS])
    for row in report['rows']:
        values = []
        for key in COLUMN_KEYS:
            value = row[key]
            labels = DISPLAY.get(key)
            if labels and value in labels:
                value = labels[value]
            values.append(safe_cell(value))
        writer.writerow(values)
    return '﻿' + buffer.getvalue()


def to_json(report):
    return json.dumps(report, ensure_ascii=False, indent=2) + '\n'


def filename(report, extension):
    scope = report['scope']
    if scope['scope'] == 'receipt_day':
        part = 'received-' + scope['day']
    elif scope['scope'] == 'import_task':
        part = 'import-' + scope['task_id'][:8]
    else:
        part = 'selected-%d' % len(scope['ids'])
    stamp = re.sub(r'[^0-9T]', '', report['generated_at'][:19])
    return 'PhotoQuay-batch-report-%s-%s.%s' % (part, stamp, extension)


def export(lib, request):
    fmt = request.get('format') if isinstance(request, dict) else None
    if fmt not in ('csv', 'json'):
        raise ValueError('请选择 CSV 或 JSON')
    report = build(lib, request)
    content = to_csv(report) if fmt == 'csv' else to_json(report)
    mime = 'text/csv; charset=utf-8' if fmt == 'csv' else 'application/json; charset=utf-8'
    return content.encode('utf-8'), mime, filename(report, fmt)


def preview(lib, request):
    """Summary for the dialog: counts, findings and only actionable rows."""
    report = build(lib, dict(request, format='json') if isinstance(request, dict) else request)
    attention = [r for r in report['rows'] if r['next_step']][:50]
    return {k: report[k] for k in ('schema', 'generated_at', 'scope', 'scope_label', 'evidence', 'date_basis',
                                   'summary', 'reconciliation', 'verification')} | {'attention': attention}


# ---------------------------------------------------------------- re-verification

class BatchVerifier:
    """One bounded read-only re-verification job at a time."""

    def __init__(self, lib, runner):
        self.lib = lib
        self.runner = runner
        self.lock = threading.Lock()
        self.cancels = {}
        self.closed = False

    def _scope_assets(self, request):
        spec = parse_scope(request)
        with import_ledger.snapshot(self.lib):
            collect = {'receipt_day': _receipt_rows, 'import_task': _task_rows, 'assets': _selected_rows}[spec['scope']]
            raw, meta = collect(self.lib, spec)
        assets = {}
        for item in raw:
            if item['asset'] is not None:
                assets.setdefault(item['asset']['id'], item['asset'])
        scope = {k: v for k, v in spec.items() if v is not None}
        if 'upper' in meta:
            scope['upper'] = meta['upper']
        return scope, list(assets.values())

    def start(self, request):
        if not isinstance(request, dict) or set(request) - {'scope', 'day', 'upper', 'task_id', 'ids'}:
            raise ValueError('核验参数无效')
        scope, assets = self._scope_assets(request)
        if not assets:
            raise ValueError('这一范围没有可核验的归档原片')
        if len(assets) > MAX_ROWS:
            raise ValueError('一次最多核验 %d 个原片' % MAX_ROWS)
        with self.lock:
            if self.closed:
                raise ValueError('应用正在关闭')
            if self.cancels:
                raise ValueError('已有核验任务在进行，请等待完成或先停止')
            job = uuid.uuid4().hex
            now = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
            self.lib.execute('INSERT INTO batch_check_jobs(id,scope,status,total,created) VALUES(?,?,?,?,?)',
                             (job, json.dumps(scope, ensure_ascii=False), 'running', len(assets), now))
            cancel = threading.Event()
            self.cancels[job] = cancel
            try:
                self.lib.start_task(self._run, (job, [a['id'] for a in assets], cancel), 'batch-verify:' + job)
            except Exception:
                self.cancels.pop(job, None)
                self.lib.execute("UPDATE batch_check_jobs SET status='error',error='未能启动核验' WHERE id=?", (job,))
                raise
        return self.status({'id': job})

    def _yield_to_receipts(self, cancel):
        # Receiving always has priority. Wait briefly while archive work is queued.
        deadline = time.monotonic() + RECEIVE_YIELD
        while (self.lib.pending.unfinished_tasks and time.monotonic() < deadline
               and not cancel.is_set() and not self.lib.stop.is_set()):
            cancel.wait(.25)

    def _run(self, job, ids, cancel):
        status, error = 'done', ''
        try:
            for index, aid in enumerate(ids):
                if cancel.is_set() or self.lib.stop.is_set():
                    status = 'cancelled'
                    break
                self._yield_to_receipts(cancel)
                rows = self.lib.rows('SELECT id,path,bytes,sha FROM assets WHERE id=?', (aid,))
                now = lambda: datetime.datetime.now().astimezone().isoformat(timespec='seconds')
                if not rows:
                    self._record(job, aid, '', None, '', 'record_changed', None, None, now())
                    continue
                asset = rows[0]
                try:
                    found = self.runner('verify_asset', {'asset': {k: asset[k] for k in ('path', 'bytes', 'sha')}},
                                        cancel, timeout=VERIFY_TIMEOUT)
                except InterruptedError:
                    status = 'cancelled'
                    break
                except Exception as failure:  # noqa: BLE001 - recorded per file, job continues
                    if cancel.is_set():
                        status = 'cancelled'
                        break
                    found = {'match': False, 'bytes': None, 'sha256': None, 'error': str(failure)}
                if found.get('match') is True and found.get('sha256') == asset['sha'] and found.get('bytes') == asset['bytes']:
                    result = 'verified'
                elif found.get('bytes') is None:
                    result = 'unreadable'
                elif found.get('bytes') != asset['bytes']:
                    result = 'size_mismatch'
                else:
                    result = 'content_mismatch'
                self._record(job, aid, asset['path'], asset['bytes'], asset['sha'], result,
                             found.get('bytes'), found.get('sha256'), now())
        except Exception as failure:  # noqa: BLE001 - job state must always settle
            status, error = 'error', str(failure)
        finally:
            with self.lock:
                self.cancels.pop(job, None)
            try:
                self.lib.execute('UPDATE batch_check_jobs SET status=?,error=?,finished=? WHERE id=?',
                                 (status, error, datetime.datetime.now().astimezone().isoformat(timespec='seconds'), job))
            except Exception:  # noqa: BLE001 - library may be closing; restart marks it interrupted
                pass

    def _record(self, job, aid, path, size, sha, result, actual_bytes, actual_sha, at):
        self.lib.execute('''INSERT OR REPLACE INTO batch_checks(job_id,asset_id,path,expected_bytes,expected_sha,result,
            actual_bytes,actual_sha,checked_at) VALUES(?,?,?,?,?,?,?,?,?)''',
                         (job, aid, path, size, sha, result, actual_bytes, actual_sha, at))
        self.lib.execute('UPDATE batch_check_jobs SET checked=checked+1 WHERE id=?', (job,))

    def status(self, request):
        if not isinstance(request, dict) or set(request) != {'id'}:
            raise ValueError('核验任务编号无效')
        job, _ = _checks(self.lib, request['id'])
        counts = {r['result']: r['n'] for r in self.lib.rows(
            'SELECT result,count(*) n FROM batch_checks WHERE job_id=? GROUP BY result', (request['id'],))}
        problems = self.lib.rows('''SELECT c.asset_id,c.result,a.name FROM batch_checks c LEFT JOIN assets a ON a.id=c.asset_id
            WHERE c.job_id=? AND c.result!='verified' ORDER BY c.rowid LIMIT 50''', (request['id'],))
        job['scope'] = json.loads(self.lib.rows('SELECT scope FROM batch_check_jobs WHERE id=?', (request['id'],))[0]['scope'])
        return dict(job, counts=counts, problems=problems, can_cancel=job['status'] == 'running')

    def cancel(self, request):
        if not isinstance(request, dict) or set(request) != {'id'}:
            raise ValueError('核验任务编号无效')
        with self.lock:
            event = self.cancels.get(request['id'])
            if event is not None:
                event.set()
                self.lib.execute("UPDATE batch_check_jobs SET status='cancelling' WHERE id=? AND status='running'",
                                 (request['id'],))
        return self.status(request)

    def latest(self):
        rows = self.lib.rows('SELECT id FROM batch_check_jobs ORDER BY rowid DESC LIMIT 1')
        return self.status({'id': rows[0]['id']}) if rows else None

    def close(self):
        with self.lock:
            self.closed = True
            for event in self.cancels.values():
                event.set()
