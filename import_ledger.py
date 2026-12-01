"""Bounded, read-only projections of the persistent import ledger.

Archive locations here are database records, never fresh integrity proofs.
This module does not open media, scan a source, reconcile or retry imports.
"""
from contextlib import contextmanager
import sqlite3
import uuid

from core import ClosingError


TASK_COLUMNS = """
 t.id,t.backend,t.source,t.status,t.watch,t.created,t.error,t.destination,
 CASE WHEN json_type(CASE WHEN json_valid(t.filters) THEN t.filters ELSE '{}' END,'$.scope')='text'
      THEN json_extract(t.filters,'$.scope') ELSE 'all' END AS scope,
 CASE WHEN json_type(CASE WHEN json_valid(t.filters) THEN t.filters ELSE '{}' END,'$.day')='text'
      THEN json_extract(t.filters,'$.day') ELSE NULL END AS day,
 CASE WHEN json_type(CASE WHEN json_valid(t.filters) THEN t.filters ELSE '{}' END,'$.media')='text'
      THEN json_extract(t.filters,'$.media') ELSE 'all' END AS media,
 CASE WHEN json_extract(CASE WHEN json_valid(t.manifest) THEN t.manifest ELSE '{}' END,'$.selection.mode')='fixed'
      THEN 'fixed' ELSE 'all' END AS selection_mode,
 CASE WHEN json_type(CASE WHEN json_valid(t.manifest) THEN t.manifest ELSE '{}' END,'$.selection.excluded_count')='integer'
           AND json_extract(t.manifest,'$.selection.excluded_count')>=0
      THEN json_extract(t.manifest,'$.selection.excluded_count') ELSE 0 END AS excluded_count
"""

# Use JSON projections inside SQLite, not a Python decode of every entry or
# the potentially multi-megabyte fixed-selection key manifest.
SUMMARY_SQL = """
 SELECT COUNT(*) AS row_total,
   COALESCE(SUM(CASE WHEN COALESCE(i.status,'')!='excluded' THEN 1 ELSE 0 END),0) AS selected_total,
   COALESCE(SUM(i.status='done'),0) AS done,
   COALESCE(SUM(i.status='duplicate'),0) AS duplicates,
   COALESCE(SUM(i.status='error'),0) AS failed,
   COALESCE(SUM(i.status='queued'),0) AS queued,
   COALESCE(SUM(i.status='archiving'),0) AS archiving,
   COALESCE(SUM(i.status='excluded'),0) AS excluded,
   COALESCE(SUM(CASE WHEN i.status IS NULL OR i.status NOT IN
      ('queued','archiving','done','duplicate','error','excluded') THEN 1 ELSE 0 END),0) AS other,
   COALESCE(SUM(CASE WHEN i.status='error' OR (i.status='archiving' AND r.status='error')
      THEN 1 ELSE 0 END),0) AS error_count,
   COALESCE(SUM(CASE WHEN i.status IN ('done','duplicate') AND
      json_type(CASE WHEN json_valid(i.entry) THEN i.entry ELSE '{}' END,'$.bytes')='integer'
      AND typeof(json_extract(i.entry,'$.bytes'))='integer'
      AND json_extract(i.entry,'$.bytes')>=0
      THEN json_extract(i.entry,'$.bytes') ELSE 0 END),0) AS bytes_done
 FROM import_items AS i LEFT JOIN receipts AS r ON r.id=i.receipt_id
 WHERE i.task_id=?
"""

FILTERS = {
    'all': '1',
    'unfinished': "COALESCE(i.status,'') NOT IN ('done','duplicate','excluded')",
    'completed': "i.status IN ('done','duplicate')",
    'error': "(i.status='error' OR (i.status='archiving' AND r.status='error'))",
}

HISTORY_FILTERS = {
    'all': '1',
    'unfinished': "COALESCE(t.status,'') NOT IN ('done','cancelled')",
    'completed': "t.status='done'",
    'cancelled': "t.status='cancelled'",
}


