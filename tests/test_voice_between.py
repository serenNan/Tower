"""它在想、正准备念的空当里用户又开口：听得见，换成这句；杂音不碍着等回答。"""
import shutil
import unittest

from tests import test_voice_page_js as page
from tests.test_voice_desk_cutin import DESK

HELP = r'''
const sent=()=>posts.filter(p=>p[0]==='talk').map(p=>p[1].text),last=()=>posts.findLast(p=>p[0]==='talk')[1];
const speak=async(text,ms=900)=>{server.heard=text?{text}:{quiet:true,ok:false};run(.1,ms);run(0,1300);await flush();await flush()};
'''


@unittest.skipUnless(shutil.which('node'), 'node not found')
class Between(unittest.TestCase):
    run_page = page.VoicePageJs.run_js

    def desk(self, scene):
        self.run_page(HELP+scene, before=DESK)

    def phone(self, scene):
        self.run_page(HELP+scene, before=page.PHONE+'app.cutin=true;')

    def test_speaking_while_it_thinks_is_heard_the_first_time(self):
        self.desk("""await say();assert.strictEqual(phase(),'thinking');await speak('不对，是论文那个');
 assert.deepStrictEqual(sent(),['你好','不对，是论文那个'],'说一遍就该听到');assert.strictEqual(phase(),'thinking');
 server.reply.spoken='论文在改';await poll();assert.deepStrictEqual(said,['论文在改'],'前一句的回答不再念');assert.strictEqual(phase(),'speaking');""")

    def test_the_ball_shows_it_is_heard_while_it_thinks(self):
        self.desk("""await say();assert.strictEqual(phase(),'thinking');run(.1,500);assert.strictEqual(phase(),'hearing','听到了就要看得出来');server.heard={text:'换一个'};
 run(0,1300);assert.strictEqual(phase(),'thinking');await flush();await flush();assert.deepStrictEqual(posts.filter(p=>p[0]==='note'&&p[1].what==='aside').map(p=>p[1].why),['换成这句']);""")

    SLOW = """clock+=5200;await poll();const wait='稍等，我正在看论文的任务。';assert.deepStrictEqual(said,[wait]);clock+=1000;"""
    BUSY = "server.reply={turn:null,busy:true,step:'正在看「论文」的任务'};"

    def test_its_own_wait_word_is_not_taken_for_him(self):
        """它说「稍等」的声音漏进麦克风：不当成他说的，接着等原来的回答。"""
        rest = """assert.strictEqual(count('talk'),1);assert.strictEqual(phase(),'thinking');END;await flush();clock+=1000;
 server.reply={turn:'t',busy:false,spoken:'还剩两件'};await poll();await poll();assert.deepStrictEqual(said,[wait,'还剩两件']);"""
        self.desk(self.BUSY+'await say();'+self.SLOW+"await speak('稍等我正在看论文的认务');"+rest.replace('END', 'ended()'))
        self.phone(self.BUSY+'await talk();'+self.SLOW+"app.text='稍等我正在看论文的认务';server.heard={text:app.text};await talk();await flush();"+rest.replace('END', 'window.__tnSaid()'))

    def test_words_across_the_end_of_the_wait_word_are_kept_whole(self):
        self.desk(self.BUSY+'await say();'+self.SLOW+"""let size=0;const real=fetch;fetch=(url,init)=>{if(url.includes('transcribe'))size=init.body.size;return real(url,init)};
 server.heard={text:'改成灵动岛那个'};run(.1,900);ended();run(.1,900);run(0,1300);await flush();await flush();
 assert.strictEqual(count('talk'),2);assert.ok(size/32000>1.7||size/96000>1.7,'应声说完时他正说着，前半截不能丢：'+size);""")

    def test_a_short_word_over_the_wait_word_still_counts(self):
        """「等下」跟「稍等」只差一个字，也是他说的。"""
        self.desk(self.BUSY+'await say();'+self.SLOW+"await speak('等下');assert.deepStrictEqual(sent(),['你好','等下']);")

    def test_he_can_speak_over_the_wait_word(self):
        """说「稍等」的时候、说完以后，他改口都听得到。"""
        for end in ('', 'ended();await flush();clock+=1000;'):
            self.desk(self.BUSY+'await say();'+self.SLOW+end+"await speak('改成灵动岛那个');assert.deepStrictEqual(sent(),['你好','改成灵动岛那个']);assert.ok(!last().cut,'「稍等」不算没念完的回答');")
        self.phone(self.BUSY+'await talk();'+self.SLOW+"app.text='改成灵动岛那个';server.heard={text:app.text};await talk();await flush();assert.strictEqual(count('talk'),2);assert.ok(!last().cut);")

    def test_noise_and_nods_do_not_disturb_the_answer(self):
        self.desk("""await say();await speak('');await speak('嗯');assert.deepStrictEqual(sent(),['你好']);assert.strictEqual(phase(),'thinking');
 await poll();assert.deepStrictEqual(said,['答']);assert.strictEqual(phase(),'speaking');""")

    def test_two_sentences_in_the_gap_become_one(self):
        self.desk("""await say();server.hold.transcribe=[];await speak('先看论文');await speak('再看日报');const one=server.hold.transcribe;assert.strictEqual(one.length,1,'一句一句听');
 delete server.hold.transcribe;server.heard={text:'再看日报'};one[0](ok({text:'先看论文'}));await flush();await flush();assert.deepStrictEqual(sent(),['你好','先看论文，再看日报']);""")

    HALF = """const look=async()=>{for(const t of timers.splice(0)){if(t&&t[1]===200)t[0]();else if(t)timers.push(t)}await flush();await flush()};
 const half=async text=>{server.heard={text,more:true};run(.1,900);run(0,1300);await flush();await flush()};await say();await half('导致小白他');assert.deepStrictEqual(sent(),['你好'],'没说完先不发');"""

    def test_half_a_sentence_in_the_gap_waits_for_the_rest(self):
        """它在想时他说了半句：等下文，拼成一句再发。"""
        self.desk(self.HALF+"""clock+=1000;await look();await speak('念得慢');await look();assert.deepStrictEqual(sent(),['你好','导致小白他，念得慢']);""")

    def test_half_a_sentence_in_the_gap_is_sent_when_nothing_follows(self):
        self.desk(self.HALF+"""clock+=1000;await look();assert.strictEqual(sent().length,1);clock+=2000;await look();assert.deepStrictEqual(sent(),['你好','导致小白他…'],'等不到也不丢');""")

    def test_half_a_sentence_waits_while_he_is_still_talking(self):
        self.desk(self.HALF+"""run(.1,900);clock+=3000;await look();assert.strictEqual(sent().length,1,'正说着不能发');server.heard={text:'念得慢'};run(0,1300);await flush();await look();await look();
 assert.deepStrictEqual(sent(),['你好','导致小白他，念得慢']);""")

    def test_half_a_sentence_survives_the_earlier_answer(self):
        """等下文时前一句的回答到了：先不念，半句照样送出去。"""
        self.desk(self.HALF+"""for(const t of timers.splice(0)){if(t&&t[1]===400)t[0]();else if(t)timers.push(t)}for(let i=0;i<4;i++)await flush();assert.notStrictEqual(phase(),'speaking','先不念');clock+=3000;await look();await look();assert.deepStrictEqual(sent(),['你好','导致小白他…']);""")

    def test_long_rest_of_a_half_sentence_is_kept_whole(self):
        """后半句一口气说了十几秒，也不拆开、不丢。"""
        self.desk(self.HALF+"""glimpsed='还在说';let size=0;const real=fetch;fetch=(url,init)=>{if(url.includes('transcribe')&&!init.headers['X-Voice-Peek']&&!init.headers['X-Voice-Live'])size=init.body.size;return real(url,init)};
 server.heard={text:'后面很长'};server.words=true;for(let i=0;i<12;i++){run(.1,1000);clock+=1000;await look()}assert.strictEqual(sent().length,1,'正说着不能发');
 run(0,1300);await flush();await look();await look();assert.deepStrictEqual(sent(),['你好','导致小白他，后面很长']);assert.ok(size/32000>11,'录音不能缺：'+size);""")

    def test_half_a_sentence_keeps_listening_when_the_answer_is_not_spoken(self):
        """播报关着：前一句的回答到了，他正说的后半句照样听完。"""
        self.desk(self.HALF+"""els.auto.checked=false;run(.1,900);for(const t of timers.splice(0)){if(t&&t[1]===400)t[0]();else if(t)timers.push(t)}for(let i=0;i<4;i++)await flush();await look();
 assert.strictEqual(sent().length,1);server.heard={text:'念得慢'};run(0,1300);await flush();await look();await look();assert.deepStrictEqual(sent(),['你好','导致小白他，念得慢']);""")

    def test_noise_does_not_hold_a_half_sentence_forever(self):
        self.desk(self.HALF+"""server.heard={quiet:true,ok:false};for(let i=0;i<6;i++){run(.1,900);run(0,1300);clock+=2000;await flush();await look()}assert.deepStrictEqual(sent(),['你好','导致小白他…']);""")

    def test_half_a_sentence_is_not_lost_when_leaving(self):
        """切走：手上的半句照发；后半句正说着就留给他补全。"""
        self.desk(self.HALF+"""document.hidden=true;await refresh();assert.deepStrictEqual(sent(),['你好','导致小白他…']);""")
        self.desk(self.HALF+"""run(.1,900);document.hidden=true;await refresh();assert.deepStrictEqual(sent(),['你好']);assert.strictEqual(els.words.value,'导致小白他');""")

        self.desk(self.HALF+"""server.hold.transcribe=[];run(.1,900);run(0,1300);await flush();await look();await look();assert.strictEqual(server.hold.transcribe.length,1);
 document.hidden=true;await refresh();assert.deepStrictEqual(sent(),['你好'],'后半句还在听写，不能只发前半截');assert.strictEqual(els.words.value,'导致小白他');""")

    def test_long_rest_is_not_cut_while_the_earlier_answer_waits(self):
        """前一句的回答到了、压着没念：他接着长说，不许到点切断。"""
        self.desk(self.HALF+"""glimpsed='还在说';server.heard={text:'后面很长'};run(.1,900);for(const t of timers.splice(0)){if(t&&t[1]===400)t[0]();else if(t)timers.push(t)}for(let i=0;i<4;i++)await flush();
 for(let i=0;i<12;i++){run(.1,1000);clock+=1000;every();await flush();await look()}assert.strictEqual(sent().length,1);run(0,1300);await flush();await look();await look();assert.deepStrictEqual(sent(),['你好','导致小白他，后面很长']);""")

    def test_half_a_sentence_is_kept_as_a_draft_when_the_rest_is_unsure(self):
        self.desk(self.HALF+"""server.heard={text:'念得慢',unsure:true};run(.1,900);run(0,1300);await flush();await look();await look();assert.deepStrictEqual(sent(),['你好']);assert.strictEqual(els.words.value,'导致小白他，念得慢');""")

    def test_half_a_sentence_is_kept_as_a_draft_when_the_rest_fails(self):
        self.desk(self.HALF+"""server.heard={ok:false,error:'坏了'};run(.1,900);run(0,1300);await flush();await look();await look();assert.deepStrictEqual(sent(),['你好']);assert.strictEqual(els.words.value,'导致小白他');""")

    def test_half_a_sentence_is_dropped_when_muted(self):
        self.desk(self.HALF+"""els.mute.onclick();await flush();clock+=3000;await look();assert.deepStrictEqual(sent(),['你好']);""")

    def test_bystander_in_the_gap_does_not_cost_him_the_answer(self):
        """旁人的话前台只回一个标点：接着等他原来问的那句。"""
        self.desk("""await say();server.reply={turn:null,busy:true};await poll();await speak('今天天气不错');assert.strictEqual(sent().length,2);
 server.reply={turn:'b',busy:false,spoken:'。'};await poll();assert.strictEqual(phase(),'thinking');assert.deepStrictEqual(said,[]);
 server.reply={turn:'a',busy:false,spoken:'原来的回答'};await poll();assert.deepStrictEqual(said,['原来的回答']);""")

    def test_resting_waits_for_the_answer_he_asked_for(self):
        """旁人连着说、该歇着了，可他前面问的那句还没答：先等那句。"""
        self.desk("""await say();server.reply={turn:null,busy:true};await poll();await speak('今天天气不错');
 server.reply={turn:'b',busy:false,restOnce:true,spoken:'我先歇着'};await poll();assert.strictEqual(phase(),'thinking');assert.deepStrictEqual(said,[]);
 server.reply={turn:'a',busy:false,spoken:'原来的回答'};await poll();assert.deepStrictEqual(said,['原来的回答']);""")

    def test_last_words_survive_an_interruption(self):
        """「我先歇着」正要念，旁人又说了一句：听完不是叫它的，照样念出来。"""
        self.desk("""await say();server.hold.tts=[];server.reply={turn:'b',busy:false,restOnce:true,spoken:'我先歇着'};await poll();const tts=server.hold.tts;delete server.hold.tts;assert.strictEqual(tts.length,1);
 server.hold.transcribe=[];await speak('今天天气不错');const heard=server.hold.transcribe;delete server.hold.transcribe;assert.strictEqual(heard.length,1);
 tts[0]({ok:true,headers:{get:()=>null},blob:async()=>({type:'audio/mpeg',arrayBuffer:async()=>new ArrayBuffer(8)})});for(let i=0;i<4;i++)await flush();
 const before=said.length;heard[0](ok({ok:false,quiet:true}));for(let i=0;i<6;i++)await flush();
 assert.strictEqual(said.length,before+1,'接着念');assert.strictEqual(said.at(-1),'我先歇着');assert.strictEqual(store['tower.voice.wake'],'once');""")

    def test_answer_waits_while_he_is_talking(self):
        """声音备好了，用户正说着：不抢话，让他说完，换成他这句。"""
        self.desk("""await say();server.hold.tts=[];await poll();assert.strictEqual(phase(),'speaking');const tts=server.hold.tts;delete server.hold.tts;
 glimpsed='等一下先别';run(.1,900);tts[0]({ok:true,headers:{get:()=>null},blob:async()=>({type:'audio/mpeg',arrayBuffer:async()=>new ArrayBuffer(8)})});for(let i=0;i<4;i++)await flush();
 assert.strictEqual(phase(),'hearing','他在说，先不念');server.heard={text:'等一下先别念'};run(0,1300);for(let i=0;i<6;i++)await flush();
 assert.deepStrictEqual(sent(),['你好','等一下先别念']);assert.strictEqual(last().cut,'答','没念出来的要告诉前台');""")

    def test_answer_goes_on_when_it_was_not_words(self):
        self.desk("""await say();server.hold.tts=[];await poll();const tts=server.hold.tts;delete server.hold.tts;
 glimpsed='等一下';run(.1,900);tts[0]({ok:true,headers:{get:()=>null},blob:async()=>({type:'audio/mpeg',arrayBuffer:async()=>new ArrayBuffer(8)})});for(let i=0;i<4;i++)await flush();
 server.heard={quiet:true,ok:false};run(0,1300);for(let i=0;i<6;i++)await flush();assert.deepStrictEqual(sent(),['你好']);assert.strictEqual(phase(),'speaking');assert.deepStrictEqual(said,['答','答']);""")

    def test_phone_hears_him_before_it_speaks(self):
        """手机上在想的时候通话通道已经开着，声音要接过来。"""
        self.phone("""await talk();assert.strictEqual(phase(),'thinking');assert.strictEqual(calls('phase').at(-1).talk,true);app.text='不对换一个';await talk();await flush();
 assert.strictEqual(posts.filter(p=>p[0]==='heard').length,2);assert.strictEqual(sent().length,2);assert.strictEqual(phase(),'thinking');
 await poll();await flush();assert.strictEqual(phase(),'speaking');window.__tnSaid();await flush();clock+=1000;await refresh();assert.strictEqual(phase(),'listening');assert.strictEqual(app.open,1);""")

    def test_two_bystanders_do_not_cost_him_the_answer_either(self):
        self.desk("""await say();server.reply={turn:null,busy:true};await poll();await speak('今天天气不错');await poll();await speak('是啊挺暖和');assert.strictEqual(sent().length,3);
 server.reply={turn:'c',busy:false,spoken:'。'};await poll();await poll();assert.strictEqual(phase(),'thinking');server.reply={turn:'a',busy:false,spoken:'原来的回答'};await poll();assert.deepStrictEqual(said,['原来的回答']);""")

    def test_what_was_said_before_muting_is_not_sent(self):
        self.desk("""await say();server.hold.transcribe=[];await speak('把旧稿删掉');const one=server.hold.transcribe[0];delete server.hold.transcribe;els.mute.onclick();await flush();
 one(ok({text:'把旧稿删掉'}));await flush();await flush();assert.deepStrictEqual(sent(),['你好']);els.mute.onclick();await flush();assert.deepStrictEqual(sent(),['你好']);""")

    def test_calling_its_name_alone_opens_the_floor(self):
        self.phone("""store['tower.voice.wake']='1';app.text='小克你好';await talk();app.text='小克';await talk();await flush();assert.strictEqual(count('talk'),1);app.text='换一个';await talk();await flush();assert.strictEqual(count('talk'),2);""")

    def test_words_right_behind_the_name_count_even_while_it_is_being_heard(self):
        self.desk("""await say();store['tower.voice.wake']='1';const heads=[],real=fetch;fetch=(url,init)=>{if(url.includes('transcribe'))heads.push(init.headers['X-Voice-Wake']);return real(url,init)};
 server.hold.transcribe=[];await speak('小克');await speak('换一个');const one=server.hold.transcribe[0];delete server.hold.transcribe;one(ok({ok:false,quiet:true,hailed:true}));for(let i=0;i<6;i++)await flush();
 assert.deepStrictEqual(heads,['1',undefined],'后一句不用再叫');assert.deepStrictEqual(sent(),['你好','换一个']);""")

    def test_wake_word_mode_still_needs_the_name(self):
        self.phone("""store['tower.voice.wake']='1';app.text='小克你好';await talk();assert.strictEqual(phase(),'thinking');app.text='随便聊聊';await talk();await flush();
 assert.strictEqual(count('talk'),1);app.text='小克，换一个';await talk();await flush();assert.strictEqual(count('talk'),2);""")

    def test_muting_clears_it(self):
        self.desk("""await say();run(.1,900);els.mute.onclick();await flush();assert.strictEqual(phase(),'thinking');els.mute.onclick();run(0,1300);await flush();assert.deepStrictEqual(sent(),['你好'],'静音前说到一半的作废');""")


if __name__ == '__main__':
    unittest.main()
