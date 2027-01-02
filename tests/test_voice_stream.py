"""长回答先念第一句，后面的念着时再合成：接得上、打断得了、续得上，对外还是一整段。"""
import shutil
import unittest
from unittest.mock import patch

from tests import test_voice_page_js as page
from tests.test_voice_desk_cutin import DESK, TALK
from tower_plugins.voice.ui import mirror_voice_routes as routes

ONE, TWO = '论文在等你挑标题。', '图改好了，还有三件事没做完，不急，晚上再说。'
THREE = '表格那边也重新跑过一遍了，数字和昨天的对得上，没有发现新的问题，参考文献还差两条没补齐，等你回来再看一眼就可以了，别的都不用你管，先去吃饭。'
ALL = ONE+TWO+THREE
# 露出正在放的那个，好查念到哪儿了
PEEK = page.page.JS.removeprefix('<script>').removesuffix('</script>').replace('function pieces(', 'window.__now=()=>player;function pieces(')
# 选了自己练的声音、那头装好了；每截多长由 lens 定，按要的先后
OURS = "server.m.windows='ready';store['tower.voice.speaker']='xiaobai';"
START = TALK.split("server.reply=")[0]+f"""const begin=async(text='{ALL}')=>{{server.reply={{turn:'t',busy:false,spoken:text}};await say();await poll();await flush()}},parts=()=>posts.filter(p=>p[0]==='tts').map(p=>p[1]);
const over=async()=>{{const one=voices.at(-1);one.ended=one.paused=true;one.onended?.();await flush()}};"""


