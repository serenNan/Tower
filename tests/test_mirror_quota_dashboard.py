import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.hub.dispatch.mirror_quota_roles as roles
from tower_plugins.quota import mirror_quota_page as page, mirror_quota_usage_view as view
from tower_plugins.quota import mirror_pool_forecast as forecast, mirror_quota_dashboard as dashboard


def account(name, used, reset=100000):
    return dict(name=name, used=used, reset_at=reset, available=True, plan='pro')


class PoolTest(unittest.TestCase):
    def test_partial_pool(self):
        accounts = [account('first', 30), account('second', 20), account('unknown', None),
                    dict(account('off', 1), available=False), account('bad', -1)]
        result = forecast.summary({'data': {'accounts': accounts}}, 10000)
        self.assertEqual((result['used'], result['count'], result['total']), (25, 2, 5))
        self.assertIn('1.5', result['balance'])
        self.assertIsNone(forecast.summary({'data': {'accounts': accounts[2:]}}, 10000)['used'])

    def test_forecast_and_resets(self):
        data = {}
        for index in range(7):
            data['accounts'] = [account('one', 20 + index * 5), account('two', 20, 110000)]
            forecast.record(data, data, 10000 + index * 600)
        self.assertIn('提前', forecast.summary({'data': data}, 13600)['prediction'])
        self.assertNotIn('提前', forecast.summary({'data': data, 'stale': True}, 13600)['prediction'])
        previous = data
        data = {'accounts': [account('one', 50, 200000), account('two', 20, 110000)]}
        forecast.record(data, previous, 14200)
        self.assertEqual(len(data['samples']), 1)

    def test_slow_usage_reaches_iso_reset(self):
        data = {}
        for index in range(7):
            data['accounts'] = [account('one', 20 + index, '2026-12-18T02:00:00Z')]
            forecast.record(data, data, 1797552000 + index * 600)
        self.assertIn('可撑到首次重置', forecast.summary({'data': data}, 1797555600)['prediction'])
        card, details = dashboard._pool_card({'data': data}, 1797555600).split('<section')
        self.assertIn('可撑到首次重置', card)
        self.assertNotIn('等权估算', card)
        self.assertIn('等权估算', details)

    def test_counter_drop_and_bound(self):
        data = {'accounts': [account('one', 40, 900000)]}
        for index in range(200):
            forecast.record(data, data, 10000 + index * 600)
        self.assertLessEqual(len(data['samples']), 145)
        data['accounts'][0]['used'] = 2
        forecast.record(data, data, 130000)
        self.assertEqual(len(data['samples']), 1)


