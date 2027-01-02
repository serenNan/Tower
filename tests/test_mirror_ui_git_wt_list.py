"""工作树下拉的显示：分支名全写不收缩、目录只写有区分度的末段、排序（当前 → 本会话涉及 → 其余按名字）、
游离 / 失效的树殿后置灰且失效的不可选。"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests.test_mirror_ui_git_panel import run_js
from tower_plugins.git_changes import mirror_ui_git_css as css

import tower_plugins.task_list.mirror_goal_card as goal_card

M = "/r/repo"
OPTS = ('[{path:"%s",branch:"main",main:true,label:"repo"},'
        '{path:"%s/.claude/worktrees/zeta",branch:"worktree-zeta",main:false,label:"zeta"},'
        '{path:"%s/.claude/worktrees/alpha",branch:"feat/alpha",main:false,label:"alpha"},'
        '{path:"%s/.claude/worktrees/mid",branch:"feat/mid",main:false,label:"mid"},'
        '{path:"/x/codex/9a/repo",branch:"",main:false,label:"repo",detached:true,head:"abc1234"},'
        '{path:"/x/gone",branch:"",main:false,label:"gone",detached:true,prunable:true,head:"dead000"}]') % (M, M, M, M)


def wtb(selected=M, involved="[]", extra=""):
    return ('{selected:"%s",source:"cwd",branch:"main",main:true,involved:%s,%s options:%s}'
            % (selected, involved, extra, OPTS))


def open_rows(block):
    """打开下拉，返回按顺序的 [(class, 分支文本, 目录文本, 是否可点)] 与分组标题。"""
    out = run_js("""
gchg({git:git()});await answer("/gitchanges",200,listing({worktree:%s,unstaged:files(1)}));
TG.adv=TG.wto=true;rail();
out.h=RAILHTML""" % block)
    h = out["h"]
    rows = []
    for _, attrs, body in re.findall(r"<(button|div)\b([^>]*)>(.*?)</\1>", h):
        m = re.search(r'class="(tg-wtsel[^"]*)"', attrs)
        if m:
            rows.append((m.group(1), re.findall(r'tg-wtsel-b">([^<]*)', body),
                         re.findall(r'tg-wtsel-d">([^<]*)', body), "data-tgwtsel" in attrs))
    return h, rows


class WtListTest(unittest.TestCase):
    def test_dir_shows_distinguishing_tail_and_full_path_in_title(self):
        h, rows = open_rows(wtb())
        dirs = [r[2][0] for r in rows[1:]]  # 第 0 行是「跟随会话」
        self.assertIn("主树", dirs)
        self.assertIn("alpha", dirs)
        self.assertIn("9a/repo", dirs)  # 仓库外：末两段
        self.assertNotIn(".claude", "".join(dirs))
        self.assertIn('title="%s/.claude/worktrees/alpha（feat/alpha）"' % M, h)

    def test_branch_is_never_shrunk_or_ellipsized(self):
        m = re.search(r"\.tg-wtsel-b\{([^}]*)\}", css.CSS).group(1)
        self.assertIn("flex:0 0 auto", m)
        self.assertNotIn("ellipsis", m)
        self.assertNotIn("nowrap", m)

    def test_order_current_then_involved_then_by_name(self):
        _, rows = open_rows(wtb(selected=M, involved='["%s/.claude/worktrees/zeta"]' % M))
        names = [r[2][0] for r in rows[1:] if "is-dim" not in r[0] and "is-off" not in r[0]]
        self.assertEqual(names, ["主树", "zeta", "alpha", "mid"])

    def test_detached_and_prunable_go_last_dimmed_with_headers(self):
        h, rows = open_rows(wtb())
        classes = [r[0] for r in rows[1:]]
        self.assertIn("is-dim", classes[-2])
        self.assertIn("is-off", classes[-1])
        self.assertIn("游离 HEAD", h)
        self.assertIn("已失效", h)
        self.assertLess(h.index("游离 HEAD"), h.index("已失效"))
        self.assertIn("游离 @abc1234", h)

    def test_prunable_row_is_not_selectable(self):
        _, rows = open_rows(wtb())
        off = [r for r in rows if "is-off" in r[0]]
        self.assertEqual(len(off), 1)
        self.assertFalse(off[0][3], "失效的树不能带 data-tgwtsel")
        self.assertEqual(sum(1 for r in rows if r[3]), 1 + 5)  # 自动 + 5 棵可选

    def test_involved_row_has_hint_tag(self):
        h, _ = open_rows(wtb(involved='["%s/.claude/worktrees/zeta"]' % M))
        self.assertIn("本会话", h)

    def test_open_dropdown_is_not_clipped_by_section_body(self):
        """分区正文 overflow:auto 会裁掉下拉：含下拉的分区须放出裁切并浮在其它分区之上。"""
        from tower_app.features.web.chat.mirror_ui_railsec import RAILSEC_CSS
        m = re.search(r"\.rsec:has\(\.tg-wtp\)\{([^}]*)\}", RAILSEC_CSS)
        self.assertIsNotNone(m, "缺少「含下拉的分区浮在其它分区之上」的规则")
        self.assertRegex(m.group(1), r"z-index:\s*\d+")
        self.assertIn("overflow:visible", RAILSEC_CSS.split(".rsec:has(.tg-wtp) .rsec-b{")[1].split("}")[0])


if __name__ == "__main__":
    unittest.main()
