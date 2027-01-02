#if TOWER_CHROMIUM
/// 在独立脚本环境里对单个控件执行的函数；网页自己的脚本看不到也改不了它们。
/// 每个函数的 this 是控件节点，参数和返回值都是普通 JSON。
enum BrowserAgentScript {
    private static let shared = #"""
      const element = node => node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
      const squash = (text, limit) => (text || '').replace(/\s+/g,' ').trim().slice(0,limit);
      // 从控件一路走到主文档，逐层给出「根 + 本层代表节点」；封闭组件也走得通。
      const layers = node => {
        const out = [];
        for (let at = node; at;) { const root = at.getRootNode(); out.push([root,at]); at = root.host; }
        return out;
      };
      const holdsFocus = node => layers(node).every(([root,at]) => root.activeElement === at) && document.hasFocus();
      const typing = 'input,textarea,[contenteditable=""],[contenteditable=true],[contenteditable=plaintext-only]';
      const editable = node => node.matches(typing) || node.isContentEditable ? node
        : node.querySelector(typing) || node.shadowRoot?.querySelector(typing) || null;
      const read = node => node instanceof HTMLSelectElement ? Array.from(node.selectedOptions, o => squash(o.label)).join('、')
        : 'value' in node && !(node instanceof HTMLButtonElement) ? String(node.value ?? '') : node.innerText || '';
      const submission = node => {
        const form = node.form;
        const fields = ['action','method','target','enctype','novalidate'];
        return [node.type, form?.action, node.formAction, document.querySelector('base[target]')?.target,
          ...fields.map(key => [form && Element.prototype.getAttribute.call(form,key), node.getAttribute('form'+key)])];
      };
      // 控件指纹：读取时记一份，执行前再比一次。值会变，不算在内；提交目标算。
      const print = node => JSON.stringify([node.tagName, node.getAttribute('role'), node.getAttribute('aria-label'), node.name,
        node.closest('a,area')?.href, node.matches('input,textarea,select') ? node.type : squash(node.innerText,100),
        node.matches('button,input[type=submit],input[type=button]') ? node.value : null, submission(node)]);
      const controls = 'input,textarea,select,button,[contenteditable]';
      // 给出去的文字由 App 先遮敏感值再截短，这里只防超长。
      const ample = 4000;
      // 没有正式标签的输入框，用紧挨在前面的文字当名称；中间隔着别的控件就不算。
      const nearby = (node, limit = 60) => {
        for (let at = node, level = 0; at && level < 4; level++) {
          let text = '';
          for (let side = at.previousSibling; side; side = side.previousSibling) {
            if (side.nodeType === Node.ELEMENT_NODE && (side.matches(controls) || side.querySelector(controls))) return squash(text).slice(-limit);
            if (side.nodeType !== Node.TEXT_NODE && side.nodeType !== Node.ELEMENT_NODE) continue;
            if (side.nodeType === Node.ELEMENT_NODE && side.matches('style,script')) continue;
            text = side.textContent + ' ' + text;
            if (text.length > 400) break;
          }
          if (squash(text,1)) return squash(text).slice(-limit);
          at = at.parentElement || at.getRootNode().host;
        }
        return '';
      };
      const toggles = 'input[type=checkbox],input[type=radio]';
      // 组件库常把占位文字盖在输入框上，点到外壳一样有效；外壳里只能有这一个控件，且不能比它高太多。
      const shell = node => {
        const toggle = node.matches(toggles);
        if (!toggle && node.matches('button,a,select,[role]:not([role=combobox],[role=textbox])')) return node;
        let best = node;
        const limit = Math.max(80, node.getBoundingClientRect().height*3);
        for (let at = node.parentElement, level = 0; at && level < 6; at = at.parentElement, level++) {
          const {width,height} = at.getBoundingClientRect();
          if (at.querySelectorAll('input,textarea,select,button,a').length > 1 || height > limit) break;
          best = at;
          // 开关和勾选框常把原生控件缩没了另外画一个：取最里面看得见的那个，别放大到整行文字。
          if (toggle && width >= 8 && height >= 8) break;
        }
        return best;
      };
      // 组件库的开关以它自己声明的状态为准，藏起来的原生控件不一定跟着变。
      const checked = node => {
        const said = node.getAttribute('aria-checked');
        return said ? (said === 'mixed' ? said : said === 'true') : 'checked' in node ? node.checked : null;
      };
      // 浮在页面上的那一层：日历、菜单、弹出的列表。
      const layer = node => {
        for (let at = node; at && at !== document.body; at = at.parentElement || at.getRootNode().host) {
          const {position,zIndex} = getComputedStyle(at);
          if (/absolute|fixed/.test(position) && zIndex !== 'auto') return at;
        }
        return null;
      };
      // own：只看控件自己怎么标注，不看旁边的文字，也不管现在的内容。
      function sensitive(node, name, own) {
        const about = ['autocomplete','name','id','aria-label','placeholder','title','label','type'];
        // 说明很长时关键词可能在开头，也可能在末尾，两头都看。
        const context = own ? '' : nearby(node,ample), roots = layers(node).map(([,at]) => at);
        const hints = own ? [] : [name, context.slice(0,100), context.slice(-400)];
        for (const at of roots) hints.push(...about.map(key => at.getAttribute(key)));
        // 下拉框写 new-password 只是为了关掉浏览器自动填充，不是密码框。
        if (node.matches('input[role=combobox]:not([type=password])') && node.autocomplete === 'new-password')
          hints.splice(hints.indexOf('new-password'),1);
        for (const label of node.labels || []) hints.push(label.textContent);
        for (const id of (node.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean))
          hints.push(node.getRootNode().getElementById?.(id)?.textContent);
        // 同一个词有 otpCode、otp-code、OTP code 几种写法：拆成单词比一次，去掉分隔再比一次。
        const plain = hints.map(value => (value || '').normalize('NFKC').replace(/[\u200b-\u200d]/g,'')
          .replace(/([a-z0-9])([A-Z])/g,'$1 $2').replace(/([A-Z])([A-Z][a-z])/g,'$1 $2').toLowerCase());
        const tight = plain.map(value => value.replace(/[\s_\-.:*/]+/g,'')).join('|');
        const words = plain.map(value => ' '+value.replace(/[^a-z0-9]+/g,' ')+' ').join('|');
        return /password|passwd|passcode|onetimecode|verif(?:y|ication)code|securitycode|smscode|authcode|creditcard|debitcard|cardnumber|cvv|cvc|otpcode|(?:sms|login|email|mobile|phone|user|input|txt)otp|密码|验证码|校验码|动态码|短信码|安全码|口令|银行卡|信用卡|储蓄卡|卡号/.test(tight)
          || / (?:otp|csc|pin|pwd) | card (?:number|num|no) | cc (?:name|number|num|no|exp|csc|type|given|additional|family) /.test(words)
          || plain.some(value => /(?:^|[^a-z])cc-/.test(value))
          // 代填过的密码，网页把它切成明文显示也算。
          || covert(node) || !own && !!globalThis.towerFilled?.words.includes(read(node));
      }
      // 自己什么都没标、紧挨着写「验证码」的框，或者起名就叫 captcha 的。
      // 短信验证码框常写成 type=tel，不能凭它当成手机号；写了 autocomplete 的才算标明了。
      const marked = node => /username|email|tel/.test(node.autocomplete) || node.type === 'email' || Array.from(node.labels || []).some(label => squash(label.textContent,1))
        || ['placeholder','aria-label','aria-labelledby','title'].some(key => node.getAttribute(key));
      const coded = node => /captcha/i.test([node.name,node.id]) || !marked(node) && /(?:验证码|校验码|动态码)[\s:：*]*$/.test(nearby(node));
      // 能不能往里输入。代填时密码只进一直显示成圆点的框；账号框上方常写着「密码登录 / 验证码登录」，只看它自己是不是验证码、卡号。
      const barred = (node, name, granted) => granted === 'password' ? !covert(node)
        : sensitive(node, name, granted === 'account') || granted === 'account' && coded(node);
      // 内核自带的 PDF 阅读器也长成内嵌框架，但里面就是这份文件（提单预览），没有输入框要防。
      // 别家网站的一律不信它自称是 PDF：里面可能是付款页。
      const paper = node => node.ownerDocument.contentType === 'application/pdf'
        || node.matches('embed[type="application/pdf"],object[type="application/pdf"]') && new URL(node.src || node.data || '', document.baseURI).origin === location.origin;
      // 走遍主文档、开放组件和同源框架；其他网站的框架进不去，交给 blocked。
      const walk = (root, visit, blocked, enter) => {
        enter?.(root);
        for (const node of root.querySelectorAll('*')) {
          if (node.shadowRoot) walk(node.shadowRoot, visit, blocked, enter);
          if (node.matches('iframe,frame,object,embed')) {
            let inner = null;
            try { inner = node.contentDocument; } catch {}
            if (inner) walk(inner, visit, blocked, enter); else if (!paper(node)) blocked?.(node);
          } else if (node.matches(fields) && sensitive(node,'')) visit(node);
        }
      };
      // 打进去的字显示成圆点的框。没画出来的查不到样式，是空的：组件常另放一个不显示的同值输入框来提交表单，那不是密码。
      const covert = node => node.type === 'password' || !['','none'].includes(getComputedStyle(node).webkitTextSecurity);
      const fields = ':is(input:not([type=button],[type=submit],[type=reset],[type=checkbox],[type=radio],[type=image],[type=file],[type=hidden]),'
        + 'textarea,select,[contenteditable=""],[contenteditable=true],[contenteditable=plaintext-only],[role=slider],[role=spinbutton],[role=combobox],[role=searchbox],[role=textbox])';
      // 敏感字段现在的值；下拉的「请选择」之类没有号码的不算。
      const values = node => [read(node),node.getAttribute('aria-valuetext'),node.getAttribute('aria-valuenow')]
        .filter(value => value?.length >= 3 && (!node.matches('select') || /\d{3}/.test(value)));
    """#

    private static func function(_ parameters: String, _ body: String) -> String {
        "function(\(parameters)) {\(shared)\(body)}"
    }

    /// 参数是一批节点、它们的名称和是否输入类；返回指纹、是否敏感、下拉选项与真实值。
    static let survey = function("names, inputs, ...nodes", #"""
      const times = new Map(), lines = new Map();
      for (const name of names) times.set(name,(times.get(name) || 0)+1);
      const line = node => {
        const row = node.closest('tr,[role=row],li,[role=listitem]');
        if (row && !lines.has(row)) lines.set(row,squash(row.innerText,ample));
        return lines.get(row) || '';
      };
      return nodes.map((node,index) => {
        node = element(node);
        if (!node) return null;
        const field = node.matches('select') ? null : editable(node);
        const out = {print:print(node)};
        // 一排同名的勾选框、「编辑」按钮只看名字分不清是哪一行的，把那一行的文字带上。
        if (times.get(names[index]) > 1) out.row = line(node);
        if (node.matches(toggles) && checked(node) !== node.checked) out.checked = checked(node);
        if (inputs[index] || node.matches('input,textarea,select') || field) {
          out.sensitive = sensitive(field || node, names[index]) || (!!field && field !== node && sensitive(node,''));
          if (!names[index]) Object.assign(out, {hint:squash(node.placeholder,ample),near:nearby(node,ample),tag:node.name || ''});
          if (covert(field || node)) out.password = true;
          if ((field || node).readOnly) out.readonly = true;
          if (!out.sensitive && (field || node.matches('select'))) out.value = read(field || node).slice(0,ample);
          // 组件库下拉的当前选择写在外壳文字里，输入框本身是空的。
          if (!out.sensitive && !out.value && node.matches('[role=combobox]')) out.shown = squash(shell(node).innerText,ample);
          if (!out.sensitive && node.matches('select')) out.options = Array.from(node.options, o => squash(o.label,ample)).slice(0,60);
        }
        return out;
      });
    """#)

    /// 执行前复核，并算出可点的位置；preview 时先滚进可视区。
    static let prepare = function("request", #"""
      const fail = error => ({ok:false,error});
      const node = element(this);
      if (!node?.isConnected) return fail('控件已不在页面上，请重新读取');
      if (request.print && print(node) !== request.print) return fail('控件已变化，请重新读取页面');
      if (node.matches(':disabled') || node.closest('[aria-disabled=true],[inert]')) return fail('控件已禁用');
      if (node.matches('input[type=file]') && !request.chooser) return fail('这是选文件的控件，传文件用 upload');
      if (request.press && node.matches('select')) return fail('这是下拉框，请用 select 选择');
      const field = request.typing ? editable(node) : null;
      if (request.typing) {
        if (!field) return fail('不是可输入的控件');
        if (field.readOnly || field.getAttribute('aria-readonly') === 'true') return fail('控件只读');
        if (barred(field, request.name, request.granted)) return fail(request.granted ? '它像是验证码、卡号框，或者密码框切成了明文，没有填；切回圆点再重新读取'
          : '密码、验证码类字段只能由用户自己填写；登录密码可以用 login 填用户存好的');
      }
      if (request.button) {
        const outer = 'a,area,[role~=link i],[href],button,label,summary,select,textarea,[role~=button i],[onclick]';
        if (!(node instanceof HTMLButtonElement) || node.matches('[href],[role~=link i]') || layers(node).some(([,at]) => at.parentElement?.closest(outer)))
          return fail('需要独立的原生按钮');
      }
      const main = field || node, cover = shell(main);
      const seen = (at,x,y) => layers(at).every(([root,layer]) => {
        const hit = root.elementFromPoint(x,y);
        return hit && (hit === layer || layer.contains(hit) || (at === main && cover.contains(hit)));
      });
      // 先按控件自己的位置点；输入框小到没有画面时才点外壳，再不行点标签。
      const places = [main, ...(main.matches('input,textarea,[role=combobox]') ? [cover] : []), ...(main.labels || [])];
      // 贴着上下边的先挪到中间：那里会被提示条、吸底工具栏压住，人也看不清在操作什么。
      // 弹层里的选项只挪到看得见为止，整页一滚弹层就收起来了。
      const {top:above,bottom:below} = cover.getBoundingClientRect(), edge = above < 80 || below > innerHeight-80;
      const blocks = !request.preview ? [''] : edge && !layer(main) ? ['center','nearest'] : ['nearest','center'];
      for (const [at,block] of blocks.flatMap(block => places.map(at => [at,block]))) {
        if (block) at.scrollIntoView({block,inline:'nearest',behavior:'instant'});
        // 折行的链接整体外框里有空白，要按每一行的框去找；自身没有框的用内容的框。
        let boxes = [...at.getClientRects()];
        if (!boxes.length) { const range = document.createRange(); range.selectNodeContents(at); boxes = [...range.getClientRects()]; }
        for (const box of boxes.slice(0,20)) {
          const left = Math.max(0,box.left), top = Math.max(0,box.top);
          const width = Math.min(innerWidth,box.right)-left, height = Math.min(innerHeight,box.bottom)-top;
          if (width < 1 || height < 1) continue;
          for (const [a,b] of [[.5,.5],[.2,.5],[.8,.5],[.5,.2],[.5,.8]]) {
            const x = left+width*a, y = top+height*b;
            if (!seen(at,x,y)) continue;
            const geometry = [left,top,width,height,innerWidth,innerHeight];
            if (request.expected && geometry.some((value,index) => Math.abs(value-request.expected[index]) > 0.5))
              return {...fail('控件一直在移动，没有点'),shifted:true};
            return {ok:true,geometry,x,y,segmented:!!field?.matches(
              'input[type=date],input[type=time],input[type=month],input[type=week],input[type=datetime-local],input[type=color],input[type=range]')};
          }
        }
      }
      const box = main.getBoundingClientRect();
      const over = document.elementFromPoint(box.left+box.width/2, box.top+box.height/2);
      const popup = over && (over.closest('dialog,[role=dialog],[role=alertdialog],[aria-modal=true]') || layer(over)), blocker = popup || over;
      const edits = blocker?.isContentEditable || blocker?.querySelector('[contenteditable]');
      const about = over && squash(blocker.getAttribute('aria-label') || (edits ? '' : blocker.innerText),ample);
      return {...fail('控件被遮挡或不在画面内'),about,shifted:!request.preview,
        floating:!!popup && !popup.contains(main) && !popup.matches('[aria-modal=true],dialog:modal')};
    """#)

    /// 鼠标守卫：按下时若不在目标上就拦掉，网页其他位置收不到这次点击。
    /// 目标在组件内部时，窗口层只看得到组件外壳，还要在组件里面再核对一次，免得点到同组件的别的按钮。
    /// 组合填写提交时另带输入框、应有内容和按钮指纹，直到点完每一刻都要对得上。
    static let watchPress = function("text, expected, field", #"""
      const target = element(this), root = target.getRootNode();
      const inner = () => editable(element(field)) || element(field), held = field && inner();
      const intact = () => !field || (print(target) === expected && held.isConnected && inner() === held && read(held) === text);
      const accepted = [target, shell(target), ...(target.labels || [])];
      const outer = accepted.map(near => layers(near).at(-1)[1]);
      const state = {blocked:0,landed:0,clicked:0,changed:false}, stop = new AbortController();
      const watch = (place, exact) => {
        for (const type of ['pointerdown','mousedown','pointerup','mouseup','click']) place.addEventListener(type, event => {
          if (!event.isTrusted) return;
          const path = event.composedPath(), changed = !intact();
          if (!changed) {
            const on = (exact ? accepted : outer).some(near => path.includes(near));
            // 按下已落在目标上：选项点中后弹层会消失，松开落到下面属正常，不再拦。
            if (state.landed) { if (exact && on && type === 'click') state.clicked++; return; }
            if (on) { if (exact) state.landed++; return; }
          }
          state.changed ||= changed;
          state.blocked++;
          event.preventDefault();
          event.stopImmediatePropagation();
        }, {capture:true,signal:stop.signal});
      };
      watch(globalThis, root === document);
      if (root !== document) watch(root, true);
      globalThis.towerPress = {state,stop};
      return true;
    """#)

    static let endPress = "() => { const press = globalThis.towerPress; press?.stop.abort(); delete globalThis.towerPress; return press?.state ?? null; }"

    /// 按键守卫：确认焦点和字段性质，按需全选；输入期间焦点一离开或字段变成敏感就拦掉其余按键。
    /// mode：edit 会改内容；enter 在多行框里是换行，也算改内容；其余只确认焦点。
    static let watchKeys = function("replace, name, mode, granted", #"""
      const target = editable(element(this)) || element(this);
      if (!holdsFocus(target)) target.focus({preventScroll:true});
      if (!holdsFocus(target)) return {ok:false};
      const field = target.matches(fields) || target.isContentEditable;
      const strict = mode === 'edit' || (mode === 'enter' && (target.isContentEditable || target.matches('textarea,[role=textbox]:not(input)')));
      const secret = () => field && barred(target,name,granted);
      if (strict && secret()) return {ok:false,sensitive:true};
      const before = replace ? read(target) : null;
      if (replace) {
        if (target.select) target.select();
        else target.ownerDocument.getSelection().selectAllChildren(target);
      }
      const state = {blocked:0,landed:0,lost:false}, stop = new AbortController();
      const safe = () => !state.lost && target.isConnected && holdsFocus(target) && !(strict && secret());
      for (const type of ['keydown','keypress','beforeinput',...(replace ? ['keyup'] : [])]) addEventListener(type, event => {
        if (!event.isTrusted) return;
        if (safe()) { state.landed++; return; }
        // 焦点离开过一次就不再放行，哪怕它又回来：中间丢了字，继续输入只会写错。
        if (replace) state.lost = true;
        if (type !== 'keyup') state.blocked++;
        event.preventDefault();
        event.stopImmediatePropagation();
      }, {capture:true,signal:stop.signal});
      globalThis.towerKeys = {state,stop,safe,target,secret};
      // 全选会触发页面的选择事件，让它们先跑完；焦点因此被移走的话一个字都还没输入。
      // 选择事件跟着下一帧画面发，只等消息会赶在它前面；网页没在显示就没有下一帧，最多等 0.2 秒。
      const turn = () => new Promise(done => { const {port1,port2} = new MessageChannel(); port1.onmessage = done; port2.postMessage(0); });
      const frame = () => document.hidden ? turn() : new Promise(done => { requestAnimationFrame(done); setTimeout(done, 200); });
      return (replace ? frame().then(turn) : Promise.resolve()).then(() => {
        if (!strict || safe()) return {ok:true,before,empty:!before};
        stop.abort();
        delete globalThis.towerKeys;
        return {ok:false,sensitive:secret()};
      });
    """#)

    static let safeKeys = "globalThis.towerKeys?.safe() === true"

    /// 登录页上的这个框该填哪一项；不是单行输入框就返回 null。
    static let slot = function("", #"""
      const node = element(this), field = node && editable(node);
      if (!(field instanceof HTMLInputElement)) return null;
      return covert(field) ? 'password' : field.autocomplete === 'organization' ? 'company' : 'user';
    """#)

    /// 收起按键守卫并回读；读的是实际输入的那个节点，变成敏感字段或被换掉就不给值。
    static let endKeys = function("", #"""
      const keys = globalThis.towerKeys;
      if (!keys) return null;
      keys.stop.abort();
      delete globalThis.towerKeys;
      const out = {...keys.state,rich:!('value' in keys.target),sensitive:keys.secret(),gone:!keys.target.isConnected};
      if (!out.sensitive && !out.gone) out.value = read(keys.target);
      return out;
    """#)

    /// 日期、时间等分段控件逐键输入受系统语言影响，改用原生赋值并补齐事件。
    static let assign = function("text, name", #"""
      const target = editable(element(this));
      if (sensitive(target,name)) return {ok:false};
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(target,text);
      for (const type of ['input','change']) target.dispatchEvent(new Event(type,{bubbles:true,composed:true}));
      return sensitive(target,name) ? {ok:false} : {ok:true,value:read(target)};
    """#)

    /// 选项可能在读取后重排，按序号写之前核对名称。
    static let choose = function("index, label", #"""
      const target = element(this), option = target.options[index];
      if (!option || squash(option.label || option.value) !== label) return {ok:false,error:'选项刚变了，请重试'};
      if (option.disabled || option.parentElement.disabled) return {ok:false,error:'该选项不可选'};
      if (sensitive(target,'')) return {ok:false,error:'密码、验证码类字段只能由用户自己填写'};
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'selectedIndex').set.call(target,index);
      for (const type of ['input','change']) target.dispatchEvent(new Event(type,{bubbles:true,composed:true}));
      if (sensitive(target,'')) return {ok:false,done:true,error:'选择后它变成了密码、验证码类字段，请用户自己核对'};
      const now = target.selectedOptions[0];
      return now && squash(now.label || now.value) === label ? {ok:true,value:read(target)}
        : {ok:false,done:true,value:read(target),error:'页面没有接受这个选项，现在是 value 里的内容'};
    """#)

    static let options = function("", #"""
      const node = element(this), names = list => Array.from(list, o => squash(o.label || o.value));
      if (node instanceof HTMLSelectElement) return sensitive(node,'') ? 'sensitive' : names(node.options);
      // 浏览器自带的建议框没有可点的选项，选中就是把那一项的值填进去。
      return node.list ? {names:names(node.list.options),values:Array.from(node.list.options, o => o.value)} : null;
    """#)
    static let toggled = function("", "const node = element(this); return node?.isConnected ? checked(node) : null;")
    static let focused = function("", "return holdsFocus(editable(element(this)) || element(this));")
    /// 下拉框现在显示的内容：第一项是框里的值，后面是外壳上的文字，展开的选项不算；敏感时返回 null。
    /// 文字按整块给，同一句话里加粗的几个字不会单独成段。
    static let showing = function("first", #"""
      const node = element(this), blocks = new Map();
      // 有的组件选中后把占位文字整个换掉，只有外壳还在，所以认打开前的那个外壳。
      if (first) globalThis.towerShell = shell(node);
      const box = globalThis.towerShell, here = node?.isConnected, field = here ? editable(node) : null;
      if (!box?.isConnected) return [];
      if (here && sensitive(field || node,'')) return null;
      const words = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
      while (words.nextNode()) {
        const text = squash(words.currentNode.data,ample);
        let at = words.currentNode.parentElement;
        if (!text || !at?.checkVisibility({visibilityProperty:true})
          || at.closest('[role=listbox],[role=option],[role=menu],[role=menuitem],[role=tree],style,script')) continue;
        while (at !== box && /^(inline|contents)$/.test(getComputedStyle(at).display)) at = at.parentElement;
        // 缩成零尺寸的是读屏副本；透明的可能是正在淡入的提示，要算。
        const {width,height} = at.getBoundingClientRect(), old = blocks.get(at);
        if (!width && !height) continue;
        if (old !== text) blocks.set(at, old ? old+' '+text : text);
      }
      return [field ? read(field).slice(0,ample) : '', ...new Set(blocks.values())];
    """#)
    static let contains = function("text", "const node = element(this); return !!node?.isConnected && squash(node.textContent,2000).includes(squash(text,200));")

    /// 选项是不是这个下拉框自己的：下拉框声明了列表就以声明为准，列表还没出现时谁都不算；没声明返回 null。
    static let linked = function("...options", #"""
      const node = element(this), lists = [];
      let declared = false;
      for (const [root,at] of [node,editable(node)].filter(Boolean).flatMap(layers))
        for (const id of ((at.getAttribute('aria-controls') || '')+' '+(at.getAttribute('aria-owns') || '')).split(/\s+/).filter(Boolean)) {
          declared = true;
          const list = root.getElementById?.(id) || document.getElementById(id);
          if (list?.matches('[role=listbox],[role=menu],[role=tree]') || list?.querySelector('[role=option]')) lists.push(list);
        }
      // 声明的列表可能只是读屏用的副本，看得见的那份在同一个弹层里。
      const popups = lists.map(list => {
        for (let at = list; at && at !== document.body; at = at.parentElement)
          if (/absolute|fixed/.test(getComputedStyle(at).position)) return at.contains(node) ? list : at;
        return list;
      });
      return options.map(option => popups.length ? layers(element(option)).some(([,at]) => popups.some(popup => popup.contains(at))) : declared ? false : null);
    """#)

    static let framed = "!!document.activeElement?.matches('iframe,frame,object,embed')"
    /// 没有焦点，按键只会滚动页面。
    static let idle = "!document.activeElement || document.activeElement === document.body || document.activeElement === document.documentElement"

    /// 页面上敏感字段的当前值，只在本机用来把别处的回显一起遮掉，不外传。
    /// 参数是封闭组件里的输入类控件，脚本自己走不进去。
    static let secrets = function("...nodes", #"""
      const out = [];
      walk(document, node => out.push(...values(node)));
      for (const node of nodes) if (node.matches(fields) && sensitive(node,'')) out.push(...values(node));
      return out;
    """#)

    /// 截图前把敏感字段和进不去的框架整个变透明，并核对确实生效；返回新遮住几处，-1 表示遮不住。
    static let veil = function("...nodes", #"""
      const veiled = globalThis.towerVeil ??= new Map(), found = new Set();
      const add = node => {
        // 有的组件把输入框做成透明、另外画字，要连外壳一起遮。
        const look = getComputedStyle(node);
        found.add(node);
        if (!veiled.has(node) && (Number(look.opacity) < .1 || /, 0\)$/.test(look.color))) found.add(shell(node));
      };
      const known = [], roots = new Set();
      const visit = node => { add(node); known.push(...values(node)); };
      for (const node of nodes) {
        roots.add(node.getRootNode());
        if (node.matches('iframe,frame,object,embed')) { if (!paper(node)) found.add(node); }
        else if (node.matches(fields) && sensitive(node,'')) visit(node);
      }
      walk(document, visit, node => found.add(node), root => roots.add(root));
      const filled = globalThis.towerFilled?.pattern && new RegExp(globalThis.towerFilled.pattern,'i');
      const echoes = text => known.some(value => value.length > 3 ? text.includes(value) : text.split(/[^0-9A-Za-z]+/).includes(value))
        || !!filled && filled.test(text);
      // 正文里回显的同一个值也遮掉；夹在别的框里的（比如一串网址）连框一起遮。
      if (known.length || filled) for (const root of roots) {
        for (const field of root.querySelectorAll('input,textarea,select'))
          if (!found.has(field) && [read(field),field.placeholder].some(text => text && echoes(text))) add(field);
        const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        while (texts.nextNode()) {
          const { data, parentElement } = texts.currentNode;
          if (parentElement && echoes(data)) found.add(parentElement);
        }
      }
      let fresh = 0;
      for (const node of found) {
        if (!veiled.has(node)) {
          fresh++;
          veiled.set(node, ['opacity','transition','animation'].map(key => [key,node.style.getPropertyValue(key),node.style.getPropertyPriority(key)]));
          for (const [key,value] of [['transition','none'],['animation','none'],['opacity','0']]) node.style.setProperty(key,value,'important');
        }
        // 查不到样式的没画出来，截图里本来就没有。
        if (!['','0'].includes(getComputedStyle(node).opacity)) return -1;
      }
      return fresh;
    """#)

    /// 每次操作结束都执行：撤掉没来得及撤的守卫，还原截图时的遮盖。
    static let clean = #"""
    (() => {
      globalThis.towerPress?.stop.abort(); globalThis.towerKeys?.stop.abort();
      const veiled = globalThis.towerVeil || [];
      const back = (node,[key,value,priority]) => value ? node.style.setProperty(key,value,priority) : node.style.removeProperty(key);
      // 先还原透明度并让它生效，再还原过渡动画，免得页面自带的过渡让字段慢慢浮现。
      for (const [node,old] of veiled) { back(node,old[0]); getComputedStyle(node).opacity; }
      for (const [node,old] of veiled) old.slice(1).forEach(entry => back(node,entry));
      delete globalThis.towerPress; delete globalThis.towerKeys; delete globalThis.towerShell; delete globalThis.towerVeil;
    })()
    """#

    /// guarded：整页被换成了真人验证（滑块、勾选），正文在别家框架里读不到，也不该由 AI 代做。
    static let page = """
    ({title:document.title,width:innerWidth,height:innerHeight,scroll:Math.round(scrollY),
      bottom:Math.max(0,Math.round(document.documentElement.scrollHeight-innerHeight)),paper:document.contentType === 'application/pdf',
      guarded:/^just a moment/i.test(document.title) || [...document.querySelectorAll('iframe')].some(frame =>
        /captcha-delivery\\.com|hcaptcha\\.com.*frame=challenge|recaptcha\\/[a-z0-9]+\\/bframe|arkoselabs\\.com/.test(frame.src) &&
        frame.getClientRects().length && frame.offsetHeight > 200 && getComputedStyle(frame).visibility !== 'hidden')})
    """

    /// 坐标点击前看一眼落点：原生下拉和文件选择会弹出系统面板，把页面卡住。
    static func refusal(_ x: Double, _ y: Double) -> String {
        """
        (() => {
          let at = document.elementFromPoint(\(x),\(y));
          while (at?.shadowRoot) { const inner = at.shadowRoot.elementFromPoint(\(x),\(y)); if (!inner || inner === at) break; at = inner; }
          const node = at?.closest('label')?.control || at;
          return node?.closest('select') ? '这是下拉框，请读取页面后用 select 选择'
            : node?.closest('input[type=file]') ? '这是选文件的控件，读取页面后用 upload 传文件' : null;
        })()
        """
    }
}
#endif
