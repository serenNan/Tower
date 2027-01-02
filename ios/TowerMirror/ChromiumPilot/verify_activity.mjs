import assert from 'node:assert/strict';
import {existsSync, readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {loadPlaywright, resolveShell} from '../../../tests/tools/playwright_shell.mjs';

const evidence = resolve(process.argv[2]);
const port = Number(readFileSync(`${evidence}/run.env`, 'utf8').match(/^PORT=(\d+)$/m)[1]);
assert(port >= 18792 && port <= 18899);
const origin = `http://127.0.0.1:${port}`;
const {chromium} = loadPlaywright();
const file = new URL('../Sources/Mac/BrowserActivityScript.swift', import.meta.url);
const source = existsSync(file) ? readFileSync(file, 'utf8').split('#"""')[1].split('"""#')[0] : '';
const browser = await chromium.launch({executablePath:resolveShell().shell, headless:true});
try {
  const page = await browser.newPage({viewport:{width:760,height:550}});
  await page.route('**/*', route => route.request().url() === `${origin}/s` ? route.continue() : route.abort());
  assert.equal((await page.goto(`${origin}/s`, {waitUntil:'domcontentloaded'})).status(), 200);
  await page.evaluate(() => {
    const main = document.querySelector('#main');
    document.body.replaceChildren(main);
    main.style.cssText = 'display:flex;position:fixed;inset:0;width:100%;height:100%;background:var(--bg)';
    history.replaceState({}, '', '/s/test%3A1');
    main.dataset.pid = 'test:1';
    main.innerHTML = `<div class="cw"><div class="chat" id="chat" data-send-pane="test:1" data-send-sid="fixture-sid" data-identity-pending="0">
      ${'<div class="b ai">历史测试消息</div>'.repeat(32)}
      <div class="b me" data-id="ask-a" data-send-key="request">请检查示例网站</div><div class="b thk">准备检查</div>
      <div class="tpw">待办 · 核对示例</div></div></div>`;
    document.querySelector('#chat').scrollTop = 100000;
  });
  const client = await page.context().newCDPSession(page);
  let contextId;
  async function install() {
    const {frameTree} = await client.send('Page.getFrameTree');
    contextId = (await client.send('Page.createIsolatedWorld', {
      frameId:frameTree.frame.id, worldName:'activity-test'
    })).executionContextId;
    await run(`globalThis.sent=[];globalThis.anchorsSent=[];globalThis.webkit={messageHandlers:{towerActivity:{postMessage:data=>(data.action==='anchor'?anchorsSent:sent).push(data)}}};\n${source}`);
  }
  async function run(expression) {
    const response = await client.send('Runtime.evaluate', {contextId,expression,returnByValue:true});
    assert(!response.exceptionDetails, response.exceptionDetails?.exception.description);
    return response.result.value;
  }
  await install();
  assert.equal(await run('typeof towerActivityUpdate'), 'function', 'missing activity renderer');
  assert.equal(await page.evaluate(() => typeof globalThis.towerActivityUpdate), 'undefined');
  const payload = {pane:'test:1',sid:'fixture-sid',id:'one',host:'example.test',message:'正在填写',finished:false,userId:'',replyId:'',sendId:''};
  const update = changes => run(`towerActivityUpdate(${JSON.stringify({...payload,...changes})})`);
  const card = page.locator('[data-tower-activity]');
  const chat = page.locator('#chat');
  const button = action => card.locator(`[data-action=${action}]`);
  const previous = () => card.evaluate(node => node.previousElementSibling.textContent);
  const bottom = () => chat.evaluate(node => node.scrollHeight-node.clientHeight-node.scrollTop);
  await update({value:'private-test'});
  assert.equal(await previous(), '准备检查');
  assert.equal(await bottom(), 0);
  assert(!/fixture-sid|private-test|data-id/.test(await card.evaluate(node => node.outerHTML)));
  await chat.evaluate(node => {
    node.insertAdjacentHTML('beforeend','<div class="b ai" data-id="reply-a">正在检查示例页面。</div>');
    node.scrollTop = node.scrollHeight;
  });
  assert.equal(await previous(), '正在检查示例页面。');
  await button('stop').evaluate(node => node.click());
  await button('view').click();
  await button('stop').click();
  await chat.evaluate(node => node.outerHTML = node.outerHTML);
  assert.equal(await card.count(), 1);
  await chat.evaluate(node => node.insertAdjacentHTML('beforeend','<div class="b ai">第二段测试</div>'));
  assert.equal(await previous(), '正在检查示例页面。');
  await page.mouse.move(160,250);
  await page.mouse.wheel(0,-700);
  await page.waitForFunction(() => document.querySelector('#chat').scrollTop < 800);
  const offset = await chat.evaluate(node => node.scrollTop);
  await update({message:'正在读取'});
  assert.equal(await chat.evaluate(node => node.scrollTop),offset);
  assert((await card.boundingBox()).y > 550);
  await chat.evaluate(node => node.scrollTop = node.scrollHeight);
  for (const [key,wrong] of [['sendSid','rebound'],['sendPane','test:2'],['identityPending','1']]) {
    const original = await chat.evaluate((node,key) => node.dataset[key],key);
    await chat.evaluate((node,[key,value]) => node.dataset[key]=value,[key,wrong]);
    assert.equal(await card.count(),0);
    await chat.evaluate((node,[key,value]) => node.dataset[key]=value,[key,original]);
    assert.equal(await card.count(),1);
  }
  await page.evaluate(() => history.pushState({},'', '/s/test:2'));
  await card.waitFor({state:'detached',timeout:1500});
  await page.evaluate(() => document.querySelector('#main').dataset.pid='test:2');
  await page.evaluate(() => history.pushState({},'', '/s/test%3A1'));
  assert.equal(await card.count(),0);
  await page.evaluate(() => document.querySelector('#main').dataset.pid='test:1');
  assert.equal(await previous(), '正在检查示例页面。');
  await page.setViewportSize({width:320,height:480});
  await update({host:'very-long-subdomain-for-layout.example.test',message:'正在填写 private-test'});
  assert(!(await card.innerText()).includes('private-test'));
  for (const theme of ['light','dark']) {
    await page.evaluate(theme => document.documentElement.dataset.theme=theme,theme);
    await chat.evaluate(node => node.scrollTop=node.scrollHeight);
    assert(await card.evaluate(node => node.scrollWidth <= node.clientWidth && node.getBoundingClientRect().right <= 320));
    await chat.screenshot({path:`${evidence}/activity-${theme}.png`});
  }
  const old = await button('stop').elementHandle();
  const height = (await card.boundingBox()).height;
  await update({finished:true});
  assert((await card.boundingBox()).height < height);
  await old.evaluate(node => document.querySelector('#chat').append(node));
  await old.click();
  await old.evaluate(node => node.remove());
  await chat.evaluate(node => {
    node.insertAdjacentHTML('beforeend','<div class="b me" data-id="ask-b" data-send-key="next">下一轮测试</div><div class="b ai" data-id="reply-b">下一轮回复</div>');
    node.scrollTop=node.scrollHeight;
  });
  assert.equal(await previous(), '正在检查示例页面。');
  await chat.screenshot({path:`${evidence}/activity-finished.png`});
  const saved = await run('anchorsSent.at(-1)');
  await button('dismiss').click();
  assert.deepEqual(await run('sent'), ['view','stop','dismiss'].map(action => ({pane:payload.pane,id:'one',action})));
  await run('towerActivityUpdate(null)');
  assert.equal(await card.count(),0);
  await update({id:'two'});
  assert.equal(await previous(),'下一轮回复');
  await update({id:'other',pane:'test:2'});
  assert.equal(await card.count(),0);
  const markup = await chat.evaluate(node => node.outerHTML);
  await page.evaluate(() => history.replaceState({},'', '/s'));
  await page.reload({waitUntil:'domcontentloaded'});
  await page.evaluate(html => {
    const main = document.querySelector('#main');
    document.body.replaceChildren(main);
    main.style.cssText = 'display:flex;position:fixed;inset:0;width:100%;height:100%;background:var(--bg)';
    history.replaceState({},'', '/s/test%3A1');
    main.dataset.pid='test:1';
    main.innerHTML=`<div class="cw">${html}</div>`;
    document.querySelector('#chat').scrollTop=100000;
  },markup);
  await install();
  await update({finished:true,userId:saved?.userId,replyId:saved?.replyId,sendId:saved?.sendId});
  const refreshed = await card.evaluateAll(nodes => nodes[0]?.previousElementSibling.dataset.id || 'hidden');
  await chat.screenshot({path:`${evidence}/activity-reloaded.png`});
  await update({finished:true});
  assert.equal(await previous(),'正在检查示例页面。');
  await update({id:'legacy',finished:true,userId:undefined,replyId:undefined,sendId:undefined});
  assert.equal(await card.count(),0);
  await update({id:'unknown',finished:true});
  const unknown = await card.count();
  await page.evaluate(() => document.querySelector('#main').classList.add('busy'));
  await update({id:'cached'});
  assert.equal(await card.count(),0);
  await page.evaluate(() => document.querySelector('#main').classList.remove('busy'));
  assert.equal(await card.count(),0);
  await chat.evaluate(node => node.outerHTML=node.outerHTML);
  assert.equal(await previous(),'下一轮回复');
  await run('towerActivityUpdate(null)');
  const sendJS = readFileSync('tower_app/features/web/chat/mirror_ui_send_state.py','utf8');
  const feedJS = sendJS.slice(sendJS.indexOf('function scFeed('),sendJS.indexOf('function scAfter('));
  await chat.evaluate(node => {
    node.dataset.sendIdentity='fixture-key';
    node.closest('#main').classList.add('busy');
  });
  const retained = await chat.elementHandle();
  await update({id:'retained'});
  await page.evaluate(() => document.querySelector('#main').classList.remove('busy'));
  await update({id:'retained'});
  assert.equal(await card.count(),0);
  const feed = (tok,sid) => run(`(() => {
    const c=document.querySelector('#chat'), P=c.dataset.sendPane, f=true, t=true, scFault=false;
    const scIdentity=()=>c.dataset.sendIdentity, scAll=()=>[];
    ${feedJS}
    scFeed({tok:${JSON.stringify(tok)},order:['ask-c','reply-c'],identity_pending:false,
      send_identity:{pane:P,sid:${JSON.stringify(sid)},key:scIdentity()}});
  })()`);
  await feed('live',payload.sid);
  assert.equal(await card.count(),0);
  await chat.evaluate(node => node.insertAdjacentHTML('beforeend','<div class="b me" data-id="ask-c">补齐的问题</div><div class="b ai" data-id="reply-c">补齐的回复</div>'));
  await feed('part',payload.sid);
  await feed('live','other-sid');
  assert.equal(await card.count(),0);
  await update({id:'retained',finished:true});
  await feed('live',payload.sid);
  assert.equal(await card.count(),0);
  await update({id:'after-poll'});
  assert.equal(await retained.evaluate(node => node===document.querySelector('#chat')),true);
  assert.equal(await card.count(),1,'same chat must recover after a matching poll');
  assert.equal(await previous(),'补齐的回复');
  await chat.evaluate(node => node.scrollTop=node.scrollHeight);
  await chat.screenshot({path:`${evidence}/activity-retained.png`});
  await run('towerActivityUpdate(null)');
  const pendingHTML = '<div class="b me" data-id="old" data-send-key="same">好</div><div class="b ai">上轮</div><div class="b me pend" data-send-id="send-test-1234">好</div>';
  await chat.evaluate((node,html) => node.innerHTML=html,pendingHTML);
  await update({id:'withdrawn'});
  await chat.evaluate(node => node.querySelector('.pend').outerHTML='<div class="b me" data-id="different">另一个问题</div><div class="b ai" data-id="different-answer">别的回复</div>');
  await chat.screenshot({path:`${evidence}/activity-withdrawn.png`});
  assert.deepEqual({refreshed,unknown,withdrawn:await card.count()},{refreshed:'reply-a',unknown:0,withdrawn:0});
  assert.deepEqual(saved,{pane:payload.pane,id:'one',action:'anchor',userId:'ask-a',replyId:'reply-a',sendId:''});
  await chat.evaluate((node,html) => node.innerHTML=html,pendingHTML);
  await update({id:'pending'});
  assert.equal(await previous(),'好');
  await chat.evaluate(node => node.insertAdjacentHTML('beforeend','<div class="b me" data-id="real" data-send-key="same">好</div><div class="b ai" data-id="answer">本轮</div>'));
  const matchJS = sendJS.slice(sendJS.indexOf('function scRows()'),sendJS.indexOf('function scProofText('));
  await run(`(() => {
    const c=document.querySelector('#chat'), SC_EMPTY_KEY='empty';
    const record={identity:'identity',revision:'',id:'send-test-1234'};
    const scIdentity=()=>record.identity, scRead=()=>[record], scSamePending=()=>true, scDrop=()=>true, esMove=()=>{};
    ${matchJS}
    scTryMatch(record,{...record,state:'correlated',cursor:'old',before:['old'],key:'same',match:'real'});
  })()`);
  assert.equal(await chat.locator('[data-id=real]').getAttribute('data-correlated-send-id'),'send-test-1234');
  assert.equal(await previous(),'本轮');
  assert.deepEqual(await run('anchorsSent.filter(item=>item.id==="pending")'),[
    {pane:payload.pane,id:'pending',action:'anchor',userId:'',replyId:'',sendId:'send-test-1234'},
    {pane:payload.pane,id:'pending',action:'anchor',userId:'real',replyId:'answer',sendId:'send-test-1234'}
  ]);
  await chat.evaluate(node => node.insertAdjacentHTML('beforeend','<div class="b me" data-id="later" data-send-key="same">好</div><div class="b ai">后轮</div>'));
  await run('towerActivityUpdate(null)');
  await update({id:'pending',finished:true});
  assert.equal(await previous(),'本轮');
  await chat.evaluate(node => node.replaceChildren());
  await update({id:'empty'});
  assert.equal(await card.count(),1);
  await chat.evaluate(node => node.insertAdjacentHTML('beforeend','<div class="b ai" data-id="only">当前回复</div>'));
  await chat.evaluate(node => node.insertAdjacentHTML('afterbegin','<div class="b me" data-id="history">较早提问</div>'));
  assert.equal(await card.count(),1);
  assert.equal(await previous(),'当前回复');
  // 停用后会话 AI 又想操作：卡片给「允许」「不用」，只认真人点击。
  await run('towerActivityUpdate(null)');
  await chat.evaluate(node => node.innerHTML = '<div class="b me" data-id="q">继续补料</div><div class="b ai" data-id="a">控制停用了，等你允许。</div>');
  await run('sent.length=0');
  await update({id:'wish',message:'',consent:'你 10:41 收回了控制'});
  assert.equal(await card.count(),1);
  const words = await card.innerText();
  assert(words.includes('会话 AI 想继续操作网页') && words.includes('你 10:41 收回了控制'), words);
  assert.deepEqual(await card.locator('button').allInnerTexts(), ['允许','不用']);
  await button('allow').evaluate(node => node.click());
  assert.deepEqual(await run('sent'), []);
  for (const theme of ['light','dark']) {
    await page.evaluate(theme => document.documentElement.dataset.theme=theme,theme);
    assert(await card.evaluate(node => node.scrollWidth <= node.clientWidth && node.getBoundingClientRect().right <= 320));
    await chat.screenshot({path:`${evidence}/consent-card-${theme}.png`});
  }
  await button('allow').click();
  await button('deny').click();
  assert.deepEqual(await run('sent'), ['allow','deny'].map(action => ({pane:payload.pane,id:'wish',action})));
  await update({id:'next',consent:''});
  assert.deepEqual(await card.locator('button').allInnerTexts(), ['查看','收回']);
  console.log('PASS isolated bridge, turn anchoring, scrolling, remount, identity, route, trusted clicks, privacy, narrow themes, finish and reset');
} finally {
  await browser.close();
}
