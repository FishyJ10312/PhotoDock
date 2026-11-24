"""Named editing records. Trash is reversible; media and tracking files stay untouched."""
import hashlib
import json
from datetime import datetime
from review_workspace import valid_id, validate_draft, tracking_details


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS studio_drafts (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, revision INTEGER NOT NULL,
      payload TEXT NOT NULL, sources TEXT NOT NULL, updated TEXT NOT NULL,
      deleted INTEGER NOT NULL DEFAULT 0 CHECK(deleted IN (0,1)))''')
    db.commit()


def check(request, fields):
    if not isinstance(request,dict) or set(request)!=set(fields):raise ValueError('草稿请求不完整')
    if 'id' in fields and not valid_id(request['id']):raise ValueError('草稿编号无效')
    if 'revision' in fields and (type(request['revision']) is not int or request['revision']<1):raise ValueError('草稿版本无效')


def name(value):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>80 or any(ord(c)<32 for c in value):raise ValueError('草稿名称须为1至80个字符，不能包含换行')
    return value.strip()


def row_for(lib, aid):
    rows=lib.rows('SELECT * FROM studio_drafts WHERE id=?',(aid,))
    if not rows:raise ValueError('草稿不存在，请刷新列表')
    return rows[0]


def summary(row):
    return {k:row[k] for k in ('id','name','revision','updated','deleted')}


def listing(lib, request):
    check(request, [])
    rows=lib.rows('SELECT id,name,revision,updated,deleted,json_array_length(json_extract(payload,\'$.ids\')) AS count FROM studio_drafts ORDER BY updated DESC,id')
    return {'library_key':hashlib.sha256(str(lib.root.resolve()).encode()).hexdigest(),'drafts':rows}


def get(lib, request, tracker=None):
    check(request,['id'])
    with lib.lock:
        row=row_for(lib,request['id'])
        if row['deleted']:raise ValueError('草稿已删除，可在“已删除”中恢复')
        payload=validate_draft(json.loads(row['payload']));expected=json.loads(row['sources']);assets=[];issues=[]
        for aid in payload['ids']:
            try:
                a=lib.asset(aid)
                if a['sha']!=expected.get(aid):raise ValueError('原片记录已变化')
                assets.append({k:a[k] for k in ('id','name','kind','preview','bytes','created','captured','backup')})
            except (ValueError,KeyError):issues.append('草稿中的照片记录缺失或已变化：'+aid)
    detail={}
    try:detail=tracking_details(payload,tracker)
    except (ValueError,OSError,KeyError):issues.append('追踪记录缺失或与选片不符，暂不能恢复；草稿保持不变')
    return dict(**summary(row),draft=payload,assets=assets,issues=issues,**detail)


def encode(lib, value, tracker):
    payload=validate_draft(value);tracking_details(payload,tracker)
    sources={aid:lib.asset(aid)['sha'] for aid in payload['ids']}
    return json.dumps(payload,sort_keys=True,separators=(',',':')),json.dumps(sources,sort_keys=True)


def create(lib, request, tracker=None):
    check(request,['id','name','draft']);title=name(request['name'])
    with lib.lock:
        payload,sources=encode(lib,request['draft'],tracker)
        old=lib.rows('SELECT * FROM studio_drafts WHERE id=?',(request['id'],))
        if old:
            row=old[0]
            if row['name']==title and row['payload']==payload and row['sources']==sources and not row['deleted']:return dict(saved=True,**summary(row))
            raise ValueError('草稿创建编号已使用，请重新创建')
        if lib.rows('SELECT count(*) AS n FROM studio_drafts')[0]['n']>=1000:raise ValueError('已达到1000份草稿容量，当前编辑仍保留')
        now=datetime.now().isoformat(timespec='microseconds')
        lib.execute('INSERT INTO studio_drafts VALUES(?,?,1,?,?,?,0)',(request['id'],title,payload,sources,now))
        return dict(saved=True,**summary(row_for(lib,request['id'])))


def save(lib, request, tracker=None):
    check(request,['id','revision','draft'])
    with lib.lock:
        old=row_for(lib,request['id'])
        if old['deleted']:raise ValueError('草稿已在其他窗口删除；本页编辑保留，请恢复草稿或另存新草稿')
        payload,sources=encode(lib,request['draft'],tracker)
        if old['revision']!=request['revision']:return dict(saved=False,conflict=True,**summary(old))
        if (payload,sources)==(old['payload'],old['sources']):return dict(saved=True,**summary(old))
        lib.execute('UPDATE studio_drafts SET payload=?,sources=?,revision=revision+1,updated=? WHERE id=?',(payload,sources,datetime.now().isoformat(timespec='microseconds'),old['id']))
        return dict(saved=True,**summary(row_for(lib,old['id'])))


def manage(lib, action, request):
    check(request,['id','revision','name'] if action=='rename' else ['id','revision'])
    title=name(request['name']) if action=='rename' else None
    with lib.lock:
        old=row_for(lib,request['id'])
        if old['revision']!=request['revision']:raise ValueError('草稿已在其他窗口改变，请刷新列表后重试')
        if action=='rename':
            if old['deleted']:raise ValueError('请先恢复草稿再重命名')
            column,value='name',title
        elif action in ('trash','restore'):column,value='deleted',int(action=='trash')
        else:raise ValueError('草稿操作无效')
        if old[column]!=value:
            lib.execute('UPDATE studio_drafts SET '+column+'=?,revision=revision+1,updated=? WHERE id=?',(value,datetime.now().isoformat(timespec='microseconds'),old['id']))
        return summary(row_for(lib,old['id']))
