import tempfile, unittest, json
from datetime import datetime
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app

class ImportNotionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        app.DB = Path(self.tmp.name)/'test.db'; app.setup()
    def test_import_merge_no_loss(self):
        now = datetime(2026,12,16,12)
        with app.closing(app.sqlite3.connect(app.DB)) as db, db:
            app.merge_import(db, dict(days={'2026-12-15':dict(events={},minutes={},note='',
                diet=[dict(name='鸡腿饭',kcal=650,protein=42)])}))  # 旧饮食数据经导入保留
        payload = dict(days={'2026-12-15':dict(events={},minutes={},note='导入备注',
            diet=[dict(name='鸡腿饭',kcal=650,protein=42),dict(name='鸡蛋',kcal=80,protein=7)],
            strength=[dict(name='高位下拉',w=64,sets=[12,12])]),
            '2026-12-14':dict(events={},minutes={},note='',cardio=[dict(name='羽毛球',minutes=90,kcal=520,avgHr=138)])},
            plans={'2026-12-15':[dict(id='a1',title='练背',done=False)]})
        with app.closing(app.sqlite3.connect(app.DB)) as db, db:
            app.merge_import(db, payload)
            app.merge_import(db, payload)  # 重复导入不重复
        d = app.data()['days']
        self.assertEqual(len(d['2026-12-15']['diet']),2)
        self.assertEqual(len(d['2026-12-15']['strength']),1)
        self.assertEqual(d['2026-12-14']['cardio'][0]['avgHr'],138)
        self.assertEqual(app.data()['plans']['2026-12-15'][0]['title'],'练背')
        self.assertRaises(ValueError, app.merge_import, app.sqlite3.connect(app.DB), dict(days={'bad':{}}))
    def test_notion_path_guard(self):
        self.assertTrue(app.NOTION_PATH.match('databases/4261cbde-4d94-81b4-b4a4-d92387f28edd'))
        self.assertTrue(app.NOTION_PATH.match('pages'))
        self.assertFalse(app.NOTION_PATH.match('users/me'))
        self.assertFalse(app.NOTION_PATH.match('pages/../../search'))
        self.assertRaises(ValueError, app.notion_call, dict(method='DELETE',path='pages',body=None))
    def test_notion_call_reads_notion_slot(self):
        # notion_call 必须从 notion 槽位读 Token（回归：曾误传 slot= 参数）
        orig=app.vault
        app.vault=lambda action,key='',provider='deepseek': 'tok-12345678' if provider=='notion' else ''
        seen={}
        class Resp:
            status=200
            def read(self,n=-1): return b'{"ok":true}'
            def __enter__(self): return self
            def __exit__(self,*a): return False
        def opener(req,timeout=0):
            seen['auth']=req.headers.get('Authorization'); return Resp()
        try:
            r=app.notion_call(dict(method='GET',path='databases/'+'a'*32,body=None),opener=opener)
        finally:
            app.vault=orig
        self.assertEqual((r['status'],seen['auth']),(200,'Bearer tok-12345678'))
    def test_vault_notion_slot(self):
        st=app.vault('status',provider='notion'); self.assertEqual((st['saved'],st['active']),(False,'deepseek'))
        self.assertRaises((ValueError,KeyError), app.vault, 'status', provider='bogus')
if __name__=='__main__': unittest.main()