@unittest.skipUnless(shutil.which('node'), 'node not found')
class Stream(unittest.TestCase):
    run_page = page.VoicePageJs.run_js

    def desk(self, scene, before=''):
        self.run_page(START+scene, before=DESK+OURS+before, script=PEEK)

    def test_first_sentence_speaks_while_the_rest_is_made(self):
        """头一句到手就开口，不等后面的；短截按句号/超长逗号切，全念完才算完，一个字不漏。"""
        self.desk(f"""await begin();assert.strictEqual(phase(),'speaking');assert.strictEqual(voices.length,1);
 assert.deepStrictEqual(parts().map(p=>[p.text,p.more]),[['{ONE}',undefined],['{TWO}',true]]);
 while(phase()==='speaking')await over();
 assert.strictEqual(parts().map(p=>p.text).join(''),'{ALL}');
 assert.ok(parts().length>=3&&parts().every(p=>p.text.length<=42),parts().map(p=>p.text.length));""")

    def test_short_or_other_voices_stay_whole(self):
        self.desk(f"""await begin('{ONE}好。');assert.strictEqual(parts().length,1);""")
        self.desk(f"""await begin();assert.strictEqual(parts().length,1);""", "server.m.windows='loading';")
        self.desk(f"""await begin();assert.strictEqual(parts().length,1);""", "store['tower.voice.speaker']='xiaoyi';")
        quoted = '给个人总管发「先看看第一章。再把第二章重写一遍，写完告诉我」，确认吗？'
        self.desk(f"""await begin('{quoted}');assert.strictEqual(parts().length,1,'引号里的不拆');""")
        nums = '你好呀，先听我说。今天这笔账一共要付给对方差不多正好是10,000元，而且会议改到明天上午10:30和下午14：20准时开始，请大家提前到场不要迟到。'
        self.desk(f"""await begin('{nums}');while(phase()==='speaking')await over();
 const all=parts().map(p=>p.text);assert.strictEqual(all.join(''),'{nums}');
 assert.ok(all.some(t=>t.includes('10,000元'))&&all.some(t=>t.includes('10:30'))&&all.some(t=>t.includes('14：20')),all);""")

    def test_waits_for_a_late_part(self):
        """后一截还没合成好：算还在念，不提前收尾；到了马上接上。这时打断照样停得住，迟到的不会冒出来。"""
        slow = "let give=[];const quick=global.fetch;global.fetch=async(url,opts={})=>{const got=await quick(url,opts);if(url==='/voice/tts'&&JSON.parse(opts.body).more)await new Promise(ok=>give.push(ok));return got};"
        self.desk("""await begin();await over();assert.strictEqual(phase(),'speaking');assert.strictEqual(voices.length,1);give.shift()();await flush();await flush();assert.strictEqual(voices.length,2);assert.strictEqual(phase(),'speaking');""", slow)
        self.desk("""await begin();await over();els.orb.onclick();assert.notStrictEqual(phase(),'speaking');give.shift()();await flush();await flush();assert.strictEqual(voices.length,1);""", slow)

    def test_a_part_that_never_comes(self):
        """后一截要两次都不行：收尾，不能一直显示在念。"""
        broken = "const good=global.fetch;let tries=0;global.fetch=async(url,opts={})=>{if(url==='/voice/tts'&&JSON.parse(opts.body).more){tries++;return {ok:false,status:503}}return good(url,opts)};"
        self.desk("""await begin();await over();await flush();assert.strictEqual(tries,2);assert.notStrictEqual(phase(),'speaking');""", broken)

    def test_cut_in_tells_what_was_left(self):
        """念到第二截时插嘴：停的是第二截，没念到的按整段算；听错了从停的地方接着念。"""
        self.desk(f"""await begin();await over();await voice(0,1500);await cut('先说第三件');await flush();assert.ok(voices[1].paused);
 const last=posts.filter(p=>p[0]==='talk').at(-1)[1];assert.strictEqual(last.text,'先说第三件');assert.ok(last.cut&&'{ALL}'.endsWith(last.cut)&&!last.cut.includes('论文在等你'),last.cut);""")
        self.desk("""await begin();await over();await voice(0,1500);glimpsed='先说第三件';server.heard={quiet:true,ok:false};await voice(.3,900);assert.ok(voices[1].paused);await voice(0,1300);assert.ok(!voices[1].paused);assert.ok(voices[0].ended);""")

    def test_leaving_midway_hands_over_the_rest(self):
        """念到第一截就换页：第二截还没念，也要留给下一页。"""
        store = "const gone=[];window.addEventListener=(k,fn)=>{if(k==='pagehide')gone.push(fn)};const sess={};global.sessionStorage={getItem:k=>sess[k]??null,setItem:(k,v)=>{sess[k]=v},removeItem:k=>{delete sess[k]}};"
        for halfway, has in (('', True), ('await over();await voice(0,4000);', False)):
            self.desk(f"""await begin();await voice(0,1000);{halfway}for(const go of gone)go();const rest=JSON.parse(sess['tower.voice.carry']).say;assert.ok('{ALL}'.endsWith(rest)&&rest.includes('先去吃饭'),rest);assert.strictEqual(rest.includes('论文在等你'),{str(has).lower()},rest);""", store)

    def test_stopped_in_the_gap_keeps_what_was_left(self):
        """两截之间插嘴，后一截这时才到：没念到的还是没念到，不能算念完；接着念就从那一截开始。"""
        slow = "let give=[];const quick=global.fetch;global.fetch=async(url,opts={})=>{const got=await quick(url,opts);if(url==='/voice/tts'&&JSON.parse(opts.body).more)await new Promise(ok=>give.push(ok));return got};"
        self.desk("""await begin();await voice(0,9000);await over();const part=window.__now().currentTime/window.__now().duration;assert.ok(part<.3,part);window.__now().hold();give.shift()();await flush();await flush();
 assert.strictEqual(voices.length,1);assert.strictEqual(window.__now().currentTime/window.__now().duration,part);window.__now().go();await flush();assert.strictEqual(voices.length,2);assert.ok(window.__now().currentTime/window.__now().duration<.6);""", slow)

    def test_paused_right_as_a_part_starts(self):
        """后一截刚要响就被暂停，浏览器说「播放被中止」：不是放不出来，接着念还得接得上。"""
        self.desk("""await begin();const plain=global.Audio;let refuse;global.Audio=function(...all){const one=new plain(...all),play=one.play;one.play=()=>{play();return refuse?Promise.resolve():new Promise((_,no)=>refuse=()=>no(Object.assign(Error('中止'),{name:'AbortError'})))};return one};
 await over();window.__now().hold();refuse();await flush();assert.strictEqual(phase(),'speaking');window.__now().go();await flush();assert.ok(!voices[1].paused);assert.strictEqual(phase(),'speaking');""")

    def test_a_part_that_never_answers(self):
        """后一截一直不回话：等一阵就收尾，并说一声看文字。"""
        stuck = "const quick=global.fetch;global.fetch=async(url,opts={})=>url==='/voice/tts'&&JSON.parse(opts.body).more?new Promise(()=>{}):quick(url,opts);"
        self.desk("""await begin();await over();assert.strictEqual(phase(),'speaking');await due(12000);await flush();assert.notStrictEqual(phase(),'speaking');assert.match(els.notice.textContent,/看文字/);""", stuck)

    def test_a_phone_call_stops_it(self):
        """手机来电把这一截掐断，用的也是「念完了」那个信号：没念到头就停下，不能接着放后一截。"""
        for call in ('clock+=1000;window.__tnSaid();', 'clock+=5900;window.__tnSaid(true);', 'clock+=6000;window.__tnSaid();window.__tnSaid(true);'):
            self.run_page(self.PHONE_START+call+"""await flush();await flush();assert.strictEqual(calls('play').length,1);assert.notStrictEqual(phase(),'speaking');""", before=page.PHONE+'app.cutin=true;app.len=6;'+OURS)

    PHONE_START = page.VoicePageJs.SPOKEN+f"""const parts=()=>posts.filter(p=>p[0]==='tts').map(p=>p[1].text);server.reply={{turn:'t',busy:false,spoken:'{ALL}'}};server.heard={{text:'开始'}};talkBox.postMessage=async body=>body.op==='recognize'?{{text:'开始'}}:plainPost(body);await talk();await poll();await flush();"""

    def test_phone_app_reads_part_by_part(self):
        self.run_page(self.PHONE_START+f"""assert.strictEqual(phase(),'speaking');assert.strictEqual(calls('play').length,1);assert.deepStrictEqual(parts(),['{ONE}','{TWO}']);
 while(phase()==='speaking'){{clock+=6000;window.__tnSaid();await flush();await flush()}}
 assert.strictEqual(parts().join(''),'{ALL}');assert.strictEqual(calls('play').length,parts().length);""", before=page.PHONE+'app.cutin=true;app.len=6;'+OURS)

    def test_other_windows_wait_for_the_whole(self):
        """后半截提前要的：别的窗口要等到整段念完，不是从要的那一刻算。"""
        with patch.object(routes, '_talking', ('a'*8, 100+1+10)), patch.object(routes.time, 'monotonic', return_value=100), patch.object(routes, '_action', return_value=(200, b'x', 'audio/mpeg')), \
                patch.object(routes, '_here', return_value=False), patch.object(routes, 'heard_elsewhere', return_value=False), patch.object(routes, '_holder'), patch.object(routes, '_locked', return_value=False):
            from unittest.mock import MagicMock
            handler = MagicMock()
            handler.headers.get.side_effect = {'X-Voice-Page': 'a'*8}.get
            routes.post(handler, '/voice/tts', dict(text='字'*20, more=True))
            self.assertEqual(routes._talking[1], 100+1+10+5)
            routes.post(handler, '/voice/tts', dict(text='字'*20))
            self.assertEqual(routes._talking[1], 100+1+5)


if __name__ == '__main__':
    unittest.main()
