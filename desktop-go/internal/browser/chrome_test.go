//go:build darwin

package browser

import (
	"bytes"
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/pbkdf2"
	"crypto/sha1"
	"crypto/sha256"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

func seal(t *testing.T, value, host, password string) []byte {
	key, err := pbkdf2.Key(sha1.New, password, []byte("saltysalt"), 1003, 16)
	if err != nil {
		t.Fatal(err)
	}
	block, _ := aes.NewCipher(key)
	sum := sha256.Sum256([]byte(host))
	plain := append(sum[:], value...)
	pad := aes.BlockSize - len(plain)%aes.BlockSize
	plain = append(plain, bytes.Repeat([]byte{byte(pad)}, pad)...)
	cipher.NewCBCEncrypter(block, bytes.Repeat([]byte(" "), 16)).CryptBlocks(plain, plain)
	return append([]byte("v10"), plain...)
}

type chrome struct {
	t       *testing.T
	mu      sync.Mutex
	refused bool
	folder  string
	key     string
	rows    map[string][]Cookie // 身份 → 明文的登录
}

func (c *chrome) Path(p string) string { return filepath.Join(c.folder, p) }
func (c *chrome) Has(p string) bool    { return c.rows[p] != nil }
func (c *chrome) Refused(string) bool  { c.mu.Lock(); defer c.mu.Unlock(); return c.refused }
func (c *chrome) Key() []byte          { return []byte(c.key) }
func (c *chrome) OpenSettings()        { c.mu.Lock(); c.refused = false; c.mu.Unlock() }
func (c *chrome) Cookies(p string) (out []ChromeCookie, _ error) {
	for _, one := range c.rows[p] {
		row := ChromeCookie{Cookie: one, Sealed: seal(c.t, one.Value, one.Domain, "chrome-key")}
		row.Value = ""
		out = append(out, row)
	}
	return out, nil
}

func waitFor(t *testing.T, what string, ok func() bool) {
	t.Helper()
	for end := time.Now().Add(5 * time.Second); !ok(); time.Sleep(10 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal("没等到：" + what)
		}
	}
}

func bench(t *testing.T, c *chrome) (*Browser, *fake) {
	f := &fake{fresh: map[int]bool{}}
	b := New(f, Load(filepath.Join(t.TempDir(), "b.json")), memory{})
	f.b = b
	b.Server = func() string { return "http://127.0.0.1:1" }
	b.Fetch = func(context.Context, string) ([]byte, error) { return nil, errors.New("没有") }
	if c != nil {
		b.Chrome = c
	}
	return b, f
}

func TestImportFromChrome(t *testing.T) {
	later := float64(time.Now().Add(time.Hour).Unix())
	yi := Cookie{Name: "sid", Value: "乙的", Domain: "erp.example.com", Path: "/", HTTPOnly: true, Expires: later}
	c := &chrome{t: t, key: "chrome-key", rows: map[string][]Cookie{
		"Profile 1": {
			{Name: "sid", Value: "新的", Domain: ".example.com", Path: "/", HTTPOnly: true, Expires: later},
			{Name: "cf_clearance", Value: "x", Domain: ".example.com", Path: "/", Expires: later},
			{Name: "old", Value: "过期", Domain: ".example.com", Path: "/", Expires: 5},
			{Name: "sid", Value: "少的", Domain: ".mine.example.org", Path: "/", HTTPOnly: true, Expires: later},
			{Name: "bad", Value: "写不进", Domain: "bad.example.net", Path: "/", Expires: later},
			{Name: "tmp", Value: "没期限", Domain: "bad.example.net", Path: "/", Session: true},
		},
		"Profile 2": {yi},
	}}
	b, f := bench(t, c)
	b.Profiles = Profiles{Profiles: map[string]string{"甲公司": "Profile 1", "乙公司": "Profile 2", "丙公司": "Profile 9"}}
	jia := b.store.Space("甲公司")
	f.logins = map[string][]Cookie{jia: {
		{Name: "stale", Value: "旧", Domain: "www.example.com", Path: "/"},
		{Name: "sid", Value: "旧", Domain: ".example.com", Path: "/", HTTPOnly: true},
		{Name: "sid", Value: "Tower登的", Domain: ".mine.example.org", Path: "/", HTTPOnly: true},
		{Name: "extra", Value: "更全", Domain: ".mine.example.org", Path: "/", HTTPOnly: true},
	}}
	if err := b.store.SetOpen("w1:p1", true); err != nil {
		t.Fatal(err)
	}
	b.Visit("w1:p1")
	waitFor(t, "问一次", func() bool { return strings.Contains(f.last().Notice, "带过来") })
	if !f.last().Chrome {
		t.Error("菜单里也要有入口")
	}
	b.Pick("yes", 0, "")
	waitFor(t, "带完", func() bool { return strings.HasPrefix(f.last().Notice, "带好") })
	if got := f.last().Notice; got != "带好 2 家公司、2 个网站，1 个没带全：bad.example.net" {
		t.Error(got)
	}
	values := []string{}
	for _, one := range f.logins[jia] {
		values = append(values, one.Name+"="+one.Value)
	}
	slices.Sort(values)
	if got := strings.Join(values, " "); got != "extra=更全 sid=Tower登的 sid=新的 tmp=没期限" {
		t.Error(got)
	}
	if got := f.logins[b.store.Space("乙公司")]; len(got) != 1 || got[0].Value != "乙的" || got[0].Domain != "erp.example.com" {
		t.Error("各家各带各的，单个主机的不能放宽", got)
	}
	b.Pick("no", 0, "")
	waitFor(t, "收起那一行", func() bool { return f.last().Notice == "" })
	if again := Load(b.store.path); !ask(again, func(d *saved) bool { return d.AskedChrome }) {
		t.Error("问过就要记住")
	}
}

