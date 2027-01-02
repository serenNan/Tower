enum BrowserActivityScript {
    static let source = #"""
    (() => {
      if (globalThis !== globalThis.top || globalThis.towerActivityUpdate) return;
      const marker = '[data-tower-activity]';
      const anchors = new Map();
      const cached = new WeakSet();
      const statuses = new Set(['正在读取网页','正在读取','正在点击','正在填写','正在操作','正在传文件','等待下一步','未执行成功']);
      let current, card, route, timer;
      const style = document.createElement('style');
      style.textContent = `
        #chat > [data-tower-activity] {
          --ink:color-mix(in srgb,#159884 74%,var(--fg));
          display:flex;align-items:center;flex:none;flex-wrap:wrap;gap:8px;
          align-self:stretch;min-width:0;padding:12px 14px;border-radius:13px;
          background:color-mix(in srgb,var(--ink) 7%,var(--card));color:var(--fg);
          border:1px solid color-mix(in srgb,var(--ink) 23%,transparent);
          font:500 13px/1.45 -apple-system,system-ui,sans-serif;
        }
        [data-tower-activity] .activity-info {flex:1 1 152px;min-width:0}
        [data-tower-activity] .activity-actions {display:flex;gap:4px;margin-left:auto;flex-wrap:wrap}
        [data-tower-activity] strong {font-weight:600;overflow-wrap:anywhere}
        [data-tower-activity] strong::before {content:'';display:inline-block;width:7px;height:7px;
          margin:0 9px 2px 3px;border-radius:50%;background:var(--ink);
          box-shadow:0 0 0 4px color-mix(in srgb,var(--ink) 13%,transparent)}
        [data-tower-activity] small {display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
          color:var(--mute);font-size:12px;margin:3px 0 0 19px}
        [data-tower-activity] button {color:var(--fg);background:transparent;border:none;
          padding:6px 9px;border-radius:8px;font:inherit;cursor:pointer;white-space:nowrap}
        [data-tower-activity] button[data-action=view] {background:color-mix(in srgb,var(--ink) 14%,transparent)}
        [data-tower-activity] button:hover {background:color-mix(in srgb,var(--ink) 24%,transparent)}
        [data-tower-activity] button[data-action=allow] {background:var(--ink);color:var(--card)}
        [data-tower-activity] button[data-action=allow]:hover {background:color-mix(in srgb,var(--ink) 84%,var(--fg))}
        [data-tower-activity] button[data-action=deny] {background:color-mix(in srgb,var(--ink) 14%,transparent)}
        [data-tower-activity].asking small {white-space:normal}
        #chat > [data-tower-activity].returned {padding:4px 8px;background:transparent;border-color:var(--line);gap:4px}
        .returned[data-tower-activity] .activity-info {flex-basis:100px;color:var(--mute)}
        .returned[data-tower-activity] strong::before {content:'✓';box-shadow:none;background:none;color:var(--ink)}
      `;

      function matchingChat() {
        const main = document.getElementById('main');
        const chat = main?.querySelector('#chat');
        if (!current || !chat || main.dataset.pid !== current.pane ||
            chat.dataset.sendPane !== current.pane || chat.dataset.sendSid !== current.sid ||
            chat.dataset.identityPending !== '0') return null;
        const match = /^\/s\/([^/]+)\/?$/.exec(location.pathname);
        try { return match && decodeURIComponent(match[1]) === current.pane ? chat : null; }
        catch { return null; }
      }

      function validId(value) {
        return typeof value === 'string' && value.trim() && !/[\p{Cc}\p{Cf}]/u.test(value) &&
          new TextEncoder().encode(value).length <= 256;
      }

      function unique(rows,match) {
        const hits = rows.filter(match);
        return hits.length === 1 ? hits[0] : undefined;
      }

      function remember(userId,replyId,sendId) {
        const {pane,id,anchor} = current;
        if (anchor.userId === userId && anchor.replyId === replyId && anchor.sendId === sendId) return;
        Object.assign(anchor,{userId,replyId,sendId});
        globalThis.webkit.messageHandlers.towerActivity.postMessage({pane,id,action:'anchor',userId,replyId,sendId});
      }

      function position(chat) {
        const rows = Array.from(chat.querySelectorAll(':scope > .b'));
        const anchor = current.anchor;
        const reply = node => node.classList.contains('ai');
        if (anchor.replyId) return unique(rows,node => reply(node) && node.dataset.id === anchor.replyId);
        const users = rows.filter(node => node.classList.contains('me'));
        const pending = node => node.classList.contains('pend');
        let {userId,sendId} = anchor;
        if (!userId && !sendId) {
          if (current.finished || anchor.unresolved) return undefined;
          if (chat.closest('#main.busy')) {
            cached.add(chat);
            if (chat.dataset.activityFeed !== 'cached') chat.dataset.activityFeed = 'cached';
          }
          if (chat.dataset.activityFeed === '1') cached.delete(chat);
          if (cached.has(chat)) return undefined;
          const latest = users.at(-1);
          if (!latest && !rows.some(reply)) return chat.querySelector(':scope > .hint');
          anchor.unresolved = true;
          if (latest && pending(latest)) {
            sendId = latest.dataset.sendId || '';
            if (!/^[A-Za-z0-9_-]{12,80}$/.test(sendId)) return undefined;
          } else if (latest) {
            userId = latest.dataset.id;
            if (!validId(userId)) return undefined;
          }
        }
        if (sendId && !userId) {
          const draft = unique(users,node => pending(node) && node.dataset.sendId === sendId);
          if (draft) {
            remember('','',sendId);
            return draft;
          }
          userId = unique(users,node => !pending(node) && node.dataset.correlatedSendId === sendId)?.dataset.id;
          if (!validId(userId)) return undefined;
        }
        const user = userId && unique(users,node => !pending(node) && node.dataset.id === userId);
        if (userId && !user) return undefined;
        const start = user ? rows.indexOf(user) + 1 : 0;
        const next = rows.findIndex((node,index) => index >= start && node.classList.contains('me'));
        const turn = rows.slice(start, next < 0 ? undefined : next);
        const answer = turn.filter(reply).at(-1);
        const replyId = answer?.dataset.id;
        const identified = validId(replyId) && unique(rows,node => reply(node) && node.dataset.id === replyId);
        if (!userId && !identified) return undefined;
        remember(userId,identified ? replyId : '',sendId);
        return identified || (answer ? user : turn.at(-1) || user);
      }

      function makeCard(state) {
        const root = document.createElement('section');
        root.setAttribute('data-tower-activity','');
        root.setAttribute('aria-label','浏览器活动');
        root.classList.toggle('returned',state.finished);
        root.classList.toggle('asking',!!state.consent);
        const info = document.createElement('div');
        info.className = 'activity-info';
        const title = document.createElement('strong');
        title.textContent = state.consent ? '会话 AI 想继续操作网页' : state.finished ? '已归还控制' : '正在操作浏览器';
        info.append(title);
        if (!state.finished) {
          const detail = document.createElement('small');
          detail.setAttribute('role','status');
          detail.textContent = state.detail;
          info.append(detail);
        }
        const actions = document.createElement('div');
        actions.className = 'activity-actions';
        root.append(info,actions);
        function control(action,label) {
          const button = document.createElement('button');
          button.type = 'button';
          button.dataset.action = action;
          button.textContent = label;
          button.addEventListener('click', event => {
            if (!event.isTrusted || current !== state || root !== card || !root.isConnected ||
                root.parentElement !== matchingChat() || actions.parentElement !== root || button.parentElement !== actions ||
                button.dataset.action !== action || root.previousElementSibling !== position(root.parentElement)) return;
            event.stopPropagation();
            const {pane,id} = state;
            globalThis.webkit.messageHandlers.towerActivity.postMessage({pane,id,action});
          });
          actions.append(button);
        }
        if (state.consent) {
          control('allow','允许');
          control('deny','不用');
          return root;
        }
        control('view',state.finished ? '查看结果' : '查看');
        if (state.finished) control('dismiss','关闭');
        else control('stop','收回');
        return root;
      }

      function reconcile() {
        route = location.pathname;
        const chat = matchingChat();
        if (!chat) { card?.remove(); return; }
        const after = position(chat);
        const stale = Array.from(chat.querySelectorAll(':scope > '+marker)).filter(node => node !== card);
        if (!stale.length && card?.parentElement === chat && card.previousElementSibling === after) return;
        const pinned = chat.scrollHeight - chat.scrollTop - chat.clientHeight <= 2;
        stale.forEach(node => node.remove());
        if (after === undefined) { card?.remove(); return; }
        if (!style.isConnected) document.head.append(style);
        if (!card) card = makeCard(current);
        if (after) after.after(card);
        else if (chat.firstElementChild !== card) chat.prepend(card);
        if (pinned) chat.scrollTop = chat.scrollHeight;
      }

      const observer = new MutationObserver(records => {
        if (records.some(record => record.target.id === 'chat' || record.target.id === 'main' ||
            !card?.isConnected || record.target.contains(card) || location.pathname !== route)) reconcile();
      });
      globalThis.towerActivityUpdate = payload => {
        observer.disconnect();
        clearInterval(timer);
        removeEventListener('popstate',reconcile);
        if (!payload || ![payload.pane,payload.sid,payload.id].every(value => typeof value === 'string' && value.trim()) ||
            typeof payload.finished !== 'boolean') {
          card?.remove();
          card = current = null;
          return;
        }
        const {pane,sid,id,finished,message,host} = payload;
        const consent = typeof payload.consent === 'string' ? payload.consent : '';
        const key = JSON.stringify([pane,sid,id]);
        const anchor = anchors.get(key) || {userId:'',replyId:'',sendId:''};
        for (const field of ['userId','replyId','sendId']) {
          const value = payload[field];
          if (!value || anchor[field]) continue;
          if (field === 'sendId' ? typeof value === 'string' && /^[A-Za-z0-9_-]{12,80}$/.test(value) : validId(value)) {
            anchor[field] = value;
          } else anchor.unresolved = true;
        }
        if (finished || !['userId','replyId','sendId'].every(field => typeof payload[field] === 'string')) {
          anchor.unresolved = true;
        }
        anchors.set(key,anchor);
        if (anchors.size > 32) anchors.delete(anchors.keys().next().value);
        const domain = typeof host === 'string' && /^[\p{L}\p{N}.:\[\]-]+$/u.test(host) ? host : '网页';
        const detail = consent || `${statuses.has(message) ? message : '正在操作'} · ${domain}`;
        if (current?.anchor !== anchor || current.finished !== finished) {
          current = {pane,id,sid,finished,anchor,detail,consent};
          card?.remove();
          card = null;
        } else if (current.detail !== detail) {
          current.detail = detail;
          const line = card?.querySelector('small');
          if (line) line.textContent = detail;
        }
        reconcile();
        observer.observe(document,{subtree:true,childList:true,attributeFilter:[
          'data-pid','data-send-pane','data-send-sid','data-identity-pending','data-correlated-send-id','data-activity-feed'
        ]});
        addEventListener('popstate',reconcile);
        timer = setInterval(() => { if (location.pathname !== route) reconcile(); },200);
      };
    })();
    """#
}