def ensure_history_revision(lib):
    """Schema metadata only; change counters never rewrite task records."""
    lib.execute('''CREATE TABLE IF NOT EXISTS import_history_revision (
        id INTEGER PRIMARY KEY CHECK(id=1), all_revision INTEGER NOT NULL,
        unfinished_revision INTEGER NOT NULL, completed_revision INTEGER NOT NULL,
        cancelled_revision INTEGER NOT NULL)''')
    lib.execute('INSERT OR IGNORE INTO import_history_revision VALUES(1,0,0,0,0)')
    for action in ('INSERT','DELETE'):
        lib.execute('''CREATE TRIGGER IF NOT EXISTS import_history_%s_revision
            AFTER %s ON import_tasks BEGIN
            UPDATE import_history_revision SET all_revision=all_revision+1,
              unfinished_revision=unfinished_revision+1,completed_revision=completed_revision+1,
              cancelled_revision=cancelled_revision+1 WHERE id=1; END''' % (action.lower(),action))
    lib.execute('''CREATE TRIGGER IF NOT EXISTS import_history_update_revision
        AFTER UPDATE OF id,created,status ON import_tasks BEGIN
        UPDATE import_history_revision SET
          all_revision=all_revision+(NEW.id IS NOT OLD.id OR NEW.created IS NOT OLD.created),
          unfinished_revision=unfinished_revision+(
            NEW.id IS NOT OLD.id OR NEW.created IS NOT OLD.created OR
            (COALESCE(NEW.status,'') NOT IN ('done','cancelled')) !=
            (COALESCE(OLD.status,'') NOT IN ('done','cancelled'))),
          completed_revision=completed_revision+(
            NEW.id IS NOT OLD.id OR NEW.created IS NOT OLD.created OR
            (COALESCE(NEW.status,'')='done') != (COALESCE(OLD.status,'')='done')),
          cancelled_revision=cancelled_revision+(
            NEW.id IS NOT OLD.id OR NEW.created IS NOT OLD.created OR
            (COALESCE(NEW.status,'')='cancelled') != (COALESCE(OLD.status,'')='cancelled'))
          WHERE id=1; END''')


def history_revision(lib, filter_name):
    # Column comes exclusively from the fixed filter allowlist. Decimal text
    # keeps this opaque counter exact across JavaScript's integer boundary.
    if not isinstance(filter_name,str) or filter_name not in HISTORY_FILTERS:
        raise ValueError('Invalid history filter')
    column=filter_name+'_revision'
    value=lib.rows('SELECT '+column+' AS revision FROM import_history_revision WHERE id=1')[0]['revision']
    if type(value) is not int or not 0<=value<=9223372036854775807:
        raise ValueError('历史任务修订号无效，请检查台账')
    return str(value)


@contextmanager
def snapshot(lib):
    """One read snapshot without committing a caller's outer transaction."""
    with lib.lock:
        if lib.closed:
            raise ClosingError('照片库已关闭')
        name = 'import_ledger_' + uuid.uuid4().hex
        lib.db.execute('SAVEPOINT ' + name)
        try:
            yield
        finally:
            lib.db.execute('RELEASE SAVEPOINT ' + name)


def tasks(lib, identifier=None, priority=()):
    if identifier is None:
        if priority:
            placeholders=','.join('?' for _ in priority)
            order=('CASE WHEN t.id IN ('+placeholders+') THEN 0 ELSE 1 END,'
                   't.created DESC,t.rowid DESC')
            # Choose bounded row identities before projecting JSON metadata.
            # Real registered workers remain visible even after their durable
            # status changed to paused/cancelled while cleanup is still alive.
            return lib.rows('SELECT '+TASK_COLUMNS+' FROM import_tasks AS t '
                            'WHERE t.rowid IN (SELECT t.rowid FROM import_tasks AS t ORDER BY '+order+' LIMIT 20) '
                            'ORDER BY '+order,tuple(priority)+tuple(priority))
        return lib.rows('SELECT ' + TASK_COLUMNS + ' FROM import_tasks AS t '
                        'ORDER BY t.created DESC,t.rowid DESC LIMIT 20')
    return lib.rows('SELECT ' + TASK_COLUMNS + ' FROM import_tasks AS t WHERE t.id=?', (identifier,))


