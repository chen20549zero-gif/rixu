import tempfile
import unittest
from datetime import datetime
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class DiaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        app.DB=Path(self.tmp.name)/'test.db'
        app.setup()

    def test_meal_estimate(self):
        now = datetime(2026,1,1,12)
        day = '2026-01-01'
        app.data(dict(stamp='lunch'),now)
        memo = dict(day=day,memory='lunch',text='rice',photo=None,id=None)
        item = app.data(memo,now)['days'][day]['memories'][0]
        result = dict(low=100,total=120,high=150,detail='rice')
        request = dict(day=day,energy='lunch',source=[[item['id'],'rice','']],result=result)
        self.assertRaises(ValueError,app.data,dict(request,energy='breakfast'),now)
        self.assertRaises(ValueError,app.data,dict(request,result=dict(result,total=500)),now)
        app.data(request,now)
        self.assertEqual(app.data()['days'][day]['energy']['lunch'],result)
        app.data(dict(memo,id=item['id'],text='rice and eggs'),now)
        self.assertNotIn('lunch',app.data()['days'][day]['energy'])
        self.assertRaises(ValueError,app.data,request,now)

    def test_midnight(self):
        now=datetime(2026,1,1,0,0)
        result=app.data({'stamp':'sleep'},now)
        self.assertEqual(result['saved'],'2025-12-31')
        self.assertRaises(ValueError,app.data,{'stamp':'sleep'},now)
        self.assertRaises(ValueError,app.data,{'stamp':'wake'},now)
        self.assertEqual(app.data({'stamp':'breakfast'},now)['saved'],'2025-12-31')
        self.assertEqual(app.data(now=now)['today'],'2025-12-31')
        self.assertEqual(app.data(now=now.replace(hour=6))['today'],'2026-01-01')
        self.assertEqual(app.data({'stamp':'sleep'},now.replace(hour=20))['saved'],'2026-01-01')

    def test_boundaries(self):
        for key,allowed,blocked in [
            ('sleep',[1200,1439,0,359],[360,1199]),
            ('wake',[360,719,720],[359,721,1200]),
            ('breakfast',[0,660,1439],[]),
            ('lunch',[0,1000,1439],[]),
            ('dinner',[0,850,1439],[])]:
            for i,t in enumerate(allowed+blocked):
                now=datetime(2026,2,1+2*i,t//60,t%60,59)
                if t in blocked:
                    self.assertRaises(ValueError,app.data,dict(stamp=key),now)
                    continue
                d=app.data(dict(stamp=key),now)['saved']
                self.assertEqual(d,(now.date()-app.timedelta(days=int(t<360))).isoformat())
                self.assertRaises(ValueError,app.data,dict(stamp=key),now)

    @unittest.skipUnless(sys.platform=='win32','Windows DPAPI')
    def test_key(self):
        key='dummy-test-key-123'
        self.assertTrue(app.vault('save',key)['saved'])
        app.setup()
        self.assertEqual(app.vault('load'),key)
        self.assertNotIn(key.encode(),app.DB.read_bytes())
        self.assertNotIn(key,str(app.data()))
        self.assertFalse(app.vault('clear')['saved'])
        self.assertEqual(app.vault('load'),'')

    def test_immutable(self):
        now=datetime(2026,2,1,8)
        for k in ['wake','breakfast']:
            app.data({'stamp':k},now)
            self.assertRaises(ValueError,app.data,{'stamp':k},now)
        self.assertRaises(ValueError,app.data,{'stamp':'lunch','day':'2026-01-01'},now)
        self.assertRaises(ValueError,app.data,{'stamp':'wake','t':420},now)
        self.assertRaises(ValueError,app.data,{'day':'2026-01-01','scores':{},'note':''},now)
        x={'day':'2026-02-01','minutes':{'play':0},'note':''}
        r=app.data(x,now)['days'][x['day']]
        self.assertEqual(r['events']['wake']['t'],480)
        self.assertEqual(r['minutes']['play'],0)
        for bad in [-1,1441,True,1.3]:
            self.assertRaises(ValueError,app.data,dict(x,minutes={'sport':bad}),now)

    def test_vault_slots(self):
        # 餐食服务商槽位与 Notion 槽位(5)隔离；保存 Notion 不切换当前服务商
        orig=app.protect
        app.protect=lambda v,decrypt=False: v[::-1]
        try:
            app.vault('save','deepseek-dummy-1')
            app.vault('save','google-dummy-22',provider='google')
            app.vault('save','notion-dummy-333',provider='notion')
            self.assertEqual(app.vault('load'),'deepseek-dummy-1')
            self.assertEqual(app.vault('load',provider='google'),'google-dummy-22')
            self.assertEqual(app.vault('load',provider='notion'),'notion-dummy-333')
            self.assertEqual(app.vault('status')['active'],'google')
            app.vault('clear',provider='notion')
            self.assertEqual(app.vault('load',provider='notion'),'')
            self.assertEqual(app.vault('load',provider='google'),'google-dummy-22')
            with self.assertRaises((ValueError,KeyError)):
                app.vault('status',provider='bogus')
        finally:
            app.protect=orig


if __name__=='__main__':
    unittest.main()

class SectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        app.DB=Path(self.tmp.name)/'test.db'
        app.setup()
        self.now=datetime(2026,12,14,19,0)

    def test_strength_and_removed_sections(self):
        r=app.data({'day':'2026-12-14','section':'strength',
                    'items':[{'name':'高位下拉','w':66,'sets':[12,12,10]}]},self.now)
        self.assertEqual(r['days']['2026-12-14']['strength'][0]['w'],66)
        # 板块写入不覆盖已有字段
        self.assertEqual(r['days']['2026-12-14']['strength'][0]['name'],'高位下拉')
        # 饮食/学习板块已按上游 3.0 移除：section 写入拒绝，旧数据仍保留在 journal/导出导入中
        for sec in ('diet','study'):
            self.assertRaises(ValueError,app.data,
                {'day':'2026-12-14','section':sec,'items':[]},self.now)

    def test_per_set_weights(self):
        # ws 每组重量：合法保存，长度不一致/越界/非重量动作带 ws 拒绝
        r=app.data({'day':'2026-12-14','section':'strength','items':[
            {'name':'高位下拉','metric':'weight_reps','w':64,'sets':[12,12,10],'ws':[64,64,68]}]},self.now)
        self.assertEqual(r['days']['2026-12-14']['strength'][0]['ws'],[64,64,68])
        for bad in [{'name':'高位下拉','w':64,'sets':[12,12],'ws':[64]},
                    {'name':'高位下拉','w':64,'sets':[12],'ws':[501]},
                    {'name':'引体向上','metric':'reps','w':0,'sets':[6],'ws':[0]}]:
            with self.assertRaises(Exception):
                app.data({'day':'2026-12-14','section':'strength','items':[bad]},self.now)

    def test_cardio(self):
        r=app.data({'day':'2026-12-14','section':'cardio',
            'items':[{'name':'羽毛球','minutes':90},{'name':'跑步','minutes':30}]},self.now)
        self.assertEqual(r['days']['2026-12-14']['cardio'][0]['minutes'],90)
        r=app.data({'day':'2026-12-14','section':'cardio','items':[
            {'name':'羽毛球','minutes':90,'kcal':650,'avgHr':142,'note':'步伐'},
            {'name':'户外跑步','minutes':30}]},self.now)
        bb=r['days']['2026-12-14']['cardio'][0]
        self.assertEqual((bb['kcal'],bb['avgHr'],bb['note']),(650,142,'步伐'))
        for bad in [{'name':'羽毛球','minutes':0},{'name':'羽毛球','minutes':1441},
                    {'name':'','minutes':30},{'name':'羽毛球','minutes':1.5},
                    {'name':'羽毛球','minutes':90,'kcal':10001},
                    {'name':'羽毛球','minutes':90,'kcal':-1},
                    {'name':'羽毛球','minutes':90,'avgHr':251},
                    {'name':'羽毛球','minutes':90,'avgHr':142.5},
                    {'name':'羽毛球','minutes':90,'note':'x'*101},
                    {'name':'羽毛球','minutes':90,'extra':1},
                    {'name':'户外跑步','minutes':30,'kcal':300}]:
            with self.assertRaises(Exception):
                app.data({'day':'2026-12-14','section':'cardio','items':[bad]},self.now)

    def test_section_validation(self):
        for bad in [
            {'day':'2026-12-14','section':'x','items':[]},
            {'day':'2026-12-14','section':'strength','items':[{'name':'推举','w':50,'sets':[]}]},
            {'day':'2026-12-14','section':'strength','items':[{'name':'推举','w':50,'sets':[10]*13}]},
            {'day':'2026-12-15','section':'strength','items':[]},
        ]:
            self.assertRaises(ValueError,app.data,bad,self.now)

class StrengthLibraryTest(unittest.TestCase):
    # 2026-12-14 运动大改：动作库整批存档（含自重动作 w=0）
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        app.DB=Path(self.tmp.name)/'test.db'
        app.setup()
        self.now=datetime(2026,12,14,21,30)

    def test_full_library_batch_and_legacy_study(self):
        names=['坐式胸肌推举','蝴蝶机夹胸','史密斯卧推','上斜哑铃卧推','双杠臂屈伸',
               '高位下拉','坐姿划船','杠铃划船','引体向上','直臂下压',
               '坐姿推肩','侧平举','反向蝴蝶机','面拉',
               '二头弯举','锤式弯举','绳索下压','坐姿臂屈伸',
               '腿举','深蹲','腿屈伸','腿弯举','提踵','臀推',
               '平板支撑','卷腹','悬垂举腿']
        items=[{'name':n,'w':0 if n in ('双杠臂屈伸','引体向上','平板支撑','卷腹','悬垂举腿') else 50,
                'sets':[12,12,10]} for n in names]
        r=app.data({'day':'2026-12-14','section':'strength','items':items},self.now)
        self.assertEqual(len(r['days']['2026-12-14']['strength']),27)
        self.assertEqual(len(r['days']['2026-12-14']['strength']),27)

class MetricTest(unittest.TestCase):
    # 指标类型：weight_reps / reps(自重次数) / time(秒)，旧存档无 metric 兼容
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        app.DB=Path(self.tmp.name)/'test.db'
        app.setup()
        self.now=datetime(2026,12,14,21,40)

    def test_metric_types_and_legacy(self):
        items=[{'name':'坐式胸肌推举','metric':'weight_reps','w':50,'sets':[12,12,12,10]},
               {'name':'引体向上','metric':'reps','w':0,'sets':[8,7,6]},
               {'name':'平板支撑','metric':'time','w':0,'sets':[90,60]},
               {'name':'高位下拉','w':64,'sets':[12,12]}]  # 旧格式无 metric
        r=app.data({'day':'2026-12-14','section':'strength','items':items},self.now)
        got=r['days']['2026-12-14']['strength']
        self.assertEqual([x.get('metric') for x in got],['weight_reps','reps','time',None])
        # 每组独立重量 ws：与 sets 等长，旧格式无 ws 仍可存（上行高位下拉）
        r=app.data({'day':'2026-12-14','section':'strength','items':[
            {'name':'腿屈伸','metric':'weight_reps','w':30,'sets':[15,12,10],'ws':[30,32.5,35]}]},self.now)
        self.assertEqual(r['days']['2026-12-14']['strength'][0]['ws'],[30,32.5,35])
        for bad in [
            {'name':'腿屈伸','metric':'weight_reps','w':30,'sets':[15,12],'ws':[30]},        # ws 与 sets 不等长
            {'name':'腿屈伸','metric':'weight_reps','w':30,'sets':[15],'ws':[501]},          # 每组重量超上限
            {'name':'腿屈伸','metric':'weight_reps','w':30,'sets':[15],'ws':[-1]},
            {'name':'引体向上','metric':'reps','w':0,'sets':[8],'ws':[0]},                   # 自重不带 ws
            {'name':'平板支撑','metric':'time','w':5,'sets':[60]},       # time 不带重量
            {'name':'引体向上','metric':'reps','w':0,'sets':[201]},      # 次数超上限
            {'name':'平板支撑','metric':'time','w':0,'sets':[3601]},     # 秒数超上限
            {'name':'推举','metric':'x','w':50,'sets':[12]},
        ]:
            self.assertRaises(ValueError,app.data,
                {'day':'2026-12-14','section':'strength','items':[bad]},self.now)

if __name__=='__main__':
    unittest.main()
