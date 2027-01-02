package browser

import (
	"fmt"
	"net/url"
	"regexp"
	"slices"
	"strings"
	"sync"
	"unicode"
	"unicode/utf16"
)

// Mask 记着代填过的密码，以及怎么在文字和网址里认出它们：换大小写、转义过、空格被合并的都算。
// 纯数字、纯字母和三位的容易撞上单号和普通单词，单独出现才算；再短的不管。
type Mask struct {
	mu    sync.Mutex
	words []word
}

type word struct {
	text  string
	body  string
	re    *regexp.Regexp
	plain bool
}

func (m *Mask) Add(text string) {
	text = strings.TrimSpace(text)
	if len([]rune(strings.Join(strings.Fields(text), ""))) < 3 {
		return
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	if slices.ContainsFunc(m.words, func(w word) bool { return w.text == text }) {
		return
	}
	body, spaced := "", false
	for _, r := range text {
		if unicode.IsSpace(r) {
			if !spaced {
				body += `(?:\s|\+|%(?:25)*20)+`
			}
			spaced = true
			continue
		}
		spaced = false
		body += "(?:" + forms(r) + ")"
	}
	only := func(ok func(rune) bool) bool {
		return !strings.ContainsFunc(text, func(r rune) bool { return r > 127 || !ok(r) })
	}
	m.words = append(m.words, word{text, body, regexp.MustCompile("(?i)" + body),
		len([]rune(text)) == 3 || only(unicode.IsDigit) || only(unicode.IsLetter)})
	// 长的先换，免得短的先把它拆散
	slices.SortStableFunc(m.words, func(a, b word) int { return len(b.text) - len(a.text) })
}

// forms 是一个字的几种写法：原样、网址里的 %22、JSON 里的 \" 和 \u0022、HTML 里的 &quot; 和 &#34;。
func forms(r rune) string {
	plain := regexp.QuoteMeta(string(r))
	if !unicode.IsLetter(r) && !unicode.IsDigit(r) {
		plain = `\\{0,3}` + plain
	}
	var percent, escaped strings.Builder
	for _, b := range []byte(string(r)) {
		fmt.Fprintf(&percent, "%%(?:25)*%02X", b)
	}
	for _, unit := range utf16.Encode([]rune{r}) {
		fmt.Fprintf(&escaped, `\\{1,3}u%04X`, unit)
	}
	named := map[rune]string{'&': "|amp", '<': "|lt", '>': "|gt", '"': "|quot", '\'': "|apos"}[r]
	return strings.Join([]string{plain, percent.String(), escaped.String(),
		fmt.Sprintf("&(?:amp;)*(?:#0*%d|#x0*%x%s);", r, r, named)}, "|")
}

var escape = regexp.MustCompile(`(?i)(?:%[0-9A-F]{2}|\\[bfnrt]|\\u[0-9A-F]{4})$`)

func alone(text string, from, to int) bool {
	letter := func(b byte) bool {
		return b >= '0' && b <= '9' || b >= 'a' && b <= 'z' || b >= 'A' && b <= 'Z'
	}
	if to < len(text) && letter(text[to]) {
		return false
	}
	// 前面紧挨着的是转义符号（%20、\n）也算单独出现
	return from == 0 || !letter(text[from-1]) || escape.MatchString(text[max(0, from-6):from])
}

func (w word) hide(text string) string {
	var out strings.Builder
	for at := 0; ; {
		hit := w.re.FindStringIndex(text[at:])
		if hit == nil {
			out.WriteString(text[at:])
			return out.String()
		}
		from, to := at+hit[0], at+hit[1]
		if w.plain && !alone(text, from, to) {
			out.WriteString(text[at : from+1])
			at = from + 1
			continue
		}
		out.WriteString(text[at:from] + "…")
		at = to
	}
}

// Hide 把文字里的密码换成省略号。
func (m *Mask) Hide(text string) string {
	if m == nil {
		return text
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, w := range m.words {
		text = w.hide(text)
	}
	return text
}

// Pattern 给网页脚本用同一套认法；没有代填过就是空的。
func (m *Mask) Pattern() string {
	m.mu.Lock()
	defer m.mu.Unlock()
	var all []string
	for _, w := range m.words {
		if w.plain {
			all = append(all, `(?:(?<![0-9A-Za-z])|(?<=%[0-9A-F]{2}|\\[bfnrt]|\\u[0-9A-F]{4}))`+w.body+`(?![0-9A-Za-z])`)
		} else {
			all = append(all, w.body)
		}
	}
	return strings.Join(all, "|")
}

var origin = regexp.MustCompile(`^[a-z]+://[^/?#]*`)

// HideURL 不动网站名，后面放在哪都遮。
func (m *Mask) HideURL(address string) string {
	head := origin.FindString(address)
	return head + m.Hide(address[len(head):])
}

// Bare 是存盘用的网址：写在网站前面的账号密码不留；带着存过的密码就去掉参数，路径里也有就只留网站。
func (m *Mask) Bare(address string) string {
	if u, err := url.Parse(address); err == nil && u.User != nil {
		u.User = nil
		address = u.String()
	}
	if m.HideURL(address) == address {
		return address
	}
	u, err := url.Parse(address)
	if err != nil {
		return ""
	}
	u.RawQuery, u.Fragment, u.RawFragment = "", "", ""
	if text := u.String(); m.HideURL(text) != text {
		u.Path, u.RawPath = "/", ""
	}
	return u.String()
}

// 编号、文件位置、公司名不是网页给的，AI 要原样用。
var ours = []string{"ref", "path", "downloaded", "company", "companies"}

// HideAll 遮整份返回内容，哪一层的文字都遮。
func (m *Mask) HideAll(value any) any {
	switch v := value.(type) {
	case string:
		return m.Hide(v)
	case []any:
		for i := range v {
			v[i] = m.HideAll(v[i])
		}
	case []string:
		for i := range v {
			v[i] = m.Hide(v[i])
		}
	case []map[string]any:
		for i := range v {
			m.HideAll(v[i])
		}
	case Reply:
		m.HideAll(map[string]any(v))
	case map[string]any:
		for key := range v {
			if !slices.Contains(ours, key) {
				v[key] = m.HideAll(v[key])
			}
		}
	}
	return value
}
