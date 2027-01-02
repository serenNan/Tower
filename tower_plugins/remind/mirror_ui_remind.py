"""定时提醒：全站共享轮询、顶栏设置、侧栏闹钟与到点弹框；不访问磁盘。"""
import html, json

import tower_app.features.web.core.mirror_ui_remind_form as form_css

ALARM = '<svg class="rm-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="13" r="7"/><path d="M12 9.5V13l2.5 1.5M5 3.5 2.5 6M19 3.5 21.5 6"/></svg>'

CSS = form_css.CSS + r"""
.remind-btn{border:1px solid transparent!important;border-radius:8px!important;gap:4px}.remind-btn.on{color:var(--remind);border-color:color-mix(in srgb,var(--remind) 45%,transparent)!important}
.remind-icon{color:var(--remind);flex:none;display:inline-flex}.rm-ico{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;flex:none;vertical-align:-2px}.remind-btn .rm-ico{width:19px;height:19px;vertical-align:0}.rm-label:empty{display:none}.remind-btn:not(.on){width:34px;padding:0;justify-content:center}#rm-title .rm-ico{width:17px;height:17px;margin-right:6px;vertical-align:-3px}
.rm-pop{position:fixed;z-index:80;width:min(294px,calc(100vw - 24px));max-height:calc(100dvh - 24px);overflow-y:auto;padding:12px;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:0 8px 24px #0005;font-size:14px}
.rm-pop[hidden]{display:none}.rm-pop b{display:block;margin-bottom:6px}.rm-chips{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
.rm-chips button{border:1px solid var(--line);border-radius:999px;background:none;color:var(--fg);font:inherit;padding:4px 10px;cursor:pointer}.rm-chips button.sel{color:var(--remind);border-color:var(--remind)}
.rm-pop input{width:100%;min-width:0;box-sizing:border-box;background:var(--sunk);border:1px solid var(--line);color:var(--fg);border-radius:8px;padding:7px 8px;font:inherit;margin:4px 0}
.rm-pop .rm-when input{width:auto}
.rm-save{margin-top:8px;width:100%;background:var(--remind);color:#111;border:0;border-radius:8px;padding:8px;font:inherit;font-weight:600;cursor:pointer}
.rm-dialog{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;width:360px;max-width:100%;box-shadow:0 10px 30px #0007;overflow-wrap:anywhere}
.rm-dialog h3{margin:0 0 4px;font-size:16px;line-height:1.5}.rm-sub{color:var(--faint);font-size:13px}
.rm-save:disabled{opacity:.5;cursor:wait}
@media(max-width:600px){.remind-btn .rm-label{display:none}.remind-btn.on{width:34px;padding:0;justify-content:center}}
"""

HELPERS = r"""
function rmNoticeMatches(item,id,at){return !!item&&item.id===id&&item.due&&Number(at)===item.at}
function rmForPane(items,pane,now){return items.filter(function(x){return x.pane===pane&&(x.due||x.at>(now||Date.now()/1000))}).sort(function(a,b){return a.at-b.at})[0]}
function rmPlacement(rect,width,height,vw,vh){return{left:Math.max(12,Math.min(rect.right-width,vw-width-12)),top:Math.max(12,Math.min(rect.bottom+8,vh-height-12))}}
function rmAt(choice,now){now=now||new Date();if(choice==='morning'){var d=new Date(now.getTime()+28800000);return Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate()+1,9)/1000-28800}return Math.floor(now.getTime()/1000)+Number(choice)*60}
function rmCustom(value,now){var n=new Date(value+'+08:00').getTime()/1000;return isFinite(n)&&n>(now||new Date()).getTime()/1000?n:null}
function rmSlot(now){return(Math.floor((now||new Date()).getTime()/300000)+1)*300}
function rmJoin(d,t){return d&&t?d+'T'+t:''}
function rmLeft(at,now){var n=Math.ceil((at-(now||Date.now()/1000))/60);return n<=0?'到时间':n<60?n+'分钟后':n<1440?Math.ceil(n/60)+'小时后':Math.ceil(n/1440)+'天后'}
function rmIconHost(a){return a.querySelector('.row-bottom')||a}  // 有第二行就贴第二行（离火焰图标最近处），单行行保持原位
function rmLocal(at){var d=new Date(at*1000+28800000);function z(n){return String(n).padStart(2,'0')}return d.getUTCFullYear()+'-'+z(d.getUTCMonth()+1)+'-'+z(d.getUTCDate())+'T'+z(d.getUTCHours())+':'+z(d.getUTCMinutes())}
"""

