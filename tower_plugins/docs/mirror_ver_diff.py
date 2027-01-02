"""mirror_ver_diff.py — 改动对比的纯计算（JS 源码，拼进 mirror_ver_js；tests 用 node 单测）。全部只吃字符串和数组，不碰页面：
dvPairs(a,b)：两串 key -> 对得上的下标对 [[i,j]…]（最长公共子序列，先掐掉相同的头尾）；太大算不动返回 null。
dvWords(a,b)：两段文字 -> {ins:[[起,止]…] 新文里新加的范围, del:[{at 插在新文哪个位置, text}…]}；空白不算改动；差太多就整段换，不拆得零零碎碎。
dvBlocks(A,B)：两版的段落 [{k 种类, t 文字}] -> [{op:"=" 没动 | "~" 改了 | "-" 删了 | "+" 加了, i 旧下标, j 新下标}…]，按阅读顺序。"""

JS = r"""
var dvSeg=typeof Intl!=="undefined"&&Intl.Segmenter?new Intl.Segmenter("zh",{granularity:"word"}):null;
function dvKey(s){return s.replace(/\s+/g,"")}
function dvToks(s){var o=[];if(dvSeg){for(var x of dvSeg.segment(s))if(/\S/.test(x.segment))o.push({t:x.segment,s:x.index,e:x.index+x.segment.length});return o}
var r=/[A-Za-z0-9_]+|[^\s]/g,m;while(m=r.exec(s))o.push({t:m[0],s:m.index,e:m.index+m[0].length});return o}
function dvPairs(a,b){var n=a.length,m=b.length,p=0,q=0,o=[],i,j;while(p<n&&p<m&&a[p]===b[p]){o.push([p,p]);p++}while(q<n-p&&q<m-p&&a[n-1-q]===b[m-1-q])q++;
var N=n-p-q,M=m-p-q;if(N*M>6e6||N>65000||M>65000)return null;
if(N&&M){var W=M+1,L=new Uint16Array((N+1)*W);for(i=N-1;i>=0;i--)for(j=M-1;j>=0;j--)L[i*W+j]=a[p+i]===b[p+j]?L[(i+1)*W+j+1]+1:Math.max(L[(i+1)*W+j],L[i*W+j+1]);
i=j=0;while(i<N&&j<M){if(a[p+i]===b[p+j]){o.push([p+i,p+j]);i++;j++}else if(L[(i+1)*W+j]>=L[i*W+j+1])i++;else j++}}
for(i=q;i>0;i--)o.push([n-i,m-i]);return o}
function dvWords(a,b){var whole={ins:b.trim()?[[0,b.length]]:[],del:a.trim()?[{at:0,text:a}]:[]},x=dvToks(a),y=dvToks(b);if(!x.length||!y.length)return whole;
var ps=dvPairs(x.map(function(t){return t.t}),y.map(function(t){return t.t}));if(!ps)return whole;
var same=ps.reduce(function(s,p){return s+x[p[0]].t.length},0);if(same<Math.min(dvKey(a).length,dvKey(b).length)*.3)return whole;
var runs=[];ps.forEach(function(p){var r=runs[runs.length-1];if(r&&p[0]===r.i+r.n&&p[1]===r.j+r.n)r.n++;else runs.push({i:p[0],j:p[1],n:1})});
runs=runs.filter(function(r,k){if(k===0&&r.i===0&&r.j===0||k===runs.length-1&&r.i+r.n===x.length&&r.j+r.n===y.length)return true;  // 夹在两处改动中间的一个标点、一个字：并进去，免得一句话碎成七八块
return x.slice(r.i,r.i+r.n).reduce(function(s,t){return s+t.t.length},0)>1});
var o={ins:[],del:[]},i=0,j=0;runs.concat([{i:x.length,j:y.length,n:0}]).forEach(function(r){
if(r.i>i)o.del.push(r.j>j?{at:y[j].s,text:a.slice(x[i].s,x[r.i-1].e)}:  // 光删没加：连着旁边的空白、换行一起划，免得和邻居粘在一起
j<y.length?{at:y[j].s,text:a.slice(x[i].s,x[r.i].s)}:{at:y[j-1].e,text:a.slice(x[i-1].e,x[r.i-1].e)});if(r.j>j)o.ins.push([y[j].s,y[r.j-1].e]);i=r.i+r.n;j=r.j+r.n});return o}
function dvSim(a,b){var m={},n=0,A=dvToks(a),B=dvToks(b),la=0,lb=0;A.forEach(function(t){la+=t.t.length;m["$"+t.t]=(m["$"+t.t]||0)+1});B.forEach(function(t){lb+=t.t.length;if(m["$"+t.t]>0){m["$"+t.t]--;n+=t.t.length}});return la+lb?2*n/(la+lb):0}
// 表格一行里新旧各格怎么配：格数一样就按位置，不一样（加了列、删了列）才按内容对
function dvCells(a,b){if(a.length===b.length)return b.map(function(_,i){return{op:"~",i:i,j:i}});var c=function(t){return{k:"",t:t}};return dvBlocks(a.map(c),b.map(c))||[]}
function dvBlocks(A,B){var ps=dvPairs(A.map(function(x){return dvKey(x.t)}),B.map(function(x){return dvKey(x.t)}));if(!ps)return null;var o=[],i=0,j=0;
function gap(i1,j1){var n=i1-i,m=j1-j,r,c,S=[],G=[];
if(n&&m&&n*m<=4000){for(r=n;r>=0;r--){S[r]=[];G[r]=[];for(c=m;c>=0;c--){if(r===n||c===m){S[r][c]=0;continue}var s=A[i+r].k===B[j+c].k?dvSim(A[i+r].t,B[j+c].t):0;if(s<.35)s=0;
var hit=s?s+S[r+1][c+1]:-1,best=Math.max(hit,S[r+1][c],S[r][c+1]);S[r][c]=best;G[r][c]=best===hit?"~":best===S[r+1][c]?"-":"+"}}}
r=c=0;while(r<n||c<m){var g=r<n&&c<m?(G[r]?G[r][c]:"-"):r<n?"-":"+";if(g==="~"){o.push({op:"~",i:i+r,j:j+c});r++;c++}else if(g==="-")o.push({op:"-",i:i+r++});else o.push({op:"+",j:j+c++})}}
ps.concat([[A.length,B.length]]).forEach(function(p){gap(p[0],p[1]);if(p[0]<A.length)o.push({op:"=",i:p[0],j:p[1]});i=p[0]+1;j=p[1]+1});
return o.reduce(function(r,x,n){var l=r[r.length-1],y=o[n-2],z=o[n+1];  // 就一段换成另一段（前后没有别的增删）：算改了一处，不算删一处又加一处
if(x.op==="+"&&l&&l.op==="-"&&!(y&&y.op==="-")&&!(z&&/[-+]/.test(z.op))&&A[l.i].k===B[x.j].k)r[r.length-1]={op:"~",i:l.i,j:x.j};else r.push(x);return r},[])}
"""
