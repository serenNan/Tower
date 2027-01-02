"""电脑上它念着的时候开口打断：网页自己放、系统消回声、Windows 听写先听清是用户再停。"""
import shutil
import unittest

from tests import test_voice_page_js as page

# 假的放音带进度；念着时电脑听到什么字由 glimpsed 定，busy 是那台正忙，bad 是连不上
DESK = r'''
let asked={},glimpsed='',busy=0,bad=false,looks=0;navigator.mediaDevices.getUserMedia=want=>{asked=want.audio;return mic()};server.m.hear='windows';
global.Audio=function(){let at=0,since=0;const one={duration:10,ended:false,paused:true,load(){primed++;voices.pop()},get currentTime(){return one.ended?one.duration:one.paused?at:at+(clock-since)/1000},pause(){at=one.currentTime;one.paused=true},async play(){since=clock;one.paused=false}};voices.push(one);return one};
const plain=global.fetch;global.fetch=async(url,opts={})=>{if(url!=='/voice/transcribe'||!opts.headers['X-Voice-Live'])return plain(url,opts);looks++;if(bad)throw Error('连不上');return {ok:true,json:async()=>({ok:true,text:busy-->0?null:glimpsed})}};
'''
TALK = r'''
const voice=async(level,ms)=>{for(let i=0;i<ms/21.33;i++){clock+=21.33;frame(level);if(i%5===4)await flush()}await flush()},due=async ms=>{clock+=ms;const now=timers;timers=[];for(const t of now)if(t&&t[1]<=ms)await t[0]();await flush()};
const notes=()=>posts.filter(p=>p[0]==='note'&&!['sound','reach'].includes(p[1].what)).map(p=>[p[1].what,p[1].why]),sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),now=()=>voices.at(-1);
const cut=async(text,ms=900)=>{glimpsed=text;server.heard={text};await voice(.3,ms);await voice(0,1300)};
server.reply={turn:'t',busy:false,spoken:'论文在等你挑标题，图改好了，还有三件事没做完，不急，晚上再说'};await say();await poll();assert.strictEqual(phase(),'speaking');await voice(0,1000);
'''