HTML = r"""<div class="rm-pop" id="rm-pop" role="dialog" aria-label="设置提醒" hidden>
<b>多久后提醒</b><div class="rm-chips"><button type="button" data-rm-time="30">30 分钟</button><button type="button" class="sel" data-rm-time="60">1 小时</button><button type="button" data-rm-time="120">2 小时</button><button type="button" data-rm-time="morning">明早 9 点</button><button type="button" data-rm-time="custom">自定义…</button></div>
<div class="rm-when" id="rm-at" hidden><input type="date" id="rm-date" aria-label="提醒日期（北京时间）"><input type="time" id="rm-time" step="300" aria-label="提醒时间（北京时间）"></div><input id="rm-note" placeholder="写一句提醒内容" aria-label="提醒内容" maxlength="500">
<div class="rm-err" id="rm-set-error" role="status"></div><button type="button" class="rm-save" id="rm-save">设好</button></div>
<div class="rm-overlay" id="rm-modal" hidden><section class="rm-dialog" role="alertdialog" aria-modal="true" aria-labelledby="rm-title" aria-describedby="rm-sub" tabindex="-1">
<h3 id="rm-title"></h3><div class="rm-sub" id="rm-sub"></div><div class="rm-actions"><button type="button" class="primary" data-rm-action="ack">打开会话</button><button type="button" data-rm-action="snooze">10 分钟后</button><button type="button" data-rm-action="done">完成</button></div><div class="rm-err" id="rm-action-error" role="status"></div></section></div>"""