func TestImportStopsWithoutKey(t *testing.T) {
	for key, want := range map[string]string{"": "系统没给", "wrong": "没带成：不分公司"} {
		c := &chrome{t: t, key: key, refused: true, rows: map[string][]Cookie{"Default": {{Name: "a", Value: "b", Domain: ".example.com", Path: "/", Session: true}}}}
		b, f := bench(t, c)
		_ = b.store.SetOpen("w1:p1", true)
		b.Visit("w1:p1")
		b.Pick("chrome", 0, "")
		waitFor(t, "说要去设置里打开", func() bool { return f.last().Yes == "打开设置" })
		b.Pick("yes", 0, "")
		waitFor(t, want, func() bool { return strings.Contains(f.last().Notice, want) })
		if len(f.logins[b.store.Space("")]) != 0 {
			t.Error("钥匙不对什么都不能写")
		}
	}
}

func TestAdoptOldTower(t *testing.T) {
	b, _ := bench(t, nil)
	was := b.store.Space("甲公司")
	old := Old{Spaces: map[string]string{"甲公司": "AAAA", "总部": "BBBB"}, Default: "总部", Accounts: "/tmp/a.json", Asked: true,
		Favorites: []Favorite{{"https://example.com/", "示例"}, {"file:///etc/hosts", "坏的"}}}
	if err := b.store.Adopt(old); err != nil {
		t.Fatal(err)
	}
	s := Load(b.store.path)
	if was == "AAAA" || s.Space("甲公司") != "AAAA" || s.Space("") != "BBBB" || s.Accounts() != "/tmp/a.json" || len(s.data.Favorites) != 1 || !s.data.AskedChrome {
		t.Error(s.data)
	}
	old.Spaces["甲公司"] = "CCCC"
	_ = s.Adopt(old)
	if s.Space("甲公司") != "AAAA" {
		t.Error("只接一次")
	}
	b.store = s
	b.loadCompanies(t.Context())
	if !slices.Equal(b.companies, []string{"总部", "甲公司"}) && !slices.Equal(b.companies, []string{"甲公司", "总部"}) {
		t.Error("原来的公司要能选", b.companies)
	}
}

func TestPanelFullAndRetryLogin(t *testing.T) {
	b, f := bench(t, nil)
	b.loginWait = 50 * time.Millisecond
	dir := t.TempDir()
	address := "http://10.0.0.8:8090/login"
	_ = os.WriteFile(filepath.Join(dir, "a.json"), []byte(`[{"company":"甲公司","company_field":"甲","login_url":"http://10.0.0.8:8090","account":"op1","password":"Secret#99"}]`), 0o600)
	_ = b.store.SetAccounts(filepath.Join(dir, "a.json"))
	_ = b.store.SetCompany("w1:p1", "甲公司")
	_ = b.store.SetOpen("w1:p1", true)
	b.Visit("w1:p1")
	b.Pick("full", 0, "")
	if !f.last().Full {
		t.Error("点了要铺满")
	}
	b.Pick("full", 0, "")
	if f.last().Full {
		t.Error("再点要退回来")
	}
	b.Pick("go", 0, address)
	sent := func() (n int) {
		f.mu.Lock()
		defer f.mu.Unlock()
		for _, one := range f.did {
			if strings.HasPrefix(one, "submit 甲") {
				n++
			}
		}
		return n
	}
	waitFor(t, "自动登一次", func() bool { return sent() == 1 })
	waitFor(t, "没登上给重试", func() bool { return f.last().Yes == "重试" })
	b.Pick("yes", 0, "")
	waitFor(t, "点了再登", func() bool { return sent() == 2 })
	b.Pick("reload", 0, "")
	b.Pick("go", 0, address)
	waitFor(t, "之后不再自动，给登录按钮", func() bool { return f.last().Yes != "" })
	time.Sleep(100 * time.Millisecond)
	if sent() != 2 {
		t.Error("一家只自动试一次")
	}
}