@unittest.skipUnless(shutil.which('node'), 'node not found')
class DeskCutIn(unittest.TestCase):
    run_page = page.VoicePageJs.run_js

    def desk(self, scene):
        self.run_page(TALK+scene, before=DESK)

    def test_speaking_up_stops_the_reading(self):
        self.desk("""assert.strictEqual(asked.echoCancellation,true,'不消回声就听不清插嘴');assert.ok(els.hint.textContent.includes('直接说话'));
 const one=now();glimpsed='先说第三件';server.heard={text:'先说第三件'};await voice(.3,900);assert.ok(one.paused,'还在说着就该停了');await voice(0,1300);
 assert.deepStrictEqual(sent(),['你好','先说第三件']);assert.deepStrictEqual(notes(),[['hold','用户说话']]);""")

    def test_reading_leaves_a_note_of_how_loud_the_mic_got(self):
        """触发音量调高后，念着时压低了的说话声够不着门槛就听不到：记下最响和门槛，查得出来。"""
        self.desk("""const heardNotes=()=>posts.filter(p=>p[0]==='note'&&p[1].what==='reach').map(p=>p[1].why);
 now().ended=now().paused=true;now().onended();await flush();await voice(0,600);store['tower.voice.gateAt']='70';posts.length=0;
 await voice(.3,900);await voice(0,1300);await poll();assert.strictEqual(phase(),'speaking');await voice(0,500);looks=0;const one=now();
 glimpsed='先说第三件';await voice(.06,900);await voice(0,1300);assert.ok(!one.paused);assert.strictEqual(looks,0);
 await voice(.3,20);await voice(0,300);one.ended=one.paused=true;one.onended();await flush();
 assert.deepStrictEqual(heardNotes(),['最响60门槛100听了0次']);""")

    def test_the_note_counts_looks_and_keeps_how_he_may_cut_in(self):
        """插嘴成功的记下听了几次；叫名字才理的方式，念的是问话时可以直接答，不能记成要叫；一点声音都没收到也要记。"""
        self.desk("""const why=()=>posts.filter(p=>p[0]==='note'&&p[1].what==='reach').map(p=>p[1].why);
 await cut('先说第三件');assert.ok(/^最响300门槛15听了[1-9]\\d*次$/.test(why()[0]),why()[0]);""")
        for text, named in (('图改好了，要发给老王吗？', ''), ('图改好了。', '要叫')):
            with self.subTest(text=text):
                self.desk(f"""now().ended=now().paused=true;now().onended();await flush();await voice(0,600);posts.length=0;
 server.reply={{turn:'t',busy:false,spoken:'{text}'}};await voice(.3,900);await voice(0,1300);store['tower.voice.wake']='1';await poll();assert.strictEqual(phase(),'speaking');
 now().ended=now().paused=true;now().onended();await flush();
 assert.deepStrictEqual(posts.filter(p=>p[0]==='note'&&p[1].what==='reach').map(p=>p[1].why),['最响0门槛15听了0次{named}']);""")

    def test_normal_volume_and_short_commands_cut_in_promptly(self):
        """正常说话音量（0.018）和短指令（如「取消」「算了」「先说三」）应一轮立刻打断，不必喊得很大声或等复核。"""
        for text in ('取消', '算了', '先说三'):
            with self.subTest(text):
                self.desk(f"""const one=now();glimpsed='{text}';server.heard={{text:'{text}'}};await voice(.018,450);assert.ok(one.paused,'{text} 应立刻打断');await voice(0,1300);assert.strictEqual(sent().at(-1),'{text}');""")

    def test_noise_and_its_own_voice_do_not_stop_it(self):
        self.desk("""const one=now();for(const text of ['','嗯','论文在等你挑标题','论文在等你调标题','文在等你调表题','轮文在等尼']){await cut(text);assert.ok(!one.paused,text);assert.strictEqual(phase(),'speaking');clock-=2200}
 assert.deepStrictEqual(sent(),['你好']);assert.ok(looks>=4);""")

    def test_its_own_voice_heard_wrong_is_never_sent(self):
        """回声听岔得厉害，先停了：整句听完一对照是它自己念的，从停的地方接着念，不当成用户的话发出去。"""
        self.desk("""const one=now();await cut('伦纹再等你挑');await flush();assert.ok(!one.paused,'停错了没接着念');assert.strictEqual(phase(),'speaking');
 assert.deepStrictEqual(notes().map(one=>one[0]),['hold','go']);assert.deepStrictEqual(sent(),['你好']);""")

    def test_long_words_borrowed_from_it_are_answered(self):
        """用户长句里一半是它的原话：停下就得答他，不能听完又接着念、把话扔了。"""
        self.desk("""const one=now();await cut('图改好了发给老王');await flush();assert.ok(one.paused);assert.deepStrictEqual(sent(),['你好','图改好了发给老王']);""")

    def test_stops_wrongly_twice_at_most(self):
        self.desk("""const one=now();for(let i=0;i<5;i++){await cut('伦纹再等你挑');await flush();clock-=2200}
 assert.ok(!one.paused);assert.strictEqual(notes().filter(note=>note[0]==='hold').length,2);""")

    def test_borrowing_its_words_still_counts(self):
        """用户插嘴带着它正念的字眼：错得比听岔多，照样停。"""
        for text in ('标题换一个', '论文先放着', '图改好了没有给我看看'):
            with self.subTest(text):
                self.desk(f"""const one=now();await cut('{text}');assert.ok(one.paused);""")

    def test_busy_or_broken_hearing_never_stops_it(self):
        """那台正忙就过一会儿再问，说完的那句不丢；连不上时不能乱停。"""
        self.desk("""const one=now();busy=99;await cut('先说第三件');assert.ok(!one.paused);busy=0;await due(400);assert.ok(one.paused);await flush();assert.strictEqual(sent().at(-1),'先说第三件');""")
        self.desk("""const one=now();bad=true;await cut('先说第三件');await due(400);assert.ok(!one.paused);assert.strictEqual(phase(),'speaking');assert.deepStrictEqual(sent(),['你好']);""")

    def test_wrong_stop_goes_on_from_where_it_was(self):
        self.desk("""const one=now();glimpsed='先说第三件';server.heard={quiet:true,ok:false};await voice(.3,900);assert.ok(one.paused);const at=one.currentTime;await voice(0,1300);
 assert.ok(!one.paused,'没听成是人话，接着念');assert.ok(one.currentTime-at<1.5);assert.strictEqual(phase(),'speaking');""")

    def test_talking_as_the_reading_ends(self):
        """快念完时就接话了：前半句不能丢。没人说话就照常收尾。"""
        self.desk("""const one=now();clock+=8300;glimpsed='';await voice(.3,300);one.ended=one.paused=true;one.onended();server.heard={text:'帮我发给老王'};await voice(.3,500);await due(500);await voice(.3,900);await voice(0,1300);assert.strictEqual(sent().at(-1),'帮我发给老王');""")
        self.desk("""const one=now();clock+=8800;one.ended=one.paused=true;one.onended();await flush();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');""")

    def test_its_last_words_are_not_taken_as_his(self):
        """回声没消干净时，最后一句的尾音跟着念完就停了：不能当成用户说的发出去，它会跟自己聊起来。"""
        self.desk("""const one=now();clock+=7300;glimpsed='不急晚上';server.heard={text:'事没做完不急晚上再说'};await voice(.3,1500);one.ended=one.paused=true;one.onended();await voice(.3,120);await voice(0,400);await due(500);await voice(0,1300);
 assert.deepStrictEqual(sent(),['你好']);clock+=1000;await refresh();assert.strictEqual(phase(),'listening');""")

    def test_length_unknown_still_knows_its_own_voice(self):
        self.desk("""const one=now();one.duration=Infinity;await cut('论文在等你挑标题');assert.ok(!one.paused);""")

    def test_paused_from_outside_or_muted(self):
        """键盘上的暂停键停了它，就当没在念；静音了不再听。"""
        self.desk("""now().pause();await refresh();assert.strictEqual(phase(),'listening');""")
        self.desk("""els.mute.onclick();await flush();const before=looks;await cut('先说第三件');assert.strictEqual(looks,before);assert.deepStrictEqual(sent(),['你好']);""")

    def test_only_its_name_counts_when_he_chose_so(self):
        self.run_page("store['tower.voice.wake']='1';server.heard={text:'你好'};"+TALK+"""const one=now();await cut('先说第三件');assert.ok(!one.paused);await cut('小克先说第三件');assert.ok(one.paused);""", before=DESK)

    def test_slow_hearing_keeps_the_old_way(self):
        """只能在 Mac 上听的太慢：照旧点圆球停，说的话不收。"""
        self.run_page(TALK+"""const one=now();assert.ok(!els.hint.textContent.includes('直接说话'));await cut('先说第三件');assert.ok(!one.paused);assert.strictEqual(looks,0);assert.deepStrictEqual(sent(),['你好']);""", before=DESK.replace("server.m.hear='windows';", ''))


if __name__ == '__main__':
    unittest.main()