JS = '<script id="remind-runtime">(function(){' + HELPERS + r"""
if(window.__towerReminders)return;window.__towerReminders=true;
var rmItems=[],rmToken=document.body.dataset.csrf||document.getElementById('remind-runtime').dataset.csrf||'',rmHasTodo=document.getElementById('remind-runtime').dataset.todo!=='0',rmChoice='60',rmPane='',rmGeneration=0,rmBusy=false,rmDue='',rmPrevious=null,rmHash=null,rmNotice=new URLSearchParams(location.search).get('reminder')||'',rmNoticePending=false,rmNoticeAt=Number(new URLSearchParams(location.search).get('reminder_at'));
var rmRoot=document.createElement('div');rmRoot.innerHTML=__HTML__;document.body.appendChild(rmRoot);
function rmEl(id){return document.getElementById(id)}
function rmClose(){rmEl('rm-pop').hidden=true;document.querySelectorAll('.remind-btn').forEach(function(b){b.setAttribute('aria-expanded','false')})}
function rmCurrent(){var m=rmEl('main');return m&&m.dataset.pid||''}
function rmApply(data){if(!data||!Array.isArray(data.items))return;var hash=JSON.stringify(data.items),changed=rmHash!==null&&hash!==rmHash;rmHash=hash;rmItems=data.items;rmDecorate();if(!rmNoticeCheck())rmModal();if(changed)document.dispatchEvent(new CustomEvent('tower-reminders-change',{detail:data}))}
function rmNoticeClear(){rmNotice='';var url=new URL(location.href);url.searchParams.delete('reminder');url.searchParams.delete('reminder_at');history.replaceState(history.state,'',url.pathname+url.search+url.hash);rmModal()}
function rmNoticeCheck(){if(!rmNotice)return false;var item=rmItems.find(function(x){return x.id===rmNotice});if(rmNoticePending)return true;if(!rmNoticeMatches(item,rmNotice,rmNoticeAt)){rmNoticeClear();return false}rmNoticePending=true;rmPost({op:'ack',id:item.id,at:item.at}).then(rmNoticeClear).catch(function(){rmModal();rmEl('rm-action-error').textContent='确认提醒失败，可点打开会话重试'}).finally(function(){rmNoticePending=false});return true}
function rmLoad(){var generation=rmGeneration;return fetch('/reminders',{credentials:'same-origin'}).then(function(r){return r.ok?r.json():Promise.reject()}).then(function(d){if(generation===rmGeneration)rmApply(d)}).catch(function(){})}
function rmPost(body){rmGeneration++;return fetch('/reminders',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':rmToken},body:JSON.stringify(body)})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw Error(r.status===409?'这条提醒已被修改，请重试':'保存失败，请重试');rmApply(d);return d})})}
function rmDecorate(){var p=rmCurrent(),item=rmForPane(rmItems,p);document.querySelectorAll('.remind-btn').forEach(function(b){b.classList.toggle('on',!!item);var label=b.querySelector('.rm-label');if(label)label.textContent=item?rmLeft(item.at):'';b.title=item?item.text+' · '+new Date(item.at*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):'设置提醒';b.setAttribute('aria-label',item?'提醒 '+rmLeft(item.at)+' · '+item.text:'设置提醒')});
document.querySelectorAll('.side a[data-pid],.ssheet a[data-pid]').forEach(function(a){var it=rmForPane(rmItems,a.dataset.pid),icon=a.querySelector('.remind-icon'),host=rmIconHost(a);if(!it){if(icon)icon.remove();return}if(!icon){icon=document.createElement('i');icon.className='remind-icon';icon.innerHTML=__ALARM__}if(icon.parentNode!==host)host.appendChild(icon);icon.title=it.text+' · '+new Date(it.at*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'});icon.setAttribute('aria-label','有定时提醒')})}
function rmModal(){var due=rmItems.find(function(x){return x.due}),modal=rmEl('rm-modal');if(!due){if(!modal.hidden&&rmPrevious&&rmPrevious.isConnected)rmPrevious.focus();modal.hidden=true;rmDue='';return}if(rmBusy)return;
if(rmDue!==due.id){rmPrevious=document.activeElement;rmDue=due.id;rmEl('rm-action-error').textContent='';rmEl('rm-title').innerHTML=__ALARM__;rmEl('rm-title').appendChild(document.createTextNode(due.text));var age=Math.max(1,Math.floor((Date.now()/1000-due.created)/60));rmEl('rm-sub').textContent=(due.name||'待办事项')+' · '+(age<60?age+' 分钟':Math.floor(age/60)+' 小时')+'前设的';modal.hidden=false;rmClose();modal.querySelector('[data-rm-action="ack"]').textContent=due.pane?'打开会话':(rmHasTodo?'打开待办':'知道了');modal.querySelector('.primary').focus()}}
function rmPosition(button){if(!button)return;var pop=rmEl('rm-pop'),r=button.getBoundingClientRect();if(!r.width){var sm=document.querySelector('.head .menu summary');if(sm)r=sm.getBoundingClientRect()}var position=rmPlacement(r,pop.offsetWidth,pop.offsetHeight,window.innerWidth,window.visualViewport?window.visualViewport.height:window.innerHeight);pop.style.right='auto';pop.style.left=position.left+'px';pop.style.top=position.top+'px'}
function rmOpen(button){if(!rmEl('rm-pop').hidden){rmClose();return}rmPane=rmCurrent();if(!rmPane)return;rmChoice='60';rmEl('rm-at').hidden=true;rmEl('rm-date').value='';rmEl('rm-time').value='';rmEl('rm-note').value='';rmEl('rm-set-error').textContent='';rmEl('rm-pop').querySelectorAll('[data-rm-time]').forEach(function(b){b.classList.toggle('sel',b.dataset.rmTime==='60')});
var pop=rmEl('rm-pop');pop.hidden=false;rmPosition(button);button.setAttribute('aria-expanded','true');rmEl('rm-note').focus()}
function rmSave(){var error=rmEl('rm-set-error'),note=rmEl('rm-note').value.trim(),at=rmChoice==='custom'?rmCustom(rmJoin(rmEl('rm-date').value,rmEl('rm-time').value)):rmAt(rmChoice);if(!note){error.textContent='写一句提醒内容';return}if(!at){error.textContent='请选择未来的提醒时间';return}var save=rmEl('rm-save');if(save.disabled)return;save.disabled=true;error.textContent='';rmPost({op:'set',pane:rmPane,note:note,at:at}).then(rmClose).catch(function(e){error.textContent=e.message||'网络不通，请重试'}).finally(function(){save.disabled=false})}
function rmAction(button){if(rmBusy)return;var item=rmItems.find(function(x){return x.id===rmDue});if(!item)return;var op=button.dataset.rmAction,url=item.pane?'/s/'+encodeURIComponent(item.pane):(rmHasTodo?'/todo':'');rmBusy=true;rmEl('rm-action-error').textContent='';rmEl('rm-modal').querySelectorAll('button').forEach(function(b){b.disabled=true});
rmPost(op==='ack'?{op:op,id:item.id,at:item.at}:{op:op,id:item.id}).then(function(){if(op==='ack'&&url){if(window.towerReminderNavigate)window.towerReminderNavigate(url);else location.href=url}}).catch(function(e){rmEl('rm-action-error').textContent=e.message||'网络不通，请重试'}).finally(function(){rmBusy=false;rmEl('rm-modal').querySelectorAll('button').forEach(function(b){b.disabled=false});rmModal()})}
document.addEventListener('click',function(e){var button=e.target.closest&&e.target.closest('.remind-btn,[data-rm-time],#rm-save,[data-rm-action]');if(button){if(button.matches('.remind-btn'))rmOpen(button);else if(button.dataset.rmTime){rmChoice=button.dataset.rmTime;rmEl('rm-at').hidden=rmChoice!=='custom';if(rmChoice==='custom'&&!rmEl('rm-date').value){var v=rmLocal(rmSlot()).split('T');rmEl('rm-date').value=v[0];rmEl('rm-time').value=v[1]}rmEl('rm-pop').querySelectorAll('[data-rm-time]').forEach(function(b){b.classList.toggle('sel',b===button)});rmPosition(document.querySelector('.remind-btn'))}else if(button.id==='rm-save')rmSave();else rmAction(button);return}if(!e.target.closest('#rm-pop'))rmClose()});
document.addEventListener('keydown',function(e){if(!rmEl('rm-modal').hidden&&e.key==='Tab'){var bs=Array.from(rmEl('rm-modal').querySelectorAll('button:not(:disabled)'));if(!bs.length){e.preventDefault();return}var first=bs[0],last=bs[bs.length-1];if(e.shiftKey&&document.activeElement===first){last.focus();e.preventDefault()}else if(!e.shiftKey&&document.activeElement===last){first.focus();e.preventDefault()}return}if(e.key==='Escape')rmClose();if(e.key==='Enter'&&!e.isComposing&&e.target===rmEl('rm-note')){e.preventDefault();rmSave()}});
var observer=new MutationObserver(function(changes){if(changes.some(function(m){return m.target.id==='main'}))rmClose();rmDecorate()});['main','sidelist'].forEach(function(id){var node=rmEl(id);if(node)observer.observe(node,{childList:true})});
document.addEventListener('visibilitychange',function(){if(!document.hidden)rmLoad()});window.addEventListener('online',rmLoad);function rmResize(){if(!rmEl('rm-pop').hidden)rmPosition(document.querySelector('.remind-btn'))}window.addEventListener('resize',rmResize);if(window.visualViewport)window.visualViewport.addEventListener('resize',rmResize);
function rmLoop(){return (document.hidden?Promise.resolve():rmLoad()).finally(function(){setTimeout(rmLoop,2000)})}rmLoop();
})()</script>"""

