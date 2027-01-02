"""锁屏后在手机 App 里接着跑的语音脚本：放进只有语言本身、没有任何网页功能的空环境里，由假 App 应答。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_voice_web import routes  # noqa: F401  先把服务端导入路径准备好
from tower_plugins.voice.ui import mirror_voice_pocket as pocket

JSC = Path('/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc')
HANDED = dict(token='口令', page='pageone', path='/s/w1:p2', kept={'tower.voice.talk': '1000000000000'}, passes={'tower.voice.owner': 'pageone'})
WORLD = r'''
const assert=require('assert'),vm=require('vm');let clock=1e12;const flush=async()=>{for(let i=0;i<14;i++)await new Promise(r=>setImmediate(r))};
const server={m:{running:true,channel:'web',pane_id:'w1:p1',news:null,tell:true,pending:null,active:'pageone'},heard:{text:'现在谁在等我'},reply:{turn:'t',busy:false,spoken:'论文在等你回话，还有三件事要你定'}};
const web=[],app={ops:[],sounds:[],over:[],quiet:0,text:'现在谁在等我',cutin:false},timers=new Map(),count=name=>web.filter(one=>one.name===name).length,ops=name=>app.ops.filter(one=>one.op===name).length;
const back=(id,data)=>setImmediate(()=>world.__tnBack(id,'',data));
const tower={given:JSON.stringify(HANDED),later:(id,ms)=>timers.set(id,clock+ms),quiet:()=>{app.quiet++},over:(why,left)=>app.over.push([why,JSON.parse(left)]),
 sound:(id,audio)=>{app.sounds.push(audio);back(id,{length:app.long||4})},
 http(id,method,path,headers,text,audio){
  const name=path.split('?')[0].slice(7),body=text?JSON.parse(text):null;web.push({name,path,method,body,audio,headers:JSON.parse(headers)});
  if(server.down)return setImmediate(()=>world.__tnBack(id,'连不上'));
  const data={m:server.m,heard:server.heard,reply:server.reply,talk:server.handled||{pane_id:'w1:p1',after:'x'},ear:{wait:0},told:{taken:true},ready:{names:['论文完善'],sharp:!!server.sharp},transcribe:server.mac}[name]||{};
  back(id,name==='tts'?{status:200,type:'audio/mpeg',data:'AAEC/w==',text:''}:{status:200,type:'application/json',data:'',text:JSON.stringify({ok:true,...data})});
 },
 post(id,text){const body=JSON.parse(text);app.ops.push(body);back(id,body.op==='open'?(app.dead?{error:'NotReadableError'}:{dictation:'ready'}):body.op==='recognize'?{text:app.text}:body.op==='play'?(app.cutin?{length:app.long||4}:{error:'放不了'}):body.op==='phase'?{locked:false,cutin:app.cutin,cue:true}:{})}};
const world=vm.createContext({__tower:tower});vm.runInContext('Date.now=()=>__clock();Math.random=()=>.5',Object.assign(world,{__clock:()=>clock}));
const wait=async ms=>{const end=clock+ms;for(;;){const due=[...timers].filter(([,at])=>at<=end).sort((a,b)=>a[1]-b[1])[0];if(!due)break;timers.delete(due[0]);clock=Math.max(clock,due[1]);world.__tnTick(due[0]);await flush()}clock=end;await flush()};
const chunk=level=>world.__tnEar?.(Buffer.from(new Int16Array(1600).fill(level*32767).buffer).toString('base64'));
const talk=async()=>{for(const [level,n] of [[0,4],[.1,9],[0,11]])for(let i=0;i<n;i++){chunk(level);await wait(100)}};
const last=name=>web.filter(one=>one.name===name).at(-1);
'''


@unittest.skipUnless(shutil.which('node'), 'node not found')
class PocketJs(unittest.TestCase):
    TURNS = "const turns=[],post=tower.post,speak=async(n,loud=.1)=>{for(let i=0;i<n;i++){chunk(loud);await wait(100)}};tower.post=(id,raw)=>{const body=JSON.parse(raw);if(body.op==='words'&&'pop' in body)turns.push({...body,at:clock});post(id,raw)};"      # turns：岛开、收的先后

    def run_js(self, scene, before='', js=pocket.JS, **handed):
        code = f'const HANDED={json.dumps(dict(HANDED, **handed))};{WORLD}{before}\nvm.runInContext({json.dumps(js)},world);(async()=>{{await flush();{scene}\nconsole.log("跑完")}})().catch(e=>{{console.error(e);process.exit(1)}});'
        done = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertIn('跑完', done.stdout)

    def test_a_whole_round_without_a_page(self):
        self.run_js('''
 assert.strictEqual(count('ear'),0,'同一个窗口编号，不用再抢');assert.strictEqual(ops('open'),1);await talk();await wait(500);
 assert.strictEqual(last('heard').headers['X-Voice-Page'],'pageone');assert.strictEqual(last('heard').headers['X-Board-Token'],'口令');assert.strictEqual(last('talk').headers['X-Voice-Locked'],'1');
 assert.deepStrictEqual(last('talk').body,{text:'现在谁在等我',pane_id:'w1:p1',voice:'xiaoyi',on:'/s/w1:p2',at:'w1:p2',heard:true});assert.ok(ops('cue')>=0);
 assert.strictEqual(last('tts').body.text,'论文在等你回话，还有三件事要你定');assert.deepStrictEqual(app.sounds,['AAEC/w==']);assert.strictEqual(ops('recognize')>0,true);
 const heard=count('heard');for(let i=0;i<9;i++)chunk(.1);await wait(100);assert.strictEqual(count('heard'),heard,'念的时候不听');
 await wait(4000);world.__tnSoundEnd();await wait(6000);await talk();await wait(500);assert.strictEqual(count('talk'),2);assert.strictEqual(app.over.length,0);''')

    def test_brings_the_ball_to_the_phone(self):
        self.run_js("assert.strictEqual(ops('look'),0,'没画好就不送，手机用原来那张')")
        with patch.object(pocket.ball, 'look', return_value=dict(image='iVBORw0K+/=', play=dict(over=dict(cell=1)))):
            self.run_js("assert.deepStrictEqual(app.ops.filter(one=>one.op==='look'),[{op:'look',image:'iVBORw0K+/=',play:{over:{cell:1}}}]);assert.strictEqual(app.over.length,0)", js=pocket.script())

    def test_sharp_mac_works_while_locked(self):
        self.run_js("""server.sharp=true;server.mac={text:'电脑听到的',sharp:true};await wait(100);await talk();await wait(500);assert.ok(last('transcribe').audio);assert.strictEqual(last('talk').body.text,'电脑听到的');
 assert.strictEqual(count('note'),0);""", before='server.sharp=true;const later=tower.later;tower.later=(id,ms)=>{assert.ok(Number.isFinite(ms),"时限要是个数");later(id,ms)};')

    def test_takes_over_what_was_going_on(self):
        ask = json.dumps(dict(ask='prompt=%E8%B0%81&pane_id=w1%3Ap1&after=x', text='谁', pane='w1:p1', at=10**12))
        self.run_js('''await wait(600);assert.strictEqual(count('talk'),0,'不重复提问');assert.ok(last('reply').path.includes('prompt=%E8%B0%81'));assert.strictEqual(app.sounds.length,1);''',
                    passes={'tower.voice.owner': 'pageone', 'tower.voice.carry': ask})
        self.run_js('''await wait(100);assert.strictEqual(last('tts').body.text,'还有三件事');''',
                    passes={'tower.voice.owner': 'pageone', 'tower.voice.carry': json.dumps(dict(say='还有三件事', at=10**12))})

    def test_hands_back_when_the_page_returns(self):
        self.run_js('''
 await talk();await wait(500);assert.strictEqual(app.sounds.length,1);clock+=2000;const left=JSON.parse(world.__tnPocketEnd());
 assert.strictEqual(JSON.parse(left.passes['tower.voice.carry']).say,'还有三件事要你定');assert.strictEqual(left.passes['tower.voice.owner'],'pageone');assert.ok(Number(left.kept['tower.voice.talk'])>1e12);assert.strictEqual(app.quiet,1);
 const before=web.length;await wait(20000);assert.strictEqual(web.length,before,'交还之后不能再动');assert.strictEqual(app.over.length,0);''')

    def test_stops_for_good(self):
        self.run_js('''
 await wait(605000);assert.strictEqual(app.over.length,1);assert.strictEqual(app.over[0][0],'muted');const before=web.length;await wait(30000);assert.strictEqual(web.length,before);''')
        self.run_js('''server.m.active='别的窗口';await wait(6000);assert.deepStrictEqual(app.over.map(one=>one[0]),['elsewhere']);''')
        self.run_js('''server.m.running=false;await wait(6000);assert.deepStrictEqual(app.over.map(one=>one[0]),['off']);''')
        self.run_js('''await wait(100);assert.deepStrictEqual(app.over.map(one=>one[0]),['denied']);''', before='app.dead=true;')

    def test_keeps_going_through_a_bad_network(self):
        self.run_js('''server.down=true;await wait(15000);assert.strictEqual(app.over.length,0);server.down=false;await wait(6000);await talk();await wait(500);assert.strictEqual(count('talk'),1);''')

    def test_wraps_up_after_the_sentence_is_settled(self):
        """用户回来时正说到一半、刚问出去：等落定再还；又走了就接着听。"""
        self.run_js('''
 for(let i=0;i<9;i++)chunk(.1);world.__tnPocketWrap();await wait(300);assert.strictEqual(app.over.length,0,'话没说完');for(let i=0;i<13;i++){chunk(0);await wait(100)}
 await wait(300);assert.strictEqual(app.over[0][0],'back');assert.strictEqual(count('talk'),1);assert.strictEqual(JSON.parse(app.over[0][1].passes['tower.voice.carry']).text,'现在谁在等我');''', before="server.reply={busy:true};")
        self.run_js('''
 for(let i=0;i<9;i++)chunk(.1);world.__tnPocketWrap();await wait(200);world.__tnPocketStay();for(let i=0;i<13;i++){chunk(0);await wait(100)}await wait(1000);assert.strictEqual(app.over.length,0);assert.strictEqual(count('talk'),1);
 world.__tnPocketWrap();await wait(100);assert.strictEqual(app.over.length,1);''')

    def test_does_not_hold_the_microphone_without_a_network(self):
        self.run_js("await wait(120000);assert.deepStrictEqual(app.over.map(one=>one[0]),['lost']);", before='server.down=true;')
        self.run_js("await wait(6000);server.down=true;await wait(60000);assert.strictEqual(app.over.length,0);await wait(60000);assert.deepStrictEqual(app.over.map(one=>one[0]),['lost']);")

    def test_opening_a_session_waits_for_the_page(self):
        self.run_js('''server.handled={handled:true,spoken:'打开额度页',open:'/quota'};await talk();await wait(300);assert.strictEqual(JSON.parse(world.__tnPocketEnd()).goTo,'/quota');''')
        self.run_js('''server.handled={handled:true,spoken:'打开论文完善',open:'/s/w1:p9'};await talk();await wait(300);assert.strictEqual(last('tts').body.text,'打开论文完善');assert.strictEqual(JSON.parse(world.__tnPocketEnd()).goTo,'/s/w1:p9');''')

        self.run_js('''await talk();await wait(1000);assert.strictEqual(last('tts').body.text,'打开论文完善');assert.strictEqual(JSON.parse(world.__tnPocketEnd()).goTo,'/s/w1:p9');''',
                    before="server.reply={turn:'t',busy:false,spoken:'打开论文完善',open:'/s/w1:p9'};")

    @unittest.skipUnless(JSC.is_file(), 'no jsc')
    def test_loads_in_the_engine_the_app_uses(self):
        code = 'globalThis.__tower={given:'+json.dumps(json.dumps(HANDED))+',http(){},later(){},post(){},sound(){},quiet(){},over(){}};\n'+pocket.JS+'\nprint(typeof __tnPocketEnd,btoa(atob("AAEC/w==")),new Date(0).getTime())'
        done = subprocess.run([str(JSC), '-e', code], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.stdout.strip(), 'function AAEC/w== 0', done.stderr)

    def test_tells_the_island_what_was_said(self):
        """灵动岛上要看到刚才的一问一答；没当成对它说的，把那句撤下来。"""
        self.run_js('''
 const words=()=>app.ops.filter(one=>one.op==='words').map(({asked,said})=>[asked,said]);
 await talk();await wait(500);assert.deepStrictEqual(words(),[['现在谁在等我',''],['现在谁在等我','论文在等你回话，还有三件事要你定'],['现在谁在等我','论文在等你回话，还有三件事要你定']]);
 world.__tnSoundEnd();await wait(4000);server.reply={turn:'t',busy:false,spoken:'。'};await talk();await wait(900);assert.deepStrictEqual(words().at(-1),['','']);assert.strictEqual(app.ops.filter(one=>one.op==='words').at(-1).pop,false);
 server.m.news={ids:['n1'],text:'论文做完了'};server.told={taken:true};await wait(6000);assert.deepStrictEqual(words().at(-1),['','论文做完了']);''')

    def test_the_island_shows_the_words_while_they_are_spoken(self):
        """一开口就让岛展开、显示听到的字：一秒最多更新一次，话长了留最后几句；没当成对它说的，换回上一问一答。"""
        self.run_js('''
 const words=()=>app.ops.filter(one=>one.op==='words').map(({asked,said})=>[asked,said]),speak=async n=>{for(let i=0;i<n;i++){chunk(.1);await wait(100)}},hush=async()=>{for(let i=0;i<12;i++){chunk(0);await wait(100)}};
 app.text='现在';await speak(9);assert.deepStrictEqual(words(),[['现在','']],'话没说完就显示');
 const at=[];for(const text of ['现在谁','现在谁在','现在谁在等','现在谁在等我']){app.text=text;const before=words().length;await speak(5);if(words().length>before)at.push(clock)}
 assert.ok(at.length>=1&&at.every((one,i)=>!i||one-at[i-1]>=1000),'更新太密系统会拦');
 app.text='现在谁在等我';await hush();await wait(500);assert.deepStrictEqual(words().at(-1),['现在谁在等我','论文在等你回话，还有三件事要你定']);''')
        self.run_js('''
 const words=()=>app.ops.filter(one=>one.op==='words').map(({asked,said})=>[asked,said]);
 await talk();await wait(500);const round=words().at(-1);world.__tnSoundEnd();await wait(4000);assert.ok(round[1]);
 app.text='前面说了很长的一段'.repeat(9)+'最后这句要看得见';for(let i=0;i<9;i++){chunk(.1);await wait(100)}const [long]=words().at(-1);assert.ok(long.length===60&&long.startsWith('…')&&long.endsWith('最后这句要看得见'),long);await talk();await wait(500);world.__tnSoundEnd();await wait(4000);
 for(let i=0;i<30;i++){app.text='嗯嗯嗯'+'嗯'.repeat(i/8);chunk(.1);await wait(100)}assert.ok(/^嗯{5,}$/.test(words().at(-1)[0])&&!words().at(-1)[1]);app.ops.length=0;
 app.text='';server.heard={text:''};for(let i=0;i<12;i++){chunk(0);await wait(100)}await wait(500);assert.deepStrictEqual(words().at(-1),round,'没说成就还原');assert.ok(!app.ops.some(one=>one.pop),'还原不用展开');''')

    def test_the_island_opens_whenever_someone_speaks(self):
        """他一开口、它一出声，都叫岛开着；它在想、声音还没合成好，不为这个再叫。"""
        self.run_js('''
 const pops=()=>app.ops.filter(one=>one.op==='words'&&one.pop).map(({asked,said})=>[asked,said]),fresh=()=>{app.ops.length=0},words=()=>app.ops.filter(one=>one.op==='words').at(-1);
 const at=[],post=tower.post;tower.post=(id,raw)=>{const body=JSON.parse(raw);if(body.pop)at.push({...body,at:clock});post(id,raw)};
 const began=clock;for(let i=0;i<170;i++){app.text='我想问'+'啊'.repeat(i/5);chunk(.1);await wait(100)}assert.ok(words().asked.startsWith('我想问啊啊啊啊啊'),'字跟着变');
 assert.ok(at[0].pop&&at[0].asked.startsWith('我想问')&&at[0].at-began<=1000,'一开口就展开');assert.strictEqual(at.length,1,'说十七秒也只展开一次');
 app.text='现在谁在等我';server.reply={busy:true};await talk();fresh();await wait(60000);assert.deepStrictEqual(pops(),[],'说完了，它在想的时候不弹');assert.ok(!app.ops.some(one=>/稍等/.test(one.said||'')),'应的那声不写上岛');
 tower.slow=true;server.reply={turn:'t',busy:false,spoken:'论文在等你回话，还有三件事要你定'};await wait(8000);assert.strictEqual(words().said,server.reply.spoken);assert.deepStrictEqual(pops(),[],'声音还没好，先不弹');
 tower.slow=false;tower.held();await wait(300);assert.strictEqual(app.sounds.length,2,'前一声是「稍等」');assert.deepStrictEqual(pops(),[['现在谁在等我',server.reply.spoken]],'一出声就展开');
 world.__tnSoundEnd();fresh();await wait(30000);assert.deepStrictEqual(pops(),[],'念完就让它收起');
 server.handled={handled:true};await talk();await wait(4000);assert.deepStrictEqual(pops(),[['现在谁在等我','']],'一句只弹一次，没有回话就不再弹');
 server.handled=null;server.reply={turn:'t',busy:false,spoken:'发给论文完善：写完摘要，确认吗？',pending:{id:'1',name:'论文完善',text:'写完摘要'}};await talk();fresh();await wait(500);assert.deepStrictEqual(pops(),[['现在谁在等我',server.reply.spoken]],'等确认的也一样');
 world.__tnSoundEnd();await wait(9000);fresh();server.m.news={ids:['n1'],text:'论文做完了'};await wait(6000);assert.deepStrictEqual(pops(),[['','论文做完了']],'派出去的结果，念出来才展开');''', before="const http0=tower.http;tower.http=(...all)=>{if(all[2]==='/voice/tts'&&tower.slow)tower.held=()=>http0(...all);else http0(...all)};")
        ask = json.dumps(dict(ask='prompt=%E8%B0%81&pane_id=w1%3Ap1&after=x', text='谁', pane='w1:p1', at=10**12))
        self.run_js('''await wait(600);const said=app.ops.filter(one=>one.op==='words').map(one=>[one.asked,one.said,!!one.pop]);assert.deepStrictEqual([said[0],said.at(-1)],[['谁','',false],['谁',server.reply.spoken,true]],'离开前问的也一样');''',
                    passes={'tower.voice.owner': 'pageone', 'tower.voice.carry': ask})
        half = json.dumps(dict(said='帮我看看谁在等', at=10**12))
        self.run_js('''server.reply={busy:true};await wait(9000);assert.strictEqual(count('talk'),1);assert.deepStrictEqual(app.ops.filter(one=>one.pop).map(one=>[one.asked,!!one.pop]),[['帮我看看谁在等',true]],'离开时才说到一半的，替他发出去那一刻展开一次');''',
                    before='server.reply={busy:true};', passes={'tower.voice.owner': 'pageone', 'tower.voice.carry': half})

    def test_the_island_opens_when_his_words_only_come_at_the_end(self):
        """手机没法边说边写，说完才由电脑听出来：他一开口就展开，听出来了填上，不再弹一次。"""
        self.run_js('''server.heard=server.mac={text:'现在谁在等我'};server.reply={busy:true};await talk();await wait(9000);assert.ok(last('transcribe'));assert.strictEqual(count('talk'),1);
 assert.deepStrictEqual(app.ops.filter(one=>one.pop).map(one=>[one.asked,one.said,!!one.pop]),[['……','',true]]);assert.strictEqual(app.ops.filter(one=>one.op==='words').at(-1).asked,'现在谁在等我');''',
                    before="const post0=tower.post;tower.post=(id,raw)=>JSON.parse(raw).op==='recognize'?setImmediate(()=>world.__tnBack(id,'听写坏了')):post0(id,raw);")

    def test_the_island_opens_before_the_phone_has_written_anything(self):
        """手机听写慢，头几个字要两三秒才出来：他一开口就先展开，字到了再填，不再弹第二次。"""
        slow = "const post0=tower.post;tower.post=(id,raw)=>{if(JSON.parse(raw).op!=='recognize')return post0(id,raw);app.ops.push(JSON.parse(raw));timers.set('w'+id,clock+2500);late.set('w'+id,id)};const late=new Map(),tick=world.__tnTick;"
        tick = "world.__tnTick=id=>late.has(id)?world.__tnBack(late.get(id),'',{text:app.text}):tick0(id);const tick0=world.__tnTickOwn;"
        pops = "const pops=()=>app.ops.filter(one=>one.pop).map(one=>one.asked),speak=async(ms,loud=.1)=>{for(let i=0;i<ms/100;i++){chunk(loud);await wait(100)}};"
        slowly = "world.__tnTickOwn=world.__tnTick;"+tick+pops
        self.run_js(slowly+'''
 app.text='现在谁在等我';await speak(900);assert.deepStrictEqual(pops(),['……'],'一秒内就展开');await speak(3000);
 assert.strictEqual(app.ops.filter(one=>one.op==='words').at(-1).asked,'现在谁在等我','字到了就填上');assert.strictEqual(pops().length,1);''', before=slow)
        self.run_js(slowly+'''
 app.text='';server.heard={text:'',quiet:true};await speak(300);await speak(3000,0);assert.deepStrictEqual(pops(),[],'咳一声不弹');
 await speak(900);assert.strictEqual(pops().length,1);await speak(9000,0);const back=app.ops.filter(one=>one.op==='words').at(-1);assert.deepStrictEqual([back.asked,back.said,back.pop],['','',false],'只是响声就撤下来');
 for(let n=0;n<5;n++){await speak(900);await speak(6000,0)}assert.strictEqual(pops().length,1,'猜错过一回，短短一响不再弹');
 await speak(1400);assert.strictEqual(pops().length,1);await speak(800);assert.strictEqual(pops().length,2,'一直在出声，多半是真在说：照样展开，不等听出字');await speak(9000,0);
 await speak(2500);assert.strictEqual(pops().length,2,'又猜错，再等久一点');await speak(1000);assert.strictEqual(pops().length,3,'长话最晚三秒多也要展开');await speak(9000,0);
 app.text='现在谁在等我';server.heard={text:app.text};await speak(2000);await speak(6000,0);world.__tnSoundEnd();await speak(3000,0);app.text='';server.heard={text:'',quiet:true};const was=pops().length;await speak(900);assert.strictEqual(pops().length,was+1,'听成过一句，又回到半秒多就展开');''', before=slow)

    def test_the_answer_stays_while_there_is_noise(self):
        """念着时旁边有响声：停下来听，岛上还是正念的答案；听出他在说话才换成他的话。"""
        deaf = "app.cutin=true;app.long=40;const post0=tower.post;tower.post=(id,raw)=>JSON.parse(raw).op==='recognize'&&app.deaf?setImmediate(()=>world.__tnBack(id,'听写坏了')):post0(id,raw);"
        self.run_js('''
 server.reply={turn:'t',busy:false,spoken:'论文在等你回话。'.repeat(20)};await talk();await wait(3000);app.deaf=true;app.ops.length=0;
 for(let i=0;i<20;i++){chunk(.1);await wait(100)}assert.ok(ops('hold')>=1,'停下来听了');const words=()=>app.ops.filter(one=>one.op==='words');
 assert.ok(words().every(one=>one.said.includes('论文在等你')&&!one.pop),JSON.stringify(words()));
 app.deaf=false;for(let i=0;i<40;i++){app.text='等一下先别念'+'啊'.repeat(i/5);chunk(.1);await wait(100)}assert.ok(words().at(-1).asked.startsWith('等一下先别念'));''', before=deaf)

    def test_an_early_opening_gives_up(self):
        """先展开了却一直听不出字：十秒就撤下，不撑到断句，也不再弹。静音不算猜错，取消静音后照样一开口就展开。"""
        slow = "const post0=tower.post;tower.post=(id,raw)=>{if(JSON.parse(raw).op!=='recognize')return post0(id,raw);app.ops.push(JSON.parse(raw));if(app.text)back(id,{text:app.text})};"
        self.run_js('''
 app.text='';for(let i=0;i<140;i++){chunk(.1);await wait(100)}const words=()=>app.ops.filter(one=>one.op==='words');
 assert.deepStrictEqual(words().map(one=>[one.asked,one.pop]),[['……',true],['',false]],JSON.stringify(words()));''', before=slow)
        self.run_js('''
 app.text='';server.heard={text:'',quiet:true};for(let i=0;i<600;i++){chunk(.1);await wait(100)}
 const pops=app.ops.filter(one=>one.pop).length;assert.ok(pops<=4,'听写坏了、又连着响：分不清是不是在说长话，每段录音最多弹一次，这回一分钟弹了 '+pops+' 次');''', before=slow)
        self.run_js('''
 app.text='';server.heard={text:'',quiet:true};for(let n=0;n<10;n++){for(let i=0;i<60;i++){chunk(i<40?.1:0);await wait(100)}}
 const pops=app.ops.filter(one=>one.pop).length;assert.ok(pops<=3,'一阵一阵地响，越往后越不容易弹：十阵弹了 '+pops+' 次');''', before=slow)
        self.run_js('''
 app.text='';const pops=()=>app.ops.filter(one=>one.pop).length,speak=async()=>{for(let i=0;i<9;i++){chunk(.1);await wait(100)}};
 await speak();assert.strictEqual(pops(),1);world.__tnPocketMute();await wait(4000);world.__tnPocketMute();await wait(4000);await speak();assert.strictEqual(pops(),2,'静音前那次不算猜错');''', before=slow)

    def test_the_island_opens_once_for_him_and_once_for_the_answer(self):
        """说得长、说得短都一样：开口叫一次，开始念叫一次，念得再久也不再叫。"""
        for long in (9, 30, 50):
            self.run_js(f'const LONG={long};'+'''
 const at=[],post=tower.post;tower.post=(id,raw)=>{const body=JSON.parse(raw);if(body.op==='words')at.push([body.pop?'pop':'',body.said]);post(id,raw)};
 for(let i=0;i<LONG;i++){app.text='现在谁在等我'+'呀'.repeat(i/4);chunk(.1);await wait(100)}for(let i=0;i<11;i++){chunk(0);await wait(100)}await wait(16000);assert.strictEqual(app.sounds.length,1);
 assert.deepStrictEqual(at.filter(one=>one[0]),[['pop',''],['pop',server.reply.spoken]],JSON.stringify(at));world.__tnSoundEnd();await wait(30000);assert.strictEqual(at.filter(one=>one[0]).length,2);''', before='app.long=17;')

    def test_the_island_stays_until_the_answer_is_read_out(self):
        """他一开口就开着，说完、在想、在念都不收，念完两秒才收：中间不缩一下、不弹一下。"""
        for long in (3, 40):
            self.run_js(f'app.long={long};'+self.TURNS+'''
 server.reply={busy:true};await speak(12);await speak(11,0);await wait(4000);server.reply={turn:'t',busy:false,spoken:'论文在等你回话。'.repeat(20)};await wait(app.long*1000);
 assert.deepStrictEqual(turns.map(one=>[one.pop,one.asked,one.said.slice(0,8)]),[[true,'现在谁在等我',''],[true,'现在谁在等我','论文在等你回话。']],JSON.stringify(turns));
 assert.ok(turns[0].stay>=60&&turns[1].stay>app.long&&turns[1].stay<app.long+20,'告诉 App 至少还要开多久');const ended=clock;world.__tnSoundEnd();await wait(30000);
 assert.deepStrictEqual(turns.slice(2).map(one=>one.pop),[false]);assert.ok(turns[2].at-ended>=1500&&turns[2].at-ended<=3500,'念完两秒左右收 '+(turns[2].at-ended));''', before='app.text="现在谁在等我";')

    def test_the_island_closes_when_thinking_takes_long(self):
        """想了十几秒还没想好：先收，别一直挡着；出声时再开。"""
        self.run_js(self.TURNS+'''
 server.reply={busy:true};await speak(12);await speak(11,0);const asked=clock;await wait(9000);assert.deepStrictEqual(turns.map(one=>one.pop),[true]);await wait(21000);
 assert.deepStrictEqual(turns.map(one=>one.pop),[true,false]);assert.ok(turns[1].at-asked<=14000);
 server.reply={turn:'t',busy:false,spoken:'论文在等你回话'};await wait(3000);assert.deepStrictEqual(turns.map(one=>one.pop),[true,false,true]);world.__tnSoundEnd();await wait(9000);assert.deepStrictEqual(turns.map(one=>one.pop),[true,false,true,false]);''', before='app.text="现在谁在等我";')

    def test_speaking_while_it_thinks_is_heard_and_leaves_the_island_alone(self):
        """锁屏后，它在想时又说一句：听得到、换成这句；岛上不闪「……」，也不收掉。"""
        self.run_js(self.TURNS+'''
 server.reply={busy:true};await speak(12);await speak(11,0);assert.strictEqual(count('talk'),1);app.text='换成论文那个';server.heard={text:'换成论文那个'};await speak(12);
 assert.deepStrictEqual(turns.map(one=>one.asked),['现在谁在等我'],JSON.stringify(turns));await speak(11,0);await wait(1500);assert.strictEqual(count('talk'),2);assert.strictEqual(last('heard').body.text,'换成论文那个');
 assert.ok(turns.every(one=>one.pop!==false&&one.asked!=='……'),JSON.stringify(turns));assert.strictEqual(turns.at(-1).asked,'换成论文那个');''', before='app.cutin=true;app.text="现在谁在等我";')

    def test_the_island_stays_when_he_speaks_again(self):
        """刚念完他接着说：不收，换成他的话；没有回话的吩咐，说完两秒多收。"""
        self.run_js(self.TURNS+'''
 await speak(12);await speak(11,0);await wait(3000);world.__tnSoundEnd();await wait(1000);server.handled={handled:true};await speak(30);assert.ok(turns.every(one=>one.pop),JSON.stringify(turns));
 await speak(11,0);await wait(6000);assert.strictEqual(turns.at(-1).pop,false);assert.strictEqual(turns.filter(one=>one.pop===false).length,1);''', before='app.text="现在谁在等我";')

    def test_the_island_stays_when_he_speaks_just_before_it_closes(self):
        """正要收的时候他又开口，听写还慢：说得长、只说一个字，都不先收再弹。"""
        slow = 'app.text="现在谁在等我";const quick=tower.post,held=[];tower.post=(id,raw)=>{if(tower.slow&&JSON.parse(raw).op==="recognize")held.push([clock+1500,id,raw]);else quick(id,raw)};'
        for gap, long in ((23, 20), (19, 20), (23, 4), (13, 4)):
            self.run_js(self.TURNS+f'const GAP={gap},LONG={long};'+'''
 const go=async(n,loud)=>{for(let i=0;i<n;i++){await speak(1,loud);while(held.length&&held[0][0]<=clock){quick(...held.shift().slice(1));await flush()}}};
 await speak(12);await speak(11,0);await wait(3000);world.__tnSoundEnd();tower.slow=true;server.reply={busy:true};await go(GAP,0);await go(LONG,.1);await go(60,0);
 assert.strictEqual(count('talk'),2);assert.ok(turns.length>2&&turns.every(one=>one.pop),[GAP,LONG]+' '+JSON.stringify(turns.map(one=>[one.at-turns[1].at,one.pop,one.asked])));''', before=slow)

    def test_the_island_closes_even_when_it_is_noisy(self):
        """念完以后屋里一直有短促的响声：状态来回闪，岛照样两三秒收起。"""
        self.run_js(self.TURNS+'''
 await speak(12);await speak(11,0);await wait(3000);app.text='';server.heard={text:'',quiet:true};const ended=clock;world.__tnSoundEnd();for(let n=0;n<9;n++){await speak(3);await speak(9,0)}
 assert.deepStrictEqual(turns.slice(2).map(one=>one.pop),[false],JSON.stringify(turns));assert.ok(turns[2].at-ended<=4000);''', before='app.text="现在谁在等我";')

    def test_the_island_leaves_time_to_read(self):
        """声音合不出来、只能看字的：字越多留得越久，最多十五秒。"""
        fails = "const http0=tower.http;tower.http=(id,method,path,...rest)=>path==='/voice/tts'?setImmediate(()=>world.__tnBack(id,'合成不了')):http0(id,method,path,...rest);"
        for words, least, most in ((8, 3000, 7000), (400, 13000, 18000)):
            self.run_js(self.TURNS+f'const WORDS={words},LEAST={least},MOST={most};'+'''
 server.reply={turn:'t',busy:false,spoken:'字'.repeat(WORDS)};await speak(12);await speak(11,0);await wait(700);const shown=app.ops.filter(one=>one.op==='words').at(-1);assert.ok(shown.said.startsWith('字'));const at=clock;await wait(40000);
 assert.strictEqual(turns.at(-1).pop,false);assert.strictEqual(turns.filter(one=>one.pop===false).length,1);assert.ok(turns.at(-1).at-at>=LEAST&&turns.at(-1).at-at<=MOST,'留了 '+(turns.at(-1).at-at));''', before='app.text="现在谁在等我";'+fails)

    def test_the_island_closes_when_it_was_only_noise(self):
        """一直有响声，先被误听出一个字，后面再听不出字：撤下那个字，让岛收起，不一直撑着。"""
        self.run_js('''
 const pops=()=>app.ops.filter(one=>one.pop).length;app.text='嗯';for(let i=0;i<9;i++){chunk(.1);await wait(100)}assert.strictEqual(pops(),1);
 app.text='';for(let i=0;i<50;i++){chunk(.1);await wait(100)}const back=app.ops.filter(one=>one.op==='words').at(-1);assert.deepStrictEqual([back.asked,back.said,back.pop],['','',false],'撤下来，没送成的展开也作废');
 const seen=pops();for(let i=0;i<600;i++){chunk(.1);await wait(100)}assert.strictEqual(seen,1);assert.strictEqual(pops(),seen,'不再弹');
 app.text='现在谁在等我';for(let i=0;i<9;i++){chunk(.1);await wait(100)}assert.strictEqual(pops(),seen+1,'真开口了照样展开');''')

    def test_the_island_stays_shut_when_he_ends_it_first(self):
        """声音还在合成他就点了结束：不弹。"""
        self.run_js('''await talk();app.ops.length=0;await wait(1000);assert.ok(tower.held);world.__tnPocketOver();await wait(500);assert.strictEqual(app.over.length,1);assert.strictEqual(app.ops.filter(one=>one.pop).length,0);''',
                    before="const http0=tower.http;tower.http=(...all)=>{if(all[2]==='/voice/tts')tower.held=true;else http0(...all)};")

    def test_the_island_opens_when_the_voice_fails(self):
        """声音合不出来：没有声音可等，直接展开给他看字。"""
        self.run_js('''await talk();await wait(1000);assert.strictEqual(app.sounds.length,0);const pops=app.ops.filter(one=>one.pop&&one.said);assert.strictEqual(pops.length,1);assert.strictEqual(pops[0].said,server.reply.spoken);
 app.ops.length=0;await wait(20000);assert.strictEqual(app.ops.filter(one=>one.pop).length,0);''', before="const http0=tower.http;tower.http=(id,method,path,...rest)=>path==='/voice/tts'?setImmediate(()=>world.__tnBack(id,'合成不了')):http0(id,method,path,...rest);")

    def test_one_failed_voice_does_not_confuse_the_next_round(self):
        """合成失败过一次：还没念成之前，派出去的结果直接展开给他看字；下一句照常等出声，合成时取消的不弹；念成了就都恢复。"""
        before = "const http0=tower.http;tower.bad=true;tower.http=(...all)=>all[2]!=='/voice/tts'?http0(...all):tower.bad?setImmediate(()=>world.__tnBack(all[0],'合成不了')):tower.slow?tower.held=()=>http0(...all):http0(...all);const pops=()=>app.ops.filter(one=>one.pop&&one.said).map(one=>[one.asked,one.said]);"
        self.run_js('''await talk();await wait(1000);assert.strictEqual(pops().length,1);await wait(9000);app.ops.length=0;
 server.m.news={ids:['n1'],text:'论文做完了'};await wait(12000);assert.deepStrictEqual(pops(),[['','论文做完了']],'念不出来，展开一次给他看');app.ops.length=0;server.m.tell=false;server.m.news={ids:['n3'],text:'合同改好了'};await wait(6000);assert.ok(app.ops.some(one=>one.said==='合同改好了'));assert.deepStrictEqual(pops(),[],'选了问了才念的不弹');server.m.tell=true;server.m.news=null;
 app.ops.length=0;tower.bad=false;await talk();await wait(1000);assert.strictEqual(app.sounds.length,1);assert.deepStrictEqual(pops(),[['现在谁在等我',server.reply.spoken]],'出声才展开，只一次');world.__tnSoundEnd();await wait(9000);
 app.ops.length=0;server.m.news={ids:['n2'],text:'接单分析好了'};await wait(6000);assert.strictEqual(app.sounds.length,2,'念成过就又会念了');''', before=before)
        self.run_js('''await talk();await wait(9000);app.ops.length=0;tower.bad=false;tower.slow=true;await talk();await wait(1000);assert.ok(tower.held);
 world.__tnPocketOver();await wait(500);assert.strictEqual(app.over.length,1);assert.deepStrictEqual(pops(),[],'还没出声就结束了，不弹');''', before=before)

    def test_the_island_opens_when_he_speaks_right_after(self):
        """刚念完他又开口：照样展开一次。"""
        self.run_js('''const at=[],post=tower.post;tower.post=(id,raw)=>{const body=JSON.parse(raw);if(body.pop)at.push({...body,at:clock});post(id,raw)};
 await talk();await wait(2000);world.__tnSoundEnd();await wait(1000);at.length=0;const began=clock;for(let i=0;i<100;i++){app.text='再问一句'+'啊'.repeat(i/5);chunk(.1);await wait(100)}
 assert.strictEqual(at.length,1,JSON.stringify(at));assert.ok(at[0].at-began<=1000&&at[0].asked.startsWith('再问一句')&&!at[0].said);''')

    def test_the_answer_on_the_island_follows_the_voice(self):
        """岛和锁屏卡上只放得下三行：念着每隔几秒翻到正念的那句，不停在开头，也不再弹；念完换回整段。"""
        parts = ['最急的是语音助手，它等你选锁屏后继续听还是只念完。', '论文初稿在等你挑标题，', '接单分析等你看报价，', '这两件都不急，晚上回来再定也行。', '浏览器那条线已经合并，', '等你在手机上点开试一下。']
        self.run_js(f'const parts={json.dumps(parts)},whole=parts.join("");'+'''
 const sent=[],post=tower.post;tower.post=(id,raw)=>{const body=JSON.parse(raw);if(body.op==='words'&&body.said)sent.push({...body,at:clock});post(id,raw)};
 app.long=22;server.reply={turn:'t',busy:false,spoken:whole};await talk();await wait(500);assert.deepStrictEqual(sent.map(one=>[one.said,!!one.pop]),[[whole,false],[whole,true]],'刚开始念，从头显示');
 const began=sent[1].at;await wait(21000);const turns=sent.slice(2);assert.strictEqual(turns.length,4,'念二十二秒，翻四次');assert.ok(turns.every(one=>!('pop' in one)),'只换字');
 for(const one of turns){const at=whole.length-one.said.length;assert.ok(whole.endsWith(one.said)&&(at===0||'。，'.includes(whole[at-1])),'从一句的开头起');
  const due=(one.at-began)/22000*whole.length;assert.ok(at<=due+1&&due-at<30,'翻到的就是正念的那句 '+at+' '+due)}
 assert.ok(turns.every((one,i)=>!i||one.said.length<turns[i-1].said.length),'一次比一次往后');assert.ok(turns.every(one=>one.asked==='现在谁在等我'));
 world.__tnSoundEnd();const before=sent.length,page=sent.at(-1).said;await wait(4000);assert.deepStrictEqual(sent.slice(before).map(one=>[one.said,one.pop]),[[page,false]],'刚念完：岛收起，字先不动');await wait(8000);assert.deepStrictEqual(sent.slice(before+1).map(one=>[one.said,one.pop]),[[whole,undefined]],'换回整段，长按还看得全');''')

    def test_turning_never_cuts_an_amount_or_mixes_things_up(self):
        """「1,280 元」不能翻成「280 元」；念着被插了一声，接着念时还停在那一页；接着念别的结果时，不把它的字配到上一问下面。"""
        self.run_js('''
 const said=()=>app.ops.filter(one=>one.op==='words'&&one.said).map(one=>one.said);
 app.long=12;server.reply={turn:'t',busy:false,spoken:'这个月的开销我算好了，房租水电加上吃饭和路上花的一共是 1,280 元比上个月多了三成左右'};await talk();await wait(11500);
 assert.ok(said().length>=3);assert.ok(said().every(one=>one.includes('1,280 元')),said().join(' | '));''')
        self.run_js('''
 const words=()=>app.ops.filter(one=>one.op==='words'),whole=Array.from({length:20},(_,i)=>'第'+(i+10)+'件在等你回话。').join('');
 server.reply={turn:'t',busy:false,spoken:whole};await talk();await wait(12000);const at=words().at(-1).said;assert.ok(whole.endsWith(at)&&at!==whole,'已经翻过页');const seen=words().length;
 app.sounding=true;app.text='旁边有人在说话';server.heard={text:'',quiet:true};for(let i=0;i<14;i++){chunk(.1);await wait(100)}app.text='';for(let i=0;i<80&&!ops('go');i++){chunk(0);await wait(100)}
 assert.ok(ops('hold')>=1&&ops('go')>=1);const after=words().slice(seen);assert.ok(after.some(one=>one.asked==='旁边有人在说话'),JSON.stringify(after));assert.ok(after.at(-1).said&&after.every(one=>one.said!==whole),'接着念时还停在那一页 '+JSON.stringify(after));assert.ok(!after.some(one=>one.pop&&one.said),'接着念不用再弹一次');''', before="app.cutin=true;app.long=40;")
        self.run_js('''
 app.long=1;await talk();await wait(400);const words=()=>app.ops.filter(one=>one.op==='words').at(-1);assert.strictEqual(app.sounds.length,1);
 app.long=30;world.__tnSoundEnd();server.m.news={ids:['n1'],text:'论文做完了，等你看。'};for(let i=0;i<60&&app.sounds.length<2;i++)await wait(100);assert.strictEqual(app.sounds.length,2,'上回没念成的又来念');
 await wait(6000);assert.deepStrictEqual([words().asked,words().said],['','论文做完了，等你看。']);''', kept={'tower.voice.talk': '1000000000000', 'tower.voice.shown': 'n1论文做完了，等你看。'})

    def test_a_short_answer_is_sent_once(self):
        """一页就念完的：没翻过页，不用换回来。"""
        self.run_js('''
 app.long=5.4;await talk();await wait(12000);assert.strictEqual(app.sounds.length,1);assert.strictEqual(app.ops.filter(one=>one.op==='words').length,3,'问的、答的、出声展开');''')

    def test_the_whole_answer_comes_back_after_a_false_start(self):
        """刚念完、还停在最后一页时响了一阵没听成：撤下「……」以后照样换回整段。"""
        self.run_js('''
 const words=()=>app.ops.filter(one=>one.op==='words').at(-1),whole=Array.from({length:20},(_,i)=>'第'+(i+10)+'件在等你回话。').join('');
 app.long=20;server.reply={turn:'t',busy:false,spoken:whole};await talk();await wait(19500);const at=words().said;assert.ok(whole.endsWith(at)&&at!==whole,'翻过页');world.__tnSoundEnd();
 tower.deaf=true;app.text='';server.heard={text:'',quiet:true};for(let i=0;i<112;i++){chunk(.1);await wait(100)}assert.strictEqual(app.ops.filter(one=>one.asked==='……').length,1,'只猜过一次');for(let i=0;i<150;i++){chunk(0);await wait(100)}
 assert.strictEqual(words().said,whole,JSON.stringify(words()));''', before="const post0=tower.post;tower.post=(id,raw)=>JSON.parse(raw).op==='recognize'&&tower.deaf?app.ops.push(JSON.parse(raw)):post0(id,raw);")

    def test_the_answer_goes_on_after_someone_else_makes_a_sound(self):
        """念着被插了一声，又接着念：岛上还是正念的答案，接着往后翻，也不收起来。"""
        for text in ('旁边有人在说话', None):          # None：手机没听写成，停着听的时候没有字
            self.run_js(f'const heardText={json.dumps(text)};'+'''
 const at=[],post=tower.post;tower.post=(id,raw)=>{const body=JSON.parse(raw);if(body.op==='words')at.push({...body,at:clock});if(body.op==='recognize'&&app.sounding&&heardText===null)return setImmediate(()=>world.__tnBack(id,'听写坏了'));post(id,raw)};
 server.reply={turn:'t',busy:false,spoken:'论文在等你回话。'.repeat(20)};await talk();await wait(1500);assert.strictEqual(ops('play'),1);
 app.sounding=true;app.text=heardText||'';server.heard=server.mac={text:'',quiet:true};await wait(3000);for(let i=0;i<14;i++){chunk(.1);await wait(100)}app.text='';for(let i=0;i<80&&!ops('go');i++){chunk(0);await wait(100)}
 assert.ok(ops('hold')>=1&&ops('go')>=1,'停过，又接着念 '+ops('hold')+' '+ops('go'));const went=clock;for(let i=0;i<200;i++){chunk(0);await wait(100)}
 const after=at.filter(one=>one.at>went);assert.ok(after.length>=3&&after.every(one=>one.said&&!('pop' in one)),'接着念的二十秒里照样翻 '+JSON.stringify(after));assert.ok(!at.some(one=>one.pop===false),'停下来听的时候也不收');''', before="app.cutin=true;app.long=40;")

    def test_the_island_shows_his_words_when_he_cuts_in(self):
        """念着被他打断：展开一次，写的是他正说的话，不把念到一半的答案翻回来。"""
        self.run_js('''
 server.reply={turn:'t',busy:false,spoken:'论文在等你回话。'.repeat(20)};await talk();await wait(3000);app.ops.length=0;
 for(let i=0;i<80;i++){app.text='我想插一句'+'啊'.repeat(i/5);chunk(.1);await wait(100)}assert.ok(ops('hold')>=1);const words=app.ops.filter(one=>one.op==='words'),mine=words.findIndex(one=>one.asked.startsWith('我想插一句'));
 assert.ok(mine>=0);assert.ok(words[mine].pop);assert.strictEqual(words.slice(mine).filter(one=>one.pop).length,1);assert.ok(words.slice(mine).every(one=>!one.said&&one.asked.startsWith('我想插一句')),JSON.stringify(words.slice(mine)));''', before="app.cutin=true;app.long=40;")

    def test_the_island_forgets_the_last_session(self):
        """正说着，语音前台换了会话：上个会话的一问一答不能再盖回来。"""
        self.run_js('''
 const words=()=>app.ops.filter(one=>one.op==='words').map(({asked,said})=>[asked,said]);
 await talk();await wait(500);world.__tnSoundEnd();await wait(4000);app.text='那论文';server.heard={text:''};let seen=words().length;
 server.m={...server.m,pane_id:'w1:p7'};for(let i=0;i<60;i++){app.text='那论文'+'啊'.repeat(i/5);chunk(.1);await wait(100)}app.text='';for(let i=0;i<12;i++){chunk(0);await wait(100)}
 const after=words().slice(seen);assert.ok(after.some(one=>one.join()===','),JSON.stringify(after));assert.ok(!after.some(one=>one[1]),JSON.stringify(after));''')

    def test_muting_from_the_island(self):
        """后台关了麦克风就开不回来：点静音只是不听，麦克风留着；再点接着听。静音太久、点结束都放开。"""
        self.run_js('''
 const phases=()=>app.ops.filter(one=>one.op==='phase').map(one=>one.muted),before=count('heard');
 world.__tnPocketMute();await wait(300);assert.strictEqual(phases().at(-1),true);await talk();await wait(500);assert.strictEqual(count('heard'),before,'静音时说的不算');assert.strictEqual(app.over.length,0);
 world.__tnPocketMute();await wait(300);assert.strictEqual(phases().at(-1),false);await talk();await wait(500);assert.strictEqual(count('talk'),1);assert.strictEqual(app.over.length,0);
 world.__tnPocketMute();await wait(5000);assert.strictEqual(app.sounds.length,1,'正念着的念完');world.__tnSoundEnd();await wait(590000);assert.strictEqual(app.over.length,0);await wait(20000);assert.deepStrictEqual(app.over.map(one=>one[0]),['muted']);''')

    def test_switches_voice_while_locked(self):
        """锁着屏说换成小黑：当场换，回到页面也还是小黑。"""
        self.run_js('''
 server.handled={handled:true,spoken:'好，换成小黑了',voice:'xiaohei'};await talk();await wait(500);
 assert.deepStrictEqual([last('tts').body.text,last('tts').body.voice],['好，换成小黑了','xiaohei']);assert.strictEqual(app.over.length,0);
 world.__tnPocketOver();await wait(100);assert.strictEqual(app.over[0][1].kept['tower.voice.speaker'],'xiaohei');''')

    def test_ending_from_the_island(self):
        self.run_js('''
 await talk();await wait(500);assert.strictEqual(app.sounds.length,1);world.__tnPocketOver();await wait(100);assert.strictEqual(app.over.length,1);const [,left]=app.over[0];
 assert.strictEqual(left.kept['tower.voice.muted'],'1','回来是静音的');assert.ok(!left.passes['tower.voice.carry'],'没念完的不再念');assert.ok(app.quiet>0);''')

    def test_island_trouble_is_noted(self):
        self.run_js('''world.__tnIsland('没更新');await wait(100);assert.deepStrictEqual(last('note').body,{what:'island',why:'没更新',at:0});''')

    def test_island_hears_the_real_state(self):
        """网页平时只报 calm，免得四边亮起来；锁屏后这份没有四边，要照实报，灵动岛才写得对。"""
        self.run_js('''
 const phases=()=>app.ops.filter(one=>one.op==='phase').map(one=>one.phase);await talk();await wait(500);for(const one of ['hearing','thinking','speaking'])assert.ok(phases().includes(one),phases().join());assert.ok(!phases().includes('calm'));''')

    def test_island_shows_waiting_for_the_name(self):
        """叫小克才理的方式锁屏后照样算数：没叫的不发，灵动岛写着要先叫。"""
        self.run_js('''
 const phases=()=>app.ops.filter(one=>one.op==='phase').map(one=>one.phase);app.text='今天吃什么';await talk();await wait(500);assert.strictEqual(count('talk'),0);assert.strictEqual(count('heard'),0);assert.strictEqual(phases().at(-1),'standby');
 app.text='小克，现在谁在等我';await talk();await wait(500);assert.strictEqual(count('talk'),1);assert.strictEqual(last('heard').body.text,'现在谁在等我');''', kept={'tower.voice.talk': '1000000000000', 'tower.voice.wake': '1'})


if __name__ == '__main__':
    unittest.main()
