package browser

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"time"
)

// SetAgent 开关「AI 操作网页」；关了就收掉所有通信口。
func (b *Browser) SetAgent(on bool) error {
	b.mu.Lock()
	b.agent = on
	door := b.door
	b.door = nil
	b.mu.Unlock()
	if door != nil {
		door()
	}
	b.forget(nil)
	if !on {
		b.Render()
		return nil
	}
	folder, err := Folder()
	if err != nil {
		return err
	}
	stop, err := Listen(folder, "door", func(r Request) Reply { return b.knock(folder, r) })
	if err != nil {
		return err
	}
	b.mu.Lock()
	b.door = stop
	b.mu.Unlock()
	b.Render()
	return nil
}

// forget 收掉已经不在的会话的通信口。
func (b *Browser) forget(alive []string) {
	b.mu.Lock()
	var gone []*session
	for pane, s := range b.sessions {
		if !slices.Contains(alive, pane) {
			gone = append(gone, s)
			delete(b.sessions, pane)
		}
	}
	b.mu.Unlock()
	for _, s := range gone {
		b.end(s, "控制已结束")
	}
}

func (b *Browser) end(s *session, why string) {
	s.stop()
	b.mu.Lock()
	defer b.mu.Unlock()
	if s.cancel != nil {
		s.cancel(errors.New(why))
	}
}

// identity 问 Tower 这个窗口现在是哪个会话。Tower 一天要重启很多次，那几秒问不到就等一等。
func (b *Browser) identity(ctx context.Context, pane string) (string, error) {
	type row struct{ Pane, SID string }
	var got struct {
		View struct {
			Session    *row
			Candidates []row
		}
	}
	for end := time.Now().Add(6 * time.Second); ; {
		one, cancel := context.WithTimeout(ctx, 2*time.Second)
		raw, err := b.Fetch(one, "/sessions/directory")
		cancel()
		if err == nil {
			err = json.Unmarshal(raw, &got)
		}
		if err == nil {
			break
		}
		if time.Now().After(end) || ctx.Err() != nil {
			return "", errors.New("暂时连不上 Tower 服务，多半正在重启；过几秒重新读取页面再继续")
		}
		time.Sleep(400 * time.Millisecond)
	}
	rows := got.View.Candidates
	if got.View.Session != nil && !slices.Contains(rows, *got.View.Session) {
		rows = append(rows, *got.View.Session)
	}
	sid := ""
	for _, r := range rows {
		if r.Pane == pane && r.SID != "" {
			if sid != "" && sid != r.SID {
				return "", nil
			}
			sid = r.SID
		}
	}
	for _, r := range rows {
		if sid != "" && r.SID == sid && r.Pane != pane {
			return "", nil // 一个会话号对着两个窗口，说不清是谁
		}
	}
	return sid, nil
}

// knock：会话还没有通信口，或刚换了会话号，来敲门；名单对得上就当场接上。
func (b *Browser) knock(folder string, r Request) Reply {
	b.knocking.Lock() // 同时敲两次会开出两个口
	defer b.knocking.Unlock()
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	sid, err := b.identity(ctx, r.Pane)
	if err != nil {
		return refuse("%v", err)
	}
	b.mu.Lock()
	on, old := b.agent, b.sessions[r.Pane]
	b.mu.Unlock()
	if !on || sid == "" || sid != r.SID {
		return refuse("")
	}
	if old != nil && old.sid == sid {
		return Reply{"ok": true}
	}
	s := &session{sid: sid}
	s.stop, err = Listen(folder, Key(r.Pane, sid), func(r Request) Reply { return b.handle(s, r) })
	if err != nil {
		b.Log("浏览器通信口没开成: %v", err)
		return refuse("通信口没开成")
	}
	b.mu.Lock()
	b.sessions[r.Pane] = s
	b.mu.Unlock()
	if old != nil {
		b.end(old, "会话已更换")
	}
	return Reply{"ok": true}
}

// interrupt 停下这个会话正在做的那一步，把原因交回去。
func (b *Browser) interrupt(pane, why string) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if s := b.sessions[pane]; s != nil && s.cancel != nil {
		s.cancel(errors.New(why))
	}
}

// stopped 说的是用户有没有停用这个会话的 AI。换了会话号就不算，所以要拿现在的去比。
func (b *Browser) stopped(pane string) bool {
	b.mu.Lock()
	sid := ""
	if s := b.sessions[pane]; s != nil {
		sid = s.sid
	}
	b.mu.Unlock()
	return b.store.Stopped(pane, sid)
}

