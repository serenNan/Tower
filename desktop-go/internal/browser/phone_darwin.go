package browser

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

// devicectl 随 Xcode 装。没装就没有配对过的手机；也不走 xcrun，免得系统弹框劝人装开发工具。
const devicectl = "/Library/Developer/PrivateFrameworks/CoreDevice.framework/Versions/A/Resources/bin/devicectl"

// phones 把 Chrome 书签栏送进已配对的 iPhone：手机读不到电脑里的 Chrome，手机上的 Tower 每次打开浏览器时读送过去的那份。
// 送过什么只记在内存里：重开会再送一次，手机重装过 App 也就补上了。
type phones struct {
	file    string
	run     func(args ...string) error
	log     func(string, ...any)
	at      time.Time // 书签上次改动的时间
	latest  []byte
	sent    map[string][]byte
	next    time.Time
	trouble string
}

// SendBookmarks 一分钟看一眼，直到 ctx 结束。
func (b *Browser) SendBookmarks(ctx context.Context) {
	if _, err := os.Stat(devicectl); err != nil || b.Chrome == nil {
		return
	}
	p := &phones{file: b.Chrome.Path(filepath.Join("Default", "Bookmarks")), log: b.Log, sent: map[string][]byte{}}
	p.run = func(args ...string) error {
		ctx, cancel := context.WithTimeout(ctx, time.Minute)
		defer cancel()
		out, err := exec.CommandContext(ctx, devicectl, args...).CombinedOutput()
		if err != nil {
			return errors.New(strings.Join(args[:min(3, len(args))], " ") + " " + err.Error() + "：" + cut(string(out), 200))
		}
		return nil
	}
	for wait := 20 * time.Second; pause(ctx, wait) == nil; wait = time.Minute {
		p.check(time.Now())
	}
}

// stuck 同一个原因只记一次。
func (p *phones) stuck(why string) {
	if why != "" && why != p.trouble {
		p.log("书签没送到手机: %s", why)
	}
	p.trouble = why
}

// check：书签变了马上送；有手机没送成十分钟后再试，都送成了一小时后看有没有新配对的。
func (p *phones) check(now time.Time) {
	info, err := os.Stat(p.file)
	if err != nil {
		p.stuck("读不到 Chrome 书签")
		return
	}
	if !info.ModTime().Equal(p.at) {
		got := readBookmarks(p.file)
		if got == nil {
			p.stuck("Chrome 书签读不出来")
			return
		}
		p.at = info.ModTime()
		if fresh := got.forPhone(); !bytes.Equal(fresh, p.latest) {
			p.latest, p.next = fresh, time.Time{}
		}
	}
	if p.latest == nil || now.Before(p.next) {
		return
	}
	if err := p.send(); err != nil {
		p.stuck(err.Error())
		p.next = now.Add(10 * time.Minute)
		return
	}
	p.stuck("")
	p.next = now.Add(time.Hour)
}

func (p *phones) send() error {
	folder, err := os.MkdirTemp("", "tower-phone-bookmarks-")
	if err != nil {
		return err
	}
	defer func() { _ = os.RemoveAll(folder) }()
	list, source := filepath.Join(folder, "devices.json"), filepath.Join(folder, "bookmarks.json")
	if err := os.WriteFile(source, p.latest, 0o600); err != nil {
		return err
	}
	if err := p.run("list", "devices", "--timeout", "20", "--json-output", list); err != nil {
		return err
	}
	raw, _ := os.ReadFile(list)
	found := pairedPhones(raw)
	if len(found) == 0 {
		return errors.New("没找到已配对的手机")
	}
	var failed error
	for _, phone := range found {
		if bytes.Equal(p.sent[phone], p.latest) {
			continue
		}
		if err := p.run("device", "copy", "to", "--device", phone, "--domain-type", "appDataContainer", "--domain-identifier", "com.serennan.towermirror",
			"--source", source, "--destination", "Library/TowerDipityBookmarkBar.json", "--timeout", "30"); err != nil {
			failed = err
			continue
		}
		p.sent[phone] = p.latest
		p.log("书签送到了尾号 %s 的手机", phone[max(0, len(phone)-4):])
	}
	return failed
}

// forPhone 只留名字、网址和层级，写成手机认的样子。
func (c chromeMark) forPhone() []byte {
	type row struct {
		Children *[]any `json:"children,omitempty"`
		ID       string `json:"id"`
		Title    string `json:"title"`
		URL      string `json:"url,omitempty"`
	}
	var build func(chromeMark) row
	build = func(c chromeMark) row {
		r := row{ID: c.ID, Title: c.Name, URL: c.URL}
		if c.Children != nil {
			kids := []any{}
			for _, one := range *c.Children {
				kids = append(kids, build(one))
			}
			r.Children = &kids
		}
		return r
	}
	var out bytes.Buffer
	e := json.NewEncoder(&out)
	e.SetEscapeHTML(false)
	_ = e.Encode(build(c))
	return bytes.TrimSpace(out.Bytes())
}

// pairedPhones：真机、已配对的 iPhone 和 iPad；模拟器和手表不算。
func pairedPhones(raw []byte) (found []string) {
	var got struct {
		Result struct {
			Devices []struct {
				Hardware struct {
					Reality string `json:"reality"`
					Type    string `json:"deviceType"`
					UDID    string `json:"udid"`
				} `json:"hardwareProperties"`
				Connection struct {
					Pairing string `json:"pairingState"`
				} `json:"connectionProperties"`
			} `json:"devices"`
		} `json:"result"`
	}
	_ = json.Unmarshal(raw, &got)
	for _, d := range got.Result.Devices {
		if d.Hardware.Reality == "physical" && (d.Hardware.Type == "iPhone" || d.Hardware.Type == "iPad") && d.Connection.Pairing == "paired" && d.Hardware.UDID != "" {
			found = append(found, d.Hardware.UDID)
		}
	}
	return found
}