JS = JS.replace('__HTML__', json.dumps(HTML, ensure_ascii=False)).replace('__ALARM__', json.dumps(ALARM))


def button():
    return '<button type="button" class="pill remind-btn" aria-label="设置提醒" aria-expanded="false" aria-controls="rm-pop">' + ALARM + '<span class="rm-label"></span></button>'


def inject(page, csrf=""):
    """HTML 回包统一接入；支持文件读取的UTF-8 bytes并保持返回类型。"""
    is_bytes = isinstance(page, bytes)
    if is_bytes:
        try:
            text = page.decode("utf-8")
        except UnicodeDecodeError:
            return page
    else:
        text = page
    if 'id="remind-runtime"' in text or '</body>' not in text:
        return page
    from tower_app.features.web.core import mirror_plugins as plugins
    has_todo = "1" if plugins.ask("todo.head", default=None, safe=True) is not None else "0"
    runtime = JS.replace('id="remind-runtime"', 'id="remind-runtime" data-csrf="' + html.escape(csrf, quote=True) + '" data-todo="' + has_todo + '"', 1)
    i = text.rfind('</body>')  # 页内 JS 字符串里也有 </body>，只认最后一个
    result = text[:i] + runtime + text[i:]
    result = result.replace('</head>', '<style>' + CSS + '</style></head>', 1)
    return result.encode("utf-8") if is_bytes else result
