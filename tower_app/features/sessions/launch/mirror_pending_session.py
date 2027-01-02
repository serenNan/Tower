"""无 SID 的会话页占位数据；不调用任何 transcript/审批/投递读取。"""
import html

import tower_app.features.sessions.ai as ai


def data(api, pane, groups=(), token=''):
    color, label = api.mirror_list.indicator(pane)
    return dict(msgs=None, order=[], history_rev='', identity_pending=True,
                status=pane['status'], color=color, dot_label=label, todo=None, chg=None,
                send_supported=False, can_send=False, can_stop=False, can_attach=False,
                send_reason=ai.no_sid(pane), send_mode='', status_line=None, reminders={'items': [], 'tok': '0'},
                bgrun=None, bgfoot=None, appr=None, can_approve=False, side='', act=None,
                subs=api._subs(pane,None), ring=None, git=None, tok=token, mat='', matdot=False, goals='',
                hasdoc=False, docbody='', docs=[], arts=[], crons=[], codex='',
                park={'pane': pane['id'], 'eligible': False, 'status': 'broken',
                      'reason': '会话 ID 未就绪，记录还在生成，现在不能停放'},
                sessions=[dict(id=p['id'],color=p['color'],status=p['status'],hub=p.get('hub','work'))
                          for _,ps in groups for p in ps])


def feed(api, pane, groups, part=None, embed=False, since=None, nonav=False):
    token = api.mirror_wait.token(pane, api.mirror_wait.statuses(api.sessions))
    out = data(api,pane,groups,token)
    out['side'] = api.mirror_list.side(groups,pane['id'],api.mirror_pins.load())
    out['panes'] = api.mirror_list.panes(groups)
    out = api.delta.pack(pane['id'],out,None if part else since)
    if part:
        out.update(main=api._chat(pane,part,out),pid=pane['id'],
                   sw=api.mirror_list.sw(pane, api._sw_title(pane)),
                   nav='' if (embed or nonav) else api.mirror_nav.head('/s','/s'),bodyclass='emb' if embed else '')
    return out
