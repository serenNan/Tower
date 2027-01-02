package browser

import (
	"context"
	"slices"
	"strings"
	"time"
)

// companyList 是能选的公司；过一分钟才在后台再问一次。
func (b *Browser) companyList() []string {
	b.mu.Lock()
	defer b.mu.Unlock()
	if time.Since(b.asked) > time.Minute {
		b.asked = time.Now()
		go func() {
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			if b.loadCompanies(ctx) {
				b.Render()
			}
		}()
	}
	return slices.Clone(b.companies)
}

// loadCompanies 问 Tower 要公司清单，问不到就用账号文件里的；返回有没有变。
func (b *Browser) loadCompanies(ctx context.Context) bool {
	names := b.tenants(ctx)
	if len(names) == 0 {
		accounts, _ := ReadAccounts(b.store.Accounts())
		for _, a := range accounts {
			names = append(names, a.Company)
		}
	}
	names = append(names, b.store.owners()...)
	for name := range b.Profiles.Profiles {
		names = append(names, name)
	}
	names = slices.DeleteFunc(names, func(n string) bool { return strings.TrimSpace(n) == "" })
	slices.Sort(names)
	names = slices.Compact(names)
	b.mu.Lock()
	defer b.mu.Unlock()
	same := slices.Equal(names, b.companies)
	b.companies = names
	return !same
}