// toggleAgent 是用户点了「停用 AI」或「允许」。
func (b *Browser) toggleAgent(pane string) {
	stop := !b.stopped(pane)
	b.mu.Lock()
	sid := ""
	if s := b.sessions[pane]; s != nil {
		sid, s.asking, s.used = s.sid, false, time.Time{}
	}
	b.mu.Unlock()
	if err := b.store.SetStopped(pane, sid, stop); err != nil {
		b.Log("AI 停用没存下: %v", err)
	}
	if stop {
		b.interrupt(pane, "用户收回了控制")
	}
}

// 每个动作最多做多久，都比命令行那头短，保证能把原因带回去。
var limits = map[string]time.Duration{"wait": 18, "wait_gone": 18, "select": 22, "fill": 16, "fill_click": 21, "login": 21, "upload": 21,
	"navigate": 26, "new_tab": 26, "back": 26, "forward": 26, "reload": 26}

var doing = map[string]string{"snapshot": "正在读取", "screenshot": "正在截图", "click": "正在点击", "hover": "正在悬停", "fill": "正在填写", "fill_click": "正在填写",
	"clear": "正在清空", "select": "正在选择", "login": "正在填账号", "press": "正在按键", "scroll": "正在滚动", "wait": "正在等待", "wait_gone": "正在等待",
	"upload": "正在传文件", "navigate": "正在打开网页", "new_tab": "正在打开网页"}

// handle 处理一次动作：核对会话、看用户有没有停用，再动手。
func (b *Browser) handle(s *session, r Request) (reply Reply) {
	b.mu.Lock()
	if b.sessions[r.Pane] != s || s.sid != r.SID {
		b.mu.Unlock()
		return refuse("会话不匹配")
	}
	if b.Locked != nil && b.Locked() {
		b.mu.Unlock()
		return refuse("Tower 上着锁，等用户解锁后再试")
	}
	if s.busy {
		b.mu.Unlock()
		return refuse("已有操作正在进行")
	}
	limit := limits[r.Action]
	if limit == 0 {
		limit = 11
	}
	ctx, stop := context.WithCancelCause(context.Background())
	ctx, cancel := context.WithTimeoutCause(ctx, limit*time.Second, errors.New("页面没有响应，可能弹出了要你处理的窗口"))
	s.busy, s.cancel, s.blocked, s.popups = true, stop, false, 0
	b.mu.Unlock()
	company := ""
	defer func() {
		cancel()
		stop(nil)
		b.mu.Lock()
		if s.blocked {
			reply["note"] = "网页要选文件，没有弹系统框；传文件改用 upload（ref 指上传按钮，files 给绝对路径）"
		}
		s.busy, s.cancel, s.acted, s.doing = false, nil, time.Now(), "等待下一步"
		b.mu.Unlock()
		b.mask(company).HideAll(reply)
		b.Log("浏览器 AI %s：%v", r.Action, reply["ok"])
		b.Render()
	}()

	sid, err := b.identity(ctx, r.Pane)
	if err != nil {
		return refuse("%v", err)
	}
	if sid != r.SID {
		return refuse("会话刚变化，请重新读取页面")
	}
	if b.store.Stopped(r.Pane, sid) {
		b.mu.Lock()
		s.asking = r.Action != "release"
		b.mu.Unlock()
		b.reveal(r.Pane, s)
		return refuse("AI 操作已停用：用户收回了控制。要用户点网页上方的「允许」才能继续")
	}
	if r.Action == "release" {
		b.mu.Lock()
		s.used, s.login = time.Time{}, false
		b.mu.Unlock()
		return Reply{"ok": true}
	}
	b.reveal(r.Pane, s)
	b.mu.Lock()
	s.used, s.doing = time.Now(), doing[r.Action]
	b.mu.Unlock()
	b.Render()
	if r.Action == "company" {
		if refusal := b.switchCompany(ctx, r); refusal != nil {
			return refusal
		}
	}
	company = b.store.Group(r.Pane).Company
	reply = b.perform(ctx, s, r)
	b.stay(time.Now(), b.store.Group(r.Pane).Tabs...)
	if err := context.Cause(ctx); err != nil && reply["ok"] != true {
		return refuse("%v，请核对页面，不要自动重试", err)
	}
	return reply
}

// reveal：AI 新一轮开始用网页时展开面板让用户看见；这一轮里用户收起过就不再弹。
func (b *Browser) reveal(pane string, s *session) {
	b.mu.Lock()
	fresh := !s.active()
	b.mu.Unlock()
	if fresh && !b.store.Open(pane) {
		_ = b.store.SetOpen(pane, true)
	}
}
