"""启动机器人、换工具的弹窗。JS 拼在 side_ui 的作用域里，用它的 $、esc、postJson、refresh、toast、state。"""
from tower_app.features.web.core import mirror_icons as icons

_X = icons.svg("x", "bt-ic")

HTML = f'''
<dialog id="bt-go" class="bt-dlg" aria-labelledby="bt-go-title">
  <form id="bg-form" method="dialog">
    <div class="bt-dlg-h">
      <strong id="bt-go-title">启动</strong>
      <button type="button" class="bt-icon-btn" data-go-close aria-label="关闭">{_X}</button>
    </div>
    <div class="bt-dlg-b">
      <div class="bt-field"><span class="bt-fl">用哪个工具</span><div class="bg-tools" id="bg-tools" role="group" aria-label="用哪个工具"></div></div>
      <div class="bt-row2" id="bg-pick">
        <label>模型<select id="bg-model"></select></label>
        <label>思考档位<select id="bg-effort"></select></label>
      </div>
      <p class="bg-note" id="bg-fixed" hidden></p>
      <label>工作目录<select id="bg-place"></select></label>
      <p class="bg-note" id="bg-note"></p>
      <p class="bt-err" id="bg-err" role="alert" hidden></p>
    </div>
    <div class="bt-dlg-f">
      <button type="button" class="bt-btn" id="bg-edit">编辑</button>
      <span class="bt-sp"></span>
      <button type="button" class="bt-btn" data-go-close>取消</button>
      <button type="submit" class="bt-btn bt-primary" id="bg-go">启动</button>
    </div>
  </form>
</dialog>'''

CSS = '''
.bg-tools{display:grid;grid-template-columns:repeat(auto-fit,minmax(136px,1fr));gap:6px}
.bg-tool{min-height:40px;padding:0 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--fg);font:inherit;font-size:13px;cursor:pointer}
.bg-tool:hover{background:var(--sel)}
.bg-tool[aria-pressed="true"]{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 12%,var(--card));font-weight:600}
.bg-tool:disabled{opacity:.45;cursor:default}
.bg-note{margin:0;font-size:12.5px;line-height:1.5;color:var(--mute)}
'''