def history(lib, filter_name, page_number, page_size):
    """Caller holds snapshot; history order is live, not a frozen catalogue."""
    predicate=HISTORY_FILTERS[filter_name]
    total=lib.rows('SELECT COUNT(*) AS n FROM import_tasks AS t WHERE '+predicate)[0]['n']
    pages=max(1,(total+page_size-1)//page_size)
    actual=page_number if page_number<pages else 0
    rows=lib.rows('SELECT '+TASK_COLUMNS+' FROM import_tasks AS t '
                  'WHERE t.rowid IN (SELECT t.rowid FROM import_tasks AS t WHERE '+predicate+
                  ' ORDER BY t.created DESC,t.rowid DESC LIMIT ? OFFSET ?) '
                  'ORDER BY t.created DESC,t.rowid DESC',(page_size,actual*page_size))
    return total,pages,actual,rows


def summary(lib, identifier):
    try:
        row = lib.rows(SUMMARY_SQL, (identifier,))[0]
    except sqlite3.OperationalError as error:
        if 'integer overflow' in str(error):
            raise ValueError('导入台账总字节数超出可汇总范围，请检查记录') from error
        raise
    completed = row['done'] + row['duplicates']
    return {
        'row_total': row['row_total'], 'selected_total': row['selected_total'],
        'total': row['selected_total'], 'done': row['done'],
        'duplicates': row['duplicates'], 'completed': completed,
        'unfinished': row['selected_total'] - completed,
        'failed': row['failed'], 'error_count': row['error_count'],
        'bytes_done': row['bytes_done'],
        'statuses': {'queued': row['queued'], 'archiving': row['archiving'],
                     'done': row['done'], 'duplicate': row['duplicates'],
                     'error': row['failed'], 'excluded': row['excluded'],
                     'other': row['other']},
    }


def _field(name, kind='text', limit=4096):
    expression = "json_extract(CASE WHEN json_valid(i.entry) THEN i.entry ELSE '{}' END,'$.%s')" % name
    valid = "json_type(CASE WHEN json_valid(i.entry) THEN i.entry ELSE '{}' END,'$.%s')" % name
    if kind == 'boolean':
        return "CASE %s WHEN 'true' THEN 1 WHEN 'false' THEN 0 ELSE NULL END AS %s" % (valid, name)
    if kind == 'integer':
        return "CASE WHEN %s='integer' AND typeof(%s)='integer' THEN %s ELSE NULL END AS %s" % (valid, expression, expression, name)
    return "CASE WHEN %s='text' THEN substr(%s,1,%d) ELSE NULL END AS %s" % (valid, expression, limit, name)


ENTRY_COLUMNS = ','.join([
    'i.rowid AS row_id', 'i.source_key AS source_key',
    _field('name'), _field('kind', limit=32), _field('bytes', 'integer'),
    _field('captured', limit=128), _field('rating', 'integer'),
    _field('protected', 'boolean'), _field('slot', 'integer'),
    'i.status AS status',
    "substr(CASE WHEN COALESCE(i.error,'')!='' THEN i.error "
    "WHEN i.status='archiving' AND r.status='error' THEN COALESCE(r.error,'') ELSE '' END,1,4096) AS error",
    'r.status AS receipt_status',
    "CASE WHEN i.status='archiving' AND r.status='error' THEN substr(COALESCE(r.error,''),1,4096) ELSE '' END AS receipt_error",
    'a.id AS archive_id', 'a.name AS archive_name', 'a.path AS archive_path',
])

# Success linkage requires the recorded completed item, a well-formed SHA and
# matching recorded byte length. It never lends success to a queued/error row.
ASSET_JOIN = """
 LEFT JOIN assets AS a ON i.status IN ('done','duplicate') AND
   typeof(i.sha)='text' AND length(CAST(i.sha AS BLOB))=64 AND
   length(i.sha)=64 AND i.sha NOT GLOB '*[^0-9a-f]*' AND a.sha=i.sha AND
   json_type(CASE WHEN json_valid(i.entry) THEN i.entry ELSE '{}' END,'$.bytes')='integer' AND
   typeof(json_extract(i.entry,'$.bytes'))='integer' AND
   json_extract(i.entry,'$.bytes')>0 AND a.bytes=json_extract(i.entry,'$.bytes')
"""


def page(lib, identifier, filter_name, page_number, page_size):
    """Caller holds snapshot; return at most 100 projected entry records."""
    predicate = FILTERS[filter_name]
    params = (identifier,)
    total = lib.rows('SELECT COUNT(*) AS n FROM import_items AS i '
                     'LEFT JOIN receipts AS r ON r.id=i.receipt_id '
                     'WHERE i.task_id=? AND ' + predicate, params)[0]['n']
    pages = max(1, (total + page_size - 1) // page_size)
    if page_number >= pages:
        raise ValueError('导入明细页码已超出范围')
    rows = lib.rows('SELECT ' + ENTRY_COLUMNS + ' FROM import_items AS i '
                    'LEFT JOIN receipts AS r ON r.id=i.receipt_id ' + ASSET_JOIN +
                    ' WHERE i.task_id=? AND ' + predicate +
                    ' ORDER BY i.rowid LIMIT ? OFFSET ?',
                    (identifier, page_size, page_number * page_size))
    for row in rows:
        if row['protected'] is not None:
            row['protected'] = bool(row['protected'])
    return total, pages, rows
