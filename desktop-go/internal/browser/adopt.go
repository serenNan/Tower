package browser

import (
	"encoding/json"
	"maps"
	"os"
	"path/filepath"
	"slices"
)

// Favorite 是用户自己加的常用站。
type Favorite struct {
	URL   string `json:"url"`
	Title string `json:"title"`
}

// Old 是原来那个 Tower 记着的：换过来后接着用，网站不用重新登。
type Old struct {
	Spaces    map[string]string `json:"spaces"` // 公司 → 登录空间编号
	Default   string            `json:"-"`      // 没选公司时用的是哪家的
	Accounts  string            `json:"accounts"`
	Favorites []Favorite        `json:"favorites"`
	Asked     bool              `json:"asked"` // 问过要不要从 Chrome 带登录
}

// Adopt 接过原来的登录空间、账号文件和常用站，只做一次。
func (s *Store) Adopt(old Old) error {
	if ask(s, func(d *saved) bool { return d.Adopted }) || len(old.Spaces) == 0 {
		return nil
	}
	return s.change(func(d *saved) {
		maps.Copy(d.Spaces, old.Spaces)
		if id := old.Spaces[old.Default]; id != "" {
			d.Spaces[""] = id
		}
		if d.Accounts == "" {
			d.Accounts = old.Accounts
		}
		for _, f := range old.Favorites {
			if WebURL(f.URL) != nil && !slices.ContainsFunc(d.Favorites, func(have Favorite) bool { return have.URL == f.URL }) {
				d.Favorites = append(d.Favorites, f)
			}
		}
		d.Adopted, d.AskedChrome = true, d.AskedChrome || old.Asked
	})
}

// Adopt 接过原来那个 Tower 的浏览器设置。
func (b *Browser) Adopt(old Old) error {
	old.Default = b.Profiles.Default
	return b.store.Adopt(old)
}

// owners 是有自己登录空间的公司。
func (s *Store) owners() []string {
	return ask(s, func(d *saved) []string {
		names := slices.Collect(maps.Keys(d.Spaces))
		return slices.DeleteFunc(names, func(n string) bool { return n == "" })
	})
}

// Profiles 是公司对应哪个 Chrome 身份，写在用户目录的一个小文件里；没有这个文件就是空的。
type Profiles struct {
	Default  string            `json:"defaultProfile"`
	Profiles map[string]string `json:"profiles"`
}

func ReadProfiles(support string) (p Profiles) {
	if raw, err := os.ReadFile(filepath.Join(support, "TowerProfileHistory", "profiles.json")); err == nil {
		_ = json.Unmarshal(raw, &p)
	}
	return p
}
