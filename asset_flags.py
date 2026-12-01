"""Pick/reject flags and color labels for culling.

Kept in PhotoDock's library only, separate from star ratings and from the
Lightroom XMP sidecar path (which writes ratings alone).  Writes carry a
revision so an older window cannot silently overwrite a newer mark.
"""
from datetime import datetime

FLAGS = ('', 'pick', 'reject')
LABELS = ('', 'red', 'yellow', 'green', 'blue', 'purple')
FLAG_SQL = "coalesce((SELECT flag FROM asset_flags WHERE asset_id=assets.id),'')"
LABEL_SQL = "coalesce((SELECT label FROM asset_flags WHERE asset_id=assets.id),'')"
FLAG_FIELDS = (',' + FLAG_SQL + ' AS flag,' + LABEL_SQL + ' AS label,'
               'coalesce((SELECT revision FROM asset_flags WHERE asset_id=assets.id),0) AS flag_revision')
FLAG_FILTERS = ('all', 'pick', 'reject', 'unflagged')
LABEL_FILTERS = ('all', 'none') + LABELS[1:]


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS asset_flags (
        asset_id TEXT PRIMARY KEY,
        flag TEXT NOT NULL DEFAULT '' CHECK(flag IN ('','pick','reject')),
        label TEXT NOT NULL DEFAULT '' CHECK(label IN ('','red','yellow','green','blue','purple')),
        revision INTEGER NOT NULL, updated TEXT NOT NULL)''')


def clauses(flag_filter, label_filter):
    if flag_filter not in FLAG_FILTERS:
        raise ValueError('旗标筛选无效')
    if label_filter not in LABEL_FILTERS:
        raise ValueError('色标筛选无效')
    where, args = [], []
    if flag_filter == 'unflagged':
        where.append(FLAG_SQL + " = ''")
    elif flag_filter != 'all':
        where.append(FLAG_SQL + ' = ?'); args.append(flag_filter)
    if label_filter == 'none':
        where.append(LABEL_SQL + " = ''")
    elif label_filter != 'all':
        where.append(LABEL_SQL + ' = ?'); args.append(label_filter)
    return where, args


def info(lib, aid):
    rows = lib.rows('SELECT id' + FLAG_FIELDS + ' FROM assets WHERE id=?', (aid,))
    if not rows:
        raise ValueError('照片已不在资料库中')
    return rows[0]


def set_flags(lib, request):
    from review_workspace import valid_id
    if (not isinstance(request, dict) or not {'id', 'revision'} <= set(request) <= {'id', 'revision', 'flag', 'label'}
            or not ({'flag', 'label'} & set(request))):
        raise ValueError('旗标参数不完整')
    if not valid_id(request['id']):
        raise ValueError('照片编号无效')
    if type(request['revision']) is not int or request['revision'] < 0:
        raise ValueError('版本须为非负整数')
    if 'flag' in request and request['flag'] not in FLAGS:
        raise ValueError('旗标须为选中、拒绝或无')
    if 'label' in request and request['label'] not in LABELS:
        raise ValueError('色标须为红、黄、绿、蓝、紫或无')
    with lib.lock:
        row = info(lib, request['id'])
        flag = request.get('flag', row['flag'])
        label = request.get('label', row['label'])
        if (flag, label) == (row['flag'], row['label']):
            return row
        if row['flag_revision'] != request['revision']:
            raise ValueError('此照片的旗标或色标已在其他窗口改变，请重新打开后再标记')
        with lib.db:
            lib.db.execute('INSERT INTO asset_flags VALUES(?,?,?,?,?) ON CONFLICT(asset_id) DO UPDATE SET '
                           'flag=excluded.flag,label=excluded.label,revision=excluded.revision,updated=excluded.updated',
                           (row['id'], flag, label, row['flag_revision'] + 1,
                            datetime.now().isoformat(timespec='seconds')))
        return info(lib, row['id'])