JS = r'''
let go = null;  // 弹窗里正在选的 {bot, swap, tool, opts, busy}
const fill = (id, rows, value) => {
  $(id).innerHTML = rows.map(r => `<option value="${esc(r[0])}">${esc(r[1])}</option>`).join('');
  if (rows.some(r => r[0] === value)) $(id).value = value;
};
function goErr(msg) { $('bg-err').textContent = msg || ''; $('bg-err').hidden = !msg; }
function goEfforts(value) {
  const tool = go.opts.tools.find(t => t.key === go.tool);
  const model = tool && tool.models.find(m => m.id === $('bg-model').value);
  const list = model ? model.efforts : [];
  fill('bg-effort', list.map(e => [e, e]), list.includes(value) ? value : 'medium');
}
function goTool(key, last) {
  go.tool = key;
  const tool = go.opts.tools.find(t => t.key === key);
  $('bg-tools').innerHTML = go.opts.tools.map(t => {
    const same = go.swap && t.key === go.bot.agent;
    return `<button type="button" class="bg-tool" data-tool="${esc(t.key)}" aria-pressed="${t.key === key}"${same ? ' disabled title="现在用的就是它"' : ''}>${esc(t.name)}${same ? '（在用）' : ''}</button>`;
  }).join('');
  const models = tool ? tool.models : [];
  $('bg-pick').hidden = !models.length;
  $('bg-fixed').hidden = !tool || Boolean(models.length);
  if (tool && !models.length) $('bg-fixed').textContent = `这个工具的模型是固定的：${tool.note || '默认配置'}`;
  fill('bg-model', models.map(m => [m.id, m.label]), last && last.model);
  goEfforts(last && last.effort);
  $('bg-go').disabled = !tool || go.busy;
}
async function openGo(bot, swap) {
  go = { bot, swap, tool: '', opts: { tools: [], places: [], last: {} }, busy: false };
  const mine = go;
  $('bt-go-title').textContent = swap ? `给「${bot.name}」换工具` : `启动「${bot.name}」`;
  $('bg-go').textContent = swap ? '换过去' : '启动';
  $('bg-note').textContent = swap
    ? '会新开一个会话，让它先看旧会话最近的内容再接手。旧会话不关，改名成「#old …」留着。'
    : '开的是新会话，不接以前的聊天。以后想换工具，点它名字旁的箭头；只换模型或档位，用输入框下面的菜单。';
  $('bg-edit').hidden = swap;
  goErr('');
  goTool('');
  fill('bg-place', [['', '正在读取…']]);
  $('bt-go').showModal();
  let data = {};
  try {
    const res = await fetch('/bots/launch', { cache: 'no-store', credentials: 'same-origin' });
    data = await res.json();
    if (!res.ok) throw new Error(data.error);
  } catch (e) { if (go === mine) { fill('bg-place', []); goErr(data.error || '读不到可用的工具，请关掉重试'); } return; }
  if (go !== mine) return;
  go.opts = data;
  const last = (data.last || {})[bot.id];
  fill('bg-place', data.places.map((p, i) => [String(i), p.label]), String(data.places.findIndex(p => last && p.workspace === last.workspace && p.cwd === last.cwd)));
  goTool(last && !(swap && last.tool === bot.agent) && data.tools.some(t => t.key === last.tool) ? last.tool : '', last);
}
function closeGo() { $('bt-go').close(); }
$('bt-go').addEventListener('close', () => { go = null; });
$('bt-go').addEventListener('click', e => {
  if (e.target === $('bt-go') || e.target.closest('[data-go-close]')) { closeGo(); return; }
  const t = e.target.closest('[data-tool]');
  if (t && go && !go.busy) goTool(t.dataset.tool, (go.opts.last || {})[go.bot.id]);
});
$('bg-edit').addEventListener('click', () => { const bot = go && go.bot; if (bot) { closeGo(); openEdit(bot); } });
$('bg-model').addEventListener('change', () => goEfforts($('bg-effort').value));
$('bg-form').addEventListener('submit', async e => {
  e.preventDefault();
  if (!go || go.busy || !go.tool) return;
  const mine = go, place = go.opts.places[Number($('bg-place').value)];
  if (!place) { goErr('请选择工作目录'); return; }
  const picked = go.opts.tools.find(t => t.key === go.tool).models.length;
  mine.busy = true;
  goErr('');
  $('bg-go').disabled = true;
  $('bg-go').textContent = '正在启动，约十几秒…';
  const { ok, data } = await postJson('/bots/launch', {
    id: mine.bot.id, tool: mine.tool, model: picked ? $('bg-model').value : '', effort: picked ? $('bg-effort').value : '',
    workspace: place.workspace, cwd: place.cwd, swap: mine.swap, pane: mine.bot.pane,
  });
  mine.busy = false;
  const err = ok ? '' : (data.error || '启动失败，请重试');
  if (go === mine) {
    $('bg-go').disabled = false;
    $('bg-go').textContent = mine.swap ? '换过去' : '启动';
    if (err) { goErr(err); return; }
    closeGo();
  }
  if (err) { toast(`${mine.bot.name}：${err}`, true); return; }
  if (data.note) toast(`${mine.bot.name} 已启动。${data.note}`, true);
  else toast(`${mine.bot.name} 已${mine.swap ? '换好' : '启动'}，正在打开对话`);
  for (let i = 0; i < 8; i++) {  // 会话列表要几秒才认出新窗口
    await refresh();
    const now = state.bots.find(b => b.id === mine.bot.id);
    if (now && now.pane === data.pane) { poll(); btGo(now.url); return; }
    await new Promise(r => setTimeout(r, 1500));
  }
  poll();
});
'''
