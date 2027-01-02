"""「在等你」条目的两个纯判定（并进 mirror_ui_awbtn 的 JS，供按钮和卡片头共用）：
awNoAction：这条不用你拍（「无」「无需操作」「无需你操作」开头）；
awRecIndex：编号行里写了「建议 X」「推荐 X」「（推荐）」「我的建议是 X」并能对上某个选项，返回该选项下标，否则 -1（不猜第一个）。"""

REC_JS = r"""
var AW_MARK=/[（(](?:我的)?(?:建议|推荐)[）)]|\s(?:建议|推荐)$/,AW_MARKS=/[（(](?:我的)?(?:建议|推荐)[^）)]{0,8}[）)]/g,AW_TAIL=/\s*[（(](?:我的)?(?:建议|推荐)[^）)]+[）)]\s*$/;
var AW_NONE=/^(?:无需(?:你)?操作|无(?![一-龥A-Za-z0-9]))/,AW_WORD=/[一-龥A-Za-z0-9]/;
function awStrip(x){return x.replace(/^\s*(?:[1-9]\d*[.、）)]|[①-⑨])\s*/,"")}
// 选项末尾粘着的「（建议 X）」是对别的选项的推荐说明（按「还是」「／」切时会粘在末项上），不属于这个选项：显示和发送都去掉
function awUnmark(x){return x.replace(AW_TAIL,"")}
function awNoAction(text){return AW_NONE.test(awStrip(text))}
function awKeyOf(os,labs,i){return labs[i].k||(/^[A-D]$/.test(os[i])?os[i]:"")}
// 推荐说法：选项自己带「（建议）」→ 直接认；否则找「建议/推荐/我的建议是」后面跟的字母或选项原文（后面不能紧接汉字，免得「建议做完再说」误认成「做」）
function awRecIndex(text,os,labs){var i,re=/(?:我的建议是|我建议|建议|推荐)\s*(?:选择|选)?\s*[:：]?\s*[「“"'（(]?/g,m;
for(i=0;i<os.length;i++)if(AW_MARK.test(os[i]))return i;
while((m=re.exec(text))){var rest=text.slice(m.index+m[0].length),lm=/^([A-D])(?![A-Za-z0-9])/.exec(rest),best=-1,len=0;
if(lm)for(i=0;i<os.length;i++)if(awKeyOf(os,labs,i)===lm[1])return i;
for(i=0;i<os.length;i++){var core=labs[i].text.replace(AW_MARKS,"").split(/[，,；;]/)[0].replace(/\s+/g," ").trim();  // 「甲／乙，建议 乙」按「／」切会把后半句粘在末项上，取逗号前
if(!core||/^[A-D]\.$/.test(core)||core.length<=len||rest.indexOf(core)!==0||AW_WORD.test(rest.charAt(core.length)||" "))continue;best=i;len=core.length}
if(best>=0)return best}
return -1}
"""
