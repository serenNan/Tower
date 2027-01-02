import shutil
import subprocess
import unittest

from tests.test_mirror_ui_warm import SETUP
from tower_app.features.web.core.mirror_ui_viewer import JS


LIGHTBOX = r'''
const assert=require('node:assert/strict'),made=[];
document.createElement=tag=>{const el=Object.assign(target(),{tag,style:{transform:''},attrs:{},classes:new Set(),children:[],
 classList:{toggle(name,on){on?el.classes.add(name):el.classes.delete(name)}},setAttribute(k,v){el.attrs[k]=v},
 removeAttribute(k){delete el[k]},appendChild(x){el.children.push(x)},closest:s=>s==='button'&&tag==='button'?el:null});
 if(tag==='img')Object.assign(el,{offsetLeft:10,offsetTop:60,offsetWidth:380,offsetHeight:680,naturalWidth:380});
 if(tag==='div')Object.assign(el,{clientWidth:400,clientHeight:760});made.push(el);return el};
document.body.appendChild=()=>{};document.documentElement={hasAttribute:()=>false};
'''
OPEN = r'''
tnViewer=window.tnViewer;tnViewer.open(['/a.png','/b.png']);
const overlay=made[0],image=made[1],shut=tnViewer.close;
function findByCls(node,name){for(const x of node.children||[]){if(x.className===name)return x;const r=findByCls(x,name);if(r)return r}return null}
const named=name=>findByCls(overlay,name);
function key(name){let used=false;for(const f of window.listeners.keydown)f({key:name,preventDefault(){},stopImmediatePropagation(){used=true}});return used}
function click(on,x=200,y=400){
 for(const f of overlay.listeners.mousedown||[])f({target:on,button:0,clientX:x,clientY:y,preventDefault(){}});
 for(const f of on.listeners.click||[])f({target:on,button:0,clientX:x,clientY:y,preventDefault(){},stopPropagation(){}});
 if(on!==overlay&&on.tag!=='button')for(const f of overlay.listeners.click)f({target:on,button:0,clientX:x,clientY:y})}
function docFire(kind,ev){for(const f of document.listeners[kind]||[])f(ev)}
function touch(kind,points,changed=points){
 const coords=pair=>({clientX:pair[0],clientY:pair[1]});
 for(const handler of overlay.listeners['touch'+kind]||[])
  handler({target:image,touches:points.map(coords),changedTouches:changed.map(coords),preventDefault(){}})
}
function tap(){touch('start',[[200,400]]);touch('end',[],[[200,400]])}
function pinch(){touch('start',[[150,400],[250,400]]);touch('move',[[100,400],[300,400]])}
'''