class DashboardTest(unittest.TestCase):
    def test_default_range_uses_only_latest_data_day(self):
        rows = [dict(a='codex', day=day, sid=day, t=[120, 0, 0, 0], c=1, m={}, last=0)
                for day in ('2026-12-10', '2026-12-11')]
        with patch.object(view.sd, 'load', return_value=(rows, 100)), patch.object(view.sd, 'missing', return_value=[]), \
                patch.object(page.mirror_quota, 'line', return_value=''), patch.object(page, 'quota_summary', return_value={}):
            for overview in [page.fragment(), page.feed()['html'], page.feed(rng='invalid')['html']]:
                self.assertIn('data-range="latest" aria-pressed="true"', overview)
                self.assertNotIn('class="qd-day"', overview)
                self.assertNotIn('日均 Token', overview)
                self.assertIn('<span>消耗会话</span><b>1</b>', overview)
                self.assertIn('data-session="2026-12-11"', overview)
                self.assertNotIn('data-session="2026-12-10"', overview)
                self.assertNotIn('0 个会话未计价', overview)
                self.assertNotIn('12/11 — 12/11', overview)
            ranking = page.feed('use')['html']
            self.assertIn('data-r="latest" aria-pressed="true"', ranking)
            self.assertNotIn('从高到低', ranking)
            self.assertNotIn('data-k="2026-12-10"', ranking)
            self.assertIn('data-k="2026-12-11"', ranking)
            self.assertIn('data-k="2026-12-10"', page.feed('use', '7d')['html'])

    def test_latest_top_sessions_merge_and_rank_by_tokens_not_cost(self):
        rows = [dict(a='codex', day='2026-12-17', sid=str(index), t=[index, 0, 0, 0], c=7-index, m=[], last=0)
                for index in range(1, 7)]
        rows.append(dict(rows[0], a='claude', t=[0, 0, 0, 8]))
        names = {'1': dict(label='<test>', hub='work', key='line')}
        with patch.object(view.sd, 'load', return_value=(rows, 100)), patch.object(view.su, 'names', return_value=names):
            latest = dashboard.trend('latest')
            self.assertIn('<span>消耗会话</span><b>6</b>', latest)
            self.assertEqual(latest.count('data-session='), 5)
            self.assertNotIn('data-session="2"', latest)
            self.assertLess(latest.index('data-session="1"'), latest.index('data-session="6"'))
            self.assertIn('&lt;test&gt;', latest)
            self.assertNotIn('<test>', latest)
            week = dashboard.trend('7d')
            self.assertIn('日均 Token', week)
            self.assertEqual(week.count('class="qd-day"'), 7)
            self.assertNotIn('data-session=', week)

    def test_pool_panel_is_outside_equal_height_cards(self):
        from tower_plugins.quota import mirror_quota_dashboard_css as styles
        self.assertNotIn('.qd-grid .qd-card{min-height:100%}', styles.CSS)
        rendered = dashboard.cards({'pool': {'data': {'accounts': [account('account-one', 12)]}}}, 1000)
        summary, rest = rendered.split('aria-controls="qd-accounts"')
        card, panel = rest.split('</article>', 1)
        self.assertIn('已计入 1/1', card)
        self.assertNotIn('连续读数', card)
        self.assertIn('连续读数', panel)
        self.assertNotIn('account-one', card)
        self.assertIn('id="qd-accounts" hidden', panel)
        self.assertIn('account-one', panel)
        self.assertEqual(summary.count('<article'), 2)

    def test_small_phone_shortens_the_refresh_button(self):
        """320 宽的手机上「立即刷新」四个字会把顶栏挤成两行，压住下面的内容。"""
        from tower_plugins.quota import mirror_quota_dashboard_css as styles
        self.assertIn('@media(max-width:350px){.qp .qrf{font-size:0}.qp .qrf:after{content:"刷新";font-size:var(--fz-s)}}', styles.CSS)

    def test_rank_columns_and_cost_bars_survive_token_order(self):
        rows = [dict(a='codex', day='2026-12-17', sid=str(index), t=[100 + index, 0, 0, 0],
                     c=8 - index, m={}, last=0) for index in range(8)]
        with patch.object(view.sd, 'load', return_value=(rows, 100)), patch.object(view.sd, 'missing', return_value=[]):
            ranked = view.ranking('7d', order='tokens')
        for label in ['会话明细', '分类', '会话名称', '主力 Agent', 'Token ↓', '缓存命中', '估算费用', '占比']:
            self.assertIn(label, ranked)
        self.assertEqual(ranked.count('class="ur more"'), 1)
        self.assertIn('class="u-cost-bar" style="width:12.5%"', ranked.split('</summary>')[0])
        self.assertNotIn('class="ub"', ranked.split('</summary>')[0])

    def test_ds_uses_credit_total_not_average_and_separates_pools(self):
        buddy = dict(remaining=700, total=1000, used=300, stale=True, accounts=[
            dict(provider='workbuddy', remaining=600, total=900),
            dict(provider='workbuddy-ai', remaining=100, total=100)])
        rendered = dashboard.cards({'workbuddy': buddy}, 1000)
        for text in ['30%', '国内余 600', '国际余 100', '旧数据', '700 / 1,000']:
            self.assertIn(text, rendered)
        self.assertNotIn('0 个号', dashboard.cards({'workbuddy': {}}, 1000))

    def test_ring_and_escape(self):
        snap = {'claude': {'seven': 79, 'seven_at': 86400},
                'pool': {'data': {'accounts': [account('<script>', 30)]}}}
        rendered = dashboard.cards(snap, 1000)
        self.assertIn('79%', rendered)
        self.assertNotIn('时间已过', rendered)
        self.assertNotIn('彩环为', rendered)
        self.assertIn('<path d="M60 2v16"', rendered)
        self.assertNotIn('<script>', rendered)
        self.assertIn('&lt;script&gt;', rendered)

    def test_only_partial_reads_and_warnings_stay_visible(self):
        buddy = dict(remaining=20, total=40, accounts=[dict(provider='workbuddy', remaining=20)])
        self.assertNotIn('读到 1', dashboard._buddy_card(buddy, {'total': 1}))
        self.assertIn('1 / 2', dashboard._buddy_card(buddy, {'total': 2}))
        out = {'total': 6, 'domestic': {'lapsed': 5}, 'intl': {'lapsed': 0}}
        self.assertIn('算 1 个号，5 个掉登录', dashboard._buddy_card(buddy, out))
        self.assertIn('1 / 7 个号额度，5 个掉登录', dashboard._buddy_card(buddy, {**out, 'total': 7}))  # 还有登着却没读到的
        gone = dashboard._buddy_card({**buddy, 'stale': True}, {**out, 'total': 5})  # 全掉了：旧积分不再摆着
        self.assertIn('5 个号都掉登录', gone)
        self.assertNotIn('20 / 40', gone)
        missing = dashboard._buddy_card({}, {})
        self.assertIn('暂未读到积分', missing)
        self.assertNotIn('国内余 未知', missing)
        self.assertNotIn('余额未知', missing)
        card = dashboard._pool_card({'stale': True, 'data': {'accounts': [account('one', 15)]}}, 1000)
        self.assertIn('旧数据', card.split('<section')[0])

    def test_trend_and_filter_before_ranking(self):
        rows = [dict(a=agent, day='2026-12-17', sid=name, t=[tokens, 0, 0, 0], c=cost, m={}, last=0)
                for agent, name, tokens, cost in [('claude', 'aaa', 150, 1), ('codex', 'bbb', 50, 2)]]
        with patch.object(view.sd, 'load', return_value=(rows, 100)), patch.object(view.sd, 'missing', return_value=[]):
            self.assertIn('200', dashboard.trend('7d'))
            ranked = view.ranking('7d', order='tokens')
            self.assertLess(ranked.index('data-k="aaa"'), ranked.index('data-k="bbb"'))
            filtered = view.ranking('7d', agent='claude')
            self.assertNotIn('data-k="bbb"', filtered)
            self.assertIn('data-k="aaa"', filtered)

    def test_hub_cost_split_before_limit_and_filter(self):
        rows = [dict(a='codex', day='2026-12-17', sid=name, t=[100, 0, 0, 0], c=cost, m={}, last=0)
                for name, cost in [('aaa', 6), ('bbb', 3), ('ccc', 1)]]
        names = {name: dict(label=name, hub=hub, key=name) for name, hub in [('aaa', 'personal'), ('bbb', 'work')]}
        with patch.object(view.sd, 'load', return_value=(rows, 100)), patch.object(view.su, 'names', return_value=names), \
                patch.object(view, 'LIMIT', 1), patch.object(view.sd, 'missing', return_value=[]):
            for group in ('line', 'session'):
                ranked = page.usage('latest', group, 'codex', hub='work')
                for text in ['个人 60.0%', '工作 30.0%', '未分类 10.0%', 'data-hub="work" aria-pressed="true"',
                             'data-k="bbb"', '<span>估算费用</span><b>$3.00</b>', '1 个会话']:
                    self.assertIn(text, ranked)
                self.assertNotIn('data-k="aaa"', ranked)
            self.assertIn('data-k="aaa"', view.ranking(hub='invalid'))
            rows[:] = [dict(rows[0], c=0)]
            empty = view.ranking(hub='work')
            self.assertIn('暂无可计价消耗', empty)
            self.assertIn('data-hub="all"', empty)
            self.assertIn('工作暂无消耗', empty)

    def test_fractional_dollars_fill_the_whole_comparison_bar(self):
        items = [dict(hub='personal', c=.20), dict(hub='work', c=.30)]
        rendered = view.layout.comparison(items, view.HUB, 'all', view.usd)
        self.assertIn('class="uh-personal" style="width:40.000000%"', rendered)
        self.assertIn('class="uh-work" style="width:60.000000%"', rendered)
        empty = view.layout.comparison([], view.HUB, 'all', view.usd)
        self.assertEqual(empty.count('style="width:0.000000%"'), 2)

    def test_pool_badge_separate_from_official(self):
        with patch.object(page.mirror_quota, 'snapshot', return_value={'pool': {'data': {'accounts': [account('abc', 30)]}}}):
            summary = page.quota_summary(1000)
        badge, _ = roles._quota_info({'kind': 'codex', 'model': 'pool:gpt'}, summary)
        self.assertIn('70%', badge)
        self.assertIn('dr-expand', roles.card(summary))

    def test_pool_disabled_renders_stopped_card_and_summary(self):
        rendered = dashboard.cards({'pool': {'disabled': True}}, 1000)
        self.assertIn('Codex 号池', rendered)
        self.assertIn('已停用', rendered)
        self.assertIn('TOWER_CODEX_POOL_SSH=off', rendered)
        self.assertNotIn('aria-controls="qd-accounts"', rendered)
        with patch.object(page.mirror_quota, 'snapshot', return_value={'pool': {'disabled': True}}):
            summary = page.quota_summary(1000)
        self.assertEqual(summary['codex_pool']['text'], '已停用')
