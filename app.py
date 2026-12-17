"""日序 · 本机个人习惯记录"""
import json, base64, uuid, re
import os, http.client
import sqlite3
import webbrowser
import urllib.request, urllib.error
from datetime import date
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from contextlib import closing

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get('RIXU_DB', ROOT / 'rixu.db'))
from datetime import datetime, timedelta

WINDOWS = {'sleep': (1200, 360), 'wake': (360, 721),
           'breakfast': (0, 1440), 'lunch': (0, 1440), 'dinner': (0, 1440)}


def journal_day(now):
    return (now.date() - timedelta(days=int(now.hour < 6))).isoformat()


def current_cutoff(now):
    end = now.replace(hour=6, minute=0, second=0, microsecond=0)
    return int((end + timedelta(days=int(now >= end))).timestamp() * 1000)


def setup():
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS sport_order(id INTEGER PRIMARY KEY, body TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS ai_settings(id INTEGER PRIMARY KEY, provider TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS secrets(id INTEGER PRIMARY KEY, cipher BLOB NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, day TEXT NOT NULL, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)')
        db.execute('CREATE TABLE IF NOT EXISTS days(day TEXT PRIMARY KEY, scores TEXT, note TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS pictures(id TEXT PRIMARY KEY, jpg BLOB)')
        db.execute('CREATE TABLE IF NOT EXISTS journal(day TEXT PRIMARY KEY, body TEXT)')


def apply(db, p, now):
    if not isinstance(p, dict):
        raise ValueError
    today = journal_day(now)
    minute = now.hour * 60 + now.minute
    key = p.get('stamp')
    action = p.get('timer')
    ms = int(now.timestamp()*1000)
    if action is not None:
        if set(p) != {'timer','key','day'} or action not in ('start','stop') or p['key'] not in ('read','sport','play'):
            raise ValueError
        day = today
        if p['day'] != day:
            raise ValueError
    elif key is not None:
        if not isinstance(key, str) or set(p) != {'stamp'}:
            raise ValueError
        start, end = WINDOWS[key]
        if not (start <= minute < end if start < end else minute >= start or minute < end):
            raise ValueError
        day = today
    else:
        day = p['day']
        if date.fromisoformat(day).isoformat() != day or not '1900-01-01' <= day <= today:
            raise ValueError
    if db.execute('SELECT 1 FROM days WHERE day=?', (day,)).fetchone():
        raise ValueError
    row = db.execute('SELECT body FROM journal WHERE day=?', (day,)).fetchone()
    entry = json.loads(row[0]) if row else dict(events={}, minutes={}, note='')
    timers = entry.get('timers', {})
    if action:
        k = p['key']
        t = entry.setdefault('timers',{}).setdefault(k,dict(end=current_cutoff(now),spans=[]))
        spans=t['spans']
        running=bool(spans and spans[-1][1] is None)
        if ms>=t['end'] or running != (action=='stop'):
            raise ValueError
        if running:
            if ms<spans[-1][0]:
                raise ValueError
            spans[-1][1]=ms
        else:
            entry['minutes'].pop(k,None)
            spans.append([ms,None])
    elif key:
        if key in entry['events']:
            raise ValueError
        entry['events'][key] = dict(t=minute, ms=ms, state='desktop')
    elif 'energy' in p:
        k = p['energy']
        if k not in ('breakfast','lunch','dinner') or k not in entry['events']:
            raise ValueError
        source = [[m['id'],m['text'],m.get('photo') or '']
                  for m in entry.get('memories',[]) if m['key']==k]
        result = p['result']
        if not source or source != p['source'] or not isinstance(result,dict):
            raise ValueError
        if (any(type(result[f]) is not int for f in ('low','high','total'))
                or not 0 <= result['low'] <= result['total'] <= result['high'] <= 50000
                or not isinstance(result['detail'],str) or len(result['detail'])>4000):
            raise ValueError
        entry.setdefault('energy',{})[k] = {f:result[f] for f in ('low','high','total','detail')}
    elif 'memory' in p:
        if set(p)-{'segment'} != {'day','memory','text','photo','id'}:
            raise ValueError
        k=p['memory']
        entry.get('energy',{}).pop(k,None)
        if k not in entry['events'] and k not in entry['minutes'] and k not in timers:
            raise ValueError
        text=p['text']
        if not isinstance(text,str) or len(text)>500:
            raise ValueError
        items=entry.setdefault('memories',[])
        item=next((m for m in items if m['id']==p['id'] and m['key']==k),None)
        if p['id'] is None:
            item=dict(id=uuid.uuid4().hex,key=k,created=ms)
            items.append(item)
        if not item:
            raise ValueError
        segment=p.get('segment')
        if segment is not None and (type(segment) is not int or k not in timers or not 0<=segment<len(timers[k]['spans'])):
            raise ValueError
        item['segment']=segment
        item['text']=text
        if p['photo'] is not None:
            if not isinstance(p['photo'],str):
                raise ValueError
            db.execute('DELETE FROM pictures WHERE id=?',(item.pop('photo',None),))
            if p['photo']:
                jpg=base64.b64decode(p['photo'],validate=True)
                if not jpg.startswith(bytes([255,216,255])) or len(jpg)>1800000:
                    raise ValueError
                item['photo']=uuid.uuid4().hex
                db.execute('INSERT INTO pictures VALUES(?,?)',(item['photo'],jpg))
        if not text.strip() and not item.get('photo'):
            items.remove(item)
    elif 'section' in p:
        # 运动明细：整表替换当天该板块记录
        if set(p) != {'day','section','items'} or p['section'] not in ('strength','cardio'):
            raise ValueError
        items = p['items']
        if not isinstance(items, list) or len(items) > 50:
            raise ValueError
        for it in items:
            if not isinstance(it, dict):
                raise ValueError
            if p['section'] == 'strength':
                metric = it.get('metric', 'weight_reps')  # 旧存档无 metric 按 weight_reps
                if (not {'name','w','sets'} <= set(it) <= {'name','w','sets','metric','ws'}
                        or metric not in ('weight_reps','reps','time')
                        or not isinstance(it['name'], str)
                        or not 1 <= len(it['name']) <= 30
                        or type(it['w']) not in (int, float) or not 0 <= it['w'] <= 500
                        or (metric != 'weight_reps' and it['w'] != 0)
                        or not isinstance(it['sets'], list) or not 1 <= len(it['sets']) <= 12
                        or any(type(r) is not int or not 1 <= r <= (3600 if metric == 'time' else 200)
                               for r in it['sets'])
                        # ws=每组重量（与 sets 等长）；旧存档无 ws 按统一 w 兼容
                        or ('ws' in it and (metric != 'weight_reps'
                            or not isinstance(it['ws'], list)
                            or len(it['ws']) != len(it['sets'])
                            or any(type(x) not in (int, float) or not 0 <= x <= 500
                                   for x in it['ws'])))):
                    raise ValueError
            elif p['section'] == 'cardio':
                # 羽毛球可带 kcal/avgHr/note（后期华为运动健康自动带入同字段），其余项目只有时长
                if (not {'name','minutes'} <= set(it) <= {'name','minutes','kcal','avgHr','note'}
                        or not isinstance(it['name'], str)
                        or not 1 <= len(it['name']) <= 20
                        or type(it['minutes']) is not int or not 1 <= it['minutes'] <= 1440
                        or (it['name'] != '羽毛球' and set(it) != {'name','minutes'})
                        or ('kcal' in it and (type(it['kcal']) is not int or not 0 <= it['kcal'] <= 10000))
                        or ('avgHr' in it and (type(it['avgHr']) is not int or not 0 <= it['avgHr'] <= 250))
                        or ('note' in it and (not isinstance(it['note'], str) or len(it['note']) > 100))):
                    raise ValueError
        entry[p['section']] = items
    else:
        if (set(p) != {'day','minutes','note'} or not isinstance(p['note'],str)
                or len(p['note'])>500 or not isinstance(p['minutes'],dict)
                or not set(p['minutes']) <= {'sport','read','play'}-set(timers)
                or any(type(m) is not int or not 0<=m<=1440 for m in p['minutes'].values())):
            raise ValueError
        if any(m['key'] in entry['minutes'] and m['key'] not in p['minutes'] for m in entry.get('memories',[])):
            raise ValueError
        entry.update(minutes=p['minutes'],note=p['note'])
    db.execute('INSERT OR REPLACE INTO journal VALUES(?,?)', (day, json.dumps(entry)))
    return day


def plan(db, p, now):
    day = p['day']
    if (not isinstance(day, str) or date.fromisoformat(day).isoformat()!=day
            or not '1900-01-01' <= day <= journal_day(now)):
        raise ValueError
    action = p['task']
    if action in ('add', 'edit'):
        if not isinstance(p['title'], str) or not 1 <= len(p['title'].strip()) <= 200:
            raise ValueError
        title = p['title'].strip()
    if action == 'add':
        db.execute('INSERT INTO tasks(id,day,title) VALUES(?,?,?)',(uuid.uuid4().hex,day,title))
    else:
        if not isinstance(p['id'],str):
            raise ValueError
        args = (p['id'],day)
        if action == 'edit':
            changed=db.execute('UPDATE tasks SET title=? WHERE id=? AND day=?',(title,*args))
        elif action == 'check' and type(p['done']) is bool:
            changed=db.execute('UPDATE tasks SET done=? WHERE id=? AND day=?',(p['done'],*args))
        elif action == 'delete':
            changed=db.execute('DELETE FROM tasks WHERE id=? AND day=?',args)
        else:
            raise ValueError
        if not changed.rowcount:
            raise ValueError
    return day


def data(payload=None, now=None):
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE' if payload is not None else 'BEGIN')
        now = now or datetime.now()
        # Only extend 2.4 timers on the active journal day. Preserve past scores.
        today = journal_day(now)
        old = db.execute('SELECT body FROM journal WHERE day=?',(today,)).fetchone()
        if old:
            record = json.loads(old[0])
            end = current_cutoff(now)
            changed = False
            for timer in record.get('timers',{}).values():
                if timer['end'] == end - 60000:
                    timer['end'] = end
                    changed = True
            if changed:
                db.execute('UPDATE journal SET body=? WHERE day=?',(json.dumps(record),today))
        saved = None
        if payload is not None:
            saved = plan(db,payload,now) if isinstance(payload,dict) and 'task' in payload else apply(db,payload,now)
        plans = {}
        for d,key,title,done in db.execute('SELECT day,id,title,done FROM tasks ORDER BY rowid'):
            plans.setdefault(d,[]).append(dict(id=key,title=title,done=bool(done)))
        days = {d:dict(scores=json.loads(s), note=n, legacy=True)
                for d,s,n in db.execute('SELECT * FROM days')}
        days.update({d:json.loads(b) for d,b in db.execute('SELECT * FROM journal')})
        order = db.execute('SELECT body FROM sport_order WHERE id=1').fetchone()
        return dict(today=journal_day(now), days=days, saved=saved, plans=plans,
                    order=json.loads(order[0]) if order else [])


def protect(value, decrypt=False):
    """Encrypt for the current Windows user. Never fall back to plaintext."""
    import ctypes as c
    from ctypes import wintypes as w
    class Blob(c.Structure):
        _fields_ = [('size',w.DWORD),('ptr',c.c_void_p)]
    buf = c.create_string_buffer(value)
    src, dst = Blob(len(value),c.addressof(buf)), Blob()
    lib = c.windll.crypt32
    fn = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    if not fn(c.byref(src),None,None,None,None,1,c.byref(dst)):
        raise OSError('DPAPI')
    try:
        return c.string_at(dst.ptr,dst.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(dst.ptr))


# Slot 1 preserves keys written by the original DeepSeek-only app.
PROVIDERS = {
    'deepseek': (1,'deepseek-flash','api.deepseek.com','/chat/completions'),
    'zhipu': (2,'glm-4.6v-flash','open.bigmodel.cn','/api/paas/v4/chat/completions'),
    'google': (3,'gemini-3.1-flash-lite','generativelanguage.googleapis.com','/v1beta/openai/chat/completions'),
    'openai': (4,'gpt-5.4-mini','api.openai.com','/v1/chat/completions'),
}


def vault(action, key='', provider='deepseek'):
    # Notion Token 独立槽位 5，不占餐食服务商槽位（3=google、4=openai），也不切换当前服务商
    slot = 5 if provider == 'notion' else PROVIDERS[provider][0]
    with closing(sqlite3.connect(DB)) as db, db:
        if action == 'save':
            if not re.fullmatch(r'[A-Za-z0-9._-]{8,256}',key):
                raise ValueError
            db.execute('INSERT OR REPLACE INTO secrets VALUES(?,?)',(slot,protect(key.encode())))
        elif action == 'clear':
            db.execute('DELETE FROM secrets WHERE id=?',(slot,))
        elif action not in ('status','load','select'):
            raise ValueError
        row = db.execute('SELECT cipher FROM secrets WHERE id=?',(slot,)).fetchone()
        if action == 'load':
            return protect(row[0],True).decode('ascii') if row else ''
        if action in ('save','select') and provider in PROVIDERS:
            if not row:
                raise ValueError
            db.execute('INSERT OR REPLACE INTO ai_settings VALUES(1,?)',(provider,))
        active = db.execute('SELECT provider FROM ai_settings WHERE id=1').fetchone()
        return dict(saved=bool(row),supported=os.name=='nt',active=active[0] if active else 'deepseek')



def analyze(token, payload, provider='deepseek'):
    _,model,host,path = PROVIDERS[provider]
    if not re.fullmatch(r'Bearer [A-Za-z0-9._-]{8,256}',token):
        return dict(status=401)
    request = json.loads(payload)
    if not isinstance(request,dict) or request.get('model') != model:
        raise ValueError
    connection = http.client.HTTPSConnection(host, timeout=45)
    try:
        connection.request('POST',path,payload,
                           {'Authorization':token,'Content-Type':'application/json'})
        response = connection.getresponse()
        if response.status != 200:
            return dict(status=response.status)
        content = json.loads(response.read(131072))['choices'][0]['message']['content']
        return dict(status=200,content=content)
    except (OSError,http.client.HTTPException,ValueError,KeyError,IndexError,TypeError):
        return dict(status=0)
    finally:
        connection.close()

def merge_import(db, payload):
    """导入合并：按天合并，板块记录并集去重，其余字段本地优先、空缺补入，不丢数据。"""
    if not isinstance(payload, dict) or not isinstance(payload.get('days'), dict):
        raise ValueError
    if len(payload['days']) > 5000:
        raise ValueError
    for day, inc in payload['days'].items():
        if date.fromisoformat(day).isoformat() != day or not isinstance(inc, dict):
            raise ValueError
        row = db.execute('SELECT body FROM journal WHERE day=?', (day,)).fetchone()
        entry = json.loads(row[0]) if row else dict(events={}, minutes={}, note='')
        for sec in ('strength','diet','cardio','study'):
            items = inc.get(sec)
            if isinstance(items, list):
                cur = entry.get(sec) or []
                seen = {json.dumps(x, sort_keys=True, ensure_ascii=False) for x in cur}
                for x in items[:50]:
                    k = json.dumps(x, sort_keys=True, ensure_ascii=False)
                    if k not in seen:
                        cur.append(x); seen.add(k)
                entry[sec] = cur[:50]
        for k in ('events','minutes','timers','energy'):
            if isinstance(inc.get(k), dict):
                cur = entry.setdefault(k, {})
                for kk, vv in inc[k].items():
                    cur.setdefault(kk, vv)
        if isinstance(inc.get('memories'), list):
            cur = entry.setdefault('memories', [])
            ids = {m.get('id') for m in cur if isinstance(m, dict)}
            cur += [m for m in inc['memories'] if isinstance(m, dict) and m.get('id') not in ids]
        if not entry.get('note') and isinstance(inc.get('note'), str):
            entry['note'] = inc['note'][:500]
        db.execute('INSERT OR REPLACE INTO journal VALUES(?,?)', (day, json.dumps(entry)))
    plans = payload.get('plans')
    if isinstance(plans, dict):
        for day, items in plans.items():
            if date.fromisoformat(day).isoformat() != day or not isinstance(items, list):
                raise ValueError
            for t in items:
                if isinstance(t, dict) and isinstance(t.get('id'), str) and isinstance(t.get('title'), str):
                    db.execute('INSERT OR IGNORE INTO tasks(id,day,title,done) VALUES(?,?,?,?)',
                               (t['id'], day, t['title'][:200], 1 if t.get('done') else 0))


NOTION_PATH = re.compile(r'^(databases/[0-9a-f-]{32,36}|pages(/[0-9a-f-]{32,36})?)$')

def notion_call(payload, opener=urllib.request.urlopen):
    """Notion 直连代理：Token 只经本机加密存储读取，不进日志。"""
    if not isinstance(payload, dict) or set(payload) != {'method','path','body'}:
        raise ValueError
    method, path, body = payload['method'], payload['path'], payload['body']
    if method not in ('GET','POST','PATCH') or not isinstance(path, str) or not NOTION_PATH.match(path):
        raise ValueError
    if body is not None and not isinstance(body, dict):
        raise ValueError
    token = vault('load', provider='notion')
    if not token:
        raise ValueError
    req = urllib.request.Request('https://api.notion.com/v1/' + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={'Authorization': 'Bearer ' + token, 'Notion-Version': '2025-09-03',
                 'Content-Type': 'application/json'})
    try:
        with opener(req, timeout=30) as r:
            return dict(status=r.status, body=json.loads(r.read(1000000) or b'{}'))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read(100000) or b'{}')
        except ValueError:
            detail = {}
        return dict(status=e.code, body=detail)


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, mime='application/json'):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get('Host') != self.server.addr:
            return self.send_error(403)
        if self.path in ('/sport.js','/sport.css'):
            mime = 'application/javascript' if self.path.endswith('.js') else 'text/css'
            return self.reply((ROOT/self.path[1:]).read_bytes(), mime)
        if self.path == '/':
            return self.reply((ROOT/'index.html').read_bytes(), 'text/html')
        if re.fullmatch(r'/photo/[a-f0-9]{32}',self.path):
            with closing(sqlite3.connect(DB)) as db:
                item=db.execute('SELECT jpg FROM pictures WHERE id=?',(self.path[7:],)).fetchone()
            if item:
                return self.reply(item[0],'image/jpeg')
            return self.send_error(404)
        if self.path == '/data':
            return self.reply(data())
        self.send_error(404)

    def do_POST(self):
        if (self.path not in ('/data','/analyze','/key','/order','/notion','/import') or self.headers.get('Host') != self.server.addr or self.headers.get('Origin') != 'http://' + self.server.addr
                or self.headers.get('Content-Type') != 'application/json'):
            return self.send_error(403)
        try:
            size = int(self.headers['Content-Length'])
            if self.path == '/order' and 0 < size <= 8192:
                order = json.loads(self.rfile.read(size))
                if not isinstance(order,list) or len(order)>50 or any(not isinstance(x,str) or len(x)>30 for x in order):
                    raise ValueError
                with closing(sqlite3.connect(DB)) as db, db:
                    db.execute('INSERT OR REPLACE INTO sport_order VALUES(1,?)',(json.dumps(order),))
                return self.reply(dict(ok=True))
            if self.path == '/key' and 0 < size <= 1024:
                p = json.loads(self.rfile.read(size))
                if p['action'] not in ('save','status','clear','select'):
                    raise ValueError
                return self.reply(vault(p['action'],p.get('key',''),p.get('provider',p.get('slot','deepseek'))))
            if self.path == '/analyze' and 0 < size <= 8000000:
                provider = self.headers.get('X-Rixu-Provider','deepseek')
                if provider not in PROVIDERS:
                    raise ValueError
                token = self.headers.get('Authorization')
                if not token:
                    try:
                        token = 'Bearer '+vault('load',provider=provider)
                    except (OSError,ValueError):
                        return self.reply(dict(status=401))
                return self.reply(analyze(token,self.rfile.read(size),provider))
            if self.path == '/notion' and 0 < size <= 200000:
                return self.reply(notion_call(json.loads(self.rfile.read(size))))
            if self.path == '/import' and 0 < size <= 10000000:
                payload = json.loads(self.rfile.read(size))
                with closing(sqlite3.connect(DB, timeout=10)) as db, db:
                    db.execute('BEGIN IMMEDIATE')
                    merge_import(db, payload)
                return self.reply(data())
            if self.path != '/data' or not 0 < size <= 2500000:
                raise ValueError
            self.reply(data(json.loads(self.rfile.read(size))))
        except urllib.error.HTTPError as e:
            self.send_error(502 if e.code >= 500 else 400)
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
            self.send_error(400)


if __name__ == '__main__':
    setup()
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.addr = '127.0.0.1:' + str(server.server_port)
        url = 'http://' + server.addr
        print('Rixu', url, '  |  Ctrl+C to stop', flush=True)
        if not os.getenv('RIXU_TEST'):
            webbrowser.open(url)
        if os.getenv('RIXU_TEST') == 'check':
            raise SystemExit(0)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


