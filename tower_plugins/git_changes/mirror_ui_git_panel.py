"""mirror_ui_git_panel.py — 会话页 Git 面板的装配入口。两层：
右栏导航（只放列表：改动三组 / 历史）→ 中栏工作台（文件 diff / 提交详情）；
手机和窄屏是同一套状态逐级进入：聊天 → 全屏 Git 页 → 文件或提交，‹ 逐级退回。只读，没有任何写操作。

各部分：mirror_ui_git_state（状态与取数）、_nav（身份头与改动列表）、_hist（提交历史）、
_work（工作台与事件）、_css（样式）。数据来自 /s/<pane>/gitchanges 与 /s/<pane>/gitlog。"""
from tower_plugins.git_changes.mirror_ui_git_css import CSS as _BASE_CSS
from tower_plugins.git_changes.mirror_ui_git_explain import EXPLAIN_CSS, EXPLAIN_JS
from tower_plugins.git_changes.mirror_ui_git_hist import HIST_JS
from tower_plugins.git_changes.mirror_ui_git_nav import NAV_JS
from tower_plugins.git_changes.mirror_ui_git_state import STATE_JS
from tower_plugins.git_changes.mirror_ui_git_work import WORK_JS

PANEL_CSS = _BASE_CSS + EXPLAIN_CSS
PANEL_JS = STATE_JS + EXPLAIN_JS + NAV_JS + HIST_JS + WORK_JS

# 无转录单列提示；目录已删除但仍有可选树时保留右栏切换器。
PANEL_JS += r"""
(function(){var changes=tgChanges,railHtml=tgRailHtml;tgChanges=function(){
  var d=tgData();
  if(d&&d.error_code==="no_transcript")return '<div class="tg-em">会话还没有转录，暂时看不到工作目录</div>';
  return changes();
};tgRailHtml=function(){
  var d=tgData();
  if(d&&d.error_code==="path_missing"&&d.worktree&&(d.worktree.options||[]).length)return tgPanelHtml();
  return railHtml();
}})();
"""