@unittest.skipUnless(shutil.which('node'), '需要 node')
class LightboxTest(unittest.TestCase):
    def run_touch(self, body):
        source = SETUP + 'var tnViewer;' + LIGHTBOX + JS + OPEN + '\n(async()=>{' + body + '})().catch(e=>{console.error(e);process.exit(1)});'
        result = subprocess.run(['node', '-e', source], capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pinch_lift_one_finger_then_drag_down(self):
        self.run_touch(r'''pinch();assert.match(image.style.transform,/scale\(2\)/);
touch('end',[[100,400]],[[300,400]]);touch('move',[[130,520]]);touch('end',[],[[130,520]]);
assert.equal(overlay.hidden,false);assert.match(image.style.transform,/30px, ?120px/);
shut();assert.equal(image.style.transform,'');''')

    def test_double_tap_toggle_and_single_tap_close(self):
        self.run_touch(r'''tap();await tick(120);tap();await tick(500);
assert.equal(overlay.hidden,false);assert.match(image.style.transform,/scale\([2-4]/);
tap();await tick(120);tap();assert.equal(image.style.transform,'');
tap();await tick(500);assert.equal(overlay.hidden,true);''')

    def test_pinch_down_does_not_dismiss_even_at_original_size(self):
        self.run_touch('''pinch();touch('move',[[180,530],[220,530]]);
touch('end',[],[[180,530],[220,530]]);await tick(500);assert.equal(overlay.hidden,false);
touch('start',[[200,300]]);touch('end',[],[[200,420]]);assert.equal(overlay.hidden,true);''')

    def test_cancel_and_reopen_clear_pending_tap(self):
        self.run_touch('''tap();touch('start',[[200,400]]);touch('cancel',[]);await tick(500);
assert.equal(overlay.hidden,false);tap();shut();tnViewer.open(['/a.png']);await tick(500);
assert.equal(overlay.hidden,false);''')

    def test_cross_blank_and_esc_all_close(self):
        self.run_touch(r'''for(const leave of [()=>click(named('lbx')),()=>click(overlay),()=>assert.equal(key('Escape'),true)]){
tnViewer.open(['/a.png']);assert.equal(overlay.hidden,false);leave();assert.equal(overlay.hidden,true)}
assert.equal(key('Escape'),false);assert.equal(key('j'),false);''')  # 没开着就不抢别人的按键

    def test_phone_back_button_takes_the_picture_away_too(self):
        self.run_touch(r'''for(const name of ['popstate','pagehide']){tnViewer.open(['/a.png']);assert.equal(overlay.hidden,false);
for(const f of window.listeners[name])f({});assert.equal(overlay.hidden,true)}''')

    def test_page_shortcuts_stay_quiet_while_open(self):
        self.run_touch(r'''for(const name of ['j','k','e','Enter','ArrowDown'])assert.equal(key(name),true);
assert.equal(overlay.hidden,false);assert.equal(image.src,'/a.png');''')

    def test_flip_with_buttons_and_arrow_keys_stops_at_both_ends(self):
        self.run_touch(r'''assert.equal(image.src,'/a.png');assert.deepEqual([named('lbp').hidden,named('lbn').hidden],[true,false]);
click(named('lbn'));assert.equal(image.src,'/b.png');assert.deepEqual([named('lbp').hidden,named('lbn').hidden],[false,true]);
key('ArrowRight');assert.equal(image.src,'/b.png');key('ArrowLeft');assert.equal(image.src,'/a.png');assert.equal(overlay.hidden,false);
tnViewer.open(['/only.png']);assert.deepEqual([named('lbp').hidden,named('lbn').hidden],[true,true]);''')

    def test_mouse_click_zooms_a_big_picture_and_closes_a_small_one(self):
        self.run_touch(r'''image.naturalWidth=1140;click(image);assert.match(image.style.transform,/scale\(3\)/);assert.equal(overlay.hidden,false);
click(image);assert.equal(image.style.transform,'');assert.equal(overlay.hidden,false);
image.naturalWidth=380;click(image);assert.equal(overlay.hidden,true);''')

    def test_horizontal_swipe_flips_images_at_scale_one(self):
        self.run_touch(r'''assert.equal(image.src,'/a.png');
touch('start',[[300,400]]);touch('end',[],[[200,405]]);
assert.equal(image.src,'/b.png');assert.equal(overlay.hidden,false);
touch('start',[[150,400]]);touch('end',[],[[260,405]]);
assert.equal(image.src,'/a.png');''')

    def test_cross_message_chat_scope_collects_all_non_rewound_images(self):
        """真实 DOM 树测试：#chat 内多条消息各自包着 .shots/.in 时，点击任一图片跨消息串起全部未撤回图，跳过 .rwcut。"""
        from tower_app.features.web.core import mirror_ui_viewer
        self.assertIn(".lb-head{", mirror_ui_viewer.CSS)
        self.assertIn("min-width:40px;height:40px", mirror_ui_viewer.CSS)
        self.run_touch(r'''
// 构造 #chat -> [.b(m1) > .in > .shots > a.shot(/m1.png), .b.rwcut > .in > a.shot(/cut.png), .b(m2) > .in > .shots > a.shot(/m2.png)]
function mkShot(href, inCut){
  var a={tagName:'A',href:href,getAttribute:()=>'',querySelector:()=>({alt:href}),
    closest:function(sel){
      if(sel==='.lb'||sel==='.shot-bar')return null;
      if(sel==='.rwcut')return inCut?{}:null;
      if(sel==='#chat')return chat;
      if(sel.indexOf('a.shot')>=0)return a;
      if(sel==='.shots,.in')return {querySelectorAll:()=>[a]};
      return null;
    }};
  return a;
}
var s1=mkShot('/m1.png',false), sCut=mkShot('/cut.png',true), s2=mkShot('/m2.png',false);
var chat={querySelectorAll:()=>[s1,sCut,s2]};
for(const f of document.listeners.click)f({target:s1,button:0,defaultPrevented:false,preventDefault(){}});
assert.equal(image.src,'/m1.png');
assert.equal(named('lbn').hidden,false);
key('ArrowRight');
assert.equal(image.src,'/m2.png');
assert.equal(named('lbn').hidden,true);
''')

    def test_annotate_module_draw_undo_chip_and_send_bridge(self):
        """验证 Alma 1:1 批注模块：方框/画笔闭环保留、编号胶囊 Enter 失焦、底栏 ⌘Enter 发送、中文输入法不误截 Escape。"""
        from tower_app.features.web.core import mirror_ui_annotate
        script = r'''
const assert=require('node:assert/strict');
var listeners={},winListeners={},sent=null,exited=null,blurred=0;
function mkEl(tag){
  var _tc='',el={tagName:(tag||'div').toUpperCase(),className:'',hidden:false,disabled:false,value:'',innerHTML:'',
    get textContent(){return _tc},set textContent(v){_tc=String(v);if(!v)el.children=[]},
    dataset:{},style:{},children:[],
    classList:{_s:new Set(),toggle(k,v){v?this._s.add(k):this._s.delete(k)},contains(k){return this._s.has(k)}},
    setAttribute(){},addEventListener(k,f){(el._ev||(el._ev={}))[k]=(el._ev[k]||[]).concat(f)},
    fire(k,e){(el._ev&&el._ev[k]||[]).forEach(f=>f(e))},
    appendChild(x){el.children.push(x);return x},remove(){},
    getBoundingClientRect(){return{left:0,top:0,width:600,height:400}},
    querySelector(){return null},focus(){document.activeElement=el},blur(){blurred++;document.activeElement=null}};
  if(tag==='canvas'){
    el.width=600;el.height=400;
    el.getContext=()=>({clearRect(){},drawImage(){},save(){},restore(){},beginPath(){},strokeRect(){},ellipse(){},moveTo(){},lineTo(){},closePath(){},stroke(){},fill(){},arc(){},fillText(){},setLineDash(){}});
    el.toBlob=(cb)=>cb({size:123,type:'image/png'});
  }
  return el;
}
global.document={createElement:mkEl,activeElement:null,body:mkEl('body')};
global.window={addEventListener(k,f){(winListeners[k]||(winListeners[k]=[])).push(f)},
  tnSendAnnotated:Object.assign(function(file,text){sent={name:file.name,text:text}},{can:()=>true})};
global.File=function(parts,name,opt){this.name=name;this.type=opt&&opt.type};
''' + mirror_ui_annotate.JS + r'''
var parent=mkEl('div'),img={naturalWidth:1200,naturalHeight:800};
assert.equal(window.tnAnnotate.open(parent,img,s=>{exited=s}),true);
assert.equal(window.tnAnnotate.isOpen(),true);
var root=parent.children[0],top=root.children[0],area=root.children[1],box=area.children[0],cv=box.children[0],chips=box.children[1],foot=root.children[2];
// 1. 拖一个方框
cv.fire('mousedown',{target:cv,clientX:60,clientY:40,preventDefault(){}});
winListeners.mousemove.forEach(f=>f({clientX:300,clientY:200,preventDefault(){}}));
winListeners.mouseup.forEach(f=>f({}));
assert.equal(chips.children.length,1);
// 2. 切画笔画一个起点=终点的闭环，不应被误丢弃
top.children[0].children[3].onclick();
cv.fire('mousedown',{target:cv,clientX:100,clientY:100,preventDefault(){}});
winListeners.mousemove.forEach(f=>f({clientX:220,clientY:100,preventDefault(){}}));
winListeners.mousemove.forEach(f=>f({clientX:220,clientY:180,preventDefault(){}}));
winListeners.mousemove.forEach(f=>f({clientX:100,clientY:100,preventDefault(){}}));
winListeners.mouseup.forEach(f=>f({}));
assert.equal(chips.children.length,2);
// 撤销刚画的闭环 -> 剩 1 个，再重做 -> 2 个，再撤销 -> 1 个
var g3=top.children[4];
g3.children[0].onclick();assert.equal(chips.children.length,1);
g3.children[1].onclick();assert.equal(chips.children.length,2);
g3.children[0].onclick();assert.equal(chips.children.length,1);
// 3. 胶囊输入：中文组字 Escape 不拦截；普通 Enter 失焦
var chipInp=chips.children[0].children[1];
chipInp.focus();
chipInp.value='这里边框调淡一点';chipInp.fire('input',{});
assert.equal(window.tnAnnotate.handleKey({key:'Escape',isComposing:true,preventDefault(){}}),false);
assert.equal(blurred,0);
assert.equal(window.tnAnnotate.handleKey({key:'Enter',preventDefault(){}}),true);
assert.equal(blurred,1);
// 4. 底栏总说明按 Cmd+Enter 触发发送标注
var noteEl=foot.children[0];
noteEl.focus();noteEl.value='整体保持克制';noteEl.fire('input',{});
assert.equal(window.tnAnnotate.handleKey({key:'Enter',metaKey:true,preventDefault(){}}),true);
assert.equal(window.tnAnnotate.isOpen(),false);
assert.equal(exited,true);
assert.ok(sent&&sent.name.startsWith('批注-')&&sent.text.includes('1. 这里边框调淡一点')&&sent.text.includes('整体保持克制'));
console.log('OK');
'''
        r = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=8)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), 'OK')

    def test_annotate_css_and_attach_bridge_wired(self):
        from tower_app.features.web.core import mirror_ui_annotate, mirror_ui_viewer
        from tower_app.features.web.chat import mirror_sessions_ui
        self.assertIn('.lb-win{', mirror_ui_viewer.CSS)
        self.assertIn('width:min(1240px,86vw);height:min(920px,90vh)', mirror_ui_viewer.CSS)
        self.assertIn('padding:44px 30px 10px', mirror_ui_viewer.CSS)
        self.assertIn('pointer-events:none', mirror_ui_viewer.CSS)
        self.assertIn('resize:both', mirror_ui_viewer.CSS)
        self.assertIn('.lba-chip{', mirror_ui_annotate.CSS)
        self.assertIn('padding:8px', mirror_ui_annotate.CSS)
        self.assertIn('area.clientWidth-16', mirror_ui_annotate.JS)
        self.assertIn('area.clientHeight-16', mirror_ui_annotate.JS)
        self.assertIn('min-width:40px;height:40px', mirror_ui_annotate.CSS)
        self.assertIn('tnAnnotate', mirror_ui_viewer.HEAD)
        self.assertIn('window.tnSendAnnotated=', mirror_sessions_ui.JS)

    def test_floating_window_does_not_steal_keys_from_outside_chat_input(self):
        """开着浮动独立小窗时，用户在底层会话输入框打字不得被看图层抢走按键；且偏移小窗缩放锚点准确、全屏可切换。"""
        self.run_touch(r'''
var chatInp={tagName:'TEXTAREA',isContentEditable:false};
document.activeElement=chatInp;
assert.equal(key('ArrowLeft'),false);
assert.equal(key('Escape'),false);
assert.equal(overlay.hidden,false);
document.activeElement=null;
// 居中定位与偏移小窗缩放锚点准确：先测默认打开居中 (1440x900 下 1238x810 -> 101px, 45px)，再测偏置小窗在 (200,100) 缩放
var winEl=named('lb-win');
window.innerWidth=1440;window.innerHeight=900;
winEl.getBoundingClientRect=()=>({left:0,top:0,right:1238,bottom:810,width:1238,height:810});
tnViewer.open(['/a.png'],0);
assert.equal(winEl.style.left,'101px');
assert.equal(winEl.style.top,'45px');
winEl.getBoundingClientRect=()=>({left:200,top:100,right:600,bottom:860,width:400,height:760});
// 浮动小窗右下角 18px resize 手柄区不误关；顶栏按下移到窗内松手不误关；普通窗内空白区直接关闭
click(winEl,592,852);
assert.equal(overlay.hidden,false);
var headEl=named('lb-head');
for(const f of overlay.listeners.mousedown||[])f({target:headEl,button:0,clientX:260,clientY:115,preventDefault(){}});
for(const f of overlay.listeners.click||[])f({target:winEl,button:0,clientX:300,clientY:400});
assert.equal(overlay.hidden,false);
click(winEl,300,400);
assert.equal(overlay.hidden,true);
// 重开后测点击小窗外任意空白位置直接关闭，但批注模式打开时不误关
tnViewer.open(['/a.png'],0);
var outsideEl={closest(){return null}};
docFire('mousedown',{target:outsideEl,button:0,clientX:20,clientY:20});
docFire('click',{target:outsideEl,button:0,clientX:20,clientY:20,defaultPrevented:false,preventDefault(){}});
assert.equal(overlay.hidden,true);
tnViewer.open(['/a.png'],0);
window.tnAnnotate={isOpen(){return true},close(){}};
docFire('mousedown',{target:outsideEl,button:0,clientX:20,clientY:20});
docFire('click',{target:outsideEl,button:0,clientX:20,clientY:20,defaultPrevented:false,preventDefault(){}});
assert.equal(overlay.hidden,false);
delete window.tnAnnotate;
image.naturalWidth=1140;
click(image,400,500);
assert.match(image.style.transform,/translate\(0px, ?0px\) scale\(3\)/);
// 全屏切换与关闭还原
tnViewer.toggleFull();
assert.equal(overlay.classes.has('full'),true);
assert.equal(key('Escape'),true);
assert.equal(overlay.hidden,true);
assert.equal(overlay.classes.has('full'),false);
''')
