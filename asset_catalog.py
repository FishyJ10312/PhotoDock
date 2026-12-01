"""Read-only, bounded whole-library browsing; no media or NAS filesystem reads."""
import datetime
import json
import re
import subprocess
import sys
import threading
from review_workspace import NOTE_FIELDS, RATING_SQL
import asset_flags

PAGE_SIZE = 60
FIELDS = 'id,name,bytes,created,captured,kind,preview,backup'
REVEAL_LOCK = threading.Lock()


def asset_record(lib, request):
    if (not isinstance(request, dict) or set(request) != {'id'} or
            not isinstance(request['id'], str) or re.fullmatch(r'[0-9a-f]{32}', request['id']) is None):
        raise ValueError('文件编号无效，请重新打开文件详情')
    return lib.asset(request['id'])


def asset_details(lib, request):
    """Archived metadata only: opening details never probes a sleeping NAS."""
    row = asset_record(lib, request)
    from xmp_backup import status
    try:
        camera = json.loads(row.get('camera') or '{}')
    except (TypeError, ValueError):
        camera = {}
    return dict(asset=dict({key: row[key] for key in
                      ('id','name','path','bytes','kind','captured','created','sha','preview','backup')},
                           camera=camera if isinstance(camera, dict) else {}),
                xmp_backup=status(lib,row),
                can_reveal=sys.platform == 'darwin', metadata_basis='archive_record')


def reveal_asset(lib, request):
    row = asset_record(lib, request)
    if sys.platform != 'darwin':
        raise ValueError('此功能仅在 macOS 可用；请复制原片路径')
    if not REVEAL_LOCK.acquire(blocking=False):
        raise ValueError('正在定位另一个文件，请稍后重试')
    try:
        # Only the recorded path reaches the child, never a request path.
        # Blocking filesystem calls are isolated from HTTP/receiver threads.
        try:
            return lib._storage_process(dict(action='reveal', path=row['path'], bytes=row['bytes']), 5)
        except subprocess.TimeoutExpired:
            raise ValueError('定位超时，请检查磁盘或 NAS 连接后重试；原片未改动') from None
    finally:
        REVEAL_LOCK.release()


def cursor(value, *, zero=False):
    if not isinstance(value, str) or re.fullmatch(r'0|[1-9][0-9]{0,18}', value) is None:
        raise ValueError('照片列表位置无效，请刷新列表')
    n = int(value)
    if not (0 if zero else 1) <= n <= 9223372036854775807:
        raise ValueError('照片列表位置无效，请刷新列表')
    return n


def asset_page(lib, request):
    if not isinstance(request, dict) or set(request) - {'name', 'kind', 'start', 'end', 'upper', 'before', 'rating_filter', 'flag_filter', 'label_filter', 'notes_revision'}:
        raise ValueError('照片筛选参数无效')
    name, kind = request.get('name', ''), request.get('kind', 'all')
    if not isinstance(name, str) or len(name) > 120 or any(ord(c) < 32 for c in name):
        raise ValueError('文件名搜索最多120个字符，不含控制字符')
    name = name.strip()
    if kind not in ('all', 'image', 'raw', 'video'):
        raise ValueError('请选择全部、照片、RAW或视频')
    dates = []
    for key in ('start', 'end'):
        value = request.get(key, '')
        if not isinstance(value, str) or (value and (re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) is None)):
            raise ValueError('拍摄日期格式应为YYYY-MM-DD')
        if value:
            try:
                datetime.date.fromisoformat(value)
            except ValueError:
                raise ValueError('拍摄日期无效') from None
        dates.append(value)
    start, end = dates
    if start and end and start > end:
        raise ValueError('开始日期不能晚于结束日期')
    upper = cursor(request['upper'], zero=True) if 'upper' in request else None
    before = cursor(request['before']) if 'before' in request else None
    if before is not None and (upper is None or before > upper):
        raise ValueError('翻页需要原列表范围，请刷新列表')
    rating_filter=request.get('rating_filter','all')
    if rating_filter not in ('all','unrated','1','2','3','4','5'): raise ValueError('星级筛选无效')
    flag_filter=request.get('flag_filter','all'); label_filter=request.get('label_filter','all')
    flag_clauses, flag_args = asset_flags.clauses(flag_filter, label_filter)
    filters = dict(name=name, kind=kind, start=start, end=end)
    if 'rating_filter' in request: filters['rating_filter']=rating_filter
    if 'flag_filter' in request: filters['flag_filter']=flag_filter
    if 'label_filter' in request: filters['label_filter']=label_filter
    marked = rating_filter!='all' or flag_filter!='all' or label_filter!='all'
    reset=False
    # The lock keeps max/count/rows coherent with archive commits. New files
    # after the first page stay out until explicit refresh, preventing skips.
    with lib.lock:
        if upper is None:
            upper = lib.db.execute('SELECT coalesce(max(rowid),0) FROM assets').fetchone()[0]
        revision=str(lib.db.execute('SELECT coalesce(sum(revision),0) FROM asset_notes').fetchone()[0]
                     + lib.db.execute('SELECT coalesce(sum(revision),0) FROM asset_flags').fetchone()[0])
        if 'notes_revision' in request: cursor(request['notes_revision'],zero=True)
        if marked and before is not None and request.get('notes_revision')!=revision:
            before=None;reset=True
        clauses, args = ['rowid <= ?'], [upper]
        if rating_filter=='unrated': clauses.append(RATING_SQL+' = 0')
        elif rating_filter!='all': clauses.append(RATING_SQL+' >= ?');args.append(int(rating_filter))
        clauses += flag_clauses; args += flag_args
        if name:
            escaped = name.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            clauses.append("name LIKE ? ESCAPE '\\'")
            args.append('%'+escaped+'%')
        if kind != 'all':
            clauses.append('kind = ?'); args.append(kind)
        if start or end:
            clauses.append("length(captured) >= 10")
        if start:
            clauses.append('substr(captured,1,10) >= ?'); args.append(start)
        if end:
            clauses.append('substr(captured,1,10) <= ?'); args.append(end)
        where = ' AND '.join(clauses)
        total = lib.db.execute('SELECT count(*) FROM assets WHERE '+where, args).fetchone()[0]
        library_total = lib.db.execute('SELECT count(*) FROM assets').fetchone()[0]
        if before is not None:
            where += ' AND rowid < ?'; args.append(before)
        rows = [dict(r) for r in lib.db.execute(
            'SELECT rowid AS page_cursor,'+FIELDS+NOTE_FIELDS+asset_flags.FLAG_FIELDS+' FROM assets WHERE '+where+
            ' ORDER BY rowid DESC LIMIT ?', args+[PAGE_SIZE+1]).fetchall()]
    next_cursor = str(rows[PAGE_SIZE-1]['page_cursor']) if len(rows) > PAGE_SIZE else None
    assets = rows[:PAGE_SIZE]
    for row in assets:
        row.pop('page_cursor')
    return dict(assets=assets, upper=str(upper), next_cursor=next_cursor, page_size=PAGE_SIZE,
                total=total, library_total=library_total, filters=filters,
                order='archive_insertion_desc', date_basis='capture_date', notes_revision=revision, reset=reset)
