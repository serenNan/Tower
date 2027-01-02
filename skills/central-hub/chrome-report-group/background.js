// 本地讲解页一开始加载，就放进「会话报告」标签组并切到前台。
// 组优先找同一窗口里的，没有再找别的窗口（标签会被挪过去），都没有就在当前窗口新建。
// open-html 不用改：它新开或刷新标签都会触发这里。
const GROUP = "会话报告";
const DIRS = ["/.local/handoff/", "/.local/companies/", "/Desktop/发客户/"];

function isReport(url) {
  if (!url || !url.startsWith("file://")) return false;
  let p;
  try { p = decodeURIComponent(new URL(url).pathname); } catch (e) { return false; }
  return /\.html?$/i.test(p) && DIRS.some((d) => p.includes(d));
}

async function findGroup(windowId) {
  const all = await chrome.tabGroups.query({ title: GROUP });
  return all.find((g) => g.windowId === windowId) || all[0];
}

async function place(tab) {
  let g = await findGroup(tab.windowId);
  if (!g || tab.groupId !== g.id) {
    if (g) {
      await chrome.tabs.group({ groupId: g.id, tabIds: tab.id });
    } else {
      const id = await chrome.tabs.group({ tabIds: tab.id, createProperties: { windowId: tab.windowId } });
      await chrome.tabGroups.update(id, { title: GROUP, color: "blue" });
    }
    g = await chrome.tabGroups.get((await chrome.tabs.get(tab.id)).groupId);
  }
  if (g.collapsed) await chrome.tabGroups.update(g.id, { collapsed: false });
  await chrome.tabs.update(tab.id, { active: true });
  await chrome.windows.update(g.windowId, { focused: true });
}

chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.status !== "loading" || !isReport(tab.url)) return;
  place(tab).catch((e) => console.warn("会话报告标签组:", e));
});
