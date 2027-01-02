package browser

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"slices"
	"strings"
	"time"
)

// Account 是用户选定的账号文件里的一条。只在用到时读，不留着。
type Account struct {
	Company  string `json:"company"`
	Field    string `json:"company_field"` // 登录页公司框里填的
	URL      string `json:"login_url"`
	User     string `json:"account"`
	Password string `json:"password"`
}

func ReadAccounts(path string) ([]Account, error) {
	if path == "" {
		return nil, os.ErrNotExist
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var all []Account
	if json.Unmarshal(raw, &all) != nil {
		return nil, errors.New("账号文件的内容看不懂") // 原因里可能带着内容，不往外说
	}
	return all, nil
}

// fromFile 找账号文件里对得上这一页的：只认 8090 系统，协议、主机、端口都要一样。
func (b *Browser) fromFile(address, company string) (Account, bool) {
	u := WebURL(address)
	if u == nil || u.Port() != "8090" || company == "" {
		return Account{}, false
	}
	accounts, _ := ReadAccounts(b.store.Accounts())
	for _, a := range accounts {
		if a.Company == company && Site(a.URL) == Site(address) {
			return a, true
		}
	}
	return Account{}, false
}

type saving struct {
	User     string `json:"user"`
	Password string `json:"password"`
}

// covers：在 www 开头的首页存的，accounts 这类下级网址也能用；协议和端口要一样。
func covers(saved, site string) bool {
	old, err := url.Parse(saved)
	now, err2 := url.Parse(site)
	if err != nil || err2 != nil || old.Scheme != now.Scheme || old.Port() != now.Port() || old.Hostname() == "" {
		return false
	}
	base := strings.TrimPrefix(old.Hostname(), "www.")
	return now.Hostname() == base || strings.HasSuffix(now.Hostname(), "."+base) && External(old)
}

// stored 找钥匙串里管得着这一页的那条，名字是「网站 公司」；others 是存过这个网站的别的公司。
func (b *Browser) stored(address, company string) (name string, others []string) {
	site := Site(address)
	if site == "" {
		return "", nil
	}
	for _, n := range b.vault.Names() {
		saved, owner, ok := strings.Cut(n, " ")
		switch {
		case !ok || !covers(saved, site):
		case owner != company:
			if owner == "" {
				owner = "没选公司"
			}
			others = append(others, owner)
		case name == "" || saved == site || len(n) > len(name) && !strings.HasPrefix(name, site+" "):
			name = n
		}
	}
	slices.Sort(others)
	return name, slices.Compact(others)
}

type login struct {
	name                          string // 限次数用
	Company, User, Password, Note string
}

// credential 取 AI 要填的账号；没存过就请用户存，填得太勤就停手。
func (b *Browser) credential(g Group, address string, password bool) (*login, error) {
	var found *login
	name, others := b.stored(address, g.Company)
	if a, ok := b.fromFile(address, g.Company); ok {
		found = &login{name: a.URL + " " + a.Company, Company: a.Field, User: a.User, Password: a.Password}
	} else if name != "" {
		var s saving
		if json.Unmarshal(b.vault.Read(name), &s) != nil || s.User == "" {
			return nil, errors.New("钥匙串里的账号读不出来，请用户在浏览器「更多」菜单里重新存一次")
		}
		found = &login{name: name, User: s.User, Password: s.Password}
	}
	if found == nil {
		if u := WebURL(address); u != nil && u.Port() == "8090" && g.Company == "" {
			return nil, errors.New("8090 系统的账号按公司存：先用 company 选好公司，再打开登录页")
		}
		b.mu.Lock()
		if s := b.sessions[g.Pane]; s != nil {
			s.login = true
		}
		b.mu.Unlock()
		where := g.Company
		if where == "" {
			where = "没选公司"
		}
		hint := ""
		if len(others) > 0 {
			hint = "（" + strings.Join(others, "、") + "时存过，先和用户确认该用哪家）"
		}
		return nil, errors.New(where + "的登录空间里没存过 " + Host(address) + " 的账号" + hint + "。请用户在 Mac 右侧网页上方点「存账号」存一次，存好再登录")
	}
	if !password {
		return found, nil
	}
	b.mu.Lock()
	b.fills[found.name] = slices.DeleteFunc(b.fills[found.name], func(at time.Time) bool { return time.Since(at) > 30*time.Minute })
	full := len(b.fills[found.name]) >= 3
	if !full {
		b.fills[found.name] = append(b.fills[found.name], time.Now())
	}
	b.mu.Unlock()
	if full {
		return nil, errors.New("半小时里已经填过 3 次密码，先停手，免得账号被锁；请用户核对存的账号，或自己登录")
	}
	b.mask(g.Company).Add(found.Password) // 填之前就记上，填到一半出错也遮得住
	return found, nil
}

func (b *Browser) loginHint(g Group, address string) string {
	name, _ := b.stored(address, g.Company)
	if _, ok := b.fromFile(address, g.Company); ok || name != "" {
		return "用户存过这个网站的账号：login 传 ref=账号框、next_ref=密码框，填好再点登录；密码不会给你"
	}
	return "没存过这个网站的账号：执行一次 login，用户那边会出现「存账号」按钮"
}

// editLogin 让用户给当前网站存、改、删账号。
func (b *Browser) editLogin(tab *Tab, note string) {
	address := b.page(tab.ID).URL
	g, ok := b.store.Holder(tab.ID)
	site := Site(address)
	if !ok || site == "" {
		return
	}
	name, _ := b.stored(address, g.Company)
	var old saving
	if name != "" {
		_ = json.Unmarshal(b.vault.Read(name), &old)
	} else {
		name = site + " " + g.Company
	}
	b.stage.AskLogin(Host(address), old.User, note, old.User != "", func(user, password, what string) {
		var data []byte
		switch what {
		case "save":
			if password == "" {
				password = old.Password
			}
			if user = strings.TrimSpace(user); user == "" || password == "" {
				b.editLogin(tab, "账号和密码都要填。")
				return
			}
			data, _ = json.Marshal(saving{user, password})
		case "delete":
		default:
			b.dismiss(g.Pane)
			b.Render()
			return
		}
		if err := b.vault.Write(name, data); err != nil {
			b.Log("钥匙串没写成: %v", err)
			b.editLogin(tab, "系统钥匙串没让写，没存上。")
			return
		}
		b.mu.Lock()
		delete(b.fills, name)
		b.mu.Unlock()
		b.dismiss(g.Pane)
		b.Render()
	})
}

// submitJS 填好 8090 登录页并点登录；expected 对不上（页面已经换了）就不动。
const submitJS = `const q=s=>document.querySelector(s),box=[q('input[autocomplete=organization]'),q('input[autocomplete=username]'),q('input[autocomplete=current-password]')],go=q('button[type=submit]');
if(location.href!==expected)return 'gone';if(box.includes(null)||!go)return 'none';if(go.disabled&&probe)return 'none';if(probe)return 'ready';
box.forEach((el,i)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,values[i]);el.dispatchEvent(new Event('input',{bubbles:true}))});
await new Promise(r=>setTimeout(r,50));if(go.disabled)return 'none';go.click();return 'sent'`

// loginForm 是停在能代登的登录页时给用户的那个按钮。
type loginForm struct{ address, text, button string }

// autoLogin：选了公司、账号文件里有、正好停在登录页，就替用户登一次。这次运行里一家只自动试一次，之后要用户点。
func (b *Browser) autoLogin(g Group, id int, address string) {
	if !strings.HasSuffix(strings.TrimRight(strings.SplitN(address, "?", 2)[0], "/"), "/login") {
		return
	}
	if _, ok := b.fromFile(address, g.Company); !ok || !b.formReady(id, address) {
		return
	}
	b.mu.Lock()
	first := !b.tried[g.Company]
	b.tried[g.Company] = true
	b.mu.Unlock()
	if first {
		b.submitLogin(g, id, address)
	} else {
		b.offerLogin(id, loginForm{address, "可以用账号文件里的账号登录", "登录"})
	}
}

// formReady 看登录表单出来没有；它常常晚一点才画出来。
func (b *Browser) formReady(id int, address string) bool {
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	args := map[string]any{"expected": address, "probe": true, "values": []string{"", "", ""}}
	for range 5 {
		if said, _ := b.stage.Run(ctx, id, submitJS, args); said != `"none"` {
			return said == `"ready"`
		}
		time.Sleep(300 * time.Millisecond)
	}
	return false
}

func (b *Browser) offerLogin(id int, form loginForm) {
	b.mu.Lock()
	b.forms[id] = form
	b.mu.Unlock()
	b.Render()
}

func (b *Browser) submitLogin(g Group, id int, address string) {
	a, ok := b.fromFile(address, g.Company)
	if !ok {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	b.mask(g.Company).Add(a.Password)
	args := map[string]any{"expected": address, "probe": false, "values": []string{a.Field, a.User, a.Password}}
	said, err := b.stage.Run(ctx, id, submitJS, args)
	b.Log("浏览器代登录 %s: %s %v", Host(address), said, err)
	time.Sleep(b.loginWait)
	if b.page(id).URL == address && b.formReady(id, address) {
		b.offerLogin(id, loginForm{address, "没登上，看看网页上的提示，或者再试一次", "重试"})
	}
}
