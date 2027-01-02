package browser

// accept、refuse：那一行提示的两个按钮，和 Render 里挑哪一句的先后一样。
func (b *Browser) accept(pane string, tab *Tab) {
	b.mu.Lock()
	s, own, form := b.sessions[pane], b.notice, b.forms[tab.ID]
	asking, login := s != nil && s.asking, s != nil && s.login
	if !asking && !login {
		if b.notice = nil; own == nil {
			delete(b.forms, tab.ID)
		}
	}
	b.mu.Unlock()
	switch {
	case asking:
		b.toggleAgent(pane)
	case login:
		b.editLogin(tab, "")
	case own != nil:
		if own.yes != nil {
			go own.yes()
		}
	case form.text != "":
		if g, ok := b.store.Holder(tab.ID); ok {
			go b.submitLogin(g, tab.ID, form.address)
		}
	}
}

func (b *Browser) refuse(pane string, tab *Tab) {
	b.mu.Lock()
	s, own := b.sessions[pane], b.notice
	waiting := s != nil && (s.asking || s.login)
	if !waiting {
		if b.notice = nil; own == nil {
			delete(b.forms, tab.ID)
		}
	}
	b.mu.Unlock()
	if waiting {
		b.dismiss(pane)
	} else if own != nil && own.no != nil {
		own.no()
	}
}

func (b *Browser) dismiss(pane string) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if s := b.sessions[pane]; s != nil {
		s.asking, s.login = false, false
	}
}
