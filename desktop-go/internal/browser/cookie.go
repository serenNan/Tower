package browser

import (
	"bytes"
	"crypto/aes"
	"crypto/cipher"
	"crypto/pbkdf2"
	"crypto/sha1"
	"crypto/sha256"
	"slices"
	"strings"
	"unicode/utf8"
)

// Cookie 是一条网站登录，写法和内核的命令一样。值只在内存里过手：不进日志，不给会话 AI。
type Cookie struct {
	Name      string     `json:"name"`
	Value     string     `json:"value"`
	Domain    string     `json:"domain,omitempty"` // 以点开头的整个网站都能用，不带点的只给这一个主机
	Path      string     `json:"path"`
	URL       string     `json:"url,omitempty"`
	Expires   float64    `json:"expires,omitempty"`
	Session   bool       `json:"session,omitempty"` // 没写期限的
	Secure    bool       `json:"secure"`
	HTTPOnly  bool       `json:"httpOnly"`
	SameSite  string     `json:"sameSite,omitempty"`
	Scheme    string     `json:"sourceScheme,omitempty"`
	Port      int        `json:"sourcePort,omitempty"`
	Partition *Partition `json:"partitionKey,omitempty"`
}

// Partition 是嵌在别的网站里时另存的那种，只在那个网站里有效。
type Partition struct {
	Site  string `json:"topLevelSite"`
	Cross bool   `json:"hasCrossSiteAncestor"`
}

type cookieKey struct {
	name, host, path string
	partition        Partition
}

// key 一样就是同一条，再写就是替换。
func (c Cookie) key() cookieKey {
	k := cookieKey{name: c.Name, host: c.Domain, path: c.Path}
	if c.Partition != nil {
		k.partition = *c.Partition
	}
	return k
}

func (c Cookie) host() string { return strings.TrimPrefix(c.Domain, ".") }

// writing 是写进内核时的样子：只给一个主机的要按网址写，写成 domain 会放宽成整个网站都能用。
func (c Cookie) writing() Cookie {
	if !strings.HasPrefix(c.Domain, ".") {
		c.URL = map[bool]string{true: "https://", false: "http://"}[c.Secure] + c.Domain + "/"
		c.Domain = ""
	}
	if c.Session {
		c.Expires, c.Session = 0, false
	}
	return c
}

// ChromeCookie 是 Chrome 登录库里的一行，值还锁着。
type ChromeCookie struct {
	Cookie
	Plain  string `json:"plain"`
	Sealed []byte `json:"sealed"`
}

// unseal 用钥匙串里的口令解开；解不开的是它自己也读不了的，跳过。
func unseal(rows []ChromeCookie, password []byte, now float64) (found []Cookie, ok bool) {
	key, err := pbkdf2.Key(sha1.New, string(password), []byte("saltysalt"), 1003, 16)
	if err != nil {
		return nil, false
	}
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, false
	}
	opened := 0
	for _, row := range rows {
		c := row.Cookie
		c.Value = row.Plain
		if len(row.Sealed) > 0 {
			plain, good := open(block, row.Sealed, c.Domain)
			if !good {
				continue
			}
			c.Value = plain
		}
		if opened++; c.Session || c.Expires > now {
			found = append(found, c)
		}
	}
	return found, opened > 0 || len(rows) == 0 // 一条都解不开是钥匙不对
}

func open(block cipher.Block, sealed []byte, host string) (string, bool) {
	body, good := bytes.CutPrefix(sealed, []byte("v10"))
	if !good || len(body) == 0 || len(body)%aes.BlockSize != 0 {
		return "", false
	}
	plain := make([]byte, len(body))
	cipher.NewCBCDecrypter(block, bytes.Repeat([]byte(" "), aes.BlockSize)).CryptBlocks(plain, body)
	pad := int(plain[len(plain)-1])
	if pad < 1 || pad > aes.BlockSize || !bytes.Equal(plain[len(plain)-pad:], bytes.Repeat([]byte{byte(pad)}, pad)) {
		return "", false
	}
	plain = plain[:len(plain)-pad]
	sum := sha256.Sum256([]byte(host)) // 新版 Chrome 在前面垫了主机名的指纹
	plain = bytes.TrimPrefix(plain, sum[:])
	return string(plain), utf8.Valid(plain)
}

// 绑着原来那个浏览器的，带过来反而坏事：防爬虫发的通行记录换了浏览器会被当成偷来的；Google 这几条会让整份登录作废。
var (
	boundNames = []string{"cf_clearance", "__cf_bm", "_cfuvid", "_abck", "ak_bmsc", "datadome", "reese84", "aws-waf-token",
		"SIDCC", "__Secure-1PSIDCC", "__Secure-3PSIDCC", "__Secure-STRP", "AEC"}
	boundPrefixes = []string{"bm_", "visid_incap_", "incap_ses_", "nlbi_", "_px"}
)

func bound(c Cookie) bool {
	return slices.Contains(boundNames, c.Name) || slices.ContainsFunc(boundPrefixes, func(p string) bool { return strings.HasPrefix(c.Name, p) })
}

type siteSwap struct{ write, clear []Cookie }

// plan 定下一家公司的空间里从 Chrome 带哪些、清掉哪些。按网站整份取舍，不把两次登录混在一起。
func plan(chrome, mine []Cookie) map[string]siteSwap {
	// 谁给整个网站发过登录，谁就是一个网站；同一网站的各个下级主机算在一起
	roots := map[string]bool{}
	for _, c := range slices.Concat(chrome, mine) {
		if strings.HasPrefix(c.Domain, ".") {
			roots[c.host()] = true
		}
	}
	bySite := func(all []Cookie) map[string][]Cookie {
		groups := map[string][]Cookie{}
		for _, c := range all {
			if bound(c) {
				continue
			}
			site, parts := c.host(), strings.Split(c.host(), ".")
			for n := len(parts) - 1; n >= 0; n-- {
				if root := strings.Join(parts[n:], "."); roots[root] {
					site = root
					break
				}
			}
			groups[site] = append(groups[site], c)
		}
		return groups
	}
	old, swaps := bySite(mine), map[string]siteSwap{}
	for site, cookies := range bySite(chrome) {
		// 网页脚本读不到的那种多半就是登录凭证。只有这边多出来，说明用户在 Tower 里登过而 Chrome 里没有，整份留着
		here, there := locked(old[site]), locked(cookies)
		if !within(here, there) && within(there, here) {
			continue
		}
		keys := map[cookieKey]bool{}
		for _, c := range cookies {
			keys[c.key()] = true
		}
		swaps[site] = siteSwap{cookies, slices.DeleteFunc(slices.Clone(old[site]), func(c Cookie) bool { return keys[c.key()] })}
	}
	return swaps
}

func locked(all []Cookie) map[string]bool {
	names := map[string]bool{}
	for _, c := range all {
		if c.HTTPOnly {
			names[c.Name] = true
		}
	}
	return names
}

func within(a, b map[string]bool) bool {
	for name := range a {
		if !b[name] {
			return false
		}
	}
	return true
}

// missed 是读回来看，哪些网站有没写进去的。
func missed(swaps map[string]siteSwap, now []Cookie) map[string]bool {
	kept, out := map[cookieKey]string{}, map[string]bool{}
	for _, c := range now {
		kept[c.key()] = c.Value
	}
	for site, swap := range swaps {
		for _, c := range swap.write {
			if value, ok := kept[c.key()]; !ok || value != c.Value {
				out[site] = true
			}
		}
	}
	return out
}
