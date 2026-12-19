// Run with node tests/screen.cjs. Exercise the same inline logic as the Android WebView.
const assert=require('node:assert/strict')
const html=require('fs').readFileSync(require('path').join(__dirname,'../index.html'),'utf8').replaceAll('\r','')
const part=(a,b)=>html.slice(html.indexOf(a),html.indexOf(b,html.indexOf(a)))
const build=new Function('window',[
 part('const fmt=', 'function toast('),
 part('const names6=', 'const current='),
 part('function timerDay(', 'function elapsed(').split('function running')[0],
 part('function screenMarks(', 'let nextScan='),
 part('const weightNames=', 'try{\n const saved=JSON.parse(localStorage'),
 'return {screenMarks,mergeScreen,validWeights,mean,set:v=>weights=v,names6}'
].join('\n').replaceAll('\r',''))
const {screenMarks,mergeScreen,validWeights,mean,set,names6}=build({})
const prev='2026-12-21',day='2026-12-22'
const t=+new Date(day+'T00:00:00'),m=60000,h=60*m
const on=n=>t+n*m,off=n=>-on(n)
const marks=screenMarks([on(-65),off(-60),on(-4),off(1),on(120),off(124),on(360),off(363)+1,on(401),off(404),on(600),off(610)],t+12*h)
assert.equal(marks[prev].sleep.t,1)
assert.equal(marks[day].wake.t,401)
assert.deepEqual(screenMarks([on(360)],on(363)-1),{})
assert.equal(screenMarks([on(360)],on(363))[day].wake.t,360)
assert.deepEqual(screenMarks([on(-90),off(-85)+1,on(360),0,off(370)],on(380)),{})
assert.equal(screenMarks([on(350),off(359)],on(361))[prev].sleep.t,359)
assert.deepEqual(screenMarks([on(350),off(360)],on(361)),{})
const days={}
assert(mergeScreen(days,marks))
assert(!mergeScreen(days,marks))
days[prev].events.sleep={state:'valid',ms:1}
assert(!mergeScreen(days,marks))
const scores=Object.fromEntries(names6.map(n=>[n,0]))
scores['运动']=10
assert(Math.abs(mean({scores})-10/6)<1e-8)
set([2,2,1])
assert.equal(mean({scores}),2)
assert(!validWeights([0,0,0]))
assert(!validWeights([-1,1,2]))
assert(validWeights([0,1,0]))
assert.equal(mean({scores,legacy:true}),10/6)
console.log('screen and weights OK')
