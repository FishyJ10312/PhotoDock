"""Revisioned ratings/drafts; rating intents enqueue read-only RAW sidecars."""
import json
import math
import re
from datetime import datetime
from rating_io import rating_guard
from xmp_auto import initialize as initialize_auto, enqueue as enqueue_xmp, notify as notify_xmp

ID = re.compile(r'[0-9a-f]{32}')
RATING_SQL = 'coalesce((SELECT rating FROM asset_notes WHERE asset_id=assets.id),0)'
REVISION_SQL = 'coalesce((SELECT revision FROM asset_notes WHERE asset_id=assets.id),0)'
NOTE_FIELDS = ',' + RATING_SQL + ' AS rating,' + REVISION_SQL + ' AS rating_revision'


def initialize(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS asset_notes (
        asset_id TEXT PRIMARY KEY, rating INTEGER NOT NULL CHECK(rating BETWEEN 0 AND 5),
        revision INTEGER NOT NULL, updated TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS studio_draft (
        id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
        payload TEXT NOT NULL, sources TEXT NOT NULL, updated TEXT NOT NULL);
    ''')
    initialize_auto(db)
    from named_drafts import initialize as initialize_named
    initialize_named(db)
    from asset_flags import initialize as initialize_flags
    initialize_flags(db)


def valid_id(value):
    return isinstance(value,str) and ID.fullmatch(value) is not None


def asset_info(lib, request):
    if not isinstance(request,dict) or set(request)!={'id'} or not valid_id(request['id']):
        raise ValueError('照片编号无效')
    from asset_flags import FLAG_FIELDS
    rows=lib.rows('SELECT id,name,kind,preview,bytes,captured'+NOTE_FIELDS+FLAG_FIELDS+' FROM assets WHERE id=?',(request['id'],))
    if not rows: raise ValueError('照片已不在资料库中')
    return rows[0]


def set_rating(lib, request):
    if not isinstance(request,dict) or set(request)!={'id','rating','revision'}:
        raise ValueError('星级参数不完整')
    if type(request['rating']) is not int or not 0<=request['rating']<=5 or type(request['revision']) is not int or request['revision']<0:
        raise ValueError('星级须为0至5，版本须为非负整数')
    if not valid_id(request['id']):raise ValueError('照片编号无效')
    with rating_guard(lib,[request['id']]),lib.lock:
        row=asset_info(lib,{'id':request['id']})
        if row['rating']!=request['rating'] and row['rating_revision']!=request['revision']:
            raise ValueError('此照片的星级已在其他窗口改变，请重新打开后再标记')
        with lib.db:
            if row['rating']!=request['rating']:
                lib.db.execute('INSERT INTO asset_notes VALUES(?,?,?,?) ON CONFLICT(asset_id) DO UPDATE SET rating=excluded.rating,revision=excluded.revision,updated=excluded.updated',
                    (row['id'],request['rating'],row['rating_revision']+1,datetime.now().isoformat(timespec='seconds')))
            enqueue_xmp(lib,row['id'],force=request['revision']==row['rating_revision'])
        saved=asset_info(lib,{'id':row['id']})
    notify_xmp(lib)
    return saved


CHECKS=('align','protect','people','small_people','preserve_motion','clean_region','shadow','detail')
OPTIONS=set(CHECKS)|{'mode','fusion','format','feather'}
# Switches added after draft version 1; drafts saved before them omit the key and restore the default.
LATER_CHECKS=('match_exposure',)


def numeric(x,low,high):
    return type(x) in (int,float) and math.isfinite(x) and low<=x<=high


def validate_draft(value):
    # 'rescue' (group-photo replacement plan) and 'sequence' (time composite options) were added later and are optional.
    if not isinstance(value,dict) or not {'version','ids','options','roi','brush'}<=set(value)<={'version','ids','options','roi','brush','rescue','sequence'} or type(value['version']) is not int or value['version']!=1:
        raise ValueError('草稿格式不支持')
    ids=value['ids'];o=value['options'];roi=value['roi'];brush=value['brush']
    # A time composite takes up to 60 burst frames and one empty-scene photo; everything else 30.
    sequence=isinstance(value['options'],dict) and value['options'].get('mode')=='sequence'
    if not isinstance(ids,list) or len(ids)>(61 if sequence else 30) or not all(valid_id(i) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('草稿最多保存%d张不重复的照片' % (61 if sequence else 30))
    if not isinstance(o,dict) or not OPTIONS<=set(o)<=OPTIONS|set(LATER_CHECKS) or any(type(o[k]) is not bool for k in CHECKS+tuple(k for k in LATER_CHECKS if k in o)) or o['mode'] not in ('long','portrait','sequence') or o['fusion'] not in ('smooth','clean','deghost') or o['format'] not in ('jpg','png','tiff16') or not numeric(o['feather'],0,25):
        raise ValueError('草稿处理参数无效')
    if roi is not None and (not ids or not isinstance(roi,list) or len(roi)!=4 or not all(numeric(x,0,1) for x in roi) or roi[0]>roi[2] or roi[1]>roi[3]):
        raise ValueError('草稿框选区域无效')
    if not isinstance(brush,dict) or set(brush)!={'enabled','frames','tracking','reviewed'} or type(brush['enabled']) is not bool:
        raise ValueError('草稿画笔格式无效')
    frames=brush['frames'];reviewed=brush['reviewed'];track=brush['tracking']
    if not isinstance(frames,list) or len(frames)>len(ids) or not isinstance(reviewed,list) or len(reviewed)>len(ids) or any(i not in ids for i in reviewed):
        raise ValueError('草稿画笔与选片不符')
    seen=set();strokes=points=0
    for frame in frames:
        if not isinstance(frame,dict) or set(frame)!={'id','strokes'} or frame['id'] not in ids or frame['id'] in seen or not isinstance(frame['strokes'],list):
            raise ValueError('草稿画笔来源无效')
        seen.add(frame['id'])
        for s in frame['strokes']:
            if not isinstance(s,dict) or set(s)!={'mode','radius','points'} or s['mode'] not in ('add','erase') or not numeric(s['radius'],.0005,.25) or not isinstance(s['points'],list) or not 1<=len(s['points'])<=2000:
                raise ValueError('草稿笔划无效')
            if any(not isinstance(p,list) or len(p)!=2 or not all(numeric(n,0,1) for n in p) for p in s['points']):
                raise ValueError('草稿笔划坐标无效')
            strokes+=1;points+=len(s['points'])
    if strokes>400 or points>12000: raise ValueError('草稿画笔超过容量限制')
    if track is not None and (not ids or not isinstance(track,dict) or set(track)!={'id','seed_sha256'} or not valid_id(track['id']) or not isinstance(track['seed_sha256'],str) or re.fullmatch('[0-9a-f]{64}',track['seed_sha256']) is None):
        raise ValueError('草稿追踪引用无效')
    validate_rescue(value.get('rescue'),len(ids))
    validate_sequence(value.get('sequence'),sequence)
    return json.loads(json.dumps(value,allow_nan=False))


def validate_sequence(options,sequence):
    """Time composite options of a draft. Subjects, moments and smears belong to a preview and are not kept."""
    if options is None and not sequence: return
    if (not sequence or not isinstance(options,dict) or set(options)!={'count','shadows','order','empty_last'}
            or type(options['count']) is not int or not 2<=options['count']<=60 or type(options['shadows']) is not bool
            or options['order'] not in ('later','earlier') or type(options['empty_last']) is not bool):
        raise ValueError('草稿的时间合成选项无效')


def validate_rescue(rescue,frames):
    """Per-person face boxes with the chosen frame (None keeps the main photo) and manual rectangles."""
    if rescue is None:return
    def source(x):return type(x) is int and 1<=x<frames
    def rect(r):return isinstance(r,list) and len(r)==4 and all(numeric(n,0,1) for n in r) and r[0]<r[2] and r[1]<r[3]
    if not isinstance(rescue,dict) or set(rescue)!={'people','manual'} or not 2<=frames<=10:
        raise ValueError('草稿合照替换方案无效')
    people,manual=rescue['people'],rescue['manual']
    if not isinstance(people,list) or len(people)>100 or not isinstance(manual,list):
        raise ValueError('草稿合照替换方案无效')
    for p in people:
        if not isinstance(p,dict) or set(p)!={'box','frame'} or not isinstance(p['box'],list) or len(p['box'])!=4 \
           or not all(numeric(n,0,1) for n in p['box']) or not (p['box'][2]>0 and p['box'][3]>0) or not (p['frame'] is None or source(p['frame'])):
            raise ValueError('草稿合照人脸选择无效')
    for m in manual:
        if not isinstance(m,dict) or set(m)!={'roi','source'} or not rect(m['roi']) or not source(m['source']):
            raise ValueError('草稿合照手动区域无效')
    if len(manual)+sum(p['frame'] is not None for p in people)>20:
        raise ValueError('草稿合照替换超过 20 处')


def tracking_details(payload, tracker):
    track=payload['brush']['tracking']
    if not track: return {}
    if tracker is None: raise ValueError('当前未加载追踪功能，保留草稿等待恢复')
    record=tracker.resolve(track,payload['ids'],verify_sources=False)
    return {'tracking_record':{k:v for k,v in record.items() if k not in ('inputs','seed_brush')},'tracking_seed':record['seed_brush']}


def get_draft(lib, tracker=None):
    with lib.lock:
        rows=lib.rows('SELECT * FROM studio_draft WHERE id=1')
        if not rows:return dict(revision=0,draft=None,assets=[],issues=[])
        row=rows[0];payload=validate_draft(json.loads(row['payload']));assets=[];issues=[]
        expected=json.loads(row['sources'])
        for aid in payload['ids']:
            try:
                a=lib.asset(aid)
                if a['sha']!=expected.get(aid):raise ValueError('原片记录已变化')
                assets.append({k:a[k] for k in ('id','name','kind','preview','bytes','created','captured','backup')})
            except (ValueError,KeyError):issues.append('草稿中的照片记录缺失或已变化：'+aid)
    detail={}
    try:detail=tracking_details(payload,tracker)
    except (ValueError,OSError,KeyError):issues.append('追踪记录缺失或与选片不符，暂不能恢复；已保存的草稿保持不变')
    return dict(revision=row['revision'],draft=payload,updated=row['updated'],assets=assets,issues=issues,**detail)


def save_draft(lib, request, tracker=None):
    if not isinstance(request,dict) or set(request)!={'revision','draft'} or type(request['revision']) is not int or request['revision']<0:
        raise ValueError('草稿保存版本无效')
    payload=validate_draft(request['draft']);tracking_details(payload,tracker)
    encoded=json.dumps(payload,sort_keys=True,separators=(',',':'),allow_nan=False)
    with lib.lock:
        sources={aid:lib.asset(aid)['sha'] for aid in payload['ids']}
        sources_json=json.dumps(sources,sort_keys=True)
        rows=lib.rows('SELECT * FROM studio_draft WHERE id=1');old=rows[0] if rows else None
        current=old['revision'] if old else 0
        if old and encoded==old['payload'] and sources_json==old['sources']:
            return dict(revision=current,updated=old['updated'],saved=True)
        if request['revision']!=current:
            return dict(conflict=True,revision=current,saved=False)
        updated=datetime.now().isoformat(timespec='seconds')
        lib.execute('INSERT INTO studio_draft VALUES(1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,payload=excluded.payload,sources=excluded.sources,updated=excluded.updated',
                    (current+1,encoded,sources_json,updated))
    return dict(revision=current+1,updated=updated,saved=True)


def set_ratings(lib, request):
    """Validate the complete explicit selection before one atomic transaction."""
    if not isinstance(request,dict) or set(request)!={'items','rating'} or type(request['rating']) is not int or not 0<=request['rating']<=5:
        raise ValueError('星级须为0至5')
    items=request['items']
    if not isinstance(items,list) or not 1<=len(items)<=500:raise ValueError('每次请选择1至500个文件')
    seen=set()
    for item in items:
        if not isinstance(item,dict) or set(item)!={'id','revision'} or not valid_id(item['id']) or item['id'] in seen or type(item['revision']) is not int or item['revision']<0:raise ValueError('批量选片或版本无效')
        seen.add(item['id'])
    with rating_guard(lib,seen),lib.lock:
        rows=[asset_info(lib,{'id':i['id']}) for i in items]
        if any(a['rating_revision']!=i['revision'] and a['rating']!=request['rating'] for a,i in zip(rows,items)):
            raise ValueError('选中文件的星级已在其他窗口改变；整批未修改。请清空批选并刷新后重选')
        now=datetime.now().isoformat(timespec='seconds')
        with lib.db:
            lib.db.executemany('INSERT INTO asset_notes VALUES(?,?,?,?) ON CONFLICT(asset_id) DO UPDATE SET rating=excluded.rating,revision=excluded.revision,updated=excluded.updated',
              [(a['id'],request['rating'],a['rating_revision']+1,now) for a in rows if a['rating']!=request['rating']])
            for item,previous in zip(items,rows):enqueue_xmp(lib,item['id'],force=item['revision']==previous['rating_revision'])
        saved={'assets':[asset_info(lib,{'id':i['id']}) for i in items]}
    notify_xmp(lib)
    return saved
