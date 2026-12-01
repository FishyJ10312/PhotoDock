"""Receipt-day summaries and bounded, snapshot-stable details; metadata only."""
import datetime
import re


def day_groups(lib):
    return lib.rows("""SELECT substr(created,1,10) day,count(*) total,
        sum(status='done') done,sum(status='duplicate') duplicates,
        sum(status IN ('queued','processing')) pending,sum(status='error') errors
        FROM receipts GROUP BY substr(created,1,10) ORDER BY day DESC LIMIT 7""")


def receipt_page(lib, request):
    if set(request)-{'day','before','upper'}:
        raise ValueError('接收记录参数无效')
    day = request.get('day','')
    if not isinstance(day,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',day):
        raise ValueError('接收日期无效')
    try:
        datetime.date.fromisoformat(day)
    except ValueError:
        raise ValueError('接收日期无效') from None
    def number(key):
        value = request.get(key)
        if value is None:return None
        if not isinstance(value,str) or not re.fullmatch(r'[1-9][0-9]{0,18}',value) or int(value)>9223372036854775807:
            raise ValueError('接收记录位置无效，请刷新这一天')
        return int(value)
    upper,before=number('upper'),number('before')
    if before is not None and (upper is None or before>upper):
        raise ValueError('请从这一天的第一批记录开始查看')
    with lib.lock:
        if upper is None:
            upper=lib.db.execute('SELECT coalesce(max(rowid),0) FROM receipts').fetchone()[0]
        args=[day,upper]
        clause='substr(created,1,10)=? AND rowid<=?'
        if before is not None:clause+=' AND rowid<?';args.append(before)
        rows=lib.rows('SELECT rowid cursor,id,name,status,error,created FROM receipts WHERE '+clause+' ORDER BY rowid DESC LIMIT 61',args)
        total=lib.db.execute('SELECT count(*) FROM receipts WHERE substr(created,1,10)=? AND rowid<=?',(day,upper)).fetchone()[0]
    return dict(day=day,upper=str(upper),total=total,rows=[{k:v for k,v in r.items() if k!='cursor'} for r in rows[:60]],next=str(rows[59]['cursor']) if len(rows)>60 else None)
