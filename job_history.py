"""Bounded, insertion-ordered local job history; no export paths in responses."""
import json
import re
from pathlib import Path

FIELDS = 'id,mode,status,progress,error,created,params,output'
PAGE_SIZE = 20


def public_jobs(rows, controls=None):
    result = []
    for row in rows:
        job = dict(row)
        try:
            options = json.loads(job.pop('params'))
        except (ValueError, TypeError):
            options = {}
        if not isinstance(options, dict):
            options = {}
        version = options.get('version', '')
        job['preview'] = bool(options.get('preview', False))
        job['can_compare'] = isinstance(version, str) and (
            version in ('0.3.0', '0.3.1') or re.fullmatch(r'0\.4\.\d+', version) is not None)
        job['reference_fullres'] = options.get('comparison_reference') == 'png_output'
        job['format'] = Path(job.pop('output') or '').suffix.lstrip('.') or 'jpg'
        failures = options.get('alignment_failures')
        if job.get('status') == 'error' and isinstance(failures, list):
            job['alignment_failures'] = [
                {'index': f['index'], 'id': f['id'], 'name': f.get('name', ''), 'reason': f.get('reason', '')}
                for f in failures[:30] if isinstance(f, dict) and isinstance(f.get('index'), int)
                and isinstance(f.get('id'), str)]
            job['alignment_can_exclude'] = options.get('alignment_can_exclude') is True
            job['ids'] = [i for i in options.get('ids', []) if isinstance(i, str)][:30]
        if job.get('status') == 'error' and isinstance(options.get('refusal'), str):
            job['refusal'] = options['refusal']     # why a time composite was refused, for the interface
        control=(controls or {}).get(job['id'],{})
        job['phase']=control.get('phase',job['status'])
        job['can_cancel']=bool(control.get('can_cancel') and job['status'] in ('queued','running'))
        job.pop('page_cursor', None)
        result.append(job)
    return result


def job_page(lib, before=None, *, controls=None):
    args = []
    where = ''
    if before is not None:
        if not isinstance(before, str) or not before.isascii() or not before.isdigit() or len(before) > 19:
            raise ValueError('历史记录游标无效，请重新打开历史记录')
        value = int(before)
        if not 1 <= value <= 9223372036854775807:
            raise ValueError('历史记录游标无效，请重新打开历史记录')
        where = ' WHERE rowid < ?'
        args.append(value)
    args.append(PAGE_SIZE + 1)
    rows = lib.rows('SELECT rowid AS page_cursor,' + FIELDS + ' FROM jobs' + where +
                    ' ORDER BY rowid DESC LIMIT ?', tuple(args))
    next_cursor = str(rows[PAGE_SIZE - 1]['page_cursor']) if len(rows) > PAGE_SIZE else None
    return {'jobs': public_jobs(rows[:PAGE_SIZE],controls), 'next_cursor': next_cursor}
