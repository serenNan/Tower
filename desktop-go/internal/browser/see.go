package browser

import (
	"context"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"time"
)

func (b *Browser) snapshot(ctx context.Context, s *session, g Group, id int, filter string) Reply {
	b.settle(ctx, id, 3*time.Second)
	reply := Reply{}
	if err := b.call(ctx, g, id, "snapshot", map[string]any{"filter": filter}, &reply); err != nil {
		return fail(err)
	}
	if reply["error"] == nil {
		reply["ok"] = true
	}
	now := b.page(id)
	reply["url"] = Display(now.URL, b.mask(g.Company))
	if now.Loading {
		reply["loading"] = true
	}
	if reply["password"] == true {
		reply["login"] = b.loginHint(g, now.URL)
	}
	delete(reply, "password")
	b.opened(s, g.Pane, reply)
	b.saved(ctx, id, g, time.Now().Add(-idle), 0, reply)
	return reply
}

func (b *Browser) wait(ctx context.Context, g Group, id int, text string, gone bool) Reply {
	for end := time.Now().Add(15 * time.Second); time.Now().Before(end); {
		var shows any
		// 换页途中读不到不算失败，下一轮再看
		err := b.call(ctx, g, id, "shows", map[string]any{"text": text}, &shows)
		if err == errBarred {
			return fail(err)
		}
		if err == nil && !(gone && b.page(id).Loading) {
			if yes, ok := shows.(bool); ok && yes != gone {
				return Reply{"ok": true, "url": Display(b.page(id).URL, b.mask(g.Company))}
			}
		}
		if err := pause(ctx, 300*time.Millisecond); err != nil {
			return fail(err)
		}
	}
	if gone {
		return refuse("15 秒内没有等到「%s」消失", text)
	}
	return refuse("15 秒内没有等到「%s」出现", text)
}

// screenshot 先遮住密码、验证码再拍；遮不住就不给图。只留一天内最近 40 张。
func (b *Browser) screenshot(ctx context.Context, g Group, id int) Reply {
	folder, err := Folder()
	if err != nil {
		return fail(err)
	}
	folder = filepath.Join(folder, "shots")
	if err := os.MkdirAll(folder, 0o700); err != nil {
		return fail(err)
	}
	old, _ := filepath.Glob(folder + "/*.jpg")
	age := func(path string) time.Time {
		if info, err := os.Stat(path); err == nil {
			return info.ModTime()
		}
		return time.Time{}
	}
	slices.SortFunc(old, func(a, b string) int { return age(b).Compare(age(a)) })
	for i, path := range old {
		if i >= 39 || time.Since(age(path)) > 24*time.Hour {
			_ = os.Remove(path)
		}
	}
	defer func() { // 不管成没成，都要把遮住的还原
		done, cancel := context.WithTimeout(context.WithoutCancel(ctx), 2*time.Second)
		defer cancel()
		var none any
		_ = b.call(done, g, id, "unveil", nil, &none)
	}()
	path := filepath.Join(folder, strconv.FormatInt(time.Now().UnixNano(), 36)+".jpg")
	for range 3 {
		var hidden, more any
		if err := b.call(ctx, g, id, "veil", nil, &hidden); err != nil {
			return fail(err)
		}
		if n, ok := hidden.(float64); !ok || n < 0 {
			b.Log("浏览器截图没遮住: %v", hidden)
			return refuse("有密码、验证码类字段遮不住，没有截图")
		}
		w, h, err := b.stage.Shot(ctx, id, path)
		if err != nil {
			b.Log("浏览器截图失败: %v", err)
			return refuse("截图失败，请稍后再试")
		}
		// 截图的工夫可能冒出新的敏感字段；再查一遍，有就作废重截
		if err := b.call(ctx, g, id, "veil", nil, &more); err != nil || more != float64(0) {
			_ = os.Remove(path)
			continue
		}
		reply := Reply{"ok": true, "path": path, "width": w, "height": h, "url": Display(b.page(id).URL, b.mask(g.Company))}
		if hidden != float64(0) {
			reply["note"] = "密码、验证码类字段和其他网站的内嵌框架在图里是空白"
		}
		return reply
	}
	return refuse("页面一直在变，没法保证遮住密码、验证码，没有截图")
}
