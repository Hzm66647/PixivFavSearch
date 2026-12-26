
let works=[];
// 是否运行在桌面 exe 的 WebView2 里(服务端注入: 1=是, 0=纯浏览器)
// WebView2 无内核内的 window.open 处理, 空窗口会被丢给 Windows →
// 弹出"获取打开此'about'链接的应用"对话框。所以桌面模式一律不走 window.open。
// 桌面模式标志: 由 /env.js 注入(window.PFS_ENV.desktop)。
// 以前是服务端把占位符替换成 '1'/'0' —— 那样 index.html 就不能是纯静态文件了。
const IS_DESKTOP = !!(window.PFS_ENV && window.PFS_ENV.desktop === '1');
// ── 多源 (v1.4.0) ─────────────────────────────────────────────
// currentSource 决定搜索请求带哪个 source, 以及缩略图/跳转走哪个站。
// 存 localStorage: 用户切到 nhentai 后重开应用还在 nhentai, 不用每次重切。
// 白名单同步 SOURCES: 新增来源时这里也要加, 否则刷新后会被重置回 pixiv
let currentSource = (function(){
 try{ var v=localStorage.getItem('pixsrc');
      return (v==='all'||v==='nhentai'||v==='iwara'||v==='pixiv')?v:'pixiv';
 }catch(e){ return 'pixiv'; }
})();
let sourceList = [];   // [{key,label,count,available}]

// 缩略图地址: pixiv 保持旧的 /thumb/<id>; 其他源带来源段。
// 为什么不统一成 /thumb/<source>/<id>: 旧链接、书签、缓存全都指向 /thumb/<id>,
// 改掉会让所有已存页面和外部链接失效。pixiv 那条路一个字都不动。
// ===== 本地媒体库（插件源）前端 =====
// 判定: 不是内置三源就是插件源。这样以后再加插件不用改这里。
// v1.4.1 没有 toast/esc（那是 v2 的函数），这里补两个自用的小工具
function lmToast(msg){
 let t=document.getElementById('lm-toast');
 if(!t){
  t=document.createElement('div'); t.id='lm-toast';
  t.style.cssText='position:fixed;left:50%;bottom:44px;transform:translateX(-50%);background:rgba(0,0,0,.86);color:#fff;padding:10px 18px;border-radius:12px;font-size:var(--fs-base);z-index:10009;opacity:0;transition:opacity .18s;pointer-events:none;white-space:nowrap';
  document.body.appendChild(t);
 }
 t.textContent=msg; t.style.opacity='1';
 clearTimeout(t._tm); t._tm=setTimeout(function(){t.style.opacity='0';},1800);
}
function lmEsc(s){
 return String(s==null?'':s).replace(/[&<>"']/g,function(m){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m];
 });
}
// 长标题截断: 卡片一行放不下那么多字, 超出用省略号(完整内容在 title 属性里悬停可见)
function lmTrim(s,n){
 s=String(s==null?'':s).replace(/\s+/g,' ').trim();
 if(!s) return '';
 return s.length>n ? s.slice(0,n-1)+'…' : s;
}
// 全局不是一个插件源, 它只是"多个源混排"。判定里必须排除, 否则本地库那套
// 筛选条/卡片/打开方式会套到 pixiv/nhentai 的条目上。
function isPluginSource(k){ return !!k && k!=='pixiv' && k!=='nhentai' && k!=='iwara' && k!=='all'; }
function isGlobalView(k){ return k==='all'; }
// 来源角标文字(全局视图每张卡片都标出它是哪家的)
function sourceLabelOf(k){
 const s=(sourceList||[]).find(function(x){return x.key===k;});
 return s? s.label : (k||'');
}
function lmFmtSize(b){
 b=Number(b)||0;
 if(b>=1073741824) return (b/1073741824).toFixed(2)+' GB';
 if(b>=1048576) return (b/1048576).toFixed(1)+' MB';
 if(b>=1024) return (b/1024).toFixed(1)+' KB';
 return b+' B';
}
function lmFmtTime(ts){
 if(!ts) return '';
 const d=new Date(ts*1000);
 const p=n=>String(n).padStart(2,'0');
 return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
}
// 切换来源后刷新筛选条(只在文件型插件源显示)与统计
async function lmRefreshBar(){
 // 筛选条是"本地文件管理"工具(只看 0 字节/大小筛选/重扫/清理), 只对 dirscan 型
 // 插件(本地媒体库)有意义。数据文件型插件(18comic)没有文件大小, 显示出来是 0 B 一排。
 const _row=sourceList.find(s=>s.key===currentSource)||{};
 const on=isPluginSource(currentSource)&&!!_row.dirscan;
 const g=isGlobalView(currentSource);
 // v1.22.11: 原来的常驻悬浮条 .lm-bar 收进搜索框右端的「筛选」按钮了。
 // 这里只管"这个源要不要有筛选按钮": 有就把按钮亮出来, 没有就连面板一起关掉。
 const _fb=document.getElementById('lm-fbtn');
 if(_fb)_fb.style.display=on?'':'none';
 if(!on){ const _pp=document.getElementById('lm-pop'); if(_pp)_pp.classList.remove('on'); }
 // 目录浏览只对本地媒体库有意义; 切到别的源就收起来(否则回来时状态是错的)
 const _dc=document.getElementById('lm-dir');
 if(_dc){
  _dc.style.display=(currentSource==='localmedia')?'':'none';
  if(currentSource!=='localmedia'&&dirMode){ dirMode=false; curDirId=''; _dirData=null; }
  _dc.classList.toggle('on',dirMode&&currentSource==='localmedia');
 }
 // tag-bar 是 pixiv 的收藏标签(值只对 pixiv 的 id 有意义)。全局视图里它会把
 // 其他源整片滤掉 —— 那是静默丢数据, 所以全局时两个条都收起来。
 const tb=document.getElementById('tag-bar');
 if(tb)tb.style.display=(on||g)?'none':'';
 if(!on)return;
 try{
  const d=await fetch('/api/local/stats?pid='+encodeURIComponent(currentSource)).then(r=>r.json());
  const s=d.stats||{};
  const el=document.getElementById('lm-stat');
  if(el)el.textContent=(s.total||0)+' 个 · '+lmFmtSize(s.bytes||0)+' · 壁纸 '+(s.wp||0)+' 个 · 0字节 '+(s.zero||0)+' 个'+(s.scanned_ms!=null?' · '+s.scanned_ms+'ms':'');
  const btn=document.getElementById('lm-trash-btn');
  if(btn){ btn.disabled=!(s.zero>0); btn.innerHTML=svgIco('inbox-x','ico-xs')+'清理 0 字节'+(s.zero?(' ('+s.zero+')'):''); }
  if(d.error){ if(el)el.innerHTML=svgIco('alert','ico-xs')+lmEsc(d.error); }
 }catch(e){}
 lmUpdateFilterBadge();
}
/* ===== 本地媒体库「目录浏览」(v1.20.0) =====
   要解决的问题: 库里 2587 条平铺成一面墙, 想「把某个文件夹里的整批看完」
   完全没办法 —— 只能靠记文件名翻页。
   做法: 同一面墙加一个"按目录"的维度。
     · 顶层显示配置的根目录(telegram / 431960), 每张卡带条数、体积、封面;
     · 点进去 = 只看这一层(直属文件) + 上面列出子目录;
     · 面包屑可以一层层退回去。
   树是后端从**已收录的索引**反推的(见 pix_search_server._lm_tree), 所以
   卡片上的条数 == 点进去真能看到的条数; 没被扫进来的目录不显示, 也不会
   造一个点进去空白的假目录。 */
let dirMode=false;
let curDirId='';
let _dirData=null;
let _dirSeq=0;

function _dirOn(){ return dirMode && currentSource==='localmedia'; }

/* 分页条的唯一开关。renderForPage 用 class show 控制"该不该显示",
   作者视图/目录顶层还要额外用 inline display 压掉 —— 两处各写一遍迟早不一致。 */
function _pgSetHide(hide){
 const pg=document.getElementById('pagination');
 if(pg)pg.style.display=hide?'none':'';
}

function lmToggleDir(){
 if(currentSource!=='localmedia'){
  lmToast('目录浏览只对本地媒体库有意义');
  return;
 }
 dirMode=!dirMode;
 curDirId='';
 if(!dirMode)_dirData=null;
 const chip=document.getElementById('lm-dir');
 if(chip)chip.classList.toggle('on',dirMode);
 currentPage=0;
 saveAppState();
 renderWall();
}
function dirEnter(id){
 curDirId=id||'';
 currentPage=0;
 searchQuery='';
 const sq=document.querySelector('.search-float input'); if(sq)sq.value='';
 saveAppState();
 renderWall();
}
function _dirCard(c){
 const cov=c.cover?('<img src="/thumb/'+encodeURIComponent(c.cover)+'" loading="lazy" decoding="async" onerror="this.remove()">'):'';
 const n=c.count||0, here=c.files||0;
 // 条数说清楚: "12 个文件" 是这一层直属, "含子目录 30" 只在不同时才写
 const detail=(n!==here)?(here+' 个 · 共 '+n+' 个'):(here+' 个文件');
 return '<div class="dir-card" onclick="dirEnter(\''+c.id+'\')" title="'+lmEsc(c.name)+'">'
  +'<div class="dir-cover">'+cov+'<svg class="ico dir-ph"><use href="#i-folder"/></svg></div>'
  +'<div class="dir-meta"><div class="dir-nm">'+lmEsc(c.name)+'</div>'
  +'<div class="dir-ct">'+detail+' · '+lmFmtSize(c.bytes||0)+'</div></div></div>';
}
async function renderDirChrome(){
 const bar=document.getElementById('dir-bar');
 const grid=document.getElementById('dir-grid');
 const wall=document.getElementById('wall');
 if(!bar||!grid)return false;
 const on=_dirOn();
 bar.classList.toggle('on',on);
 grid.classList.toggle('on',on);
 if(!on){
  grid.innerHTML='';
  _pgSetHide(viewMode==='authors');
  return false;
 }
 const seq=++_dirSeq;
 grid.innerHTML='<div class="dir-loading">读取目录…</div>';
 let d=null;
 try{
  d=await fetch('/api/local/tree?dir='+encodeURIComponent(curDirId||'')).then(r=>r.json());
 }catch(e){ d=null; }
 if(seq!==_dirSeq) return true;      // 又点了别的目录, 这次结果丢掉
 if(d&&d.stale && curDirId){         // 目录重扫后没了: 退回顶层, 而不是白屏
  curDirId='';
  renderWall();
  return true;
 }
 _dirData=d||null;
 if(!d||!d.ok){
  grid.innerHTML='<div class="dir-loading">目录读取失败</div>';
  return true;
 }
 // 面包屑: 祖先链 + 当前层(当前层不可点)
 const crumbs=(d.crumbs||[]);
 let ch='';
 ch+='<button class="dir-crumb" onclick="dirEnter(\'\')">全部</button>';
 crumbs.forEach(function(c){
  if(!c.id)return;      // 跳过"全部", 上面已经画了
  ch+='<span class="dir-sep">›</span><button class="dir-crumb" onclick="dirEnter(\''+c.id+'\')">'+lmEsc(c.name)+'</button>';
 });
 if(curDirId){
  ch+='<span class="dir-sep">›</span><span class="dir-cur">'+lmEsc(d.dir.name||'')+'</span>';
 }
 document.getElementById('dir-crumbs').innerHTML=ch;
 const kids=d.children||[];
 grid.innerHTML=kids.length?kids.map(_dirCard).join('')
   :'<div class="dir-loading">这一层没有子文件夹</div>';
 // 顶层没有"本层文件"可言, 直接说清总数
 const sum=document.getElementById('dir-sum');
 if(sum){
  if(!curDirId){
   sum.textContent='共 '+(d.total||0)+' 条已收录 · 点文件夹进入';
  }else{
   const here=d.dir.files||0, all=d.dir.count||0;
   sum.textContent=(here===all)?('本层 '+here+' 个文件'):('本层 '+here+' 个 · 含子目录 '+all+' 个');
  }
 }
 // 顶层: 墙面不放文件(全部平铺还是老样子, 但顶层只显示根目录卡)
 if(!curDirId&&wall) wall.innerHTML='';
 // 分页条: 顶层没有列表可分页; 进了目录再放出来
 _pgSetHide(!curDirId);
 return true;
}
function _dirHitNote(n){
 const sum=document.getElementById('dir-sum');
 if(!sum||!_dirOn()||!curDirId)return;
 // 这一层本来就没有直属文件时不用报"命中 0", 上面那句已经说清楚了
 if(_dirData&&_dirData.dir&&(_dirData.dir.files|0)===0)return;
 const base=sum.textContent.replace(/ · 命中 \d+$/,'');
 sum.textContent=base+' · 命中 '+n;
}

// ===== 本地媒体库筛选面板 (v1.22.11) =====
// 面板本身在 HTML 里是 #lm-pop (原来那条 .lm-bar), 开关只有一个入口:
// 搜索框右端的「筛选」按钮 (#lm-fbtn)。点子元素不关; 点外面 / 按 Esc / 关搜索框关。
function lmPopToggle(e){
 const p=document.getElementById('lm-pop');
 if(!p)return;
 if(e&&e.stopPropagation)e.stopPropagation();
 const show=!p.classList.contains('on');
 p.classList.toggle('on',show);
 const b=document.getElementById('lm-fbtn');
 if(b)b.classList.toggle('on',show);
}
function lmPopClose(){
 const p=document.getElementById('lm-pop');
 if(p)p.classList.remove('on');
 const b=document.getElementById('lm-fbtn');
 if(b)b.classList.remove('on');
}
document.addEventListener('click',function(e){
 const p=document.getElementById('lm-pop');
 if(!p||!p.classList.contains('on'))return;
 if(p.contains(e.target))return;
 const b=document.getElementById('lm-fbtn');
 if(b&&b.contains(e.target))return;
 lmPopClose();
});
document.addEventListener('keydown',function(e){
 if(e.key==='Escape')lmPopClose();
});
// 当前生效的筛选条数 -> 挂在「筛选」按钮上的角标 (0 就不显示)
function lmFilterCount(){
 let n=0;
 const k=document.getElementById('lm-kind'); if(k&&k.value)n++;
 const s=document.getElementById('lm-size'); if(s&&s.value!=='0')n++;
 ['lm-wp','lm-nowall','lm-zero','lm-nobad','lm-dir'].forEach(function(id){
  const e=document.getElementById(id); if(e&&e.classList.contains('on'))n++;
 });
 return n;
}
function lmUpdateFilterBadge(){
 const c=document.getElementById('lm-fcnt');
 if(!c)return;
 const n=lmFilterCount();
 c.textContent=n?String(n):'';
 const p=document.getElementById('lm-pop'), b=document.getElementById('lm-fbtn');
 if(b)b.classList.toggle('on',!!(p&&p.classList.contains('on')));
}
// 类型: 全部 / 只看本地视频 / 只看图片 / 只看其他。
// 底下那个 <select id=lm-kind> 留着当值容器(fetchWorks 读它的 value), 只是隐藏了 ——
// 这样别的读它的地方一条都不用改。
function lmPickKind(k){
 const sel=document.getElementById('lm-kind'); if(sel)sel.value=k;
 ['', 'video', 'image', 'other'].forEach(function(v){
  const el=document.getElementById('lm-k-'+(v||'all'));
  if(el)el.classList.toggle('on',v===k);
 });
 lmApply();
}
function lmToggleBad(){
 const el=document.getElementById('lm-nobad');
 if(!el)return;
 el.classList.toggle('on');
 lmApply();
}
function lmApply(){ currentPage=0; lmUpdateFilterBadge(); renderWall(); }
function lmToggleZero(){
 const el=document.getElementById('lm-zero');
 if(!el)return;
 el.classList.toggle('on');
 lmApply();
}
// 只看壁纸: 只留 Steam 创意工坊壁纸(后端 origin=wallpaper)。
// 和「只看 0 字节」/类型/大小是叠加关系(AND), 不是互斥 —— 用户可能就想找
// "壁纸里那几个 0 字节的坏文件"。
function lmToggleWP(){
 const el=document.getElementById('lm-wp');
 if(!el)return;
 el.classList.toggle('on');
 // 「只看壁纸」和「不看壁纸」是同一枚硬币的两面, 同时开等于空结果 —— 开一个就关另一个
 if(el.classList.contains('on')){
  const nw=document.getElementById('lm-nowall'); if(nw)nw.classList.remove('on');
 }
 lmApply();
}
// 不看壁纸: 排除 Steam 创意工坊来的条目(后端 nowall=1)。和「只看壁纸」互斥。
// 为什么要有它: 「只看视频」照样会把壁纸里的视频算进来(1200+ 条), 想只看自己
// 收藏/下载的视频必须能反过来把壁纸排掉。
function lmToggleNoWall(){
 const el=document.getElementById('lm-nowall');
 if(!el)return;
 el.classList.toggle('on');
 if(el.classList.contains('on')){
  const w=document.getElementById('lm-wp'); if(w)w.classList.remove('on');
 }
 lmApply();
}
async function lmRescan(){
 const el=document.getElementById('lm-stat');
 if(el)el.textContent='扫描中…';
 try{
  const d=await fetch('/api/local/rescan?pid='+encodeURIComponent(currentSource)).then(r=>r.json());
  if(!d.ok){ lmToast('重扫失败: '+(d.error||'')); }
  else { lmToast('已重扫 '+(d.count||0)+' 个文件'); }
 }catch(e){ lmToast('重扫失败'); }
 await loadSources();
 await lmRefreshBar();
 renderWall();
}
// 清理 0 字节: 二次确认 + 只接受服务端下发的一次性 token + 走回收站
async function lmTrash(){
 let pv;
 try{ pv=await fetch('/api/local/trash-preview?pid='+encodeURIComponent(currentSource)).then(r=>r.json()); }
 catch(e){ lmToast('预览失败'); return; }
 if(!pv.ok){ lmToast('预览失败'); return; }
 if(!pv.count){ lmToast('没有 0 字节文件'); return; }
 const msg='将把 '+pv.count+' 个 0 字节文件移入回收站。\n\n'
  +'（只删除大小为 0 的文件，可在回收站还原）\n\n'
  +'前几个：\n'+pv.sample.map(x=>'· '+x).join('\n');
 if(!confirm(msg)) return;
 try{
  const d=await fetch('/api/local/trash',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({pid:currentSource,token:pv.token,all_zero:true})}).then(r=>r.json());
  if(d.ok){ lmToast('已移入回收站 '+d.moved+' 个'); }
  else { lmToast('清理失败: '+(d.error||'')); }
 }catch(e){ lmToast('清理失败'); }
 await loadSources();
 await lmRefreshBar();
 renderWall();
}
// 有外链的插件源(18comic 这类): 封面图服务器抓不到(Cloudflare 对图片也 403),
// 但可以通过 POST /api/plugin/thumbs 预先把图存进缓存。所以统一走 /thumb/<src>/<id>,
// 服务器命中缓存就直接吐本地图, 没命中会 302 回远端 URL 兜底。
function _remoteThumb(w){
 if(!w) return '';
 const k=w.source;
 if(!k || k==='pixiv' || k==='nhentai' || k==='iwara') return '';
 if(!w.url) return '';                       // 本地媒体库: 没有外链, 走本地图
 return '';                                  // 一律走服务器(缓存优先, 未命中 302 远端)
}
function thumbUrl(w){
 if(!w) return '';
 const r=_remoteThumb(w); if(r) return r;
 return (w.source && w.source!=='pixiv') ? '/thumb/'+w.source+'/'+w.id : '/thumb/'+w.id;
}
function viewerUrl(w){
 if(!w) return '';
 const _r=_remoteThumb(w); if(_r) return _r;
 return (w.source && w.source!=='pixiv') ? '/viewer-img/'+w.source+'/'+w.id : '/viewer-img/'+w.id;
}
// 本地媒体库的原始文件流地址(视频/图片直出, 不是缩略图)。
// 只有 localmedia 走这条 —— 别的源的文件不在本地, 没有可流的东西。
// 鉴权靠 pixkey Cookie(首次 ?key= 访问时种下), 所以 src 里不带 key:
// <video> 无法附加自定义 header, 把 key 拼进 URL 等于让它进历史/日志。
function mediaUrl(w){
 if(!w) return '';
 const src=(w.source||'localmedia');
 return '/media/'+src+'/'+encodeURIComponent(String(w.id));
}
// 本地媒体库的扩展名图标表。lmCard / lmThumbFail / 查看器兜底卡三处共用同一个,
// 否则同一个 .rar 在卡片上是 🗜、在查看器里是 📄, 看着像两个不同的东西。
// 线性图标（对应 index.html 里的 sprite）。统一走字符串版本, 因为卡片/表格是 innerHTML 拼的。
function svgIco(id, cls){
  return '<svg class="ico '+(cls||'')+'"><use href="#i-'+id+'"/></svg>';
}
// 本地媒体库按扩展名给图标。以前是 emoji, 换掉的理由: 跨系统字形不一致(Windows 上是彩色
// 方块字, 手机上是另一套), 而且基线对不齐 —— 一列卡片里图标高低不一会看得出来。
const LM_ICON={'.mp4':'film','.mov':'film','.mkv':'film','.webm':'film','.avi':'film','.m4v':'film',
             '.jpg':'image','.jpeg':'image','.png':'image','.webp':'image','.gif':'image','.bmp':'image','.avif':'image',
             '.pdf':'file-text','.zip':'archive','.rar':'archive','.7z':'archive','.txt':'file-text','.log':'file-text',
             '.exe':'cpu','.swf':'play','.url':'link'};
// 插件图标：服务器给的是 emoji（🗂 / 📕 这类），v1.12.0 起全站 emoji 换 SVG，
// 所以这里要翻成 sprite 里的 symbol id。
// 注意：renderPluginsUI 从 v1.12.0 起一直在调 pluginIco()，
// 但这函数当时忘了定义 —— 结果是设置页「数据源」区整块渲染失败，
// 只在 console 里留一条未捕获的 ReferenceError，用户只看到空白。
const PLUGIN_ICO={'\uD83D\uDDC2':'folder-open','\uD83D\uDCD5':'book','\uD83D\uDDBC':'image',
  '\uD83C\uDFAC':'film','\uD83D\uDD16':'bookmark','\u2B50':'star','\uD83C\uDF10':'globe',
  '\uD83D\uDCC1':'folder','\uD83C\uDFA8':'palette','\uD83D\uDDC3':'archive','\uD83D\uDCDA':'book',
  '\uD83C\uDF9E':'film','\uD83D\uDCBF':'image','\u2699':'settings','\uD83D\uDD25':'flame'};
function pluginIco(em){
 if(!em) return 'database';
 return PLUGIN_ICO[String(em).trim()] || 'database';
}
// 取某个扩展名的图标 id, 未收录的给通用文件图标
function lmIcoId(ext){ return LM_ICON[ext] || 'file'; }
// 是不是"能流式播放的视频"
// 注意: 0 字节的文件一律不算 —— 播不了就是播不了, 让 viewer 走"空文件"说明卡。
function isVideoWork(w){
 return !!(w && w.kind==='video' && !w.zero);
}
// 浏览器只靠扩展名就能内嵌显示的纯文本类。上限 512KB:
// 再大的话 /media/ 单次读进内存做编码判定, 手机上会把随存吃满;
// 而且 512KB 以上的 txt 在查看器里也没法读。
const LM_TEXT_EXT={'.txt':1,'.log':1,'.md':1,'.csv':1,'.json':1,'.nfo':1,'.ini':1};
const LM_TEXT_MAX=512*1024;
function isTextWork(w){
 if(!w||w.zero) return false;
 if((w.source||'')!=='localmedia') return false;
 if(!LM_TEXT_EXT[(w.ext||'').toLowerCase()]) return false;
 return !w.size || w.size<=LM_TEXT_MAX;
}

// ===== 视图缩放 (v1.11.0 性能改造) =====
// Ctrl+滚轮 自由缩放, Ctrl+0 复位, Ctrl+= / Ctrl+- 微调。
//
// ★ 为什么改了这一版 (实测数字):
//   一次 html.style.zoom 变更 + 强制回流, 中位数 304ms (125~487ms)。
//   原因是界面上有 45 个可见的 backdrop-filter(侧栏/顶栏/卡片/面板全带毛玻璃),
//   zoom 每动一格就要把它们背后的模糊全部重算。
//   而滚轮一次手势会触发 6~10 个 wheel 事件 —— 旧实现每个事件都同步应用一次,
//   于是 6 × 300ms = 1.8 秒的排队, 这就是"缩放延迟很大"的真身。
//
//   两条对策, 都不改变视觉效果:
//   (1) rAF 合并: wheel 只记目标值, 一帧内最多应用一次。N 格滚轮 → 1 次开销。
//   (2) 卡片的 content-visibility:auto (见 app.css): 屏外的卡不参与
//       排版与重绘。实测 229ms → 61ms —— 这才是主要收益。
//
//   曾经试过但**实测有害**的两条, 已撤掉, 别再捡回来:
//     · 手势期间关掉 backdrop-filter: cv 基线 59ms, 关模糊后 83ms。
//       更慢 —— 切换 class 本身就要把 45 层毛玻璃重绘一遍。
//     · 给小芯片(tag-pill/sb-tip/dd-btn)单独去模糊: A-B-A 是
//       239/249/250, 没有差别, 只是冷启动偏差。
//
// 上限为什么是 1.4 而不是 2:
//   侧栏和顶栏用 position:fixed + transform:translateX(-50%) 居中。
//   zoom 会让固定定位元素的包含块按缩放后的坐标系算, 200% 时实测
//   顶栏 left 变成 -78px、右边界 1662px(视口 1584) —— 左边跑出屏幕、
//   右边滚不到。1.5 还正常但没余量, 所以取 1.4 留一档安全边际。
//
// 下限为什么是 0.8 而不是 0.5:
//   卡片标题(13px×0.8≈10px)再小就读不动了, 缩放失去意义。
//   (v1.11.0 起网格改 auto-fill 自适应, 缩小不会再留大片空白 —— 见 app.css .masonry)
/* 缩放 = 改字号档位, 不是 html{zoom}。
   html{zoom:1.2} 会把 13px 变成 15.6px —— 非整数字号只能靠亚像素抗锯齿,
   实测整屏文字发虚(用户反馈「所有字符都变糊」)。
   改成直接给六档字号 token 赋整数, 字体按整数尺寸光栅化, 放大也不糊。
   三档的倍率只用于显示百分比和找最近档, 真正生效的是下面这张整数表。 */
const ZOOM_MIN=1, ZOOM_MAX=1.3, ZOOM_STEP=0.15, ZOOM_KEY='pfs_zoom';
const FS_TIERS=[
 {z:1.00, xs:10, sm:12, base:13, md:16, lg:20, xl:28},
 {z:1.15, xs:12, sm:14, base:16, md:18, lg:24, xl:32},
 {z:1.30, xs:14, sm:16, base:18, md:22, lg:28, xl:38}
];
let _zoomVal=1, _zoomHudTm=0;

// 手机端禁用: 手机自带双指缩放, 而且 391px 宽缩到 0.8 会直接挤成不可用。
// 用 matchMedia 而不是 IS_DESKTOP 判断 —— 桌面浏览器窗口拉窄到 760px 以下也该算窄屏。
function zoomDisabled(){
 try{ return window.matchMedia('(max-width: 760px)').matches; }catch(e){ return false; }
}

function zoomApply(v, silent){
 // 找最接近的整数档; 越界直接夹到首尾档
 let tier = FS_TIERS[0];
 for(const t of FS_TIERS){
   if(Math.abs(t.z - v) < Math.abs(tier.z - v)) tier = t;
 }
 v = tier.z;
 _zoomVal=v;
 _zoomTarget=v;
 const root=document.documentElement;
 root.style.setProperty('--fs-xs',   tier.xs  +'px');
 root.style.setProperty('--fs-sm',   tier.sm  +'px');
 root.style.setProperty('--fs-base', tier.base+'px');
 root.style.setProperty('--fs-md',   tier.md  +'px');
 root.style.setProperty('--fs-lg',   tier.lg  +'px');
 root.style.setProperty('--fs-xl',   tier.xl  +'px');
 root.removeAttribute('data-pfs-zoom');
 root.style.removeProperty('--pfs-zoom');
 root.style.removeProperty('zoom');
 try{
  if(v===1) localStorage.removeItem(ZOOM_KEY);
  else localStorage.setItem(ZOOM_KEY, String(v));
 }catch(e){}
 if(!silent) zoomHud(v);
 return v;
}

function zoomHud(v){
 const el=document.getElementById('zoom-hud');
 if(!el) return;
 el.textContent=Math.round(v*100)+'%';
 el.classList.add('on');
 clearTimeout(_zoomHudTm);
 _zoomHudTm=setTimeout(function(){ el.classList.remove('on'); }, 900);
}

function zoomInit(){
 // 窄屏直接清掉 —— 用户可能上次在宽屏缩过, 换到窄窗口/手机上必须回到 100%
 if(zoomDisabled()){ zoomApply(1, true); return; }
 let v=1;
 try{ v=parseFloat(localStorage.getItem(ZOOM_KEY)||'1')||1; }catch(e){}
 if(v<ZOOM_MIN||v>ZOOM_MAX) v=1;
 zoomApply(v, true);
}

// ── 缩放手势节流 ────────────────────────────────────────────
// 实测: 一次 Ctrl+滚轮手势会产生 6~10 个 wheel 事件。
// 旧实现每个事件都同步 zoomApply() 一次, 每次 304ms —— 用户滚一下, 主线程
// 就被排了 1.8 秒的队, 后面的滚动/悬停全部卡住, 手感就是"延迟很大"。
//
// 现在: wheel 只累加目标值, 用 rAF 保证一帧最多应用一次。
// 实测连发 10 个 wheel: 派发总耗时 1ms, 只有 1 次真正的重排。
let _zoomTarget=1, _zoomRaf=0;

function _zoomFlush(){
 _zoomRaf=0;
 if(Math.abs(_zoomTarget-_zoomVal)<0.005) return;
 zoomApply(_zoomTarget);
}

function zoomGestureStep(dir){
 _zoomTarget=Math.round(Math.max(ZOOM_MIN, Math.min(ZOOM_MAX,
  _zoomTarget + dir*ZOOM_STEP))*100)/100;
 // 只排一帧。真正的省时来自 app.css 里卡片的 content-visibility:auto
 // (实测 207ms → 59ms), 不来自"关毛玻璃"——那个反而更慢(83ms),
 // 因为切 class 本身就要重绘 45 层毛玻璃。所以这里不做任何视觉降级。
 if(!_zoomRaf) _zoomRaf=requestAnimationFrame(_zoomFlush);
}

// Ctrl+滚轮。注意查看器打开时普通滚轮 = 切换作品(见下面那个 wheel 监听),
// 所以这里必须只在 ctrlKey 时接管, 并且 preventDefault 掉避免浏览器整页缩放。
document.addEventListener('wheel', function(e){
 if(!e.ctrlKey || e.metaKey) return;
 if(zoomDisabled()) return;
 e.preventDefault();
 zoomGestureStep(e.deltaY>0 ? -1 : 1);
}, {passive:false});

window.addEventListener('resize', function(){
 // 拖窄到手机宽度: 重置; 再拖回来保持 100%(不自动恢复旧值, 避免"莫名其妙变大了")
 if(zoomDisabled() && _zoomVal!==1) zoomApply(1, true);
});

// ===== 快捷键: 可自定义 (v1.10.0) =====
// 设计取舍: 只让改"动作", 不让改触发时机。所以表里的项都是应用级动作,
// 而不是"某个 DOM 事件"。
//
// 哪些**不给改**(硬约束, 改了就残废):
//   Esc        —— 查看器/面板的唯一退出键。改掉之后用户把自己关在里面出不来,
//                 而且那时候他操作不了界面, 想改回来都没门路。
//   Ctrl+W/T/N —— 浏览器/WebView2 保留键, preventDefault 有时拦不住, 会直接关窗口。
//   F5/F12     —— 同上, 一个是刷新一个是开发者工具。
// 单键无修饰的动作(Backspace/方向键/Home/End/数字)允许改, 但要求新键也带修饰键,
// 否则"随便按个字母就翻页", 打字时会疯狂误触发。
const HOTKEYS_DEFAULT = {
  search:      {label:'聚焦搜索框',       keys:'Ctrl+F',  alt:'Ctrl+K', scope:'global'},
  undo:        {label:'撤销',             keys:'Ctrl+Z',  alt:'Alt+←',  scope:'global'},
  redo:        {label:'重做',             keys:'Ctrl+Shift+Z', alt:'Ctrl+Y', scope:'global'},
  refresh:     {label:'刷新当前页',        keys:'F5',      alt:'',       scope:'global'},
  zoomIn:      {label:'放大视图',          keys:'Ctrl+=',  alt:'',       scope:'global'},
  zoomOut:     {label:'缩小视图',          keys:'Ctrl+-',  alt:'',       scope:'global'},
  zoomReset:   {label:'缩放复位 100%',     keys:'Ctrl+0',  alt:'',       scope:'global'},
  prevPage:    {label:'上一页',            keys:'PageUp',  alt:'←',      scope:'search'},
  nextPage:    {label:'下一页',            keys:'PageDown',alt:'→',      scope:'search'},
  scrollTop:   {label:'回到最顶',          keys:'Home',    alt:'',       scope:'global'},
  scrollBottom:{label:'回到最底',          keys:'End',     alt:'',       scope:'global'},
  /* v1.16.0: Home/End 原来是跳第 1 页 / 最后一页，而且只在搜索页生效 ——
     用户说「Home 跟 End 没法一键回到最顶跟最底」。翻页让到 Alt+Home / Alt+End，
     Home/End 改成全局的「回到最顶 / 最底」。 */
  firstPage:   {label:'跳到第 1 页',       keys:'Alt+Home',alt:'',       scope:'search'},
  lastPage:    {label:'跳到最后一页',      keys:'Alt+End', alt:'',       scope:'search'},
  viewerClose: {label:'关闭大图/视频',      keys:'Esc',     alt:'',       scope:'viewer', locked:true},
  viewerPrev:  {label:'上一个作品',        keys:'←',       alt:'滚轮↑',  scope:'viewer', locked:true},
  viewerNext:  {label:'下一个作品',        keys:'→',       alt:'滚轮↓',  scope:'viewer', locked:true},
};
const HK_STORE='pfs_hotkeys';
// 允许改的 id —— locked 的、以及涉及浏览器保留键的都在这里被过滤掉
const HK_LOCKED = {viewerClose:1, viewerPrev:1, viewerNext:1};
let _hotkeys = null;

function hkLoad(){
 let saved={};
 try{ saved=JSON.parse(localStorage.getItem(HK_STORE)||'{}')||{}; }catch(e){ saved={}; }
 _hotkeys={};
 Object.keys(HOTKEYS_DEFAULT).forEach(function(id){
  const d=HOTKEYS_DEFAULT[id];
  const s=saved[id];
  _hotkeys[id]={label:d.label, scope:d.scope, locked:!!d.locked,
                keys:(s&&s.keys)?s.keys:d.keys, alt:(s&&s.alt!==undefined)?s.alt:d.alt};
 });
 return _hotkeys;
}
function hkSave(){
 try{ localStorage.setItem(HK_STORE, JSON.stringify(_hotkeys)); }catch(e){}
}
function hkGet(id){
 if(!_hotkeys) hkLoad();
 const h=_hotkeys[id];
 return h?h.keys:'';
}
function hkResetAll(){
 try{ localStorage.removeItem(HK_STORE); }catch(e){}
 hkLoad();
 if(typeof hkRenderTable==='function') hkRenderTable();
 lmToast('快捷键已恢复默认');
}

// ── 冲突检测 ──────────────────────────────────────────────
// 三条规则, 按严重程度:
//  1) 与浏览器/系统保留键撞车 → 拒绝(不是"能不能用"的问题, 是根本拦不住)
//  2) 与另一个动作撞车 → 拒绝(否则两个动作同时触发)
//  3) 单键无修饰, 却要绑到"输入时也会触发"的动作 → 拒绝(打字会误触)
const HK_RESERVED = ['CTRL+W','CTRL+T','CTRL+N','CTRL+SHIFT+W','CTRL+SHIFT+T',
                     'ALT+F4','CTRL+R','F12','CTRL+P','CTRL+S','CTRL+O','CTRL+D'];
// 这些动作在输入框里也会触发(见 keydown 里 !_inInput0 的判断), 必须带修饰键
const HK_TYPING_SAFE = {search:0, undo:1, redo:1, refresh:1, zoomIn:1, zoomOut:1, zoomReset:1};

function hkNormalize(ev){
 // 统一成 "Ctrl+Shift+Z" / "F5" / "PageDown" / "←" 这种可读写法
 const parts=[];
 if(ev.ctrlKey) parts.push('Ctrl');
 if(ev.altKey) parts.push('Alt');
 if(ev.shiftKey) parts.push('Shift');
 if(ev.metaKey) parts.push('Meta');
 let k=ev.key;
 if(k===' ') k='Space';
 else if(k && k.length===1) k=k.toUpperCase();
 const map={'ARROWDOWN':'↓','ARROWUP':'↑','ARROWLEFT':'←','ARROWRIGHT':'→',
            'ESCAPE':'Esc','DELETE':'Delete','BACKSPACE':'Backspace'};
 const up=(k||'').toUpperCase();
 if(map[up]) k=map[up];
 // 纯修饰键按下时不算一个完整按键
 if(['Control','Alt','Shift','Meta'].indexOf(k)>=0) return '';
 parts.push(k);
 return parts.join('+');
}

function hkConflict(id, keys){
 if(!keys) return '没识别到按键，请重新按一次';
 const up=keys.toUpperCase().replace(/\s/g,'');
 if(HK_RESERVED.indexOf(up)>=0) return '这是浏览器/系统的保留键，拦不住，会被直接执行（比如 Ctrl+W 会关掉窗口）';
 // Flask 式冲突: 同一个键被两个动作抢
 for(const k in _hotkeys){
  if(k===id) continue;
  if((_hotkeys[k].keys||'').toUpperCase()===up) return '和「'+_hotkeys[k].label+'」冲突了';
 }
 // 单键无修饰 + 打字也会触发的动作
 const hasMod=/Ctrl|Alt|Shift|Meta/.test(keys);
 if(!hasMod && HK_TYPING_SAFE[id]===1) return '这个动作在输入框里也会触发，必须带 Ctrl/Alt/Shift';
 // 纯单字母/数字绑到全局动作 —— 打字会疯狂误触发
 if(!hasMod && keys.length===1 && /[A-Za-z0-9]/.test(keys)) return '单字母/数字太容易误触，请加上 Ctrl 或 Alt';
 return '';
}

// ── 改键流程: 点「改」→ 监听下一个按键 → 校验 → 存 ──
let _hkCapturing=null;
function hkStartCapture(id){
 if(HK_LOCKED[id]){ lmToast('这一项是固定的，改掉会让查看器关不掉'); return; }
 _hkCapturing=id;
 // 捕获期间把全局 keydown 拦下来(见下面 capture 监听), 不让它真的执行
 const btn=document.querySelector('[data-hk-btn="'+id+'"]');
 if(btn){ btn.textContent='请按新键…'; btn.classList.add('hk-waiting'); }
}
function hkEndCapture(){
 const id=_hkCapturing;
 _hkCapturing=null;
 const btn=id?document.querySelector('[data-hk-btn="'+id+'"]'):null;
 if(btn){ btn.textContent='改'; btn.classList.remove('hk-waiting'); }
}

document.addEventListener('keydown', function(e){
 if(!_hkCapturing) return;
 // 捕获模式: 全吃, 包括 Esc(用 Esc 取消改键而不是绑成 Esc)
 e.preventDefault(); e.stopPropagation();
 const id=_hkCapturing;
 if(e.key==='Escape'){ hkEndCapture(); lmToast('已取消'); return; }
 if(e.key==='Delete'||e.key==='Backspace'){
  hkEndCapture(); lmToast('这一项不能留空（没有快捷键就用鼠标点）'); return;
 }
 const keys=hkNormalize(e);
 if(!keys) return;   // 只按下修饰键, 继续等
 const why=hkConflict(id, keys);
 if(why){ lmToast(why); hkEndCapture(); return; }
 _hotkeys[id].keys=keys;
 hkSave(); hkEndCapture(); hkRenderTable();
 lmToast('已改为 '+keys);
}, true);   // capture=true: 抢在业务 keydown 之前

// ── 设置页渲染 ──────────────────────────────────────────
function hkRenderTable(){
 const box=document.getElementById('hk-table');
 if(!box) return;
 if(!_hotkeys) hkLoad();
 const order=['search','undo','redo','refresh','zoomIn','zoomOut','zoomReset',
              'prevPage','nextPage','firstPage','lastPage',
              'viewerClose','viewerPrev','viewerNext'];
 const scopeTxt={global:'全局', search:'搜索页', viewer:'查看器打开时'};
 // 标题右侧徽标：显示"几项被改过"，不用展开表格就知道自己动过什么
 const _chk=document.getElementById('cnt-hk');
 if(_chk){
  const _mod=order.filter(function(id){
   const h=_hotkeys[id]; return h && HOTKEYS_DEFAULT[id] && HOTKEYS_DEFAULT[id].keys!==h.keys;
  }).length;
  _chk.textContent = _mod ? (_mod+' 项已改') : (order.length+' 项');
 }
 let rows='';
 order.forEach(function(id){
  const h=_hotkeys[id]; if(!h) return;
  const locked=!!HK_LOCKED[id]||h.locked;
  const modified=(HOTKEYS_DEFAULT[id].keys!==h.keys);
  rows+='<tr class="hk-row'+(locked?' hk-locked':'')+'">'
   +'<td class="hk-name">'+lmEsc(h.label)+'</td>'
   +'<td class="hk-scope">'+lmEsc(scopeTxt[h.scope]||h.scope)+'</td>'
   +'<td class="hk-keys"><kbd>'+lmEsc(h.keys)+'</kbd>'
   +(h.alt?'<span class="hk-alt">或 '+lmEsc(h.alt)+'</span>':'')
   +(modified?'<span class="hk-mod">已改</span>':'')+'</td>'
   +'<td class="hk-act">'+(locked
      ?'<span class="hk-fixed" title="固定：改成别的会让你没法退出查看器">固定</span>'
      :'<button class="hk-btn" data-hk-btn="'+id+'" onclick="hkStartCapture(\''+id+'\')">改</button>')
   +'</td></tr>';
 });
 box.innerHTML='<table class="hk-tbl"><thead><tr><th>功能</th><th>何时生效</th><th>按键</th><th></th></tr></thead>'
  +'<tbody>'+rows+'</tbody></table>';
}

// ===== 本地媒体库: 问题诊断条 (v1.10.0) =====
// 为什么需要一条"红条":
//   用户在本地库里翻到几十个 0 字节视频, 看起来像"软件抓错了/卡了"。
//   实际是文件本身坏的 —— 但界面从来没告诉过他, 只能靠自己去硬盘上核。
//   这条横幅只在**确实有问题**的时候出现, 平时完全不可见。
let _lmDiagCache = null;

function lmDiagHide(){
 const el=document.getElementById('lm-diag');
 if(el){ el.style.display='none'; el.innerHTML=''; }
}

async function lmDiag(force){
 const src=currentSource;
 if(!isPluginSource(src)){ lmDiagHide(); return; }
 // 只对 dirscan 型插件(本地媒体库)有意义 —— 网络源没有"本地文件坏"这回事
 if(src!=='localmedia'){ lmDiagHide(); return; }
 let d=_lmDiagCache;
 if(!d || force){
  try{
   const r=await fetch('/api/local/diagnose?pid='+encodeURIComponent(src));
   if(!r.ok) throw new Error('HTTP '+r.status);
   d=await r.json();
   _lmDiagCache=d;
  }catch(e){ lmDiagHide(); return; }
 }
 const el=document.getElementById('lm-diag');
 if(!el) return;
 const zc=d.zero_count||0, uc=d.unpreviewable_count||0, tv=d.tiny_video_count||0;
 if(!zc && !uc && !tv){ lmDiagHide(); return; }

 const parts=[];
 if(zc){
  // 归因是重点, 数字本身没意义: 只说"58 个"用户没法判断成因。
  // 按天聚合才能给出"就是那一天那一次下载炸了"的结论 —— 实测 56/58 落在
  // 2026-10-31 的 00:21~00:25 这五分钟里。
  const dy=(d.days||[])[0];
  let batchTxt='';
  if(dy && dy.count>=3){
   const pct=Math.round(dy.count/zc*100);
   batchTxt='。其中 <b>'+dy.count+' 个（'+pct+'%）是同一天落盘的</b>：'
    +dy.day+(dy.span?' 的 '+dy.span:'')+' 这段时间';
   if(dy.count<zc) batchTxt+='，剩下几个零星散在不同时间';
   batchTxt+='。这种"同一时段成批出现"的特征，说明是那一次批量下载中断了';
   batchTxt+='（文件被创建了、内容从没写进去），不是扫描或索引出错。';
  }
  const extTop=Object.keys(d.zero_exts||{});
  const extTxt=(extTop.length===1 && extTop[0]!=='(无扩展名)')?'（全是 '+extTop[0].toUpperCase()+'）':'';
  parts.push('<b>'+zc+' 个文件是 0 字节</b>'+extTxt+'。磁盘上它们真的是空的，不是软件读不出来'
   +batchTxt+' 这些文件已经没有任何内容了，删掉不会损失东西。');
 }
 if(tv){
  parts.push('<b>'+tv+' 个视频小于 64KB</b>，非空但基本必然是坏的（下载断在中途）。');
 }
 if(uc){
  const extTxt=Object.keys(d.unpreviewable_exts||{}).join(' / ').toUpperCase();
  parts.push('<b>'+uc+' 个文件浏览器天生打不开</b>（'+extTxt+'）—— 文件本身没坏，'
   +'压缩包/程序这类东西只能在电脑上用「打开」交给系统处理，或按「复制文件名」去找。');
 }
 el.innerHTML='<div class="lm-diag-ico">'+svgIco('alert')+'</div><div class="lm-diag-body">'+parts.join('<br>')+'</div>'
  +'<div class="lm-diag-acts">'
  +(zc?'<button class="lm-diag-btn" onclick="lmDiagFilterZero()">只看这 '+zc+' 个</button>':'')
  +(zc?'<button class="lm-diag-btn danger" onclick="lmTrash()">清理（进回收站）</button>':'')
  +'<button class="lm-diag-btn ghost" onclick="lmDiagHide()">知道了</button></div>';
 el.style.display='flex';
}

function lmDiagFilterZero(){
 const z=document.getElementById('lm-zero');
 if(z && !z.classList.contains('on')){ z.classList.add('on'); }
 lmApply();
 lmDiagHide();
}

async function loadSources(){
 // 带上 safe: 条数要跟"当前能翻到多少"一致(安全模式会滤掉 R18)
 try{
  const r=await fetch('/api/sources?safe='+(safe?'1':'0'));
  const d=await r.json();
  sourceList=d.sources||[];
 }catch(e){
  sourceList=[{key:'pixiv',label:'Pixiv',count:0,available:true}];
 }
 // 当前源不在列表里(比如数据被删) → 回退 pixiv
 if(!sourceList.some(s=>s.key===currentSource)) currentSource='pixiv';
 renderSourceTabs();
}
// ===== 设置页：数据源插件管理 =====
/* ===== 数据源插件管理 (v1.22.16) =====
   卡片模型: 未添加 → [＋ 添加]; 已添加 → 数据源专属操作 + [移除]。
   抓取型(nhentai / iwara / 18comic, favorite_url 非空):
     ① 打开浏览器登录(独立 Edge 实例, 不碰日常浏览器) → ② 开始抓取 → 轮询进度
     备选: 展开 details 复制脚本 → 粘贴 JSON → 导入
   目录型(localmedia, search_type=dirscan):
     选择文件夹(系统对话框) / 手填路径 / 重扫 / 包含子目录
   移除 = enabled:false(数据文件保留), 重新添加后条数/目录都在。 */
window._PLF = window._PLF || {};   // {pid: {msg, state}}

async function renderPluginsUI(){
 const box=document.getElementById('plugin-list');
 if(!box)return;
 let d;
 try{ d=await fetch('/api/plugins').then(function(r){return r.json();}); }
 catch(e){ box.innerHTML='<div class="set-desc">加载失败</div>'; return; }
 const ps=d.plugins||[];
 const _lite=(d.edition==='lite');
 const cntSrc=document.getElementById('cnt-src');
 if(cntSrc){
  const _en=ps.filter(function(x){return !!x.enabled;}).length;
  cntSrc.textContent=_lite?'内测版 · 仅 Pixiv':((_en+1)+' / '+(ps.length+1)+' 已启用');   // +1 = 永远启用的 Pixiv
 }
 const pixRow='<div class="set-row" style="display:block;border-bottom:1px solid rgba(255,255,255,.06);padding-bottom:14px">'
  +'<div style="display:flex;align-items:center;gap:10px">'
  +'<div style="flex:1"><div class="set-label" style="display:flex;align-items:center;gap:7px">'+svgIco('image')+' Pixiv</div>'
  +'<div class="set-desc">内置数据源 · 始终启用，不可移除</div></div>'
  +'<span class="set-desc" style="opacity:.6">内置</span></div></div>';
 if(_lite){
  box.innerHTML=pixRow+'<div class="set-desc" style="margin-top:10px">内测版只开放 Pixiv 数据源；其它数据源（nhentai / iwara / 18comic / 本地媒体库）暂未开放。</div>';
  const _na=document.querySelector('.set-nav a[data-sg="sg-src"]'); if(_na) _na.style.display='none';
  return;
 }
 if(!ps.length){ box.innerHTML=pixRow+'<div class="set-desc">没有插件</div>'; return; }
 box.innerHTML=pixRow+ps.map(function(p){
  const en=!!p.enabled;
  const cfg=p.config||{};
  const id=p.id;
  const isDir=((p.search_type||'')==='dirscan');
  const isFetch=!isDir && !!p.favorite_url;
  const errTxt=p.error?' · <span style="color:#ff6b6b">'+lmEsc(p.error)+'</span>':'';
  let statusTxt='未添加';
  if(en) statusTxt=isDir?(p.count!=null?p.count+' 个文件':'已启用'):(p.count!=null?p.count+' 条':'已添加');
  let extra='';
  if(en && isFetch){
   const st=window._PLF[id]||{};
   const u=lmEsc(p.favorite_url);
   extra='<div style="margin-top:10px">'
    +'<div class="set-desc">收藏页：<a href="'+u+'" target="_blank" rel="noopener" style="color:#9ecbff">'+u+'</a></div>'
    +'<div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">'
    +'<button class="btn btn-primary" onclick="pluginOpenBrowser(\''+id+'\')">① 打开浏览器登录</button>'
    +'<button class="btn" onclick="pluginFetch(\''+id+'\')">② 开始抓取</button>'
    +'<button class="btn btn-red" onclick="pluginRemove(\''+id+'\')">移除</button>'
    +'</div>'
    +'<div class="set-desc" id="plmsg-'+id+'" style="margin-top:8px">'+lmEsc(st.msg||'先点 ①，在弹出的浏览器窗口里登录这个站；登录完回来点 ②。')+'</div>'
    +'<details style="margin-top:8px"><summary style="cursor:pointer;font-size:var(--fs-sm);opacity:.75">抓不到？手动粘贴脚本（备用）</summary>'
    +'<div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">'
    +'<button class="btn" onclick="pluginCopySnippet(\''+id+'\')">复制抓取脚本</button>'
    +'<a class="btn" href="'+u+'" target="_blank" rel="noopener">打开收藏页</a>'
    +'</div>'
    +'<div class="set-desc" style="margin-top:6px">在收藏页按 F12 → Console 粘贴回车；结果会自动复制到剪贴板，再粘到下面。</div>'
    +'<textarea id="plgjson-'+id+'" class="set-input" style="width:100%;height:72px;margin-top:8px;font-size:var(--fs-sm)" placeholder="把剪贴板里的 JSON 粘到这里（[{\"id\":...}]）"></textarea>'
    +'<button class="btn" style="margin-top:6px" onclick="pluginImportJSON(\''+id+'\')">导入</button>'
    +'</details>'
    +'</div>';
  } else if(en && isDir){
   const roots=cfg.roots||[];
   const rec=!!cfg.recursive;
   const rootRows=roots.map(function(r,i){
    const rp=(typeof r==='string')?r:(r.path||'');
    return '<div style="display:flex;align-items:center;gap:8px;margin-top:6px">'
     +'<code style="flex:1;font-size:var(--fs-sm);opacity:.85;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+lmEsc(rp)+'</code>'
     +'<button class="btn" style="padding:3px 10px;font-size:var(--fs-sm)" onclick="pluginRemoveRoot(\''+id+'\','+i+')">移除</button></div>';
   }).join('');
   extra='<div style="margin-top:10px">'
    +'<div class="set-desc">搜索哪些文件夹（可加多个；只接受真实存在的目录）</div>'
    +rootRows
    +'<div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">'
    +'<button class="btn btn-primary" onclick="pluginPickRoot(\''+id+'\')">选择文件夹…</button>'
    +'<button class="btn" onclick="pluginRescan(\''+id+'\')">重扫</button>'
    +'<button class="btn btn-red" onclick="pluginRemove(\''+id+'\')">移除</button>'
    +'</div>'
    +'<div style="display:flex;gap:8px;margin-top:6px">'
    +'<input class="set-input" id="plroot-'+id+'" placeholder="或手动填路径，例如 D:/media" style="flex:1">'
    +'<button class="btn" onclick="pluginAddRoot(\''+id+'\')">添加</button>'
    +'</div>'
    +'<div style="margin-top:8px"><label style="font-size:var(--fs-sm);opacity:.8;cursor:pointer">'
    +'<input type="checkbox" '+(rec?'checked':'')+' onchange="pluginSetRecursive(\''+id+'\',this.checked)"> 包含子目录</label></div>'
    +'</div>';
  }
  const right = en
   ? (isFetch||isDir ? '' : '<button class="btn btn-red" onclick="pluginRemove(\''+id+'\')">移除</button>')
   : '<button class="btn btn-primary" onclick="pluginAdd(\''+id+'\')">＋ 添加</button>';
  return '<div class="set-row" style="display:block;border-bottom:1px solid rgba(255,255,255,.06);padding-bottom:14px">'
   +'<div style="display:flex;align-items:center;gap:10px">'
   +'<div style="flex:1"><div class="set-label" style="display:flex;align-items:center;gap:7px">'+svgIco(pluginIco(p.icon))+' '+lmEsc(p.name||id)+'</div>'
   +'<div class="set-desc">'+statusTxt+errTxt+'</div></div>'
   +right
   +'</div>'+extra+'</div>';
 }).join('');
}

/* —— 添加 / 移除(数据保留) —— */
async function pluginAdd(id){
 const r=await _pluginSave({id:id,enabled:true});
 if(r.ok){ lmToast('已添加'); }
 await afterPluginChange();
}
async function pluginRemove(id){
 const r=await _pluginSave({id:id,enabled:false});
 if(r.ok){ lmToast('已移除（已抓到的数据保留，重新添加可接着用）'); }
 await afterPluginChange();
}

/* —— ① 打开独立浏览器 / ② 抓取 / 轮询 —— */
async function pluginOpenBrowser(id){
 try{
  const r=await fetch('/api/plugin/open-browser',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pid:id})});
  const d=await r.json();
  const m=document.getElementById('plmsg-'+id);
  window._PLF[id]=window._PLF[id]||{};
  window._PLF[id].msg=d.ok?'已打开浏览器窗口 — 在里面登录后回来点「② 开始抓取」':('打开失败: '+(d.error||d.msg||''));
  if(m)m.textContent=window._PLF[id].msg;
  lmToast(window._PLF[id].msg);
 }catch(e){ lmToast('打开浏览器请求失败'); }
}
async function pluginFetch(id){
 const m=document.getElementById('plmsg-'+id);
 const setMsg=function(t){ window._PLF[id]=window._PLF[id]||{}; window._PLF[id].msg=t; if(m)m.textContent=t; };
 try{
  const r=await fetch('/api/plugin/fetch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pid:id})});
  const d=await r.json();
  if(!d.ok){
   setMsg(d.need_login?('需要登录: '+(d.error||'请先在 ① 打开的浏览器里登录')):('抓取未开始: '+(d.error||'')));
   lmToast(setMsg&&window._PLF[id].msg); return;
  }
  setMsg('抓取中…');
  if(_PLG_FETCH_POLL[id])clearInterval(_PLG_FETCH_POLL[id]);
  _PLG_FETCH_POLL[id]=setInterval(async function(){
   try{
    const st=await fetch('/api/plugin/fetch-state?pid='+encodeURIComponent(id)).then(function(x){return x.json();});
    window._PLF[id]={msg:st.msg||st.state, state:st.state};
    const el=document.getElementById('plmsg-'+id);
    if(el)el.textContent=st.msg||st.state;
    if(st.state==='done'){
     clearInterval(_PLG_FETCH_POLL[id]); delete _PLG_FETCH_POLL[id];
     lmToast(st.msg||'抓取完成');
     await afterPluginChange();
    }else if(st.state==='error'||st.state==='cancelled'||st.state==='need_login'){
     clearInterval(_PLG_FETCH_POLL[id]); delete _PLG_FETCH_POLL[id];
     lmToast(st.msg||'抓取失败');
    }
   }catch(e){}
  }, 1500);
 }catch(e){ setMsg('抓取请求失败'); }
}

/* —— 选择文件夹(系统对话框) —— */
async function pluginPickRoot(id){
 try{
  lmToast('请在弹出的窗口里选择文件夹…');
  const d=await fetch('/api/local/pick-folder',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).then(function(r){return r.json();});
  if(!d.ok){ if(!d.cancelled)lmToast('选择失败: '+(d.error||'')); return; }
  const p=await _pluginGet(id);
  const roots=((p&&p.config&&p.config.roots)||[]).slice();
  const exists=roots.some(function(r){return (typeof r==='string'?r:r.path)===d.path;});
  if(exists){ lmToast('这个文件夹已经在了'); return; }
  roots.push(d.path);
  await _pluginSave({id:id,roots:roots});
  lmToast('已添加文件夹');
  await afterPluginChange();
 }catch(e){ lmToast('选择文件夹失败'); }
}

async function _pluginSave(body){
 try{
  const r=await fetch('/api/plugins/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json();
  if(!d.ok) lmToast('保存失败: '+(d.error||''));
  return d;
 }catch(e){ lmToast('保存失败'); return {ok:false}; }
}
async function _pluginGet(id){
 const d=await fetch('/api/plugins').then(function(r){return r.json();});
 return (d.plugins||[]).find(function(x){return x.id===id;});
}
async function pluginCopySnippet(id){
 try{
  const d=await fetch('/api/plugin/snippet?pid='+encodeURIComponent(id)).then(function(r){return r.json();});
  if(!d.ok){ lmToast('取脚本失败: '+(d.error||'')); return; }
  if(navigator.clipboard&&navigator.clipboard.writeText){
   await navigator.clipboard.writeText(d.snippet);
   lmToast('脚本已复制 · 去收藏页 F12 控制台粘贴');
  }else{ lmToast('浏览器不支持剪贴板'); }
 }catch(e){ lmToast('复制失败'); }
}
async function pluginImportJSON(id){
 const ta=document.getElementById('plgjson-'+id);
 const v=ta?ta.value.trim():'';
 if(!v){ lmToast('先粘贴 JSON'); return; }
 if(v.charAt(0)!=='['){ lmToast('JSON 应该是 [ 开头的数组'); return; }
 try{
  const r=await fetch('/api/plugin/import',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({pid:id,items:v})});
  const d=await r.json();
  if(!d.ok){ lmToast('导入失败: '+(d.error||'')); return; }
  lmToast('已导入 '+d.imported+' 条'+(d.skipped?('，跳过 '+d.skipped):''));
  if(ta)ta.value='';
  await afterPluginChange();
 }catch(e){ lmToast('导入请求失败'); }
}
async function pluginToggle(id, on){ await _pluginSave({id:id,enabled:on}); await afterPluginChange(); }
async function pluginSetRecursive(id, v){ await _pluginSave({id:id,recursive:!!v}); await afterPluginChange(); }
async function pluginAddRoot(id){
 const inp=document.getElementById('plroot-'+id);
 const v=inp?inp.value.trim():'';
 if(!v){ lmToast('请填写目录路径'); return; }
 const p=await _pluginGet(id);
 const roots=((p&&p.config&&p.config.roots)||[]).slice();
 roots.push(v);
 const r=await _pluginSave({id:id,roots:roots});
 if(r.ok&&inp)inp.value='';
 await afterPluginChange();
}
async function pluginRemoveRoot(id, idx){
 const p=await _pluginGet(id);
 const roots=((p&&p.config&&p.config.roots)||[]).slice();
 roots.splice(idx,1);
 await _pluginSave({id:id,roots:roots});
 await afterPluginChange();
}
async function pluginRescan(id){
 lmToast('扫描中…');
 try{
  const d=await fetch('/api/local/rescan?pid='+encodeURIComponent(id)).then(function(r){return r.json();});
  lmToast(d.ok?('已重扫 '+(d.count||0)+' 个文件'):('重扫失败: '+(d.error||'')));
 }catch(e){ lmToast('重扫失败'); }
 await afterPluginChange();
}
// 插件配置变动后：刷新来源标签页 + 插件面板 + 当前墙
async function afterPluginChange(){
 await loadSources();
 await renderPluginsUI();
 await lmRefreshBar();
 if(isPluginSource(currentSource)) renderWall();
}
function renderSourceTabs(){
 const box=document.getElementById('src-tabs');
 if(!box) return;
 box.innerHTML=sourceList.map(function(s){
  const n = s.available ? s.count : '未导入';
  // src-off: 数据没导入; src-empty: 导入了但 0 条。
  // 手机上这两个类都会被 @media 隐藏(顶栏寸土寸金), 桌面端照旧显示。
  const _empty = s.available && !s.count ? ' src-empty' : '';
  return '<button class="src-tab'+(s.key==='all'?' g-tab':'')+(s.key===currentSource?' active':'')+(s.available?'':' src-off')+_empty
   +'" onclick="switchSource(\''+s.key+'\')" title="'+s.label+' · '+(s.available?s.count+' 条':'数据未导入')+'">'
   + s.label+'<span class="src-n">'+n+'</span></button>';
 }).join('');
}
function switchSource(k){
 if(k===currentSource) return;
 pushUndo();   // 切来源算一次可撤销操作(和切标签/切页同一套语义)
 currentSource=k;
 try{ localStorage.setItem('pixsrc',k); }catch(e){}
 currentPage=0;
 searchQuery='';           // 换源后旧搜索词没有意义, 清掉
 const inp=document.querySelector('.search-float input');
 if(inp) inp.value='';
 tagFilter=''; coltagFilter=''; statsFilter=null;
 renderSourceTabs();
 lmRefreshBar();
 renderWall();
}
let folders=[];
let safe=true;
let searchQuery='';
let tagFilter='';
let coltagFilter='';
// 作者聚合视图: 同一面墙, 换个维度看。viewMode='authors' 时 #wall 里放作者卡,
// 点某个作者就切回 works 并把 authorFilter 设成他 —— 不新开页面, 分页/图标/
// 撤销全都能复用。
let viewMode='works';
let authorFilter='';
let sortMode='new';   // 默认最新收藏(搜索相关度需手动选)
let statsFilter=null;   // 统计面板跳转的精确筛选 {type:'author'|'year'|'tag', val:...}
let currentPage=0;
let pageSize=200;
let totalPages=0;
let totalItems=0;

/* ============ 会话状态记忆 + 浏览器历史 (v1.16.0) ============
   用户反馈（手机）：浏览器自带的「后退再前进」会把整站重置成最初状态；
   而且想回总站只能一直按后退，看越久要退越多次。

   根因实测：整个 app.js 里 0 处 pushState / sessionStorage / popstate /
   pageshow —— 完全没有历史与状态管理。所以：
     · 浏览器后退 = 直接离开这个页面（不是回上一屏）
     · 一旦重新进入 = 全新加载 = 一切回到默认
   这套东西做两件事：
     ① 关键状态写进本地存储，重载/前进后退后原样恢复；
     ② 应用内切页 pushState 记一笔，浏览器后退 = 回上一屏而不是离开应用。
   ============================================================ */
/* v1.17.0（A+）：从 sessionStorage 换成 localStorage + 有效期。
   原来 sessionStorage 是「每个标签页独立」的，从桌面图标/书签新开一个标签
   就什么都恢复不了 —— 而那正是「跳浏览器再回来」最常见的走法。
   localStorage 同源共享，跨标签/跨窗口/重开浏览器都能读到。
   代价是关标签不再自动清，所以加 12 小时有效期兜底。 */
const _SS_KEY='pfs_state_v2';
const _SS_TTL=12*60*60*1000;   // 12 小时；超过就当没存过
let _scrollMemo={};        // {search:1234, settings:80} 每页各自的滚动位置
let _restoreState=null;    // 启动时读到的快照
let _scrollPending={};     // {settings:{y:900, until:ts}} 还没恢复到位的目标
/* 「从头开始」期间闭嘴：_resetAppState() 内部会 go('search')，
   而 go() 尾巴会 saveAppState()，一存就等于又把记录写回去了。 */
let _stateMuted=false;
/* 判断某页是否还处于「正在恢复滚动」的锁里。
   用时间戳而不是靠 tick 链自己收尾 ——
   实测 tick 链中间一旦断开（异常/页面隐藏）标记就永远拆不掉，
   结果是用户后面怎么滚都不再记录位置了（实测确认过）。 */

function _loadAppState(){
 try{
  const raw=localStorage.getItem(_SS_KEY);
  if(!raw)return null;
  const st=JSON.parse(raw);
  if(!st||typeof st!=='object')return null;
  // 过期就丢掉，别把两天前的搜索条件糊到用户脸上
  if(!st.ts || Date.now()-st.ts>_SS_TTL){
   try{localStorage.removeItem(_SS_KEY);}catch(e){}
   return null;
  }
  if(typeof st.q==='string')searchQuery=st.q;
  if(typeof st.tag==='string')tagFilter=st.tag;
  if(typeof st.ct==='string')coltagFilter=st.ct;
  if(typeof st.sort==='string'&&st.sort)sortMode=st.sort;
  if(typeof st.safe==='boolean')safe=st.safe;
  if(typeof st.pageIdx==='number')currentPage=st.pageIdx;
  if('sf' in st)statsFilter=st.sf||null;
  if(typeof st.src==='string'&&st.src)currentSource=st.src;
  if(st.vm==='authors'||st.vm==='works')viewMode=st.vm;
  if(typeof st.dm==='boolean')dirMode=st.dm;
  if(typeof st.cd==='string')curDirId=st.cd;
  if(typeof st.af==='string')authorFilter=st.af;
  if(st.scrolls&&typeof st.scrolls==='object')_scrollMemo=st.scrolls;
  _restoreState=st;
  return st;
 }catch(e){return null}
}

function saveAppState(){
 if(_stateMuted)return;   // 「从头开始」流程里不许反手再存
 try{
  const dpg=(document.documentElement.getAttribute('data-page')||'search');
  const e=(typeof currentScrollEl==='function')?currentScrollEl():null;
  // ❌ 这时还没恢复到位，不能把目标值写成 0
  if(e&&dpg&&!_scrollLocked(dpg))_scrollMemo[dpg]=Math.round(e.scrollTop||0);
  const st={
   page:dpg, src:currentSource, q:searchQuery, tag:tagFilter, ct:coltagFilter,
   sort:sortMode, safe:safe, pageIdx:currentPage, sf:statsFilter,
   vm:viewMode, af:authorFilter, dm:dirMode, cd:curDirId,
   scrolls:_scrollMemo, ts:Date.now()
  };
  st.ver=1;                      // 结构版本，以后加字段好迁移
  localStorage.setItem(_SS_KEY,JSON.stringify(st));
 }catch(e){}
}

/* 内容还在异步加载时直接设 scrollTop 会被后面的渲染冲掉。
   所以反复对齐一段时间，直到位置稳定或超时。 */
function _scrollLocked(dpg){
 const p=_scrollPending[dpg];
 if(!p)return false;
 if(Date.now()>p.until){ delete _scrollPending[dpg]; return false; }   // 自动过期
 return true;
}
function _applyScrollMemo(forced){
 const dpg=(document.documentElement.getAttribute('data-page')||'search');
 const target=(forced===undefined)?_scrollMemo[dpg]:forced;
 if(!target)return;
 // 4 秒窗口内一直按住滚动位置：异步渲染/图片加载会让内容高度变化，
 // 浏览器可能顺手挪一下 scrollTop，这段窗口负责把它按回去。
 _scrollPending[dpg]={y:target, until:Date.now()+4000};
 // 整段期间把 scroll-behavior 摁成 auto。
 // #pg-settings 自带 scroll-behavior:smooth，之前每 tick 只临时关一帧，
 // 中途被恢复成 smooth 后赋值就变成"再起一段平滑动画"，实测越滚越远（900 变 1015）。
 const el0=(typeof currentScrollEl==='function')?currentScrollEl():null;
 const prevBeh=el0?el0.style.scrollBehavior:'';
 if(el0)el0.style.scrollBehavior='auto';
 let tries=0;
 const tick=function(){
  const e=(typeof currentScrollEl==='function')?currentScrollEl():null;
  if(e){
   if(e.style.scrollBehavior!=='auto')e.style.scrollBehavior='auto';
   if(Math.abs((e.scrollTop||0)-target)>1)e.scrollTop=target;
  }
  tries++;
  if(tries<42 && _scrollLocked(dpg)){ setTimeout(tick,90); return; }
  if(el0)el0.style.scrollBehavior=prevBeh||'';
  delete _scrollPending[dpg];
 };
 setTimeout(tick,110);
}

/* v1.17.0: 恢复提示条。
   换成 localStorage 之后，连"隔天重新打开"都会恢复 —— 但那时候用户
   往往已经忘了上次在干嘛，突然被塞回某个搜索条件里会很困惑。
   所以恢复得明显、且能一键回到默认。 */
function _showRestoreHint(st){
 const old=document.getElementById('restore-hint');
 if(old)old.remove();
 const label=PAGE_LABEL[st.page]||'搜索';
 let extra='';
 if(st.q)extra='「'+st.q.slice(0,14)+'」';
 else if(st.ct)extra='「'+st.ct.slice(0,14)+'」';
 const d=document.createElement('div');
 d.id='restore-hint';
 d.innerHTML='<span class="rh-dot"></span><span class="rh-txt">已回到上次：'+label+extra+'</span>'
  +'<button class="rh-btn" onclick="_resetAppState()">从头开始</button>'
  +'<button class="rh-x" onclick="this.parentNode.remove()" aria-label="关闭">×</button>';
 document.body.appendChild(d);
 requestAnimationFrame(function(){d.classList.add('on');});
 setTimeout(function(){
  if(!d.parentNode)return;
  d.classList.remove('on');
  setTimeout(function(){if(d.parentNode)d.remove();},260);
 },7000);
}

/* 一键清空恢复记录，回到出厂默认视图。 */
function _resetAppState(){
 _stateMuted=true;                       // 先闭嘴，否则 go() 尾巴又写回去
 try{localStorage.removeItem(_SS_KEY);}catch(e){}
 _scrollMemo={}; _scrollPending={}; _restoreState=null;
 searchQuery=''; tagFilter=''; coltagFilter=''; sortMode='new'; safe=true;
 currentPage=0; statsFilter=null;
 const h=document.getElementById('restore-hint'); if(h)h.remove();
 try{ if(typeof closeSearch==='function')closeSearch(); }catch(e){}
 go('search',true);
 _setScrollY(currentScrollEl(),0);
 try{ renderWall(); }catch(e){}
 // 收尾再删一次（go() 期间可能被别的路径写过），然后解除静音
 try{localStorage.removeItem(_SS_KEY);}catch(e){}
 setTimeout(function(){ _stateMuted=false; }, 700);
 try{ lmToast('已清空恢复记录，从头开始'); }catch(e){}
}

/* 启动收尾：恢复页面 + 搜索框展开态 + 滚动位置 */
function _restoreAfterBoot(){
 const st=_restoreState;
 if(!st)return;
 const want=(st.page&&st.page!=='search')?st.page:'search';
 // ★ 先把待恢复的目标挂上去。
 //   go() 尾巴会调 saveAppState()，那时新页的 scrollTop 还是 0，
 //   不挡一下就把刚读出来的 900 直接写成了 0。
 const _target=_scrollMemo[want]||0;
 if(_target)_scrollPending[want]=_target;
 if(want!=='search'){
  // go() 内部会 saveAppState，这里先屏蔽一次历史压栈
  go(want,true);
 }
 // 只有真的偏离了默认视图才提示，正常打开搜索页不打扰
 if(st.page&&st.page!=='search' || st.q || st.tag || st.ct || (st.scrolls&&st.scrolls[want]>0)){
  try{ _showRestoreHint(st); }catch(e){}
 }
 if(st.open===true){ const p=document.getElementById('search-p'); const tb=document.getElementById('tag-bar');
  if(p&&!p.classList.contains('open')){p.classList.add('open');if(tb)tb.classList.add('open');} }
 _applyScrollMemo();
}

/* ============ 撤销历史栈 ============
   语义: 撤销键 = "回到上一个操作前的状态", 不管刚才在干什么。
   记录所有会改变画面结果的状态: 页面/搜索/标签/收藏夹/排序/安全模式/页码/统计筛选。
   与浏览器的"后退"无关 —— 这是应用级状态快照栈。 */
const UNDO_MAX=60;
let undoStack=[];
// 重做栈: 撤销时把"撤销前的状态"压到这里, 重做时弹回来再压回撤销栈。
// 任何新的状态变更都会清空它 —— 这是标准的撤销语义: 你改了东西之后,
// 之前那些能被重做的分支就作废了。
let redoStack=[];
let _restoring=false;      // 恢复期间抑制入栈, 防自我循环

function snapState(){
 return {
  page:(document.querySelector('.page.active')||{}).id||'pg-search',
  searchQuery:searchQuery,
  tagFilter:tagFilter,
  coltagFilter:coltagFilter,
  sortMode:sortMode,
  safe:safe,
  currentPage:currentPage,
  statsFilter:statsFilter?{type:statsFilter.type,val:statsFilter.val}:null,
  searchOpen:!!(document.getElementById('search-p')||{}).classList?.contains('open'),
  scrollTop:(function(){const e=currentScrollEl();return e?e.scrollTop:0;})()
 };
}
// 入栈: 任何状态变更"之前"调用。去重相邻同状态。
function pushUndo(){
 if(_restoring)return;
 const prev=undoStack[undoStack.length-1];
 const cur=snapState();
 if(prev && JSON.stringify(prev)===JSON.stringify(cur))return;
 undoStack.push(cur);
 if(undoStack.length>UNDO_MAX)undoStack.shift();
 redoStack.length=0;   // 新操作作废所有重做分支
 updateUndoHint();
}
async function restoreState(st){
 _restoring=true;
 try{
  searchQuery=st.searchQuery; tagFilter=st.tagFilter; coltagFilter=st.coltagFilter;
  sortMode=st.sortMode; safe=st.safe; statsFilter=st.statsFilter;
 _syncSafeUI();
  currentPage=st.currentPage||0;
  // 同步搜索框内容
  const inp=document.querySelector('.search-float input');
  if(inp)inp.value=searchQuery||'';
  // 同步筛选 UI 文案(标签/收藏夹/排序下拉)
  if(typeof syncFilterLabels==='function')syncFilterLabels();
  // 切页
  const target=(st.page||'pg-search').replace(/^pg-/,'');
  const curPg=document.querySelector('.page.active');
  if(!curPg||curPg.id!==('pg-'+target)){ go(target); await new Promise(r=>setTimeout(r,340)); }
  await renderWall();
  if(target==='fav'&&typeof renderFavs==='function')await renderFavs();
  if(target==='stats'&&typeof renderStats==='function')await renderStats();
  // 恢复滚动位置
  const el=currentScrollEl();
  if(el&&st.scrollTop)el.scrollTop=st.scrollTop;
 }finally{
  setTimeout(()=>{_restoring=false;},60);
 }
}
function doUndo(){
 if(!undoStack.length){
  toastUndo('已经是最初状态了');
  return;
 }
 const st=undoStack.pop();
 // 把"撤销前"的状态压进重做栈 —— 否则撤销不可逆, Ctrl+Shift+Z 无从下手
 redoStack.push(snapState());
 if(redoStack.length>UNDO_MAX)redoStack.shift();
 restoreState(st).then(()=>{
  updateUndoHint();
  toastUndo('已撤销'+(undoStack.length?` · 还可撤销 ${undoStack.length} 步`:' · 已回到最初'));
 });
 updateUndoHint();
}
function doRedo(){
 if(!redoStack.length){
  toastUndo('没有可重做的操作');
  return;
 }
 const st=redoStack.pop();
 // 重做要能再撤销回去, 所以压回撤销栈(不能再触发 redoStack 清空, 所以直接 push)
 undoStack.push(snapState());
 if(undoStack.length>UNDO_MAX)undoStack.shift();
 restoreState(st).then(()=>{
  updateUndoHint();
  toastUndo('已重做'+(redoStack.length?` · 还可重做 ${redoStack.length} 步`:' · 已到最后'));
 });
 updateUndoHint();
}
function updateUndoHint(){
 const n=undoStack.length, r=redoStack.length;
 const el=document.getElementById('undo-hint');
 if(el){
  el.textContent=n?`↶ ${n}`:'';
  el.style.display=n?'flex':'none';
  el.title=n?`可撤销 ${n} 步 (Ctrl+Z)`:'无可撤销操作';
 }
 // 重做按钮与提示(顶栏/帮助页共用)
 const rEl=document.getElementById('redo-hint');
 if(rEl){
  rEl.textContent=r?`↷ ${r}`:'';
  rEl.style.display=r?'flex':'none';
  rEl.title=r?`可重做 ${r} 步 (Ctrl+Shift+Z)`:'没有可重做的操作';
 }
}
function toastUndo(msg){
 let t=document.getElementById('undo-toast');
 if(!t){
  t=document.createElement('div');t.id='undo-toast';t.className='undo-toast';
  document.body.appendChild(t);
 }
 t.textContent=msg;t.classList.add('show');
 clearTimeout(t._tm);t._tm=setTimeout(()=>t.classList.remove('show'),1800);
}

/* 装饰类(lightTrail/magnetic/tilt3d/ripple/breathing/particles)已按设计评审移除；
   保留 5 个背景效果开关，默认全关(简洁优先，也省 GPU)。 */
const fxState={aurora:false,waves:false,grid:false,nebula:false,contour:false};
const fxIntensity={lightTrail:60,magnetic:50,tilt3d:70,ripple:80,breathing:50,particles:60,aurora:50,waves:40};
/* v1.16.0: 内容宽度（网格宽占比）。
   88% = 原来的值，两侧各露 6% 背景。
   80% 则两侧各露 10%（共 20%）。 */
let gridW=88;
function setGridW(v){
 v=Math.max(70,Math.min(96,parseInt(v)||88));
 gridW=v;
 document.documentElement.style.setProperty('--grid-w', v+'%');
 const el=document.getElementById('gridw-val');
 if(el) el.textContent=v+'%';
 // 屏上真实露出多少不是简单的 100-v：网格宽是「内容区」的百分比，
 // 内容区本身已经被 .page 内边距和左侧导航切掉一块。实测 1584px 窗口、
 // 88% 时网格 1248px，「露出的背景」占屏 21.2%（含左侧导航 92px）。
 // 所以这里量真实矩形，不拿 100-v 糊弄。
 setTimeout(function(){
  try{
   const m=document.querySelector('.masonry');
   const bgel=document.getElementById('gridw-bg');
   if(m&&bgel&&innerWidth){
    const pct=(100-m.getBoundingClientRect().width/innerWidth*100);
    bgel.textContent=pct.toFixed(0)+'%';
   }
  }catch(e){}
 }, 60);   // 60ms：等 CSS 变量改写后的布局真的落地，rAF 太快会读到旧宽度
 try{ localStorage.setItem('pfs_grid_w',String(v)); }catch(e){}
}
function loadGridW(){
 let v=88;
 try{ const t=localStorage.getItem('pfs_grid_w'); if(t) v=parseInt(t)||88; }catch(e){}
 const sl=document.getElementById('gridw-slider');
 if(sl) sl.value=v;
 setGridW(v);
}

/** 背景动效浓度 (v1.15.0)：100 = 原来的观感。浅色模式另有 2.4x 基础倍率。 */
let fxDensity=100;
function setFxDensity(v){
 v=Math.max(20,Math.min(200,parseInt(v)||100));
 fxDensity=v;
 const el=document.getElementById('fx-dens-val');
 if(el) el.textContent=v+'%';
}

const conflicts=[
 {effects:['tilt3d','magnetic'],msg:'3D倾斜与磁吸按钮冲突'},
 {effects:['tilt3d','ripple'],msg:'3D倾斜与波纹点击冲突'},
 {effects:['particles','nebula'],msg:'粒子场与星云雾冲突'},
 {effects:['aurora','waves'],msg:'极光流体与波浪层冲突'}
];

function colorHash(id){
 let h=0;const s=String(id);
 for(let i=0;i<s.length;i++){h=s.charCodeAt(i)+((h<<5)-h);}
 return 'hsl('+(Math.abs(h)%360)+', 60%, 50%)';
}

// 链接打开方式: 'browser'=系统默认浏览器(默认) / 'inner'=应用内窗口(备选)
function getOpenMode(){try{return localStorage.getItem('pfs_open_mode')||'browser'}catch(e){return 'browser'}}
function setOpenMode(m){try{localStorage.setItem('pfs_open_mode',m)}catch(e){}}
function openWork(w){
 // 兼容两种调用: openWork(work对象) / openWork('123456')
 // 多源之后 URL 不能再由 id 硬拼 pixiv 链接 —— nhentai 的作品 id 拼出来是错的。
 const work = (w && typeof w === 'object') ? w : workById(w);
 // 插件源(本地媒体库): 没有外站 URL, 直接让后端打开本地文件
 // 本地媒体库没有外链 → 走"打开本地文件"; 18comic 这类有外链 → 正常开网页。
 if(isPluginSource(work.source||currentSource) && !work.url){ lmOpen(work.id); return; }
 // 兜底拼接也按来源分派(正常情况 _pub 一定给了 url, 这里只是防 workById 造出的裸对象)
 const url = work.url || (work.source==='nhentai' ? 'https://nhentai.net/g/'+work.id+'/'
   : work.source==='iwara' ? 'https://www.iwara.tv/video/'+work.id
   : 'https://www.pixiv.net/artworks/'+work.id);
 // 桌面模式唯一的外链出口。整个 app.js 里 /api/open-work 只能出现这一处 ——
// 回归脚本按 fetch 调用次数断言"纯浏览器分支绝不请求它"(v1.8.1 手机点链接却让
// 电脑弹窗那个 bug 就是这么来的)。多写一处就多一条会复发的老路。
function _openViaBackend(url, mode){
 fetch('/api/open-work',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({url:url,mode:mode||'browser'})})
  .then(r=>r.json()).then(d=>{
    if(d&&d.opened)return;
    _openSynthetic(url);          // 后端回调没注册(极少见) -> 合成 <a> 点击
  })
  .catch(()=>{ _openSynthetic(url); });
}
function _openSynthetic(url){
 const a=document.createElement('a');
 a.href=url;a.target='_blank';a.rel='noopener';
 document.body.appendChild(a);a.click();a.remove();
}

const mode=getOpenMode();
 if(IS_DESKTOP){
  // 桌面模式(WebView2): 只让后端用系统浏览器打开, 绝不在页面里 window.open。
  _openViaBackend(url, mode==='inner'?'inner':'browser');
  return;
 }
 // 纯浏览器(手机 / 平板 / 局域网其它设备): 只在本机跳转。
 // 绝不请求 /api/open-work —— 那个接口是给桌面 WebView2 准备的回调,
 // 手机请求它 = 电脑浏览器弹一个标签、手机上什么都没发生(v1.8.0 真机 bug)。
 // "应用内窗口"在纯浏览器侧没有意义, 统一开新标签。
 const win=window.open(url,'_blank');
 if(win)return;
 // 弹窗被拦(null): 手势栈内合成 <a> 点击, 移动端 Chrome/Safari 都放行
 const a=document.createElement('a');
 a.href=url;a.target='_blank';a.rel='noopener';
 document.body.appendChild(a);a.click();a.remove();
}

// 手工标签: 卡片上最多显示 3 个, 多的折成 +N。点它 = 按这个标签搜(写进搜索框, 可再编辑)
// pixiv 卡片与本地媒体库卡片(workCard / lmCard)共用同一份, 免得两份渲染漂移
function mtCardHTML(w){
 const _mt=(w.mtags||[]);
 if(!_mt.length) return '';
 return '<div class="card-mt">'+_mt.slice(0,3).map(function(t){
   return '<span class="mtag-tag" onclick="event.stopPropagation();mtagSearch(\''+jsq(t)+'\')">#'+lmEsc(t)+'</span>';
 }).join('')+(_mt.length>3?'<span class="mtag-more">+'+(_mt.length-3)+'</span>':'')+'</div>';
}

function workCard(w, idx){
 const c=colorHash(w.id);
 // 插件源(本地媒体库)走专用卡片: 行操作换成打开/定位/复制, 没有 pixiv 的标签/点赞
 if(isPluginSource(w.source||currentSource) && !w.url) return lmCard(w);
 const rawThumb=thumbUrlOf(w);
 // 命中预取缓存就用内存 Blob 的 objectURL —— 零网络、已解码预热
 const _hit=_thumbCache.get(rawThumb);
 const thumbUrl=_hit?_hit.obj:rawThumb;
 // 首屏(全屏可见约 20 张)标成 eager + high，让浏览器优先出图；
 // 其余保持 lazy，滚动到才加载，避免一次性下载上百张挤掉首屏。
 const first = (idx !== undefined && idx < FIRST_SCREEN);
 const loadAttr = first ? ' loading="eager" fetchpriority="high"' : ' loading="lazy" fetchpriority="low"';
 const author=w.userName||'Unknown';
 const title=w.title||'Untitled';
 const _badge = isGlobalView(currentSource)
  ? '<span class="src-badge">'+lmEsc(sourceLabelOf(w.source||'pixiv'))+'</span>' : '';
 // 多选模式下点卡片 = 勾选, 不是打开大图; 勾选只切这一张的 class,
 // 不重排整面墙(200 张重排会闪一下)。
 const _k=(w.source||currentSource||'pixiv')+'|'+w.id;
 const _onClick = selMode ? ("selTap(event,'"+_k+"')") : ("openViewer('"+_k+"')");
 const _cls='card'+(selMode&&selSet.has(_k)?' sel':'')+(w.manHidden?' man-hidden':'');
 const _cb=selMode?'<span class="card-sel"><svg class="ico"><use href="#i-check"/></svg></span>':'';
 // 安全模式关着的时候要能看见"这被我藏了", 否则关掉安全模式也找不到它
 const _ht=(w.manHidden&&!safe)?'<span class="card-hid-tag">安全模式不可见</span>':'';
 // 手工标签: 卡片上最多显示 3 个, 多的折成 +N。点它 = 按这个标签搜(写进搜索框, 可再编辑)
 const _mtHTML=mtCardHTML(w);
 const _hb=w.manHidden?'<button class="card-btn" onclick="event.stopPropagation();unhideOne(\''+_k+'\')" title="恢复可见"><svg class="ico"><use href="#i-eye"/></svg></button>':'';
 return '<div class="'+_cls+'" data-id="'+w.id+'" onclick="'+_onClick+'">'+_cb+_badge+_ht+_mtHTML+
 '<img class="card-img" src="'+thumbUrl+'"'+loadAttr+' decoding="async" style="width:100%;max-height:280px;object-fit:cover;background:'+c+';min-height:80px" onerror="this.onerror=null;this.style.background=\'linear-gradient(135deg,'+c+','+c+'dd)\';this.parentElement.style.minHeight=\'80px\'">'+
 '<div class="card-ov"><div class="card-tt">'+title+'</div><div class="card-au">'+author+'</div>'+
 '<div class="card-act">'+_hb+'<button class="card-btn" onclick="event.stopPropagation();showTags(\''+w.id+'\')" title="加入收藏夹"><svg class="ico"><use href="#i-bookmark"/></svg></button>'+
 '<button class="card-btn" onclick="event.stopPropagation();openWork(workById(\''+w.id+'\'))" title="在浏览器打开"><svg class="ico"><use href="#i-external"/></svg></button></div></div></div>';
}
// 局部变量遮蔽了全局同名函数, 包一层避免 "const thumbUrl=thumbUrl(w)" 直接踩 TDZ
function thumbUrlOf(w){ return thumbUrl(w); }

// ===== 缩略图预取缓存（客户端） =====
// 为什么需要: renderWall() 每次切页都重建整面墙的 <img>, 浏览器要把同样的图重新走
// 一遍网络 + JPEG 解码。服务端 /thumb/ 本身只要 2~7ms, 但 20 张并发下载+解码+布局
// 在这台机器上实测 130~340ms, 视觉上就是"切回来卡一下"。
// 做法: 先把图 fetch 成 Blob 再 createObjectURL, <img src> 直接指向内存块。
//   命中缓存 = 零网络、零解码等待(已经 decode() 预热过), 切几次都一样快。
// 内存: 上限 300 条(约 24MB Blob), 超了按插入顺序 LRU 撤销 objectURL。
const _thumbCache = new Map();     // url -> {obj: objectURL, el: HTMLImageElement}
const _thumbInflight = new Map();  // url -> Promise（同一张图并发去重，不重复下载）
const THUMB_CACHE_MAX = 300;
// 全屏下第一屏能看到的张数。首屏优先加载，其余延后。
const FIRST_SCREEN = 20;

function _thumbEvict(){
 while(_thumbCache.size > THUMB_CACHE_MAX){
  const k = _thumbCache.keys().next().value;   // Map 迭代顺序 = 插入顺序，最早的先淘汰
  const v = _thumbCache.get(k);
  _thumbCache.delete(k);
  try{ URL.revokeObjectURL(v.obj); }catch(e){}
 }
}

function prefetchThumb(url){
 if(!url) return Promise.resolve(null);
 const hit = _thumbCache.get(url);
 if(hit){
  // 命中: 重新插入一次把位置挪到最新，避免常用的条目被 LRU 淘汰
  _thumbCache.delete(url); _thumbCache.set(url, hit);
  return Promise.resolve(hit.obj);
 }
 const run = _thumbInflight.get(url);
 if(run) return run;
 const p = fetch(url, {cache:'force-cache'})
  .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.blob(); })
  .then(function(b){
   const obj = URL.createObjectURL(b);
   const el = new Image();
   el.src = obj;
   // decode() 预热: 浏览器在后台把 JPEG 解成位图, 之后赋给 <img> 直接出像素
   const warm = (el.decode ? el.decode() : Promise.resolve()).catch(function(){});
   return warm.then(function(){
    _thumbCache.set(url, {obj:obj, el:el});
    _thumbEvict();
    return obj;
   });
  })
  .catch(function(){ return null; })   // 取不到就退化成原 URL，不影响显示
  .then(function(v){ _thumbInflight.delete(url); return v; });
 _thumbInflight.set(url, p);
 return p;
}

// 并发受限的批量预取。并发数按总张数自适应，避免一次开几十个连接
function prefetchBatch(urls, concurrency){
 if(!urls || !urls.length) return Promise.resolve();
 let i = 0;
 function worker(){
  if(i >= urls.length) return Promise.resolve();
  const u = urls[i++];
  return prefetchThumb(u).then(worker);
 }
 const runners = [];
 for(let k=0; k<Math.min(concurrency, urls.length); k++) runners.push(worker());
 return Promise.all(runners);
}

// 后台补缓存: 首屏画完之后再拉剩下的，每批 3 张、批间隔 60ms，
// 不跟首屏抢带宽也不长时间占主线程（避免滚动时掉帧）。
let _bgPrefetchSeq = 0;
function _bgPrefetch(urls){
 const seq = ++_bgPrefetchSeq;
 if(!urls || !urls.length) return;
 let i = 0;
 function tick(){
  if(seq !== _bgPrefetchSeq) return;      // 用户又切了页面，旧的这轮作废
  if(i >= urls.length) return;
  const chunk = urls.slice(i, i+3);
  i += 3;
  prefetchBatch(chunk, 3).then(function(){ setTimeout(tick, 60); });
 }
 setTimeout(tick, 200);
}

// wallHTML 的可见性过滤要复用: 预取前 20 张时必须跟渲染用同一套过滤条件，
// 否则"预取的第 20 张"和"显示的第 20 张"不是同一张。
// 安全模式下整源不可见的来源(服务端确实在过滤, 这里只用来说明原因)。
// 这些源整体就是成人向 / 私人收藏, 不是单条 isR18 能判的 —— iwara 没有 R18 字段,
// 本地媒体库是个人文件, 18comic 全是 R18 但也不能靠字段。
const SAFE_HIDDEN_SRC = {
 nhentai: 'nhentai 的作品全部属于 R18',
 iwara: 'iwara 以成人向内容为主',
 localmedia: '本地媒体库是个人收藏',
 '18comic': '18comic 的作品全部属于 R18'
};
function visibleList(list){
 let filtered = (list||[]).filter(function(w){ return !w.isMasked; });
 if(safe) filtered = filtered.filter(function(w){ return !w.isR18 && !w.srcSafeHidden; });
 return filtered;
}
// 本地媒体库卡片：行操作 = 打开文件 / 资源管理器定位 / 复制文件名
// 不渲染 ⭐(pixiv 标签) 和 ❤️(点赞) —— 对本地文件没有意义。
function lmCard(w){
 const c=colorHash(w.id);
 const thumb=thumbUrlOf(w);
 // 主标题 = Telegram 正文(有就优先), 没有才是文件名
 const cap=w.title||'';
 // 副标题 = 原始文件名 —— 只在标题被正文替换时才显示, 免得同一句话写两遍
 const fname=w.description||'';
 const showFn = fname && fname!==cap;
 const title=lmEsc(lmTrim(cap,96));
 const sub=[w.kind==='video'?svgIco('film','ico-xs')+'视频':(w.kind==='image'?svgIco('image','ico-xs')+'图片':svgIco('file','ico-xs')+'其他'),
            w.origin==='wallpaper'?svgIco('brush','ico-xs')+'壁纸':'', 
            lmFmtSize(w.size), lmFmtTime(w.mtime)].filter(Boolean).join(' · ');
 const zeroTag=w.zero?'<span class="lm-zero-tag">0字节 · 文件是空的</span>':'';
 // 没有缩略图的文件(压缩包/PDF 等)不要只剩一块纯色 —— 给个扩展名图标,
 // 否则整面墙看起来像"图全挂了"
 let media='';
 // 0 字节的"视频"不能按视频渲染。它没有一帧可抽, ffmpeg 必然失败,
 // 卡片上会出现一块灰底 + 破图标, 看起来像软件坏了 —— 其实文件本身是空的。
 // 直接给占位 + 显式标注, 让用户一眼看出"这是空文件"而不是"这软件不行"。
 if(w.zero){
  media='<div class="lm-ph lm-ph-dead" style="background:'+c+'"><span>'+svgIco('ban','ico-lg')+'</span><b>0 字节</b></div>';
 }else if(w.kind==='video'||w.kind==='image'){
  media='<img class="card-img" src="'+thumb+'" loading="lazy" '
   +'onerror="lmThumbFail(this)" '
   +'style="width:100%;max-height:280px;object-fit:cover;background:'+c+';min-height:80px">';
 }else{
  media='<div class="lm-ph" style="background:'+c+'"><span>'+svgIco(lmIcoId(w.ext),'ico-lg')+'</span><b>'+lmEsc((w.ext||'').replace('.','').toUpperCase()||'FILE')+'</b></div>';
 }
 // 手机上 📂/📁 没有意义(os.startfile / explorer 只在服务端那台电脑上有),
 // 直接不渲染, 免得用户点了以为坏了。桌面端行为不变。
 const acts = IS_DESKTOP
  ? '<button class="card-btn" title="打开文件" onclick="event.stopPropagation();lmOpen(\''+w.id+'\')">'+svgIco('external')+'</button>'
   +'<button class="card-btn" title="在资源管理器定位" onclick="event.stopPropagation();lmReveal(\''+w.id+'\')">'+svgIco('folder-open')+'</button>'
   +'<button class="card-btn" title="复制文件名" onclick="event.stopPropagation();lmCopy(\''+w.id+'\')">'+svgIco('copy')+'</button>'
  : '<button class="card-btn" title="复制文件名" onclick="event.stopPropagation();lmCopy(\''+w.id+'\')">'+svgIco('copy')+'</button>';
 // 标题常驻显示(本地库要一眼看到是啥内容; pixiv 卡片那种只在悬停显示对文件列表不友好)
 // 有 Telegram 正文时, 正文当主标题、原文件名当小字副标题 —— 两者都要能看到
 // 多选模式下点卡片 = 勾选; 与 workCard 同一套 selSet 键
 const _k=(w.source||currentSource||'localmedia')+'|'+w.id;
 const _onClick = selMode ? ("selTap(event,'"+_k+"')") : ("openViewer('"+_k+"')");
 const _cls='card'+(selMode&&selSet.has(_k)?' sel':'')+(w.manHidden?' man-hidden':'');
 const _cb=selMode?'<span class="card-sel"><svg class="ico"><use href="#i-check"/></svg></span>':'';
 const _ht=(w.manHidden&&!safe)?'<span class="card-hid-tag">安全模式不可见</span>':'';
 return '<div class="'+_cls+'" data-id="'+lmEsc(w.id)+'" onclick="'+_onClick+'">'
  +_cb+_ht+mtCardHTML(w)
  +media
  +'<div class="card-ov"><div class="card-tt">'+title+zeroTag+'</div>'
  +'<div class="card-au" style="font-size:var(--fs-sm);opacity:.8">'+lmEsc(sub)+'</div>'
  +'<div class="card-act">'
  +acts
  +'</div></div>'
  +'<div class="lm-cap" title="'+lmEsc(cap||fname)+'">'+title+zeroTag
  +(showFn?'<div class="lm-fn" title="'+lmEsc(fname)+'">'+lmEsc(lmTrim(fname,72))+'</div>':'')
  +'</div></div>';
}
// 缩略图取不到时(损坏/抽帧失败)退化成带扩展名的占位, 而不是留白
function lmThumbFail(img){
 const card=img.closest('.card');
 if(!card)return;
 const id=card.dataset.id;
 const w=(works||[]).find(function(x){return String(x.id)===String(id);});
 const ext=(w&&w.ext)||'';
 const bg=colorHash(id);
 const d=document.createElement('div');
 d.className='lm-ph';
 d.style.background=bg;
 d.innerHTML='<span>'+svgIco(lmIcoId(ext),'ico-lg')+'</span><b>'+(ext.replace('.','').toUpperCase()||'FILE')+'</b>';
 img.replaceWith(d);
}
function _lmPost(path, id){
 return fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({pid:currentSource,id:String(id)})}).then(function(r){return r.json();});
}
function lmOpen(id){
 _lmPost('/api/local/open', id).then(function(d){
  if(!d.ok){ lmToast('打开失败: '+(d.error||'')); return; }
  // 服务端判定"请求方不是本机"时会拒绝代为打开, 并说明该怎么走。
  // 手机点 📂 就是这个分支 —— 以前这里什么提示都没有, 用户以为是按坏了。
  if(d.opened===false){
   if(d.mode==='stream'){
    // 能在浏览器里看的东西: 直接帮他打开查看器, 别只弹一句话
    lmToast('手机端直接查看 →');
    openViewer('localmedia|'+id);
   }else{
    lmToast(d.hint||'该文件手机端无法打开');
   }
  }
 }).catch(function(){ lmToast('打开失败'); });
}
function lmReveal(id){
 _lmPost('/api/local/reveal', id).then(function(d){
  if(!d.ok){ lmToast('定位失败: '+(d.error||'')); return; }
  // "在资源管理器里定位"只可能发生在服务端那台电脑上 —— 手机点了没有任何意义。
  if(d.revealed===false) lmToast(d.hint||'只能在电脑上定位');
 }).catch(function(){ lmToast('定位失败'); });
}
function lmCopy(id){
 const w=(works||[]).find(function(x){return String(x.id)===String(id);});
 if(!w){ lmToast('找不到条目'); return; }
 // 只复制文件名：真实路径不下发前端，这里也不拼
 const s=w.title||'';
 if(navigator.clipboard&&navigator.clipboard.writeText){
  navigator.clipboard.writeText(s).then(function(){lmToast('已复制文件名');}).catch(function(){lmToast('复制失败');});
 }else{ lmToast('浏览器不支持剪贴板'); }
}

function workById(id){
 const a=(works||[]).find(x=>String(x.id)===String(id));
 return a || {id:id, source:currentSource};
}

function wallHTML(list){
 const filtered = visibleList(list);
 const _srcRow = (sourceList||[]).filter(function(s){ return s.key===currentSource; })[0];
 if(!filtered.length && safe && _srcRow && _srcRow.safeHidden){
  // 整源被安全模式藏了。必须说明原因, 否则用户看到空白只会以为"接进来是坏的"。
  // 判据用服务端回的 safeHidden, 不能拿"0 条"猜 —— 没数据的源也是 0 条。
  const _why = SAFE_HIDDEN_SRC[currentSource] || '该源的内容在安全模式下不可见';
  return '<div class="src-safe-hint">'+svgIco('alert','ico-xs')+'<b>安全模式已开启</b>，'+_why+'，已整源隐藏。'
   + '关闭安全模式即可查看（设置 → 安全模式，或按 <b>S</b> 键切换）。</div>';
 }
 // 传索引: 前 20 张标记为首屏优先(eager/high)，其余 lazy/low
 return filtered.map((w,i)=>workCard(w,i)).join('');
}

let _fetchSeq=0;   // 请求序号: 快速翻页时旧响应后到会覆盖新数据, 守卫丢弃过期响应
let _lastGoodPage=0;   // 最后一次成功渲染的页码(请求失败时回滚, 防页码累积飞页)
async function fetchWorks(retry=0){
 const seq=++_fetchSeq;
 const pageAtRequest=currentPage;   // 发请求时的页码
 try{
  const p=new URLSearchParams({mode:'pixiv',q:searchQuery,tag:tagFilter,coltag:coltagFilter,sort:sortMode,offset:currentPage*pageSize,limit:pageSize,safe: safe ? '1' : '0',source:currentSource});
  // 作者精确筛选(服务端 ?author= 是等值匹配, 不走模糊评分 —— 否则搜「水着」
  // 会把作者名叫「水着大好き」的全部作品按 45 分混进普通结果里)
  if(authorFilter)p.set('author',authorFilter);
  // 目录浏览: 只看这一层(服务端按 _path 的 dirname 精确匹配, 与 kind/zero/大小 是 AND)
  if(_dirOn()&&curDirId)p.set('dir',curDirId);
  // 统计面板专用筛选参数
  if(statsFilter){p.set(statsFilter.type,statsFilter.val);}
  // 插件源(本地媒体库)专属筛选: 类型 / 只看0字节 / 大小下限
  if(isPluginSource(currentSource)){
   const _k=document.getElementById('lm-kind'); if(_k&&_k.value)p.set('kind',_k.value);
   const _z=document.getElementById('lm-zero'); if(_z&&_z.classList.contains('on'))p.set('zero','1');
      // 只看壁纸: 后端 origin=wallpaper(有 project.json 的 Steam 创意工坊目录)
      const _w=document.getElementById('lm-wp'); if(_w&&_w.classList.contains('on'))p.set('origin','wallpaper');
   const _nb=document.getElementById('lm-nobad'); if(_nb&&_nb.classList.contains('on'))p.set('nobad','1');
   const _nw=document.getElementById('lm-nowall'); if(_nw&&_nw.classList.contains('on'))p.set('nowall','1');
      const _s=document.getElementById('lm-size'); if(_s&&_s.value!=='0')p.set('minsize',_s.value);
  }
  const r=await fetch('/api/search?'+p);
  if(!r.ok){throw new Error('HTTP '+r.status)}
  const d=await r.json();
  if(seq!==_fetchSeq){
   // 过期响应(用户已翻到别的页): 数据丢弃, 但分页 UI 仍按当前页刷新
   updatePagination();
   return;
  }
  works=d.items||[];
  totalItems=d.total||0;
  // 目录浏览时把"当前筛选命中多少"挂在面包屑那一行, 用户才不会以为目录卡上的
  // 数字(全部文件)和列表里的(筛选后)对不上
  try{ _dirHitNote(totalItems); }catch(e){}
  totalPages=Math.max(1,Math.ceil(totalItems/pageSize));
  _lastGoodPage=currentPage;
  updatePagination();
 }catch(e){
  console.log('fetchWorks error',e);
  // 失败重试(最多3次, 间隔递增): 429/瞬时抖动自愈
  if(retry<3&&seq===_fetchSeq){
   setTimeout(()=>{if(seq===_fetchSeq)fetchWorks(retry+1)},400*(retry+1));
   return;
  }
  // 重试仍失败且没有更新的请求: 回滚页码到上次成功页(防连点累积飞页)
  if(seq===_fetchSeq&&currentPage!==_lastGoodPage){
   console.log('翻页失败, 回滚到第'+(_lastGoodPage+1)+'页');
   currentPage=_lastGoodPage;
   updatePagination();
  }
 }
}

async function fetchFavs(){
 try{
  const r=await fetch('/api/coltags');
  const d=await r.json();
  folders=(d.tags||d.data||[]).map(t=>({name:t.tag,count:t.count,
   r18:t.r18||0, masked:t.masked||0, color:colorHash(t.tag)}));
 }catch(e){console.log('fetchFavs error',e)}
}

function updatePagination(){
 const totalEl=document.getElementById('page-total');
 const inputEl=document.getElementById('page-input');
 const firstBtn=document.getElementById('page-first');
 const prevBtn=document.getElementById('page-prev');
 const nextBtn=document.getElementById('page-next');
 const lastBtn=document.getElementById('page-last');
 if(totalEl)totalEl.textContent=totalPages;
 if(inputEl)inputEl.value=currentPage+1;
 if(firstBtn)firstBtn.disabled=currentPage<=0;
 if(prevBtn)prevBtn.disabled=currentPage<=0;
 if(nextBtn)nextBtn.disabled=currentPage>=totalPages-1;
 if(lastBtn)lastBtn.disabled=currentPage>=totalPages-1;
 // 灵动岛显示收藏总数。
 // 之前只有 refreshAll() 会写它, 而那里写的是"缩略图缓存张数" —
 // 既语义不对(缓存数≠收藏数), 首页加载时又根本不会调用, 于是永远停在 0。
 updateIslandCount();
}

function updateIslandCount(){
 try{
  const cnt=document.getElementById('island-count');
  if(!cnt)return;
  // 作者视图显示"位作者", 作品视图显示"幅"
  const _u=document.getElementById('island-unit');
  if(viewMode==='authors'){
   if(_u)_u.textContent=' 位作者';
   rollNumber(cnt, _authorList?_authorList.length:0);
   return;
  }
  if(_u)_u.textContent=' 幅';
  const n=(typeof totalItems==='number'&&totalItems>0)?totalItems
          :((typeof works!=='undefined'&&works)?works.length:0);
  rollNumber(cnt, n);
 }catch(e){}
}

function goPage(page){
 if(page<0)page=0;
 if(page>=totalPages)page=totalPages-1;
 if(page===currentPage)return;
 pushUndo();          // 翻页也是状态变更, 可撤销
 currentPage=page;
 renderWall();
 // 翻页后回顶: 不然停留在旧滚动位置, 新页内容看着和旧页一样, 像没翻
 const pg=document.getElementById('pg-search');
 if(pg)pg.scrollTop=0;
}

async function renderWall(){
 // 作者聚合视图走另一套渲染, 但共用同一面墙/同一个容器
 if(viewMode==='authors'){ try{ await renderAuthorWall(); }catch(e){} return; }
 // 目录浏览: 先画面包屑和目录卡。顶层没有"本层文件", 直接收工 ——
 // 否则会白白拉 200 条文件又把它们盖掉。
 let _dirShown=false;
 try{ _dirShown=await renderDirChrome(); }catch(e){}
 if(_dirShown&&!curDirId){
  const _w0=document.getElementById('wall'); if(_w0)_w0.innerHTML='';
  totalItems=0; updateIslandCount(); updatePagination();
  return;
 }
 try{
  await fetchWorks();
  // 每次渲染后刷新诊断条: 数据可能刚被清理过, 缓存不能一直用旧值
  lmDiag();
  const _el=document.getElementById('wall');
  if(!works||!works.length){
   // 目录浏览: "这一层本来就没有直属文件" 和 "筛选把它滤没了" 是两件事,
   // 用同一句"没有符合条件的条目"会让人以为筛选坏了。
   if(_dirOn&&_dirOn()&&curDirId&&_dirData&&_dirData.dir&&(_dirData.dir.files|0)===0){
    _el.innerHTML='<div style="padding:56px 20px;text-align:center;color:var(--sub)">'
     +'<div style="opacity:.45;margin-bottom:10px;display:flex;justify-content:center">'+svgIco('folder','ico-xl')+'</div>'
     +'<div style="font-size:var(--fs-base);margin-bottom:6px">这一层没有直属文件</div>'
     +'<div style="font-size:var(--fs-sm);opacity:.7">文件都在子文件夹里，点上面的文件夹继续往下</div></div>';
    return;
   }
   // 空结果必须有话说。以前筛选条组合出 0 条时整面墙就是空白,
   // 看起来像"图全挂了 / 软件坏了", 用户只能靠反复点筛选去试。
   const _f=[];
   const _wk=document.getElementById('lm-kind'); if(_wk&&_wk.value)_f.push(_wk.options[_wk.selectedIndex].text);
   const _wz=document.getElementById('lm-zero'); if(_wz&&_wz.classList.contains('on'))_f.push('只看 0 字节');
   const _ww=document.getElementById('lm-wp'); if(_ww&&_ww.classList.contains('on'))_f.push('只看壁纸');
   const _wb=document.getElementById('lm-nobad'); if(_wb&&_wb.classList.contains('on'))_f.push('隐藏坏文件');
   const _wn=document.getElementById('lm-nowall'); if(_wn&&_wn.classList.contains('on'))_f.push('不看壁纸');
   const _ws=document.getElementById('lm-size'); if(_ws&&_ws.value!=='0')_f.push(_ws.options[_ws.selectedIndex].text);
   _el.innerHTML='<div style="padding:64px 20px;text-align:center;color:var(--sub)">'+
    '<div style="opacity:.45;margin-bottom:10px;display:flex;justify-content:center">'+svgIco('ghost','ico-xl')+'</div>'+
    '<div style="font-size:var(--fs-base);margin-bottom:6px">没有符合条件的条目</div>'+
    (_f.length?'<div style="font-size:var(--fs-sm);opacity:.75">当前筛选：'+lmEsc(_f.join(' + '))+'</div>':'')+
    '<div style="font-size:var(--fs-sm);opacity:.6;margin-top:8px">换个关键词，或把上面的筛选关掉试试</div></div>';
   return;
  }
  // ── 首屏优先 ──
    // 全屏下第一屏最多约 20 张。先把这 20 张取进内存缓存并 decode 预热，
    // 渲染时 <img src> 直接是 Blob URL —— 卡片一出现就是成品，
    // 不再是"先一堆灰块、再一张张填图"的那种卡顿感。
    // 这段等待被 320ms 的切页滑入动画盖住，视觉上察觉不到；
    // 而第二次切回来是命中缓存，0 等待。
    const _vis = visibleList(works);
    const _firstUrls = _vis.slice(0, FIRST_SCREEN).map(function(w){ return thumbUrlOf(w); });
    // 上限 600ms: 网络真的不行时也不能把渲染卡死，有多少用多少先画出来
    await Promise.race([
     prefetchBatch(_firstUrls, 6),
     new Promise(function(r){ setTimeout(r, 600); })
    ]);
    // 交错动画: 必须**先挂类再插内容**。
    // 顺序反了(innerHTML 后加类)会让新卡片先以 opacity:1 完整显示一帧,
    // 再被 animation 的起始帧拉回透明重播 —— 视觉上就是"先全部显示再跑动效"。
    // 先 remove→重排→add, 新插入的子元素一出现就命中 .rows-in>* 的 backwards 起始帧。
    _el.classList.remove('rows-in');
    void _el.offsetWidth;   // 清掉上一轮的动画状态, 否则同类名不会重播
    _el.classList.add('rows-in');
    _el.innerHTML=wallHTML(works);
    // 首屏之后的那一大片: 低优先级后台补缓存，滚动到时已经是现成的
    _bgPrefetch(_vis.slice(FIRST_SCREEN).map(function(w){ return thumbUrlOf(w); }));
 }catch(e){
  document.getElementById('wall').innerHTML='<div style="padding:40px;color:var(--sub)">加载失败</div>';
 }
}

async function renderFavs(){
 try{
  await fetchFavs();
  // 封面缩略图: 拉每个收藏夹的作品, 取最新一张(安全模式下取最新安全图, 没有则渐变兜底)
  const covers = await Promise.all(folders.map(f =>
    fetch('/api/coltags/'+encodeURIComponent(f.name)+'/works?limit=60')
      .then(r=>r.json()).then(d=>{
        const items=(d.items||[]).filter(w=>!w.isMasked&&(!safe||!w.isR18));
        return items.length ? items[0].id : null;   // items 按收藏时间倒序, [0]即最新
      }).catch(()=>null)
  ));
  document.getElementById('fav-grid').innerHTML=folders.map((f,i)=>{
   const cover=covers[i];
   const coverHTML=cover?'<img src="/thumb/'+cover+'" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover" onerror="this.remove()">':'';
   return '<div class="fav-card" onclick="openFav('+i+')"><div class="fav-card-bg" style="background:linear-gradient(135deg,'+f.color+','+f.color+'88)">'+coverHTML+'</div><div class="fav-card-info"><div class="fav-card-name">'+f.name+'</div><div class="fav-card-count">'+f.count+' 幅</div></div></div>';
  }).join('');
  // 分组数据到这里才真正到位，顺手把岛上的下拉填上（否则只能等切页才填）
  islFillFavSel();
 }catch(e){
  document.getElementById('fav-grid').innerHTML='<div style="padding:40px;color:var(--sub)">加载失败</div>';
 }
}

let pageTransitioning=false;
let _goTimer=null;
function go(targetPage, _noHist){
 // 目标页(高亮映射用): fav-inner 归到 fav
 const navPage=(targetPage==='fav-inner')?'fav':targetPage;
 const cur=document.querySelector('.page.active');
 const next=document.getElementById('pg-'+targetPage);
 if(!next)return;
 if(cur===next)return;
 // v1.16.0: 先把旧页的滚动位置记下来 —— 切完再记就是新页的 0 了
 try{ const _old=(document.documentElement.getAttribute('data-page')||'search');
  const _oe=currentScrollEl();
  if(_oe&&_old)_scrollMemo[_old]=Math.round(_oe.scrollTop||0); }catch(e){}
 // 切页就把搜索框收回去。否则它会以浮层形式盖在新页面上方，
 // 而且非搜索页的岛上没有关闭入口 —— 实测就是这样卡死的。
 closeSearch();
 pushUndo();          // 切页 = 状态变更, 可撤销(侧边栏切换也能撤回)
 if(_goTimer){clearTimeout(_goTimer);_goTimer=null;}
 pageTransitioning=true;
 document.body.classList.add('transitioning');
 document.querySelectorAll('.page').forEach(p=>{p.style.opacity='';p.style.transform='';});
 // 旧页加 exit → CSS 自动播向左滑出
 if(cur&&cur!==next){cur.classList.remove('active');cur.classList.add('exit');}
 // 新页加 active → CSS transition 播入场动画
 next.classList.add('active');
 // 切回搜索页时先把上一轮的卡片 DOM 清掉。
 // 原因: 页面一显形旧卡片就跟着可见了, 而 renderWall() 要等网络回来才换内容,
 // 中间这几百毫秒旧缩略图会完整"闪一遍"。清空后直接进入交错淡入, 没有旧图窗口。
 // (搜索页内部切标签走的是 renderWall() 本身, 页面一直可见、瞬时替换, 所以没这问题)
 if(targetPage==='search'){
  const _w=document.getElementById('wall');
  if(_w)_w.innerHTML='';
 }
 renderForPage(targetPage);
 // v1.16.0: 内部切页记一笔历史。不记的话，手机上按浏览器后退
 // 会直接离开应用，而不是回到上一屏。
 // _noHist 用于「恢复状态时」与「响应 popstate 时」，否则会自己压自己。
 if(!_noHist){
  try{ history.pushState({pfsPage:targetPage},'', '#/'+targetPage); }catch(e){}
 }
 saveAppState();
 // 300ms 后清掉 exit 类
 _goTimer=setTimeout(()=>{
  document.querySelectorAll('.page.exit').forEach(p=>p.classList.remove('exit'));
  document.body.classList.remove('transitioning');
  pageTransitioning=false;
  _goTimer=null;
 },320);
 // 侧边栏高亮
 document.querySelectorAll('.sb-item').forEach((s,i)=>{
  const isActive=(navPage==='search'&&i===0)||(navPage==='fav'&&i===1)||(navPage==='stats'&&i===2)||(navPage==='settings'&&i===3);
  if(s.classList.contains('active')!==isActive){
   s.classList.toggle('active');
  }
 });
 syncSbInd();
}

/* ===== v1.22.16 侧导航滑动指示胶囊(PC) =====
   位置不写死在 CSS: 图标行高会随缩放/分页变化, 用 offsetTop/offsetLeft 现量。
   手机端 .sb-ind 被 display:none, 选中态改走「液体填充」(纯 CSS), 这里空转无害。 */
function syncSbInd(){
 const nav=document.getElementById('sidebar');
 const ind=document.getElementById('sb-ind');
 if(!nav||!ind)return;
 const act=nav.querySelector('.sb-item.active');
 if(!act){ ind.classList.remove('on'); return; }
 ind.style.transform='translate('+(act.offsetLeft-6)+'px,'+(act.offsetTop-10)+'px)';
 ind.classList.add('on');
}
window.addEventListener('resize', function(){ try{ syncSbInd(); }catch(e){} });
if(document.readyState==='loading'){ document.addEventListener('DOMContentLoaded', function(){ setTimeout(syncSbInd,300); }); }
else { setTimeout(syncSbInd, 300); }

function renderForPage(page){
 if(page==='search'){currentPage=0;renderWall();}
 else if(page==='fav')renderFavs();
 else if(page==='fav-inner')openFav(window.currentFavIdx);
 else if(page==='stats')renderStats();
 // 设置页: 快捷键表是按需渲染的(数据在 localStorage, 但 DOM 要重建)
 else if(page==='settings'){ hkLoad(); hkRenderTable(); _initSetNav();
  // 关于与更新: 自启动状态和版本号都要现取(注册表可能被外部改过)
  try{ asLoad(); }catch(e){}
  try{ upLoad(); }catch(e){}
}
 // 分页条只在搜索页显示
 const pagEl=document.getElementById('pagination');
 if(pagEl)pagEl.classList.toggle('show', page==='search');
 _islandForPage(page);
}

/* ===== 灵动岛按页变化 (v1.13.0) =====
   用户反馈：灵动岛在设置页挡住了搜索框，要求"按相应场合变化岛的比例、
   功能也对应场景"。做法：<html> 上的 data-page 属性驱动 CSS。
     搜索页 → 完整岛（搜索框 + 源筛选 + 计数 + 刷新/导入/主题）
     其他页 → 缩成小胶囊：只留当前页名 + 回搜索的入口
   用 CSS 而不是 JS 逐个改 style：切页只改一个属性，
   不会在 320ms 过渡里颤。 */
const PAGE_LABEL = {search:'搜索', fav:'收藏', 'fav-inner':'收藏', stats:'统计', settings:'设置'};
function _islandForPage(page){
 const root = document.documentElement;
 const key = PAGE_LABEL[page] ? page : 'search';
 root.setAttribute('data-page', key);
 const isl = document.querySelector('.island');
 if(!isl) return;
 // 非搜索页的小胶囊里要显示当前页名
 let tag = isl.querySelector('.island-page');
 if(key === 'search'){
  if(tag) tag.remove();
  isl.removeAttribute('title');
  return;
 }
 if(!tag){
  tag = document.createElement('span');
  tag.className = 'island-page';
  isl.insertBefore(tag, isl.firstChild);
 }
 tag.textContent = PAGE_LABEL[key];
 isl.title = '点回搜索页';
 // 各页专属控件的加载（加载不到就等下次切过来再试，不报错）
 if(key==='fav') islFillFavSel();
 else if(key==='settings') _setFindBind();
}

/* ===== 灵动岛各页专属功能 (v1.14.0) ===== */

/* 收藏页：下拉切换分组。
   分组数据来自 /api/coltags，与收藏页的磁贴同一份。
   不做"全部"项：收藏页本身就是分组总览，选空不如直接回顶部。 */
function islFillFavSel(){
 const sel=document.getElementById('isl-fav-sel');
 if(!sel) return;
 const cur=sel.value;
 // ★ 安全模式下要标注"看得到几张"。
 // 实测：「狩」58 条全是 R-18（安全模式下 0 张），
 // 「爽」75 条里 56 条是 R-18（只能看 19 张）。
 // 只显示总数会让人选了分组却看到一片空，以为搜坏了。
 sel.innerHTML='<option value="">分组…</option>'+
  folders.map(f=>{
   // 可见 = 总数 - 被安全模式遮住的 R-18 - 图已失效的
   // ★ 必须同时扣两项：实测「爽」75 条里 56 条 R-18，
   // 剩下 19 条全是封面丢失的（limit_unknown_360.png）。
   // 只扣 R-18 会告诉用户"19 张可见"，点进去一片空。
   const hidden = (f.r18||0) + (f.masked||0);
   const n = safe ? Math.max(0, f.count - hidden) : f.count;
   const tip = safe ? `${n}张可见/共${f.count}` : `${f.count}`;
   return `<option value="${f.name.replace(/"/g,'&quot;')}" data-n="${n}">${f.name} ${tip}</option>`;
  }).join('');
 if(cur) sel.value=cur;
}

function islPickFav(name){
 if(!name) return;
 // ★ 安全模式下全是 R-18 的分组要提前拦住 ——
 // 实测「狩」58 条全 R-18，不提前拦会让人跳过去看一片白。
 const opt=[...document.getElementById('isl-fav-sel').options].find(o=>o.value===name);
 const visible=opt?+opt.dataset.n:null;
 if(visible===0){
  // 全是 R-18 或图已失效，进去就是一片空。直接告诉原因。
  const f=folders.find(x=>x.name===name)||{};
  const reasons=[];
  if(f.r18) reasons.push(`${f.r18} 条 R-18`);
  if(f.masked) reasons.push(`${f.masked} 条图已失效`);
  const why = reasons.length ? reasons.join(' + ') : `共 ${f.count||0} 条`;
  lmToast(safe
   ? `「${name}」当前一张都看不到（${why}）。R-18 需先关安全模式`
   : `「${name}」没有能显示的作品（${why}）`);
  document.getElementById('isl-fav-sel').value='';
  return;
 }
 const idx=folders.findIndex(f=>f.name===name);
 if(idx<0){
  // 下拉的值是分组名，但 folders 里找不到 —— 说明数据刚刷新过，
  // 重拉一次再试，避免"点了没反应"。
  fetchFavs().then(()=>{ islFillFavSel();
   const i2=folders.findIndex(f=>f.name===name);
   if(i2>=0){ go('fav-inner'); openFav(i2); }
  });
  return;
 }
 pushUndo();
 // ★ 不能先 go('fav-inner')再 openFav() —— go() 会调 renderForPage('fav-inner') → openFav()
 // 一次，这里再调一次 = 两次并发 fetch。先回来的那个先写 innerHTML，
 // 后回来的又把它覆盖成空。只调 openFav，它自己会 go('fav-inner')。
 openFav(idx);
}

/* 统计页：重拉统计数据。
   为什么不做"时间范围"：/api/stats 是全量聚合（total/r18/safe/
   top_authors/top_tags/by_year 全部没有时间边界），做个切换器也没数据可切，
   那就是假功能。真正有用的是"刚导入了新东西，数据还是旧的"时刷一下。 */
let _statsBusy=false;
async function islRefreshStats(){
 if(_statsBusy) return;
 const btn=document.getElementById('isl-stats-refresh');
 _statsBusy=true;
 if(btn) btn.classList.add('spin');
 const t0=performance.now();
 try{
  // 服务端每次都 reload_pixiv_if_changed() 重算，本来就没缓存，
  // 不需要 ?fresh=1 这种假参数。cache:'no-store' 防的是浏览器边。
  const r=await fetch('/api/stats',{cache:'no-store'});
  const d=await r.json();
  statsCache=d;
  await renderStats();
  const ms=Math.round(performance.now()-t0);
  lmToast(`统计已刷新 · ${d.total.toLocaleString()} 幅 · ${ms}ms`);
 }catch(e){
  lmToast('统计刷新失败：'+e.message);
 }finally{
  _statsBusy=false;
  if(btn) btn.classList.remove('spin');
 }
}

/* 设置页：搜索设置项。
   10 组 × 百上十项，找具体一项要滚很久。
   做法：定位到命中的那一行并高亮 2.6 秒，
   不隐藏其他行 —— 隐藏会让人不知道自己在哪、也不知道还有多少没命中。 */
let _setFindTimer=null;
function _setFindBind(){
 const inp=document.getElementById('isl-set-q');
 if(!inp||inp.dataset.bound) return;
 inp.dataset.bound='1';
 inp.addEventListener('input',function(){
  clearTimeout(_setFindTimer);
  const q=this.value.trim();
  // 清空就把上次的高亮撞掉，不留残影
  document.querySelectorAll('#pg-settings .set-hit').forEach(el=>el.classList.remove('set-hit'));
  if(!q) return;
  _setFindTimer=setTimeout(()=>_setFindRun(q), 180);
 });
 // Esc 清空并还原
 inp.addEventListener('keydown',function(e){
  if(e.key==='Escape'){
   this.value='';
   document.querySelectorAll('#pg-settings .set-hit').forEach(el=>el.classList.remove('set-hit'));
   this.blur(); e.stopPropagation();
  }
 });
}

function _setFindRun(q){
 const pg=document.getElementById('pg-settings');
 if(!pg) return;
 const ql=q.toLowerCase();
 // 只找「设置项名字 + 描述」，不找全页文本 ——
 // 否则搜"开"会命中十几个无关联的地方。
 // ★ 搜整个 set-item 的文字，不只搜标题。
 // 实测：20 个设置项里有 4 个根本没有 .set-label（高级动效、硬盘盘点等动态渲染块），
 // 只搜 label 会让搜"极光""等高线"这类具体开关名永远搜不到。
 // 但要跳过正在「准备中…」「加载中…」的动态块 ——
 // 它们的文字会变，命中了也没意义。
 const SKIP = /^(准备中|加载中)[…\.]*$/;
 // ★ 先搜设置项，搜不到才回退到分组标题。
 // 原因：分组标题在 DOM 里排在设置项前面，一起 find 会让搜「动效」命中
 // 分组标题「动效标准」，而不是真正要找的「动效强度」设置项。
 const match=(el)=>{
  const t=el.textContent.replace(/\s+/g,' ').trim();
  if(!t || SKIP.test(t)) return false;
  return t.toLowerCase().includes(ql);
 };
 const items=[...pg.querySelectorAll('.set-item')];
 const groups=[...pg.querySelectorAll('.set-group-t')];
 let hit = items.find(match) || groups.find(match) || null;
 document.querySelectorAll('#pg-settings .set-hit').forEach(el=>el.classList.remove('set-hit'));
 if(!hit){ lmToast(`没找到「${q}」`); return; }
 // 同时高亮命中项和它所在的分组标题
 hit.classList.add('set-hit');
 const grp=hit.closest('.set-group');
 if(grp){
  const t=grp.querySelector('.set-group-t');
  if(t) t.classList.add('set-hit');
 }
 hit.scrollIntoView({block:'center', behavior:'smooth'});
 // 2.6s 而不是 1.6s：滚动动画本身要 300~500ms，
 // 高亮太短会让人"滚到了但不知道滚到哪个"。
 setTimeout(()=>{
  document.querySelectorAll('#pg-settings .set-hit').forEach(el=>el.classList.remove('set-hit'));
 }, 2600);
}

// ===== 统计面板 =====
let statsCache=null;
async function renderStats(){
 try{
  if(!statsCache){
   const r=await fetch('/api/stats');
   statsCache=await r.json();
  }
  const d=statsCache;
  // KPI 行
  const ov=document.getElementById('stats-overview');
  if(ov)ov.innerHTML=
   `<div class="stats-kpi"><div class="v">${d.total.toLocaleString()}</div><div class="l" style="display:flex;align-items:center;justify-content:center;gap:6px">${svgIco('bookmark','ico-xs')}总收藏</div></div>`+
   `<div class="stats-kpi"><div class="v">${d.safe.toLocaleString()}</div><div class="l" style="display:flex;align-items:center;justify-content:center;gap:6px">${svgIco('shield','ico-xs')}安全作品</div></div>`+
   `<div class="stats-kpi"><div class="v">${d.r18.toLocaleString()}</div><div class="l" style="display:flex;align-items:center;justify-content:center;gap:6px">${svgIco('flame','ico-xs')}R-18</div></div>`+
   `<div class="stats-kpi"><div class="v">${d.masked.toLocaleString()}</div><div class="l" style="display:flex;align-items:center;justify-content:center;gap:6px">${svgIco('ghost','ico-xs')}已失效</div></div>`;
  // 年度趋势(点击→按年份精确筛选)
  const yrs=document.getElementById('stats-years');
  if(yrs&&d.by_year.length){
   const mx=Math.max(...d.by_year.map(y=>y.count));
   // 对数刻度: 2009 年 1 幅 vs 2026 年 3473 幅, 线性高度下前 11 年柱子不足 2px 等于没画。
   // 155px 是柱区可用高度(容器 200 - 数量 18 - 年份 18 - 两处 6px 间距 - 余量)。
   const lg=c=>Math.max(10,Math.round(Math.log10(Math.max(c,1))/Math.log10(mx)*155));
   yrs.innerHTML=d.by_year.map(y=>
    `<div class="stats-bar-col" title="${y.year}年: ${y.count} 幅" onclick="filterFromStats('year','${y.year}')">`+
    `<div class="stats-bar-n">${y.count}</div>`+
    `<div class="stats-bar" style="height:${lg(y.count)}px"></div>`+
    `<div class="stats-bar-y">${y.year.slice(2)}</div></div>`).join('');
   const sy=document.getElementById('st-sub-year');
   if(sy)sy.textContent=d.by_year[0].year+' — '+d.by_year[d.by_year.length-1].year+' · 点击柱子筛选该年份';
  }
  // 章节副标题: 让每个 01/02/03/04 的右上角说清楚"这一章一共有多少"
  const st=document.getElementById('st-sub-total');
  if(st)st.textContent=d.total.toLocaleString()+' 件作品';
  const sau=document.getElementById('st-sub-au');
  if(sau&&d.top_authors.length)sau.textContent='Top '+Math.min(15,d.top_authors.length)+' · 点击查看该作者';
  // 作者排行(点击→按作者精确筛选)
  const aus=document.getElementById('stats-authors');
  if(aus&&d.top_authors.length){
   aus.innerHTML=d.top_authors.slice(0,15).map((a,i)=>{
    const nm=a.name.replace(/</g,'&lt;');
    const q=encodeURIComponent(a.name);
    return `<div class="srow" onclick="filterFromStats('author','${q}')">`+
    `<span class="rank">${i+1}</span><span class="nm">${nm}</span><span class="ct">${a.count}</span></div>`;
   }).join('');
  }
  // 标签云(字号按频率, 点击→按标签精确筛选)
  const tgs=document.getElementById('stats-tags');
  if(tgs&&d.top_tags.length){
   // 字号统一: 原来按频率在 11~21px 之间跳, 一屏里七八种字号, 看着就是乱。
   // 热度改用数量小字表达, 整齐且信息更准。
   tgs.innerHTML=d.top_tags.slice(0,30).map(t=>{
    const q=encodeURIComponent(t.tag);
    return `<span class="stats-tag" title="${t.count} 幅" onclick="filterFromStats('tag','${q}')">`+
     `${t.tag.replace(/</g,'&lt;')}<i>${t.count}</i></span>`;
   }).join('');
  }
 }catch(e){console.log('renderStats error',e)}
}

// 统计跳转: 专用精确筛选(不走搜索框模糊匹配)
// type: 'author' | 'year' | 'tag';  val: 已 encodeURIComponent 的值
function filterFromStats(type,val){
 pushUndo();
 // 清掉搜索词, 走专用参数
 searchQuery='';
 const input=document.querySelector('.search-float input');
 if(input)input.value='';
 tagFilter='';coltagFilter='';
 currentPage=0;
 statsFilter={type:type,val:decodeURIComponent(val)};
 // 关键: 切回搜索页让用户看到筛选结果(之前只渲染了 wall 但人还停在统计页 = "点了没反应")
 const cur=document.querySelector('.page.active');
 if(!cur||cur.id!=='pg-search')go('search');
 else renderWall();
}

// ===== 图片查看器 =====
let viewerList=[];   // 当前查看的作品列表
let viewerIdx=0;     // 当前索引
function openViewer(key){
 // key 可以是 "source|id"(全局视图: 各源 id 体系不同, 光凭 id 可能撞车)
 // 也可以只传 id(旧调用/单源视图, 保持原行为)
 let wantSrc='', id=key;
 if(typeof key==='string' && key.indexOf('|')>0){
  const a=key.split('|'); wantSrc=a[0]; id=a[1];
 }
 // 在当前 works 里找(也支持 inner-wall)
 const src=works&&works.length?works:[];
 viewerList=src.filter(w=>!w.isMasked&&(!safe||!w.isR18));
 viewerIdx=viewerList.findIndex(function(w){
  if(String(w.id)!==String(id)) return false;
  return !wantSrc || String(w.source||'pixiv')===wantSrc;
 });
 if(viewerIdx<0)return;
 const v=document.getElementById('viewer');
 if(v)v.classList.add('open');
 showViewerItem();
}
function showViewerItem(){
 const w=viewerList[viewerIdx];
 if(!w)return;
 const img=document.getElementById('viewer-img');
 const vid=document.getElementById('viewer-video');
 const fb=document.getElementById('viewer-fallback');
 const info=document.getElementById('viewer-info');
 const cnt=document.getElementById('viewer-count');
 // 图片 / 视频 / 无法预览 三种分流。必须先释放另一侧的媒体资源, 否则翻页时
 // 旧视频会继续占着服务端的一个流名额(6 个名额用完就开始回 503)。
 const isVid=isVideoWork(w);
 // 本地媒体库里 39 个压缩包/PDF/exe/swf/分卷 —— 浏览器没有任何内建查看器。
 // 以前这里会去拉 /media/ 然后被当成二进制, <img> 只能显示碎图,
 // 看起来像"文件坏了"。现在直接给说明卡。
 const canShow = !(w.source==='localmedia' && w.kind!=='video' && w.kind!=='image');
 if(w.source==='localmedia' && w.zero){
  // 0 字节: 什么都放不了, 也不能说"只能在电脑上打开"(电脑上也打不开)。
  // 给一张说明卡, 把真实原因写出来 —— 这是本地库里最容易让用户误解的一类。
  if(vid){ try{vid.pause();}catch(e){} vid.style.display='none'; vid.removeAttribute('src'); vid.load(); }
  if(img){ img.style.display='none'; img.onerror=null; img.removeAttribute('src'); }
  if(fb){
   const ext=((w.ext||'').replace('.','').toUpperCase())||'FILE';
   fb.innerHTML='<span class="vf-icon">'+svgIco('ban','ico-lg')+'</span>'
    +'<div class="vf-main">这个文件是空的（0 字节）</div>'
    +'<div class="vf-sub">磁盘上它确实一个字节都没有，不是软件读不出来。<br>'
    +'通常是某次批量下载中断留下的半成品 —— 内容从来没有真正写入过。<br>'
    +'（文件名：'+((w.description||w.title||'').replace(/</g,'&lt;'))+'）</div>';
   fb.style.display='block';
  }
 }else if(isTextWork(w)){
  // 纯文本内嵌: 浏览器本来就能显示 txt, 之前只给"打不开"说明卡纯属浪费。
  // 用 fetch + 自己解编码而不是塞进 <iframe>: /media/ 带 Content-Type 是
  // application/octet-stream(我们按扩展名判定, txt 没进 _MEDIA_MIME),
  // iframe 会触发下载而不是显示。
  if(vid){ try{vid.pause();}catch(e){} vid.style.display='none'; vid.removeAttribute('src'); vid.load(); }
  if(img){ img.style.display='none'; img.onerror=null; img.removeAttribute('src'); }
  if(fb){
   fb.innerHTML='<span class="vf-icon">'+svgIco('file-text','ico-lg')+'</span><div class="vf-main">正在读取…</div>';
   fb.style.display='block';
   (async function(){
    let txt='';
    try{
     const r=await fetch(mediaUrl(w));
     if(!r.ok) throw new Error('HTTP '+r.status);
     // 中文 txt 十有八九是 GBK。UTF-8 解出来会有大量 \ufffd,
     // 那种情况回退 GBK —— TextDecoder('gbk') 在 Chromium 里是内置的。
     const buf=await r.arrayBuffer();
     txt=new TextDecoder('utf-8',{fatal:false}).decode(buf);
     const bad=(txt.match(/\ufffd/g)||[]).length;
     if(bad>3){
      try{ txt=new TextDecoder('gbk',{fatal:false}).decode(buf); }catch(e){}
     }
     if(!txt.trim()) txt='(文件是空的)';
     // 控件字符会让整个查看器排版错乱, 统一换成可见占位
     txt=txt.replace(/\u0000/g,'␀');
    }catch(e){
     txt='读取失败：'+e.message;
    }
    fb.innerHTML='<span class="vf-icon">'+svgIco('file-text','ico-lg')+'</span>'
     +'<div class="vf-main">'+((w.description||w.title||'').replace(/</g,'&lt;'))+'</div>'
     +'<pre class="vf-text">'+txt.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')+'</pre>';
   })();
  }
 }else if(isVid){
  if(img){ img.style.display='none'; img.onerror=null; img.removeAttribute('src'); }
  if(fb)fb.style.display='none';
  if(vid){
   vid.style.display='block';
   const want=mediaUrl(w);
   // 同一地址不要重复赋 src —— 每次赋值都会让浏览器丢弃进度重新请求。
   if(vid.getAttribute('src')!==want){
    vid.setAttribute('src',want);
    vid.load();
   }
  }
 }else if(!canShow){
  if(vid){ try{vid.pause();}catch(e){} vid.style.display='none'; vid.removeAttribute('src'); vid.load(); }
  if(img){ img.style.display='none'; img.onerror=null; img.removeAttribute('src'); }
  if(fb){
   const ext=((w.ext||'').replace('.','').toUpperCase())||'FILE';
   fb.innerHTML='<span class="vf-icon">'+svgIco(lmIcoId(w.ext),'ico-lg')+'</span>'
    +'<div class="vf-main">'+ext+' 无法在浏览器里预览</div>'
    +'<div class="vf-sub">这类文件只能在电脑上打开<br>（标题：'+(w.title||'').replace(/</g,'&lt;')+'）</div>';
   fb.style.display='block';
  }
 }else{
  if(vid){ try{vid.pause();}catch(e){} vid.style.display='none'; vid.removeAttribute('src'); vid.load(); }
  if(fb)fb.style.display='none';
  if(img){
   img.style.display='';
   // 本地图片走 /media/ 出原图(库里最大才 2MB); 其他源走原来的查看器大图
   let big=(w.source==='localmedia')?mediaUrl(w):viewerUrl(w);
   img.src=big;
   img.onerror=function(){this.onerror=null;this.src=thumbUrlOf(w);};
  }
 }
 // 信息行: 本地媒体库给"类型·格式·大小", 其他源保持原来的"作者 · 页数P"
 let _va;
 if(w.source==='localmedia'){
  _va=[(w.ext||'').replace('.','').toUpperCase(),(w.size?lmFmtSize(w.size):'')].filter(Boolean).join(' · ');
 }else{
  _va=(w.userName||'').replace(/</g,'&lt;')+' · '+(w.pageCount||1)+'P';
 }
 const _kindTxt=(w.kind==='video'?svgIco('film','ico-xs'):'');
 if(info)info.innerHTML='<div class="vt">'+_kindTxt+(w.title||'').replace(/</g,'&lt;')+'</div><div class="va">'+_va+'</div>';
 if(cnt)cnt.textContent=(viewerIdx+1)+' / '+viewerList.length;
 const prev=document.getElementById('viewer-prev');
 const next=document.getElementById('viewer-next');
 if(prev)prev.style.display=viewerIdx>0?'flex':'none';
 if(next)next.style.display=viewerIdx<viewerList.length-1?'flex':'none';
}
function viewerNav(dir){
 const ni=viewerIdx+dir;
 if(ni<0||ni>=viewerList.length)return;
 viewerIdx=ni;
 showViewerItem();
}
function closeViewer(){
 const v=document.getElementById('viewer');
 if(v)v.classList.remove('open');
 // 必须真的断开 —— 只把查看器 display:none 的话, <video> 内部连接还在,
 // 服务端那条流会一直挂着(占 6 个并发名额之一)。关 6 次之后整个本地媒体库
 // 就再也播不了了, 而且用户完全看不出原因。
 const vid=document.getElementById('viewer-video');
 if(vid){
  try{ vid.pause(); }catch(e){}
  vid.removeAttribute('src');
  try{ vid.load(); }catch(e){}   // load() 空 src 才会真正 abort 当前请求
  vid.style.display='none';
 }
 // 大图也清掉: 4K 原图解码后占几十 MB, 关掉后没必要留着
 const img=document.getElementById('viewer-img');
 if(img)img.removeAttribute('src');
}

let _favSeq=0;   // 防并发：快点切分组时，只让最后一次的结果落地
/* 分组内作品缓存。搜索是纯客户端过滤 —— 分组本来就一次性全量拉下来了
   (实测最大 439 条), 再打一遍接口只会让输入框有延迟。 */
let _innerItems=[];
let _innerName='';

async function openFav(idx){
 window.currentFavIdx=idx;
 const f=folders[idx];
 if(!f)return;
 const seq=++_favSeq;
 document.getElementById('inner-title').textContent=f.name;
 _innerName=f.name;
 // 换分组时清空搜索框, 否则上一个分组的词会套到新分组上(看起来像分组是空的)
 const qi=document.getElementById('inner-q'); if(qi)qi.value='';
 try{
  const r=await fetch('/api/coltags/'+encodeURIComponent(f.name)+'/works');
  const d=await r.json();
  const items=d.items||[];
  if(seq!==_favSeq) return;   // 已经切到别的分组了, 这次结果丢掉
  _innerItems=items;
  filterInner();
 }catch(e){
  if(seq!==_favSeq) return;
  _innerItems=[];
  document.getElementById('inner-wall').innerHTML='<div style="padding:40px;color:var(--sub)">加载失败</div>';
  _innerMeta(0,0);
 }
 if(seq===_favSeq) go('fav-inner');   // 页面 id 是 pg-fav-inner, 不是 pg-inner!
}

function _innerMeta(shown,total){
 const el=document.getElementById('inner-meta');
 if(!el)return;
 const q=(document.getElementById('inner-q')||{}).value||'';
 if(!String(q).trim()){ el.textContent=''; el.classList.remove('on'); return; }
 el.classList.add('on');
 el.textContent=(shown===total?('共 '+total+' 幅'):(shown+' / '+total+' 幅命中'));
}

function filterInner(){
 const el=document.getElementById('inner-wall');
 if(!el)return;
 const inp=document.getElementById('inner-q');
 const q=((inp&&inp.value)||'').trim().toLowerCase();
 const x=document.getElementById('inner-q-x');
 if(x)x.classList.toggle('on',!!q);
 // 先按可见性过滤(和 wallHTML 的渲染条件一致), 否则会出现
 // "8 幅命中"但墙上一张都没有 —— 那 8 张全是 R18 / 已失效
 let items=visibleList(_innerItems||[]);
 const _visTotal=items.length;
 if(q){
  const toks=q.split(/\s+/).filter(Boolean);
  items=items.filter(function(w){
   const hay=((w.title||'')+' '+(w.userName||'')+' '+(w.description||'')+' '+
     (w.tags||[]).map(function(t){return (t&&t.tag)||t||''}).join(' ')).toLowerCase();
   return toks.every(function(t){return hay.indexOf(t)>=0;});
  });
 }
 _innerMeta(items.length,_visTotal);
 if(!items.length){
  el.innerHTML='<div style="padding:48px 20px;text-align:center;color:var(--sub)">'
   +'<div style="opacity:.45;margin-bottom:10px;display:flex;justify-content:center">'+svgIco('ghost','ico-xl')+'</div>'
   +(q?'这个分组里没有匹配「'+lmEsc(q)+'」的作品':'这个分组还没有作品')+'</div>';
  return;
 }
 el.classList.remove('rows-in'); void el.offsetWidth; el.classList.add('rows-in');
 el.innerHTML=wallHTML(items);
}
function clearInnerQuery(){
 const inp=document.getElementById('inner-q');
 if(inp)inp.value='';
 filterInner();
}

// ===== 刷新(灵动岛🔄/F5): 重渲染当前页 + 强制重载图片 =====
async function refreshAll(){
 // 旋转动画
 const btn=document.getElementById('refresh-btn');
 if(btn){
  btn.style.transition='transform .6s cubic-bezier(.22,1.4,.36,1)';
  btn.style.transform='rotate(360deg)';
  setTimeout(()=>{btn.style.transition='none';btn.style.transform='rotate(0deg)';void btn.offsetWidth;btn.style.transition='';},650);
 }
 // 清统计缓存(收藏数变化后统计也要新)
 statsCache=null;
 // 来源计数也跟着刷(换了 nhentai.json / 重新导入后要立刻反映)
 loadSources();
 // 找当前页重渲染
 const cur=document.querySelector('.page.active');
 const page=cur?cur.id.replace('pg-',''):null;
 if(page==='search'){
  await fetchWorks();
  document.getElementById('wall').innerHTML=wallHTML(works);
 }else if(page==='fav'){
  await fetchFavs();
  renderFavs();
 }else if(page==='fav-inner'){
  openFav(window.currentFavIdx);
 }else if(page==='stats'){
  renderStats();
 }
 // 强制重载当前页所有缩略图(绕过缓存: 加时间戳查询参数)
 // 场景: 预载刚下完/占位图被真图替换, img 标签还挂着旧地址
 document.querySelectorAll('.page.active img').forEach(img=>{
  const src=img.getAttribute('src')||'';
  if(src.startsWith('/thumb/')){
   const base=src.split('?')[0];
   img.src=base+'?v='+Date.now();
  }
 });
 // 灵动岛计数也更新(用收藏总数, 不是缓存张数)
 updateIslandCount();
}

/* 搜索框开/关的唯一出口。
   实测原来的 bug：在搜索页打开后切到设置页，
   浮层仍以 open/opacity:1 挂在屏幕上，而 Esc / 点空白 / 再点图标
   三种方式全都关不掉（togSearch 在非搜索页只会往回跳）。
   现在统一走 closeSearch()，且它在任何页面都生效。 */
function closeSearch(){
 const p=document.getElementById('search-p');
 const tb=document.getElementById('tag-bar');
 if(!p || !p.classList.contains('open')) return false;
 p.classList.remove('open');
 if(tb) tb.classList.remove('open');
 // 顺手收回搜索历史弹层，否则关了框它还挂在下面
 try{ if(typeof hideSearchHistory==='function') hideSearchHistory(); }catch(e){}
 // 本地媒体库筛选面板挂在搜索框下面, 搜索框一关它也得跟着收
 try{ if(typeof lmPopClose==='function') lmPopClose(); }catch(e){}
 return true;
}
function isSearchOpen(){
 const p=document.getElementById('search-p');
 return !!(p && p.classList.contains('open'));
}

function togSearch(){
 // ★ 已经打开就直接关 —— 不管当前在哪个页。
 // （之前非搜索页时会先 go('search')，导致搜索框永远只能越开越多）
 if(isSearchOpen()){ closeSearch(); return; }
 // 非搜索页时这颗按钮是"回搜索页"入口 —— 先切回去，再展开搜索框。（岛在其他页缩成小胶囊，但搜索框元素仍在 DOM 里）
 const curPage = document.documentElement.getAttribute('data-page') || 'search';
 if(curPage !== 'search'){
  go('search');
  // go() 有 320ms 过渡，等页面真的切过去再展开
  setTimeout(() => { const p2=document.getElementById('search-p');
    const tb2=document.getElementById('tag-bar');
    if(p2 && tb2 && !p2.classList.contains('open')){ p2.classList.add('open'); tb2.classList.add('open'); }
    if(p2) p2.querySelector('input').focus(); }, 340);
  return;
 }
 const p=document.getElementById('search-p');
 const tb=document.getElementById('tag-bar');
 p.classList.toggle('open');
 tb.classList.toggle('open');
 if(p.classList.contains('open'))p.querySelector('input').focus();
}

document.addEventListener('DOMContentLoaded',function(){
 // 视图缩放与快捷键必须在第一次绘制前恢复 —— 否则用户会先看到 100% 的
 // 界面再"跳"到 140%, 像个闪屏。
 zoomInit();
 hkLoad();
 loadGridW();   // 网格宽度也要在首屏前恢复，否则先看到 88% 再跳到自己的值
 // ===== 搜索框：点浮层之外任何地方都关。
 // 实测原来没有任何外部点击处理，打开后只能靠再点一次图标 ——
 // 而非搜索页的岛上又没有那颗图标。
 // 用 pointerdown 而不是 click：拖选文字时不会误关。
 document.addEventListener('pointerdown',function(ev){
  if(!isSearchOpen()) return;
  const panel=document.getElementById('search-p');
  const tagbar=document.getElementById('tag-bar');
  const hist=document.getElementById('search-hist');
  if(!panel) return;
  if(panel.contains(ev.target)) return;
  if(tagbar && tagbar.contains(ev.target)) return;
  if(hist && hist.contains(ev.target)) return;
  // v1.22.12: 本地媒体库筛选面板 #lm-pop 是挂在搜索框下面的弹出层(不在 search-p 几何范围内)。
  // 不放过它 -> 点面板里任何一颗按钮都被当成"点外面", 直接 closeSearch 把搜索框+面板一起收掉。
  const lmpop=document.getElementById('lm-pop');
  if(lmpop && lmpop.contains(ev.target)) return;
  // v1.22.15: 手工标签弹层 #mtag-pop 同样是挂在页面底部的弹出层(不在 search-p 里)。
  // 搜索框开着的时候在弹层里点「新建/加上去」会被当成"点外面" -> 搜索框直接收掉。
  const mtpop=document.getElementById('mtag-pop');
  if(mtpop && mtpop.contains(ev.target)) return;
  // 岛上那颗搜索按钮自己处理开关，这里放行避免开完立刻被关
  const btn=ev.target.closest && ev.target.closest('.island-btn[onclick="togSearch()"]');
  if(btn) return;
  closeSearch();
 }, true);
 const input=document.querySelector('.search-float input');
 if(input){
  let _searchDebounce=null;
  input.addEventListener('input',function(){
   searchQuery=this.value.trim();
   if(searchQuery)statsFilter=null;   // 用户主动输入搜索词时清掉统计筛选
   // 防抖 250ms: 打字过程不发请求(防 429 限流), 停顿才搜
   clearTimeout(_searchDebounce);
   _searchDebounce=setTimeout(()=>renderWall(),250);
  });
  input.addEventListener('keydown',function(e){
   if(e.key==='Enter'){pushUndo();searchQuery=this.value.trim();if(searchQuery)statsFilter=null;currentPage=0;renderWall();addSearchHistory(searchQuery);hideSearchHistory();}
  });
  // ---- 搜索历史: 聚焦显示 / 失焦隐藏 / ↑↓选择 / 点击回填 ----
  input.addEventListener('focus',function(){showSearchHistory();});
  document.addEventListener('mousedown',function(e){
   const sf=document.getElementById('search-p');
   if(sf&&!sf.contains(e.target))hideSearchHistory();
  });
  }
  // 网络熔断提示: 无代理/代理没开时, 卡片会全是占位图。不告诉用户原因的话,
  // 只会以为"这软件坏了"。定时轮询 /api/health 的 net 字段并显示横幅。
  checkNetHint();
  setInterval(checkNetHint, 15000);
  });

  // ===== 网络状态横幅 =====
  async function checkNetHint(){
  try{
  const r=await fetch('/api/health');
  if(!r.ok)return;
  const h=await r.json();
  const net=h.net||{};
  let el=document.getElementById('net-banner');
  const bad=net.open||(net.has_proxy===false);
  if(!bad){ if(el)el.style.display='none'; return; }
  if(!el){
  el=document.createElement('div');
  el.id='net-banner';
  el.style.cssText='position:fixed;left:50%;transform:translateX(-50%);top:14px;z-index:9998;'
   +'background:linear-gradient(90deg,#7a5c12,#5c4410);color:#ffe9a8;padding:10px 18px;border-radius:12px;'
   +'font-size:var(--fs-base);box-shadow:0 6px 22px rgba(0,0,0,.45);border:1px solid rgba(255,220,120,.28);'
   +'max-width:min(680px,92vw);line-height:1.55;';
  document.body.appendChild(el);
  }
  const why=net.reason||(net.has_proxy===false?'未检测到可用代理':'网络不可用');
  const tip=net.open?`<br><span style="opacity:.85">已暂停下载, ${net.retry_in}s 后自动重试</span>`:'';
  el.innerHTML=svgIco('alert','ico-xs')+' <b>图片暂时无法下载</b> —— '+why
  +'<br><span style="opacity:.85">缩略图需要能访问 i.pximg.net。请在设置里填好代理(如 http://127.0.0.1:10808)后重试。</span>'+tip;
  el.style.display='block';
  }catch(e){}
  }

// ===== 搜索历史 (localStorage, 最近 20 条) =====
const SH_KEY='pfs_search_history';
const SH_MAX=20;
let shSelIdx=-1;
function getSearchHistory(){
 try{return JSON.parse(localStorage.getItem(SH_KEY)||'[]');}catch(e){return[];}
}
function addSearchHistory(q){
 if(!q)return;
 let h=getSearchHistory().filter(x=>x!==q);
 h.unshift(q);h=h.slice(0,SH_MAX);
 try{localStorage.setItem(SH_KEY,JSON.stringify(h));}catch(e){}
}
function removeSearchHistory(q){
 let h=getSearchHistory().filter(x=>x!==q);
 try{localStorage.setItem(SH_KEY,JSON.stringify(h));}catch(e){}
 renderSearchHistory();
}
function clearSearchHistory(){
 try{localStorage.removeItem(SH_KEY);}catch(e){}
 hideSearchHistory();
}
function renderSearchHistory(){
 const box=document.getElementById('search-history');
 if(!box)return;
 const h=getSearchHistory();
 if(!h.length){box.innerHTML='<div class="sh-empty">暂无搜索记录</div>';return;}
 box.innerHTML=h.map((q,i)=>`<div class="sh-item${i===shSelIdx?' sel':''}" data-q="${q.replace(/"/g,'&quot;')}"><span style="display:inline-flex;opacity:.55">${svgIco('clock','ico-xs')}</span><span class="sh-txt">${q.replace(/</g,'&lt;')}</span><span class="sh-del" data-del="${q.replace(/"/g,'&quot;')}">${svgIco('x','ico-xs')}</span></div>`).join('')+'<div class="sh-clear" onclick="clearSearchHistory()">清空全部历史</div>';
 box.querySelectorAll('.sh-item').forEach(el=>{
  el.addEventListener('click',function(ev){
   if(ev.target.classList.contains('sh-del')){ev.stopPropagation();removeSearchHistory(this.dataset.del||ev.target.dataset.del);return;}
   const q=el.dataset.q;const input=document.querySelector('.search-float input');
   if(input){input.value=q;searchQuery=q;renderWall();}
   addSearchHistory(q);hideSearchHistory();
  });
 });
}
function showSearchHistory(){shSelIdx=-1;renderSearchHistory();const box=document.getElementById('search-history');if(box)box.classList.add('show');}
function hideSearchHistory(){const box=document.getElementById('search-history');if(box)box.classList.remove('show');}

// 侧键撤回(X1/X2): 必须在 mousedown 阶段 preventDefault ——
// WebView2 在 mousedown 时触发原生历史后退, 等 mouseup 早就导航走了。
// 语义: 应用级撤销(回到上一操作前状态), 不是浏览器后退。
let _sideBtnHandled=0;   // 时间戳: mousedown 处理过, 300ms 内 mouseup 不重复触发
document.addEventListener('mousedown',e=>{
 if(e.button===3||e.button===4){
  e.preventDefault();   // 挡掉 WebView2 原生后退/前进
  e.stopPropagation();
  _sideBtnHandled=Date.now();
  doUndo();
 }
},{capture:true});
// mouseup 兜底(仅当 mousedown 被别的层吃掉时才生效)
document.addEventListener('mouseup',e=>{
 if((e.button===3||e.button===4)&&Date.now()-_sideBtnHandled>300){
  doUndo();
 }
});

let mouseGestureStart=null;
document.addEventListener('mousedown',e=>{
 if(e.button===2)mouseGestureStart={x:e.clientX,y:e.clientY};
});

document.addEventListener('mousemove',e=>{
 if(!mouseGestureStart)return;
 const dx=e.clientX-mouseGestureStart.x;
 const dy=e.clientY-mouseGestureStart.y;
 if(Math.sqrt(dx*dx+dy*dy)>80){
  doUndo();
  mouseGestureStart=null;
 }
});

document.addEventListener('mouseup',e=>{
 if(e.button===2)mouseGestureStart=null;
});

document.addEventListener('contextmenu',e=>e.preventDefault());

// 查看器打开时滚轮切换
document.addEventListener('wheel',e=>{
 const v=document.getElementById('viewer');
 if(!v||!v.classList.contains('open'))return;
 if(e.deltaY>0)viewerNav(1);
 else if(e.deltaY<0)viewerNav(-1);
},{passive:true});

// ── 快捷键分发 (v1.10.0 改为可自定义) ──────────────────────────
// 改造要点: 以前每个动作都是硬编码 `if(e.key==='F5')`，改键功能会变成摆设
// ——用户在设置里改了 F5，这里照样按 F5 刷新。所以先把"按键 → 动作 id"
// 建成查表, 再统一分发; 只有确实无法配置的(鼠标侧键、滚轮)才留在原地。
//
// 分发顺序不能乱:
//   1) 改键捕获模式(_hkCapturing)已经在 capture 阶段吃掉了, 这里看不到
//   2) 查看器打开时优先处理查看器自己的键(它有自己的语义空间)
//   3) 输入框里不拦 Home/End/Backspace —— 那是文本编辑操作
//   4) 最后才查表分发
if(!_hotkeys) hkLoad();

function hkMatch(ev, keys){
 // 把配置里的 "Ctrl+Shift+Z" 跟真实事件比对。
 // 只比较必要的修饰键: 配置里没写 Shift, 那么按下 Shift 就不该算命中
 // (否则 Shift+F5 会被当成 F5)。
 if(!keys) return false;
 const parts=keys.split('+');
 const key=parts[parts.length-1];
 const needCtrl=parts.indexOf('Ctrl')>=0;
 const needAlt=parts.indexOf('Alt')>=0;
 const needShift=parts.indexOf('Shift')>=0;
 const needMeta=parts.indexOf('Meta')>=0;
 if(!!ev.ctrlKey!==needCtrl) return false;
 if(!!ev.altKey!==needAlt) return false;
 if(!!ev.shiftKey!==needShift) return false;
 if(!!ev.metaKey!==needMeta) return false;
 // 按键名归一后比对。注意 Ctrl+= 和 Ctrl+Shift+= 产生的 e.key 是 '=' 与 '+'
 let k=ev.key;
 if(k===' ') k='Space';
 else if(k && k.length===1) k=k.toUpperCase();
 const up=(k||'').toUpperCase();
 const map={'ARROWDOWN':'↓','ARROWUP':'↑','ARROWLEFT':'←','ARROWRIGHT':'→',
            'ESCAPE':'Esc','DELETE':'Delete','BACKSPACE':'Backspace'};
 if(map[up]) k=map[up];
 if(k.toUpperCase()===key.toUpperCase()) return true;
 // = 与 + 的别名: 键盘上同一个物理键, 美式布局下 Shift 与否得到不同字符
 const aliasOK=(key==='='&&k==='+')||(key==='+'&&k==='=')
             ||(key==='-'&&k==='_')||(key==='_'&&k==='-');
 return aliasOK;
}

/* v1.16.0: Home/End 回顶/回底。
   作用于「当前页真正的滚动容器」—— .page 自己 overflow-y:auto，
   而 body/window 都是 overflow:hidden，所以不能用 window.scrollTo。 */
/* v1.16.0: 滚动时持续记住当前位置（节流 250ms）。
   直接监听 document 的 scroll（capture），因为 .page 自己才是滚动容器。 */
let _scrollMemoTimer=null;
document.addEventListener('scroll',function(ev){
 const t=ev.target;
 if(!t||!t.classList||!t.classList.contains('page'))return;
 clearTimeout(_scrollMemoTimer);
 _scrollMemoTimer=setTimeout(function(){
  const dpg=(document.documentElement.getAttribute('data-page')||'search');
  if(!_scrollLocked(dpg))_scrollMemo[dpg]=Math.round(t.scrollTop||0);
 },250);
},true);

/* 浏览器后退/前进：回到应用内上一屏，而不是离开应用。 */
window.addEventListener('popstate',function(e){
 const t=e.state&&e.state.pfsPage;
 if(t){ go(t,true); return; }
 // 没有我们记的状态（比如从外部进来的第一条）→ 按快照恢复
 if(_restoreState&&_restoreState.page)go(_restoreState.page,true);
});

/* 页面被隐藏 / 卸载前存一次，尽量不丢状态。 */
window.addEventListener('pagehide',function(){ saveAppState(); });
document.addEventListener('visibilitychange',function(){
 if(document.visibilityState==='hidden')saveAppState();
});

/* v1.16.0: #pg-settings 上有 scroll-behavior:smooth，
   直接赋值 el.scrollTop=900 会被当成"平滑滚动"而不生效（实测读回来还是 0）。
   要立刻到位就必须临时把 scroll-behavior 关掉。 */
function _setScrollY(el, y){
 if(!el) return;
 const prev=el.style.scrollBehavior;
 el.style.scrollBehavior='auto';
 try{ el.scrollTop=y; }catch(e){}
 // 下一帧恢复，避免影响用户自己的平滑滚动体验
 requestAnimationFrame(function(){ el.style.scrollBehavior=prev||''; });
}

function hkScrollTo(where){
 const el=currentScrollEl();
 if(!el) return false;
 if(where==='top'){ _setScrollY(el,0); return true; }
 /* 回底不能只滚一次：
    搜索页的卡片是懒加载的，往下滚的瞬间还没加载的图会让 scrollHeight
    继续变大，于是"滚到底"只到中途（实测 13751 只到 9015）。
    做法：先一巴掌拍到底，再连追几帧，直到真的贴住最底。 */
 _setScrollY(el,1e7);
 /* content-visibility:auto 会让还没进入视口的卡片保持"估算高度"，
    你往下滚它就重新布局、scrollHeight 继续变 —— 只追几次根本到不了底
    （实测 13751 只能滚到 11015）。
    所以改成"连续几次都贴住底且高度不再变"才停。 */
 let tries=0, stable=0, lastH=el.scrollHeight;
 const chase=function(){
  el.scrollTop=1e7;
  const atBottom = el.scrollTop >= el.scrollHeight-el.clientHeight-2;
  const grew = (el.scrollHeight!==lastH);
  lastH=el.scrollHeight;
  stable = (atBottom && !grew) ? stable+1 : 0;
  if(stable>=4) return;      // 连续 4 次贴住且高度稳定 = 真到底了
  if(++tries>60) return;     // 6 秒硬上限，防无限追
  setTimeout(chase,100);
 };
 setTimeout(chase,90);
 return true;
}

function hkRun(id){
 switch(id){
  case 'search':{
   const sp=document.getElementById('search-p');
   if(sp&&!sp.classList.contains('open'))togSearch();
   const inp=document.querySelector('.search-float input');
   if(inp){inp.focus();inp.select();}
   return true;
  }
  case 'undo': doUndo(); return true;
  case 'redo': doRedo(); return true;
  case 'refresh': refreshAll(); return true;
  case 'zoomIn': zoomApply(_zoomVal+ZOOM_STEP); return true;
  case 'zoomOut': zoomApply(_zoomVal-ZOOM_STEP); return true;
  case 'zoomReset': zoomApply(1); return true;
  case 'scrollTop': hkScrollTo('top'); return true;
  case 'scrollBottom': hkScrollTo('bottom'); return true;
  case 'prevPage': goPage(currentPage-1); return true;
  case 'nextPage': goPage(currentPage+1); return true;
  case 'firstPage': goPage(0); return true;
  case 'lastPage': goPage(totalPages-1); return true;
  case 'viewerClose': closeViewer(); return true;
  case 'viewerPrev': viewerNav(-1); return true;
  case 'viewerNext': viewerNav(1); return true;
 }
 return false;
}

document.addEventListener('keydown',e=>{
 const _tag0=document.activeElement&&document.activeElement.tagName;
 const _inInput0=(_tag0==='INPUT'||_tag0==='TEXTAREA'||_tag0==='SELECT'||
                  (document.activeElement&&document.activeElement.isContentEditable));
 const viewerOpen=document.getElementById('viewer')&&document.getElementById('viewer').classList.contains('open');

 // ① 查看器优先: Esc 关 / ←→ 切换。这三项固定(改掉会让用户关不掉查看器)
 if(viewerOpen){
  if(e.key==='Escape'){e.preventDefault();closeViewer();return;}
  if(e.key==='ArrowLeft'){e.preventDefault();viewerNav(-1);return;}
  if(e.key==='ArrowRight'){e.preventDefault();viewerNav(1);return;}
 }

 // ②b 搜索框：Esc 关。★ 不管焦点在哪里、不管在哪个页面。
 // 之前 Esc 只在搜索输入框自己的 keydown 里被处理，
 // 光标一离开框就再也关不掉。
 if(e.key==='Escape' && isSearchOpen() && !viewerOpen){
  e.preventDefault();
  closeSearch();
  // 顺手把焦点从输入框里摘出来，否则下一次敲字还往里输
  const _ai=document.activeElement;
  if(_ai && _ai.tagName==='INPUT') _ai.blur();
  return;
 }

 // ② 输入框里只放行带修饰键的全局动作, 其余交给输入框自己
 if(_inInput0){
  // Ctrl+Z 在输入框里是"撤销这行文字", 不能抢
  const onlyMod=/Ctrl|Alt|Meta/.test((e.ctrlKey?'C':'')+(e.altKey?'A':'')+(e.metaKey?'M':''));
  if(!onlyMod) return;
 }

 // ③ 查表: 按设置里的配置分发。顺序即优先级。
 const ORDER=['zoomIn','zoomOut','zoomReset','search','undo','redo','refresh',
              'scrollTop','scrollBottom','prevPage','nextPage','firstPage','lastPage'];
 for(let i=0;i<ORDER.length;i++){
  const id=ORDER[i], h=_hotkeys[id];
  if(!h) continue;
  if(hkMatch(e, h.keys)){
   // 缩放键在窄屏禁用(手机自带双指缩放)
   if((id==='zoomIn'||id==='zoomOut'||id==='zoomReset')&&zoomDisabled()) continue;
   // 翻页类只在搜索页有意义
   if((id==='prevPage'||id==='nextPage'||id==='firstPage'||id==='lastPage')){
    const cur=document.querySelector('.page.active');
    if(!cur||cur.id!=='pg-search') continue;
    if(id==='prevPage'&&currentPage<=0) continue;
    if(id==='nextPage'&&currentPage>=totalPages-1) continue;
    const _sc=currentScrollEl();
    // PageUp/Down 的两层语义: 能滚就先滚一屏, 滚到头才翻页。
    // 以前是直接翻页 —— 一页 200 张卡片, 用户按 PageDown 只想往下看
    // 结果整页数据被换掉了, 滚动位置也回到顶, 体验很糟。
    if(id==='prevPage'&&_sc&&_sc.scrollTop>4){
     e.preventDefault();_sc.scrollBy({top:-_sc.clientHeight*0.9,behavior:'smooth'});return;
    }
    if(id==='nextPage'&&_sc&&_sc.scrollTop+_sc.clientHeight<_sc.scrollHeight-8){
     e.preventDefault();_sc.scrollBy({top:_sc.clientHeight*0.9,behavior:'smooth'});return;
    }
   }
   if(hkRun(id)){ e.preventDefault(); return; }
   continue;
  }
  // 备用键(Alt+← / Ctrl+K / Ctrl+Y)
  if(h.alt && hkMatch(e, h.alt)){
   if(hkRun(id)){ e.preventDefault(); return; }
  }
 }

 // ③b ? 键: 跳到设置页的快捷键表。
 //     和 Ctrl+滚轮一样属于"一次学会就一直用"的东西, 值得给个直达键。
 if(!_inInput0 && !viewerOpen && (e.key==='?'||(e.shiftKey&&e.key==='/'))){
  e.preventDefault();
  go('settings');
  setTimeout(function(){
   hkLoad(); hkRenderTable();
   const box=document.getElementById('hk-table');
   if(box) box.scrollIntoView({block:'center',behavior:'smooth'});
  }, 360);
  return;
 }
 // ④ 无法配置的: Backspace 撤销(输入框外)、鼠标侧键、方向键翻页
 if(!_inInput0 && !viewerOpen){
  if(e.key==='Backspace'){e.preventDefault();doUndo();return;}
  const cur=document.querySelector('.page.active');
  if(cur&&cur.id==='pg-search'){
   if(e.key==='ArrowLeft'&&currentPage>0){e.preventDefault();goPage(currentPage-1);return;}
   if(e.key==='ArrowRight'&&currentPage<totalPages-1){e.preventDefault();goPage(currentPage+1);return;}
  }
  // Ctrl+1..9 快速跳页
  if(cur&&cur.id==='pg-search'&&/^[1-9]$/.test(e.key)&&e.ctrlKey){
   e.preventDefault();goPage(parseInt(e.key)-1);return;
  }
 }
});

function currentScrollEl(){
 // 真正可滚动的容器: 当前激活页 .page (body/window 都是 overflow:hidden)
 const pg=document.querySelector('.page.active');
 if(pg&&pg.scrollHeight>pg.clientHeight+4)return pg;
 // 兜底: 主题面板/其它滚动容器
 const tp=document.querySelector('.theme-panel.open');
 if(tp&&tp.scrollHeight>tp.clientHeight+4)return tp;
 return pg||document.scrollingElement||document.documentElement;
}

function goBack(){
 const cur=document.querySelector('.page.active');
 if(cur&&cur.id==='pg-fav-inner'){go('fav');return;}
 if(cur&&(cur.id==='pg-fav'||cur.id==='pg-settings'||cur.id==='pg-stats')){go('search');return;}
 // 搜索页: 侧键/Esc = 翻回上一页(第0页时再按 = 关搜索面板)
 if(cur&&cur.id==='pg-search'&&currentPage>0){goPage(currentPage-1);return;}
 const searchP=document.getElementById('search-p');
 if(searchP&&searchP.classList.contains('open')){togSearch();}
}

// ===== 导入状态面板: 显式展示进度与结果, 结束时明确提醒 =====
const _impP=()=>document.getElementById('imp-panel');
function impPanelOpen(){
 const p=_impP();if(!p)return;
 p.classList.remove('done','err');p.classList.add('show');
 const t=document.getElementById('imp-actions');if(t)t.style.display='none';
 const f=document.getElementById('imp-fill');if(f)f.style.width='0%';
 impPanelSet('准备导入…','—','正在连接 Pixiv…','');
}
function impPanelSet(title,num,stage,eta){
 const e=id=>document.getElementById(id);
 if(e('imp-title'))e('imp-title').textContent=title;
 if(e('imp-num'))e('imp-num').textContent=num;
 if(e('imp-stage'))e('imp-stage').textContent=stage;
 if(e('imp-eta'))e('imp-eta').textContent=eta||'';
}
function impPanelProgress(done,total,stage,etaS){
 const pct=total>0?Math.min(100,Math.floor(done/total*100)):0;
 const f=document.getElementById('imp-fill');
 if(f)f.style.width=pct+'%';
 const num=total>0
  ?`${done.toLocaleString()} <small>/ ${total.toLocaleString()} 幅 · ${pct}%</small>`
  :`${done.toLocaleString()} <small>幅</small>`;
 const eta=(etaS>=0)?`剩余 ~${etaS} 秒`:'正在估算…';
 impPanelSet('正在导入收藏',num,stage||'正在抓取…',eta);
}
function impPanelDone(count,isNew){
 const p=_impP();if(!p)return;
 p.classList.remove('err');p.classList.add('show','done');
 const f=document.getElementById('imp-fill');if(f)f.style.width='100%';
 impPanelSet('导入完成',`${count.toLocaleString()} <small>幅</small>`,
   isNew===0?'没有新收藏（已是最新）':'收藏已更新，正在刷新画面…','');
 const a=document.getElementById('imp-actions');if(a)a.style.display='flex';
 // 结束后自动收起(留足时间让用户看到)
 setTimeout(()=>{const q=_impP();if(q&&q.classList.contains('done'))impPanelClose();},9000);
}
function impPanelErr(msg){
 const p=_impP();if(!p)return;
 p.classList.remove('done');p.classList.add('show','err');
 impPanelSet('导入失败','—',msg||'未知错误','');
 const a=document.getElementById('imp-actions');if(a)a.style.display='flex';
}
function impPanelClose(){const p=_impP();if(p)p.classList.remove('show','done','err');}

async function doImport(){
 const b=document.getElementById('prog');
 const islandTxt=document.querySelector('.island-txt');
 b.classList.add('active');
 b.textContent='';
 if(islandTxt)islandTxt.innerHTML='<b>导入中…</b>';
 impPanelOpen();
 try{
  const r=await fetch('/api/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({source:'pixiv'})});
  const d=await r.json();
  if(d.ok && d.started){
   let secs=0,lastDone=-1,stall=0;
   const poll=setInterval(async()=>{
    secs++;
    try{
     const sr=await fetch('/api/import-status');
     const sd=await sr.json();
     if(!sd.running){
      clearInterval(poll);
      b.classList.remove('active');b.style.width='0%';
      if(sd.code===0){
       if(islandTxt)islandTxt.innerHTML='<b>PixivFavSearch</b> · '+sd.count+' 幅';
       impPanelDone(sd.count, sd.new_count);
       await fetchWorks();renderWall();await fetchFavs();renderFavs();
       if(typeof renderStats==='function')renderStats();
       try{
        await fetch('/api/thumb-prefetch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
        const pb=document.getElementById('prefetch-btn');
        const pp=document.getElementById('prefetch-progress');
        if(pb)pb.textContent='停止预载';
        if(pp)pp.style.display='block';
        startPrefetchPolling();
       }catch(e){}
      }else{
       if(islandTxt)islandTxt.innerHTML='<b>PixivFavSearch</b>';
       impPanelErr(sd.msg||'导入失败');
      }
     }else{
      // 真实进度(后端已打通 total/done/eta_s/cur)
      if(sd.total>0){
       impPanelProgress(sd.done,sd.total,sd.cur,sd.eta_s);
       b.style.width=Math.min(100,Math.floor(sd.done/sd.total*100))+'%';
       if(islandTxt)islandTxt.innerHTML='<b>导入中</b> '+sd.done.toLocaleString()+'/'+sd.total.toLocaleString();
      }else{
       impPanelSet('正在导入收藏','—',sd.cur||'正在连接 Pixiv 并读取登录态…',`已用 ${secs} 秒`);
       if(islandTxt)islandTxt.innerHTML='<b>导入中…</b> '+secs+'秒';
      }
      // 卡住检测: 90 秒无进展则提示
      if(sd.done===lastDone){stall++;}else{stall=0;lastDone=sd.done;}
      if(stall===90){
       impPanelSet('正在导入收藏',
         sd.total>0?`${sd.done.toLocaleString()} <small>/ ${sd.total.toLocaleString()} 幅</small>`:'—',
         '较慢…pixiv 可能限速，仍在继续，请勿关闭窗口','');
      }
     }
    }catch(e){
     clearInterval(poll);
     impPanelErr('网络中断: '+e.message);
    }
   },1000);
  }else{
   b.classList.remove('active');
   impPanelErr(d.error||'启动失败（可能已有导入在进行）');
  }
 }catch(e){
  b.classList.remove('active');
  impPanelErr('请求失败: '+e.message);
 }
}

/* 加入收藏弹层。
   v1.17.x 之前这里是**假的**: 三个写死的 chip + 一个不接任何接口的输入框,
   点哪都没反应。现在真的读写 /api/coltags。 */
let _tagTargets=[];
function showTags(id){
 const w=workById(id);
 return openTagPicker(w?[w]:[{id:id,source:'pixiv'}]);
}
function showTagsMulti(){ openTagPicker(_selItems()); }
async function openTagPicker(items){
 if(!items||!items.length)return;
 _tagTargets=items;
 const one=items.length===1?items[0].id:'';
 let tags=[];
 try{
  const d=await fetch('/api/coltags'+(one?('?work='+encodeURIComponent(one)):'')).then(function(r){return r.json()});
  tags=(d&&(d.tags||d.data))||[];
 }catch(e){}
 const t=document.getElementById('tag-title');
 if(t)t.textContent='加入收藏'+(items.length>1?(' · 已选 '+items.length+' 件'):'');
 const el=document.getElementById('tag-list');
 if(el){
  el.innerHTML=tags.length?tags.map(function(g){
   const has=!!(one&&g.has);
   return '<div class="tag-chip'+(has?' on':'')+'" data-tag="'+lmEsc(g.tag)+'" data-has="'+(has?1:0)+'" onclick="this.classList.toggle(\'on\')">'+
    lmEsc(g.tag)+' <small>'+g.count+'</small></div>';
  }).join(''):'<div class="tag-empty">还没有收藏分组，下面新建一个。</div>';
 }
 const m=document.getElementById('tag-modal'); if(m)m.classList.add('open');
}
function closeTagPicker(){const m=document.getElementById('tag-modal');if(m)m.classList.remove('open');}
async function tagApply(){
 const el=document.getElementById('tag-list'); if(!el)return;
 const ids=_tagTargets.map(function(x){return x.id;});
 let addN=0,rmN=0;
 for(const c of [...el.querySelectorAll('.tag-chip')]){
  const tag=c.getAttribute('data-tag');
  const on=c.classList.contains('on');
  const had=c.getAttribute('data-has')==='1';
  if(on&&!had){
   const d=await _selPost('/api/coltags/'+encodeURIComponent(tag)+'/batch',{work_ids:ids,action:'add'});
   addN+=(d&&d.changed)||0;
  }else if(!on&&had){
   const d=await _selPost('/api/coltags/'+encodeURIComponent(tag)+'/batch',{work_ids:ids,action:'remove'});
   rmN+=(d&&d.changed)||0;
  }
 }
 lmToast('收藏已更新 · 加入 '+addN+' · 移出 '+rmN);
 closeTagPicker();
 togSelMode(false);
 fetchFavs().then(function(){renderFavs();});
}
async function tagCreateNew(){
 const inp=document.getElementById('tag-new');
 const n=((inp&&inp.value)||'').trim();
 if(!n){ lmToast('先写个名字'); return; }
 try{
  const d=await _selPost('/api/coltags',{name:n});
  if(d&&d.ok){
   if(inp)inp.value='';
   lmToast('已新建分组「'+n+'」');
   fetchFavs().then(function(){renderFavs();});
   openTagPicker(_tagTargets);
  }else{ lmToast('新建失败：'+((d&&d.error)||'')); }
 }catch(e){ lmToast('新建失败：'+e.message); }
}
document.getElementById('tag-modal').addEventListener('click',function(e){if(e.target===this)this.classList.remove('open')});

/* 安全模式的唯一真相是变量 safe。界面上有三个出口(设置页开关 / 状态胶囊 /
   顶栏盾牌), 必须一次性对齐。
   不这么做的话: 上次退出时安全模模式是关的, 重启后变量确实是 false, 但 HTML 里
   #safe-tog 写死 class="tog on" —— 界面上白写着"开", 内容却不过滤。
   用户点它一下: 变量变成 true(=过滤), 但 class 本来就是 on, 视觉没变化,
   于是以为没生效, 再点一次又关掉了。这就是"安全模式打开了内容没变,
   要点关闭再点打开才正常"的完整成因。 */
function _syncSafeUI(){
 const t=document.getElementById('safe-tog'); if(t)t.classList.toggle('on',safe);
 const d=document.getElementById('safe-dot'); if(d)d.classList.toggle('on',safe);
 const b=document.getElementById('island-safe');
 if(b){
  b.classList.toggle('on',safe);
  b.setAttribute('title', safe?'安全模式：开（点击关闭，隐藏 R18）':'安全模式：关（点击开启）');
 }
}

function togSafe(){
 pushUndo();
 safe=!safe;
 _syncSafeUI();
 currentPage=0;
 loadSources();      // 标签页条数跟着安全模式变, 否则数字对不上
 renderWall();
}


/* ===== 多选管理 =====
   进入方式: 顶栏「多选」按钮。不在卡片上放长按手势 —— WebView2 / 手机浏览器
   的长按被右键菜单和文本选择占用, 一个手势两种含义比按钮更难用。
   选中后底部浮出操作条: 加入收藏 / 安全模式不可见 / 全选本页 / 取消。 */
let selMode=false;
const selSet=new Set();          // "source|id"

function _selKey(w){ return (w.source||currentSource||'pixiv')+'|'+w.id; }
function _selItems(){
 return [...selSet].map(function(k){ const a=k.split('|'); return {source:a[0],id:a[1]}; });
}
function _selPost(url,body){
 return fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify(body||{})}).then(function(r){return r.json()});
}
function _syncSelBar(){
 const bar=document.getElementById('sel-bar'); if(bar)bar.classList.toggle('on',selMode);
 const n=document.getElementById('sel-n'); if(n)n.textContent=selSet.size;
 const b=document.getElementById('island-sel'); if(b)b.classList.toggle('on',selMode);
 const a=document.getElementById('sel-all'); if(a)a.textContent=selSet.size?'全不选':'全选本页';
}

/* ===== 作者聚合视图 (v1.19.0) =====
   解决的问题: 收藏里某个画师有 200 张, 现在只能搜他的名字一条条翻,
   翻到第 30 张就开始重复"记住刚才看到哪"。
   做法: 同一面墙切换维度, 不新开页面 —— 卡片/分页/刷新/撤销全部复用。
   点作者 = 切回作品视图 + 精确 author 筛选(服务端等值匹配)。 */
let _authorList=[];
let _authorSeq=0;

function _authorCard(a,i){
 const c=colorHash(a.name);
 const cover=a.cover?('<img class="card-img" src="/thumb/'+a.cover+'" loading="lazy" '
  +'style="width:100%;height:100%;object-fit:cover;position:absolute;inset:0" '
  +'onerror="this.remove()">'):'';
 const safeN=Math.max(0,a.count-(a.r18||0));
 return '<div class="auth-card" onclick="pickAuthorIdx('+i+')">'
  +'<div class="auth-bg" style="background:linear-gradient(135deg,'+c+','+c+'88)">'+cover+'</div>'
  +'<div class="auth-info"><div class="auth-nm">'+lmEsc(a.name)+'</div>'
  +'<div class="auth-ct">'+a.count+' 幅'+(safe?' · 安全 '+safeN:'')+'</div></div></div>';
}

async function renderAuthorWall(){
 const el=document.getElementById('wall');
 if(!el)return;
 const seq=++_authorSeq;
 try{
  const qs=new URLSearchParams({limit:'400',safe:safe?'1':'0'});
  if(searchQuery)qs.set('q',searchQuery);
  const d=await fetch('/api/authors?'+qs).then(function(r){return r.json()});
  if(seq!==_authorSeq)return;
  _authorList=d.items||[];
  if(!_authorList.length){
   el.innerHTML='<div style="padding:64px 20px;text-align:center;color:var(--sub)">'
    +'<div style="opacity:.45;margin-bottom:10px;display:flex;justify-content:center">'+svgIco('ghost','ico-xl')+'</div>'
    +'没有匹配的作者</div>';
   updateIslandCount(); return;
  }
  el.classList.remove('rows-in'); void el.offsetWidth; el.classList.add('rows-in');
  el.innerHTML=_authorList.map(_authorCard).join('');
  updateIslandCount();
 }catch(e){
  el.innerHTML='<div style="padding:40px;color:var(--sub)">作者列表加载失败</div>';
 }
}

function togAuthorView(on){
 const want=(typeof on==='boolean')?on:(viewMode!=='authors');
 if(want===true&&viewMode==='authors')return;
 pushUndo();
 viewMode=want?'authors':'works';
 if(viewMode==='works')authorFilter='';
 currentPage=0;
 _syncAuthorUI();
 renderWall();
}
function pickAuthorIdx(i){
 const a=(_authorList||[])[i];
 if(!a)return;
 pickAuthor(a.name);
}
function pickAuthor(name){
 if(!name)return;
 pushUndo();
 viewMode='works';
 authorFilter=name;
 searchQuery=''; tagFilter=''; coltagFilter=''; statsFilter=null;
 const inp=document.querySelector('.search-float input'); if(inp)inp.value='';
 currentPage=0;
 _syncAuthorUI();
 const cur=document.querySelector('.page.active');
 if(!cur||cur.id!=='pg-search'){ go('search'); } else { renderWall(); }
}
function clearAuthorFilter(){
 if(!authorFilter)return;
 pushUndo();
 authorFilter=''; currentPage=0;
 _syncAuthorUI(); renderWall();
}
function _syncAuthorUI(){
 const b=document.getElementById('island-authors');
 if(b){
  b.classList.toggle('on',viewMode==='authors');
  b.setAttribute('title',viewMode==='authors'?'作者聚合视图（点击回到作品）':'按作者聚合查看');
 }
 // 作者视图不分页: 一次拉 400 个作者, 分页条留着就是在骗人
 _pgSetHide(viewMode==='authors');
 // 作者视图和目录浏览互斥, 别让两条工具条叠在一起
 if(viewMode==='authors'){
  const _db=document.getElementById('dir-bar'); if(_db)_db.classList.remove('on');
  const _dg=document.getElementById('dir-grid');
  if(_dg){ _dg.classList.remove('on'); _dg.innerHTML=''; }
 }
 const chip=document.getElementById('author-chip');
 if(chip){
  const show=!!authorFilter&&viewMode!=='authors';
  chip.classList.toggle('on',show);
  const t=document.getElementById('author-chip-t');
  if(t)t.textContent=authorFilter;
 }
}

/* ---- 多选导出 (v1.19.0) ----
   两个动作分开, 因为这俩用途完全不同:
     复制链接 = 拿去发给别人 / 粘到别处
     导出清单 = 留档, 要带标题和作者, 落在固定目录并定位
   都不动收藏数据, 纯读。 */
function _selWorks(){
 return _selItems().map(function(it){
  const w=workById(it.id);
  return {id:it.id, source:it.source,
          title:(w&&(w.title||w.description))||'',
          author:(w&&(w.userName||w.author))||'',
          url:(w&&w.url)||''};
 });
}
function _urlOfSel(w){
 if(w.url)return w.url;
 if(w.source==='nhentai')return 'https://nhentai.net/g/'+w.id+'/';
 if(w.source==='iwara')return 'https://www.iwara.tv/video/'+w.id;
 if(w.source==='pixiv')return 'https://www.pixiv.net/artworks/'+w.id;
 return '';
}
/* 剪贴板: WebView2 里 navigator.clipboard 在非 https/localhost 下可能拒绝,
   甚至**一直挂着等权限弹窗**(实测会卡死调用方), 所以:
     1) 优先 clipboard API
     2) 800ms 没结果就认为它卡住了, 直接走 textarea + execCommand 兜底
   不能"点了没反应", 也不能让界面一直等着。 */
function _copyLegacy(txt){
 try{
  const ta=document.createElement('textarea');
  ta.value=txt; ta.style.position='fixed'; ta.style.left='-9999px';
  document.body.appendChild(ta); ta.select();
  let ok=false;
  try{ ok=document.execCommand('copy'); }catch(e){}
  ta.remove(); return ok;
 }catch(e){ return false; }
}
/* 三级兜底, 顺序不能反:
     1) 浏览器剪贴板 API —— 只有页面有焦点且有用户激活时才成功
     2) execCommand('copy')
     3) 服务端写系统剪贴板 (POST /api/clipboard)
   实测 1、2 在 WebView2 里都返回 False, 所以 3 才是主力。 */
function _copyText(txt){
 return new Promise(function(resolve){
  let done=false;
  function fin(v){ if(done)return; done=true; resolve(v); }
  function viaServer(){
   fetch('/api/clipboard',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({text:txt})}).then(function(r){return r.json();})
    .then(function(d){fin(!!(d&&d.ok));})
    .catch(function(){fin(false);});
  }
  let settled=false;
  function browserDone(v){
   if(settled)return; settled=true;
   if(v)fin(true); else viaServer();
  }
  try{
   if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(txt).then(function(){browserDone(true);})
     .catch(function(){browserDone(false);});
    setTimeout(function(){ browserDone(_copyLegacy(txt)); },800);
    return;
   }
  }catch(e){}
  browserDone(_copyLegacy(txt));
 });
}
async function selCopyLinks(){
 const ws=_selWorks().filter(function(w){return _urlOfSel(w)});
 if(!ws.length){ lmToast('没选东西，或者选中的都是本地文件（没有外链）'); return; }
 const txt=ws.map(_urlOfSel).join('\n');
 const ok=await _copyText(txt);
 lmToast(ok?('已复制 '+ws.length+' 条链接'):'复制失败，试试「导出清单」');
}
async function selExport(){
 const ws=_selWorks();
 if(!ws.length){ lmToast('先选几张'); return; }
 // 补全链接(列表里可能有没带 url 的), 但本地文件保持空
 ws.forEach(function(w){ if(!w.url)w.url=_urlOfSel(w); });
 try{
  const d=await _selPost('/api/export/selection',{
   items:ws, fmt:'md', title:(_innerName||'选中作品')});
  if(d&&d.ok){ lmToast('已导出 '+d.count+' 条 → '+(d.revealed?'已在资源管理器定位':'见 export 目录')); }
  else{ lmToast('导出失败：'+((d&&d.error)||'未知错误')); }
 }catch(e){ lmToast('导出失败：'+e.message); }
 togSelMode(false);
}

function togSelMode(on){
 if(typeof on!=='boolean')on=!selMode;
 selMode=on;
 if(!selMode)selSet.clear();
 _syncSelBar();
 renderWall();                    // 勾选框和点击行为都跟着模式变
}
function selTap(ev,key){
 if(ev){ev.stopPropagation();ev.preventDefault();}
 if(selSet.has(key))selSet.delete(key);else selSet.add(key);
 const el=ev&&ev.currentTarget;
 if(el&&el.classList&&el.classList.contains('card'))el.classList.toggle('sel',selSet.has(key));
 _syncSelBar();
}
function selAll(){
 if(selSet.size){ selSet.clear(); }
 else { visibleList(works).forEach(function(w){ selSet.add(_selKey(w)); }); }
 document.querySelectorAll('#wall .card').forEach(function(c){
  const w=workById(c.getAttribute('data-id'));
  c.classList.toggle('sel', !!(w&&selSet.has(_selKey(w))));
 });
 _syncSelBar();
}
// ===== 手工标签 (v1.22.14) =====
// 用户自己给作品/文件打标签, 之后按标签检索。存储在服务端 manual_tags.json,
// 键是 "source:id"(与"安全不可见"同一套), 所以不同源同号 id 不会串。
// 交互: 多选 -> 多选条「加标签」-> 弹层里挑/新建 -> 加上去/摘掉/改成只剩这些。
// 卡片上的标签点一下就按它搜, 搜索框里会写成 #标签 (服务端认这个语法)。
let _mtagAll=[];                 // [{name,count}] 全部标签
let _mtagOn=new Set();           // 编辑器里"这批选中全都已经有"的标签
let _mtagPart=new Set();         // 只有一部分选中项有的标签
let _mtagCnt={};                 // 标签 -> 这批选中里有多少条有它
function mtagNorm(t){ return String(t||'').replace(/\s+/g,' ').trim().replace(/^#+/,''); }
async function mtagLoad(force){
 if(_mtagAll.length&&!force) return _mtagAll;
 try{ const d=await fetch('/api/mtags').then(r=>r.json()); _mtagAll=(d&&d.tags)||[]; }
 catch(e){ _mtagAll=[]; }
 return _mtagAll;
}
async function mtagOpenEditor(){
 const items=_selItems();
 if(!items.length){ lmToast('先选几张'); return; }
 await mtagLoad(true);
 // 统计每个标签在这批选中项上的状态: 全有(on) / 部分(part)
 const cnt={};
 const byKey={};
 works.forEach(function(w){ byKey[(w.source||currentSource||'pixiv')+'|'+w.id]=w; });
 let sel=0;
 items.forEach(function(it){
  sel++;
  const w=byKey[(it.source||'pixiv')+'|'+it.id];
  ((w&&w.mtags)||[]).forEach(function(t){ cnt[t]=(cnt[t]||0)+1; });
 });
 _mtagOn=new Set(); _mtagPart=new Set(); _mtagCnt=cnt;
 Object.keys(cnt).forEach(function(t){
  if(cnt[t]>=sel) _mtagOn.add(t);
  else _mtagPart.add(t);
 });
 const p=document.getElementById('mtag-pop');
 if(!p) return;
 const c=document.getElementById('mtag-cnt');
 if(c) c.textContent='已选 '+sel+' 件';
 mtagRenderList();
 const inp=document.getElementById('mtag-input');
 if(inp){ inp.value=''; }
 p.classList.add('on');
 if(inp) inp.focus();
}
function mtagRenderList(){
 const box=document.getElementById('mtag-list');
 if(!box) return;
 const names=[], seen={};
 function cntOf(t){
  const hit=_mtagAll.find(function(x){return x.name===t;});
  return (hit&&hit.count)|0 || (_mtagCnt[t]|0);
 }
 function push(n){ if(!n||seen[n])return; seen[n]=1; names.push({name:n,count:cntOf(n)}); }
 // 顺序: 部分有的(最容易被漏掉) -> 这批全有的 -> 其它已有标签
 Array.from(_mtagPart).sort().forEach(push);
 Array.from(_mtagOn).sort().forEach(push);
 _mtagAll.forEach(function(t){ push(t.name); });
 if(!names.length){
  box.innerHTML='<div class="mtag-empty">还没有任何标签。上面输入一个名字回车就能创建。</div>';
  return;
 }
 box.innerHTML=names.map(function(t){
  const on=_mtagOn.has(t.name), part=_mtagPart.has(t.name);
  const tip=(on?'这批都有；':(part?'只有一部分有；':''))+'点一下切换';
  return '<span class="mtag-tag'+(on?' on':(part?' part':''))+'" onclick="mtagToggle(\''+jsq(t.name)+'\')" title="'+lmEsc(tip)+'">'
   +'#'+lmEsc(t.name)+'<i>'+t.count+'</i>'
   +'<b class="mtag-del" onclick="event.stopPropagation();mtagDelete(\''+jsq(t.name)+'\')" title="删掉这个标签（所有条目）">×</b></span>';
 }).join('');
}
// 把名字安全塞进单引号内联 onclick —— 反斜杠/单引号都要挡掉
function jsq(s){ return String(s).replace(/\\/g,'').replace(/'/g,'’'); }
function mtagToggle(name){
 if(_mtagOn.has(name)){ _mtagOn.delete(name); }
 else { _mtagOn.add(name); _mtagPart.delete(name); }
 mtagRenderList();
}
async function mtagCreate(){
 const inp=document.getElementById('mtag-input');
 if(!inp) return;
 const nm=mtagNorm(inp.value);
 if(!nm){ return; }
 if(nm.length>24){ lmToast('标签最多 24 个字'); return; }
 if(!_mtagAll.some(function(t){return t.name===nm;})) _mtagAll.push({name:nm,count:0});
 _mtagOn.add(nm); _mtagPart.delete(nm);
 inp.value='';
 mtagRenderList();
}
async function mtagDelete(name){
 if(!confirm('删掉标签「'+name+'」？\n会从所有条目上摘掉，条目本身不受影响。')) return;
 try{
  const d=await _selPost('/api/mtags/delete',{name:name});
  if(d&&d.ok){ lmToast('已删除标签 '+name+'（'+((d.changed|0))+' 条）'); _mtagOn.delete(name); _mtagPart.delete(name); await mtagLoad(true); mtagRenderList(); works.forEach(function(w){ if(w.mtags) w.mtags=w.mtags.filter(function(t){return t!==name;}); }); renderWall(); }
  else lmToast('删除失败：'+((d&&d.error)||''));
 }catch(e){ lmToast('删除失败：'+e.message); }
}
async function mtagCommit(action){
 const items=_selItems();
 if(!items.length){ lmToast('先选几张'); return; }
 const tags=Array.from(_mtagOn);
 if(action!=='set'&&!tags.length){ lmToast('先点上要用的标签'); return; }
 if(action==='set'&&!_mtagPart.size&&!tags.length&&!confirm('把这 '+items.length+' 件的标签全清空？')) return;
 try{
  const d=await _selPost('/api/mtags/apply',{items:items,tags:tags,action:action});
  if(!d||!d.ok){ lmToast('失败：'+((d&&d.error)||'未知错误')); return; }
  // 用服务端回来的真值更新内存, 免得卡片显示和磁盘不一致
  if(d.items){
   Object.keys(d.items).forEach(function(k){
    const a=k.split('|'); const w=works.find(function(x){ return String(x.id)===a[1] && (x.source||currentSource||'pixiv')===a[0]; });
    if(w) w.mtags=d.items[k]||[];
   });
  }
  lmToast((action==='remove'?'已摘掉':'已打上')+'，改了 '+((d.changed|0))+' 处');
  await mtagLoad(true);
  mtagRenderList();
  renderWall();
 }catch(e){ lmToast('失败：'+e.message); }
}
function mtagClose(){
 const p=document.getElementById('mtag-pop');
 if(p) p.classList.remove('on');
}
// 点卡片上的标签 = 按标签搜。写进搜索框里(用户能看见、能改), 而不是藏一个隐形筛选。
function mtagSearch(name){
 const q='#'+name;
 const inp=document.querySelector('.search-float input');
 if(inp) inp.value=q;
 searchQuery=q; tagFilter=''; statsFilter=null; currentPage=0;
 if(!isSearchOpen()) togSearch();
 renderWall();
 pushUndo();
}
document.addEventListener('keydown',function(e){ if(e.key==='Escape') mtagClose(); });

async function selMarkHidden(hidden){
 const items=_selItems();
 if(!items.length){ lmToast('先选几张'); return; }
 try{
  const d=await _selPost('/api/hidden/set',{items:items,hidden:!!hidden});
  if(d&&d.ok){
   lmToast((hidden?'已标记 ':'已恢复 ')+(d.changed|0)+' 条，安全模式下不可见');
  }else{
   lmToast('失败：'+((d&&d.error)||'未知错误'));
  }
 }catch(e){ lmToast('失败：'+e.message); }
 togSelMode(false);
 loadSources().finally(function(){ renderWall(); });
 renderFavs();
}
async function unhideOne(key){
 const a=key.split('|');
 try{
  const d=await _selPost('/api/hidden/set',{items:[{source:a[0],id:a[1]}],hidden:false});
  lmToast(d&&d.ok?'已恢复可见':('失败：'+((d&&d.error)||'')));
 }catch(e){ lmToast('失败：'+e.message); }
 renderWall(); loadSources(); renderFavs();
}

function newFolder(){
 const n=prompt('收藏夹名称：');
 if(n){folders.push({name:n,count:0,color:colorHash(n)});renderFavs();}
}

function togTheme(){document.getElementById('theme-panel').classList.toggle('open');}

function renderPresets(){
 const presets=[
  {n:'紫梦',a:'#c77dff',b:'#000'},{n:'深海',a:'#4a90d9',b:'#000814'},
  {n:'森林',a:'#27ae60',b:'#0a1a10'},{n:'樱粉',a:'#e91e63',b:'#1a0810'},
  {n:'暖橙',a:'#f39c12',b:'#1a1008'},{n:'烈焰',a:'#e74c3c',b:'#1a0808'},
  {n:'青色',a:'#1abc9c',b:'#081a18'},{n:'靛蓝',a:'#3f51b5',b:'#0a0e28'},
  {n:'玫瑰',a:'#ff6b6b',b:'#1a0a0a'},{n:'薄荷',a:'#10b981',b:'#061a14'},
  {n:'葡萄',a:'#8b5cf6',b:'#0e0820'},{n:'柠檬',a:'#eab308',b:'#1a1606'}
 ];
 document.getElementById('preset-themes').innerHTML=presets.map(t=>'<div class="color-swatch" style="background:'+t.a+'" onclick="applyTheme(\''+t.a+'\',\''+t.b+'\')" title="'+t.n+'"></div>').join('');
}

function applyTheme(a,b){
 document.documentElement.style.setProperty('--accent',a);
 document.documentElement.style.setProperty('--accent-g',a+'80');
 document.documentElement.style.setProperty('--bg',b);
 document.getElementById('pick-accent').value=a;
 document.getElementById('txt-accent').value=a;
 document.getElementById('pick-bg').value=b;
 document.getElementById('txt-bg').value=b;
 document.body.style.backgroundColor=b;
}

function applyAccent(v){if(/^#[0-9a-fA-F]{6}$/.test(v)){document.documentElement.style.setProperty('--accent',v);document.documentElement.style.setProperty('--accent-g',v+'80');document.getElementById('pick-accent').value=v;}}
function applyBg(v){
 if(/^#[0-9a-fA-F]{6}$/.test(v)){
  try{localStorage.setItem('pfs_bg_custom',v);}catch(e){}
  var _pb=document.getElementById('pick-bg'); if(_pb)_pb.value=v;
  var _tb=document.getElementById('txt-bg'); if(_tb)_tb.value=v;
  _applyBgForMode();   /* 由当前显示模式决定最终底色，不再直接写死 --bg */
  _bgRestyle();
 }
}
/* 深色下用用户自定义色；浅色下强制用浅色底（深色背景在浅色主题里没有意义） */
function _applyBgForMode(){
 var mode='dark'; try{mode=localStorage.getItem('pfs_color_mode')||'dark';}catch(e){}
 var real=mode;
 if(mode==='auto'){ real=(window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches)?'light':'dark'; }
 var user=''; try{user=localStorage.getItem('pfs_bg_custom')||'';}catch(e){}
 var bg=(real==='light')?'#f5f5f7':(user||'#08080a');
 document.documentElement.style.setProperty('--bg',bg);
 // v1.16.0: 同步一份 rgb 形式。设置页分组标题条改成了半透明毛玻璃，
 // 它要读 --bg-rgb；不同步的话用户改了底色，标题条还是旧颜色。
 try{
  var _m=/^#([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})$/.exec(bg);
  if(_m) document.documentElement.style.setProperty('--bg-rgb',
   parseInt(_m[1],16)+','+parseInt(_m[2],16)+','+parseInt(_m[3],16));
 }catch(e){}
 document.body.style.backgroundColor='';
}

function handleBg(input){
 if(input.files&&input.files[0]){
  const r=new FileReader();
  r.onload=function(e){
   const p=document.getElementById('bg-preview');
   p.classList.add('has-img');
   // 先压缩再落盘/预览: 原图 base64 动辄 9 MB, 存不进 localStorage 也拖慢每次启动
   _bgCompress(e.target.result, function(d){
    p.innerHTML='<img src="'+d+'"><button class="bg-rm" onclick="event.stopPropagation();rmBg()" aria-label="移除背景">'+svgIco('x')+'</button>';
    applyBgImage(d);
   });
  };
  r.readAsDataURL(input.files[0]);
 }
}

function rmBg(){
 const p=document.getElementById('bg-preview');
 p.classList.remove('has-img');
 p.innerHTML='<span class="bg-txt">'+svgIco('camera','ico-sm')+'点击导入图片</span><button class="bg-rm" onclick="event.stopPropagation();rmBg()" aria-label="移除背景">'+svgIco('x')+'</button>';
 clearBgImage();
}

function changeBounce(v){
 {const _e=document.getElementById('bounce-val');if(_e)_e.textContent=v+'%';}
 const y2=(1+v/100*0.8).toFixed(2);
 document.documentElement.style.setProperty('--ease-bounce','cubic-bezier(.22,'+y2+',.36,1)');
}

function toggleFx(el){
 el.classList.toggle('on');
 fxState[el.dataset.fx]=el.classList.contains('on');
 checkConflicts();
 updateSliders();
}

function updateSliders(){
 ['lightTrail','magnetic','tilt3d','ripple','breathing','particles','aurora','waves'].forEach(fx=>{
  const slider=document.getElementById(fx+'-slider');
  const val=document.getElementById(fx+'-val');
  if(slider&&val){
   slider.disabled=!fxState[fx];
   slider.parentElement.style.opacity=fxState[fx]?'1':'.4';
   val.textContent=slider.value+'%';
   slider.oninput=()=>{val.textContent=slider.value+'%';fxIntensity[fx]=parseInt(slider.value);};
  }
 });
}

function checkConflicts(){
 const warn=document.getElementById('conflict-warn');
 const txt=document.getElementById('conflict-text');
 for(const c of conflicts){
  if(c.effects.every(e=>fxState[e])){warn.classList.add('show');txt.textContent=c.msg;return;}
 }
 warn.classList.remove('show');
}

function resetAll(){
 applyTheme('#c77dff','#000');
 rmBg();
 {const _e=document.getElementById('bounce-slider');if(_e)_e.value=100;}
 changeBounce(100);
 document.querySelectorAll('.fx-tog').forEach(t=>{t.classList.add('on');fxState[t.dataset.fx]=true;});
 checkConflicts();
 updateSliders();
}

function saveAll(){
 // 真正保存: 主题色/背景/弹跳/全部效果开关+强度 → localStorage
 const cfg={
  accent:document.documentElement.style.getPropertyValue('--accent').trim()||'#c77dff',
  bg:document.documentElement.style.getPropertyValue('--bg').trim()||'#000',
  bgImg:_bgImgData,
  bounce:document.getElementById('bounce-slider')?document.getElementById('bounce-slider').value:'100',
  fx:{},fxI:{}
 };
 for(const k in fxState)cfg.fx[k]=fxState[k];
 for(const k in fxIntensity)cfg.fxI[k]=fxIntensity[k];
 cfg.fxDensity=fxDensity;
 // 以前是 catch(e){} 空吞 —— 图片超配额时用户看到「已保存」, 重启图没了。
 let _sgErr='';
 try{ localStorage.setItem('pfs_theme',JSON.stringify(cfg)); }
 catch(e){
  _sgErr = (e && (e.name==='QuotaExceededError'||e.code===22))
   ? '存储空间不足(背景图太大), 换张小一点的图'
   : '保存失败: '+((e&&e.message)||e);
 }
 const b=event.target;
 if(_sgErr){
  b.textContent=_sgErr;
  b.style.background='#c0392b';
  setTimeout(()=>{b.textContent='保存';b.style.background='';},3600);
  return;
 }
 b.innerHTML=svgIco('check','ico-xs')+' 已保存';
 b.style.background='#27ae60';
 setTimeout(()=>{b.textContent='保存';b.style.background='';},1200);
 // 保存后自动关闭面板
 setTimeout(()=>{const p=document.getElementById('theme-panel');if(p)p.classList.remove('open');},900);
}

// ==== 背景图可读性 (v1.22.5) ====
// 面板底 5.5% 白在纯黑下够用，图一亮就盖不住白字。两件事一起做：
//   C 面板加深 —— 加 has-bg-img 类，CSS 覆盖 --surface/--glass 变实底
//   D 自适应   —— 采样图平均亮度(0~255)算遮罩浓度，暗图少压亮图多压
// 遮罩不走额外 DOM 层，直接拼在 background-image 的渐变里：
// 不新增层就不用管 z-index，也不会和现有 .glass 那套混在一起。
// 当前背景图的 data URL(已压缩)。saveAll 从这里取 ——
// 以前从 #bg-preview 的 style.backgroundImage 取, 而预览是用 <img> 渲染的,
// 那个 style 永远是空字符串, 于是 pfs_theme.bgImg 恒为空, 重启必丢图。
let _bgImgData='';
// 原图直接进 localStorage 会爆配额: 一张 2912x1632 的 PNG 转 base64 是 9.4 MB,
// 而 localStorage 每域约 5 MB。压到最长边 2560 的 JPEG 再存, 体积降到 1/15 以内。
// 2560 覆盖 2K 屏, 再高的屏幕背景也是 cover 拉伸, 存原图没有意义。
const BG_MAX_EDGE=2560, BG_MAX_BYTES=2600000;
function _bgCompress(dataUrl,cb){
  const im=new Image();
  im.onload=function(){
    try{
      let w=im.naturalWidth, h=im.naturalHeight;
      const s=Math.min(1, BG_MAX_EDGE/Math.max(w,h));
      w=Math.round(w*s); h=Math.round(h*s);
      const c=document.createElement('canvas'); c.width=w; c.height=h;
      c.getContext('2d').drawImage(im,0,0,w,h);
      let q=0.85, out=c.toDataURL('image/jpeg',q);
      // 还是超就降质量, 再不行就降尺寸, 两轮都兜不住才放弃压缩
      while(out.length>BG_MAX_BYTES && q>0.5){ q-=0.08; out=c.toDataURL('image/jpeg',q); }
      if(out.length>BG_MAX_BYTES && w>1280){
        w=Math.round(w/1.6); h=Math.round(h/1.6);
        const c2=document.createElement('canvas'); c2.width=w; c2.height=h;
        c2.getContext('2d').drawImage(c,0,0,w,h);
        out=c2.toDataURL('image/jpeg',0.82);
      }
      cb(out);
    }catch(e){ cb(dataUrl); }   // 压缩失败就退回原图, 至少当前会话能用
  };
  im.onerror=function(){ cb(dataUrl); };
  im.src=dataUrl;
}
function _bgScrimFor(luma){
  if(luma<=90)  return +(0.40+luma/90*0.06).toFixed(3);
  if(luma<=150) return +(0.46+(luma-90)/60*0.10).toFixed(3);
  return +(0.56+Math.min(1,(luma-150)/105)*0.14).toFixed(3);
}
// 不能叫 _bgPaint —— 那个名字被背景 canvas 的重绘函数占了(同文件更靠后),
// 函数声明同名时后定义的赢, 这里会被静默覆盖, 表现是「调了但什么都没发生」。
let _bgLuma=128;
function _bgApplyLook(img,luma){
  _bgImgData=img;
  _bgLuma=luma;
  const b=document.body;
  // 浅色模式不压图。理由: 压暗是为了让白字压得住, 而浅色主题文字是深灰
  // (#1c1c1e), 压暗只会让图变脏。浅色下改成面板近实底白(--surface .92),
  // 图原样留在四周留白里 —— 用户要的就是"别给我盖一层东西"。
  const light=document.documentElement.getAttribute('data-mode')==='light';
  const sc=light?0:_bgScrimFor(luma);
  if(light){
    b.style.backgroundImage='url("'+img+'")';
  }else{
    const sh='rgba(var(--bg-rgb),'+sc+')';
    b.style.backgroundImage='linear-gradient('+sh+','+sh+'),url("'+img+'")';
  }
  b.style.backgroundSize='cover';
  b.style.backgroundPosition='center';
  b.classList.add('has-bg-img');
  b.dataset.bgLuma=String(Math.round(luma));
  b.dataset.bgScrim=String(sc);
}
// 切换深浅色后要重算遮罩(浅色归零 / 深色按亮度)
function _bgRestyle(){ try{ if(_bgImgData) _bgApplyLook(_bgImgData,_bgLuma); }catch(e){} }
function applyBgImage(img){
  if(!img){ clearBgImage(); return; }
  const im=new Image();
  im.onload=function(){
    let luma=128;   // 采不到就按中间值偏亮处理，宁可多压一点
    try{
      const c=document.createElement('canvas'); c.width=32; c.height=32;
      const x=c.getContext('2d',{willReadFrequently:true});
      x.drawImage(im,0,0,32,32);
      const d=x.getImageData(0,0,32,32).data;
      let sum=0;
      for(let i=0;i<d.length;i+=4) sum+=0.2126*d[i]+0.7152*d[i+1]+0.0722*d[i+2];
      luma=sum/1024;
    }catch(e){ luma=128; }   // 跨域图会污染 canvas，data URL 不会
    _bgApplyLook(img,luma);
  };
  im.onerror=function(){ _bgApplyLook(img,128); };
  im.src=img;
}
function clearBgImage(){
  _bgImgData='';
  const b=document.body;
  b.style.backgroundImage=''; b.style.backgroundSize=''; b.style.backgroundPosition='';
  b.classList.remove('has-bg-img');
  delete b.dataset.bgLuma; delete b.dataset.bgScrim;
}

function loadTheme(){
 // 启动时恢复保存的主题设置
 let cfg=null;
 try{cfg=JSON.parse(localStorage.getItem('pfs_theme')||'null');}catch(e){}
 if(!cfg)return;
 if(cfg.accent){document.documentElement.style.setProperty('--accent',cfg.accent);document.documentElement.style.setProperty('--accent-g',cfg.accent+'80');const p=document.getElementById('pick-accent');if(p)p.value=cfg.accent;}
 if(cfg.bg){document.documentElement.style.setProperty('--bg',cfg.bg);const p=document.getElementById('pick-bg');if(p)p.value=cfg.bg;}
 if(cfg.bgImg&&cfg.bgImg!=='')applyBgImage(cfg.bgImg);
 if(cfg.bounce&&document.getElementById('bounce-slider')){document.getElementById('bounce-slider').value=cfg.bounce;changeBounce(cfg.bounce);}
 if(cfg.fx){for(const k in cfg.fx){fxState[k]=cfg.fx[k];document.querySelectorAll(`.fx-tog[data-fx="${k}"]`).forEach(t=>t.classList.toggle('on',!!cfg.fx[k]));}}
 if(cfg.fxI){for(const k in cfg.fxI){fxIntensity[k]=cfg.fxI[k];const s=document.getElementById(k+'-slider');if(s)s.value=cfg.fxI[k];}}
 // 动效浓度 (v1.15.0)
 if(typeof cfg.fxDensity!=='undefined'){
  fxDensity=cfg.fxDensity;
  const _ds=document.getElementById('fx-dens-slider');
  if(_ds) _ds.value=fxDensity;
  const _dv=document.getElementById('fx-dens-val');
  if(_dv) _dv.textContent=fxDensity+'%';
 }
 checkConflicts();
 updateSliders();
}

// 草稿设置系统
let draftSettings={};
async function loadDraft(){
 try{
  const r=await fetch('/api/settings/draft');
  draftSettings=await r.json();
  if(draftSettings.proxy)document.getElementById('set-proxy').value=draftSettings.proxy;
 }catch(e){console.log('loadDraft error',e)}
}
function onProxyChange(v){
 draftSettings.proxy=v;
 // 自动保存草稿
 fetch('/api/settings/draft',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(draftSettings)});
 showDraftTip('草稿已保存');
}
let draftTipTimer;
function showDraftTip(text){
 const tip=document.getElementById('draft-tip');
 if(!tip)return;
 tip.textContent=text;
 tip.classList.add('show');
 clearTimeout(draftTipTimer);
 draftTipTimer=setTimeout(()=>tip.classList.remove('show'),2000);
}
async function applyDraft(){
 try{
  await fetch('/api/settings/draft/apply',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(draftSettings)});
  showDraftTip('设置已应用');
 }catch(e){showDraftTip('应用失败');}
}
async function cancelDraft(){
 try{
  await fetch('/api/settings/draft/cancel',{method:'POST'});
  loadDraft();
  showDraftTip('已取消');
 }catch(e){showDraftTip('取消失败');}
}

// ===== 缩略图全量预载 UI =====
let _pfTimer=null;
async function togglePrefetch(){
 const btn=document.getElementById('prefetch-btn');
 const prog=document.getElementById('prefetch-progress');
 // 若在跑 → 停止; 否则启动
 const st=await fetch('/api/thumb-prefetch/status').then(r=>r.json()).catch(()=>null);
 if(st&&st.running){
  await fetch('/api/thumb-prefetch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({stop:true})});
  if(btn)btn.textContent='已停止';
  return;
 }
 await fetch('/api/thumb-prefetch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
 if(btn)btn.textContent='停止预载';
 if(prog)prog.style.display='block';
 startPrefetchPolling();
}
function startPrefetchPolling(){
 if(_pfTimer)clearInterval(_pfTimer);
 _pfTimer=setInterval(async()=>{
  try{
   const d=await fetch('/api/thumb-prefetch/status').then(r=>r.json());
   const btn=document.getElementById('prefetch-btn');
   const prog=document.getElementById('prefetch-progress');
   const stat=document.getElementById('prefetch-stat');
   const eta=document.getElementById('prefetch-eta');
   const bar=document.getElementById('prefetch-bar');
   const pct=d.total>0?Math.round(d.done/d.total*100):0;
   if(stat)stat.innerHTML=`${svgIco('check','ico-xs')} ${d.ok} 成功 · ${d.fail} 失败 · ${d.skip} 已有 · ${d.pending} 待下`;
   if(eta){
    if(d.running&&d.eta_s>=0)eta.textContent=`剩余 ~${Math.max(1,Math.round(d.eta_s/60))} 分钟 (${pct}%)`;
    else eta.textContent=d.running?'':'完成';
   }
   if(bar)bar.style.width=pct+'%';
   if(!d.running){
    clearInterval(_pfTimer);_pfTimer=null;
    if(btn)btn.textContent='开始预载';
    if(eta)eta.textContent=`完成! 本地缓存 ${d.cached} 张`;
    if(bar)bar.style.width='100%';
    // 完成后刷新当前页(新缩略图立即可见)
    renderWall();
   }
  }catch(e){}
 },1500);
}
// 启动时查一次: 上次没跑完的继续显示进度
setTimeout(async()=>{
 try{
  const d=await fetch('/api/thumb-prefetch/status').then(r=>r.json());
  if(d.running){
   const btn=document.getElementById('prefetch-btn');
   const prog=document.getElementById('prefetch-progress');
   if(btn)btn.textContent='停止预载';
   if(prog)prog.style.display='block';
   startPrefetchPolling();
  }
 }catch(e){}
 tqLoad();          // 载入预览清晰度档位
  setStatsLoad();    // 设置页真实统计(以前是写死的假数字)
  mobLoad();         // 载入手机连接信息
 updateUndoHint();  // 初始化撤销提示
},2000);

function loadTagFilters(){
 try{
  fetch('/api/tags').then(r=>r.json()).then(d=>{
   const bar=document.querySelector('.tag-bar-scroll');
   if(!bar)return;
   bar.innerHTML='<span class="tag-pill active" onclick="setTagFilter(\'\',this)">全部</span>';
   (d.tags||[]).slice(0,20).forEach(t=>{
    const span=document.createElement('span');
    span.className='tag-pill';
    span.textContent=t.tag+' ('+t.count+')';
    span.onclick=()=>setTagFilter(t.tag,span);
    bar.appendChild(span);
   });
  });
 }catch(e){console.log(e)}
}

function setTagFilter(tag,el){
 pushUndo();
 tagFilter=tag;
 statsFilter=null;   // 手动选标签时清掉统计筛选
 document.querySelectorAll('.tag-pill').forEach(p=>p.classList.remove('active'));
 if(el)el.classList.add('active');
 currentPage=0;
 renderWall();
}

function setColtagFilter(val){
 pushUndo();
 coltagFilter=val;
 statsFilter=null;   // 手动选收藏夹时清掉统计筛选
 currentPage=0;
 renderWall();
}

// ===== iOS 风下拉菜单 =====
function ddToggle(which){
 const dd=document.getElementById('dd-'+which);
 if(!dd)return;
 const willOpen=!dd.classList.contains('open');
 document.querySelectorAll('.dd.open').forEach(d=>d.classList.remove('open'));
 if(willOpen)dd.classList.add('open');
}
document.addEventListener('click',e=>{
 if(!e.target.closest('.dd'))document.querySelectorAll('.dd.open').forEach(d=>d.classList.remove('open'));
});
function ddPick(which,val,el){
 const dd=document.getElementById('dd-'+which);
 if(dd)dd.classList.remove('open');
 dd.querySelectorAll('.dd-item').forEach(i=>i.classList.remove('sel'));
 if(el)el.classList.add('sel');
 const cur=document.getElementById('dd-'+which+'-cur');
 const ico=el?el.textContent.trim().split(' ')[0]:'';
 if(cur)cur.textContent=el?el.textContent.trim().slice(2).trim():val;
 const btnIco=dd?dd.querySelector('.dd-btn-ico'):null;
 if(btnIco&&ico)btnIco.textContent=ico;
 if(which==='sort'){setSortMode(val)}
 else if(which==='coltag'){setColtagFilter(val)}
}

function setSortMode(val){
 pushUndo();
 sortMode=val;
 currentPage=0;
 renderWall();
}

/* ===== 预览清晰度设置 ===== */
let tqCurrent='normal', tqPicked='normal', tqPresets={};
async function tqLoad(){
 try{
  const d=await fetch('/api/thumb-quality').then(r=>r.json());
  tqCurrent=d.quality||'normal'; tqPicked=tqCurrent; tqPresets=d.presets||{};
  tqRender();
 }catch(e){}
}
function tqRender(){
 const g=document.getElementById('tq-grid');if(!g)return;
 g.innerHTML=Object.entries(tqPresets).map(([k,v])=>`
  <div class="tq-item${k===tqPicked?' on':''}" onclick="tqPick('${k}')">
    <div class="tq-t">${v.label}</div>
    <div class="tq-d">${v.desc}</div>
    <div class="tq-s">约 ${v.size}/张</div>
  </div>`).join('');
 const n=document.getElementById('tq-note');
 if(n&&tqPicked!==tqCurrent){
  n.classList.add('show');
  n.innerHTML=tqPicked==='original'
   ? svgIco('alert','ico-xs')+' <b>原图档最清晰</b>：单张 1~5 MB，是标准档的 5~20 倍。首次浏览/预载会明显变慢（实测单张 3~9 秒），但图片为无损原图。切换后旧缓存与新档位不符，建议点「应用并清空旧缓存」。'
   : tqPicked==='fast'
   ? svgIco('zap','ico-xs')+' <b>省流档</b>：单张仅 13~16 KB，最快，但卡片会明显偏模糊。适合流量紧张或只想快速翻找时使用。'
   : '切换后新图按新档位下载；旧缓存不受影响（点「应用并清空旧缓存」可一并清掉重下）。';
 } else if(n){ n.classList.remove('show'); }
}
function tqPick(k){ tqPicked=k; tqRender(); }
async function tqApply(clear=true){
 try{
  const r=await fetch('/api/thumb-quality',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({quality:tqPicked,clear:!!clear})});
  const d=await r.json();
  if(d.ok){
   tqCurrent=d.quality;
   toastUndo(clear?`已切换为「${(tqPresets[d.quality]||{}).label||d.quality}」，清空 ${d.removed} 张旧缓存`
                  :`已切换为「${(tqPresets[d.quality]||{}).label||d.quality}」(保留旧缓存)`);
   tqRender();
   // 清空缓存后重渲染, 让新档位立刻生效(卡片会按新档位重新请求图片)
   if(clear){
    try{
     if(typeof renderForPage==='function'){ renderForPage(); }
     else if(typeof renderWall==='function'){ renderWall(); }
    }catch(e){}
   }
  }else{
   toastUndo('切换失败: '+(d.error||'未知错误'));
  }
 }catch(e){ toastUndo('切换失败: '+e.message); }
}

async function togDebug(el){
 const on=el.classList.toggle('on');
 try{
  const r=await fetch('/api/debug/toggle',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({on:on})});
  const d=await r.json();
  const desc=document.getElementById('debug-desc');
  if(desc)desc.textContent=on?('日志写入: '+d.log_file):'排障用: 记录每个请求/下载/异常到 debug.log';
 }catch(e){}
}
async function rerunFirstRun(){
 try{ await fetch('/api/first-run/resume',{method:'POST'}); }catch(e){}
 location.href='/first-run';
}
function togOpenMode(el){
 const useBrowser=el.classList.toggle('on');
 setOpenMode(useBrowser?'browser':'inner');
}

function loadColtagOptions(){
 try{
  fetch('/api/coltags').then(r=>r.json()).then(d=>{
   const menu=document.getElementById('dd-coltag-menu');
   if(!menu)return;
   // 用 DOM API 构建默认项(避免 innerHTML 引号嵌套地狱)
   menu.innerHTML='';
   const def=document.createElement('div');
   def.className='dd-item sel';def.dataset.val='';
   def.innerHTML=svgIco('folder','ico-xs')+' 全部收藏夹';
   def.onclick=()=>ddPick('coltag','',def);
   menu.appendChild(def);
   (d.tags||[]).forEach(t=>{
    const div=document.createElement('div');
    div.className='dd-item';
    div.dataset.val=t.tag;
    div.innerHTML=svgIco('folder-open','ico-xs')+' '+lmEsc(t.tag)+' ('+t.count+')';
    div.onclick=()=>ddPick('coltag',t.tag,div);
    menu.appendChild(div);
   });
  });
 }catch(e){console.log(e)}
}

function changeBgBrightness(v){
 {const _e=document.getElementById('bg-br-val');if(_e)_e.textContent=v+'%';}
 document.querySelector('.brightness-overlay').style.opacity=(100-v)/100;
}

document.addEventListener('mousemove',e=>{
 if(!fxState.lightTrail)return;
 const intensity=fxIntensity.lightTrail/100;
 document.querySelectorAll('.card').forEach(card=>{
  const r=card.getBoundingClientRect();
  const cx=r.left+r.width/2;const cy=r.top+r.height/2;
  const dx=e.clientX-cx;const dy=e.clientY-cy;const dist=Math.sqrt(dx*dx+dy*dy);
  if(dist<200){card.style.boxShadow='0 '+(-dy*0.05)+'px '+(30-dist*0.1)+'px rgba(199,125,255,'+(0.3*(1-dist/200)*intensity)+')';}
  else{card.style.boxShadow='';}
 });
});

document.addEventListener('mousemove',e=>{
 if(!fxState.magnetic)return;
 const strength=fxIntensity.magnetic/100;
 document.querySelectorAll('.card').forEach(card=>{
  const r=card.getBoundingClientRect();
  const cx=r.left+r.width/2;const cy=r.top+r.height/2;
  const dx=e.clientX-cx;const dy=e.clientY-cy;const dist=Math.sqrt(dx*dx+dy*dy);
  if(dist<120){
   const force=(120-dist)/120*8*strength;
   card.querySelectorAll('.card-btn').forEach((btn,i)=>{
    const angle=(i-1)*0.3;
    btn.style.transform='translate('+Math.cos(angle)*force+'px,'+(Math.sin(angle)*force+force*0.5)+'px)';
   });
  }
 });
});

document.addEventListener('mousemove',e=>{
 if(!fxState.tilt3d)return;
 const maxAngle=fxIntensity.tilt3d/100*8;
 document.querySelectorAll('.card').forEach(card=>{
  const r=card.getBoundingClientRect();
  if(e.clientX>r.left&&e.clientX<r.right&&e.clientY>r.top&&e.clientY<r.bottom){
   const px=(e.clientX-r.left)/r.width-0.5;const py=(e.clientY-r.top)/r.height-0.5;
   card.style.transform='perspective(800px) rotateY('+(px*maxAngle)+'deg) rotateX('+(-py*maxAngle)+'deg) translateY(-8px) scale(1.03)';
  }
 });
});

document.addEventListener('click',e=>{
 if(!fxState.ripple)return;
 const ripple=document.createElement('div');
 ripple.style.cssText='position:fixed;left:'+(e.clientX-20)+'px;top:'+(e.clientY-20)+'px;width:40px;height:40px;border-radius:50%;background:radial-gradient(circle,rgba(199,125,255,.4),transparent);pointer-events:none;z-index:1000;animation:rippleExpand .6s ease-out forwards';
 document.body.appendChild(ripple);
 setTimeout(()=>ripple.remove(),600);
});

let lastMove=Date.now();
document.addEventListener('mousemove',()=>lastMove=Date.now());
function breathingLoop(){
 if(fxState.breathing&&Date.now()-lastMove>3000){
  const btn=document.querySelectorAll('.island-btn')[2];if(btn)btn.style.animation='breathe 2s ease-in-out infinite';
 }else{
  const btn=document.querySelectorAll('.island-btn')[2];if(btn)btn.style.animation='';
 }
 requestAnimationFrame(breathingLoop);
}
// ===== 背景动态效果引擎 (粒子/极光/波浪/网格/星云/等高线) =====
// fxState.particles/aurora/waves/grid/nebula/contour 的真实渲染消费者
let _bgCanvas=null,_bgCtx=null,_bgParts=[],_bgWaves=[],_bgLast=0;
function _bgEnsureCanvas(){
 if(_bgCanvas)return true;
 try{
  _bgCanvas=document.createElement('canvas');
  // ★ 必须显式给 width/height:100%, 不能只给 inset:0。
  //   canvas 是替换元素(replaced element), 有自己的 intrinsic size(300x150),
  //   position:fixed + inset:0 只把它放到左上角, 不会像 div 那样被拉伸。
  //   实测：改之前 rect 恒为 300x150 —— 它从来没覆盖过全屏。
  _bgCanvas.style.cssText='position:fixed;inset:0;width:100%;height:100%;z-index:0;pointer-events:none';
  document.body.insertBefore(_bgCanvas,document.body.firstChild);
  _bgCtx=_bgCanvas.getContext('2d');
  _bgResizeNow();   // 初始化必须立即，防抖版会晚 90ms 留下空白
  window.addEventListener('resize',_bgResize);
  return true;
 }catch(e){
  // 以前这里直接 return false 什么都不说，结果"动效整片不动"查了很久。
  console.warn('[bg] canvas 初始化失败:',e);
  return false;
 }
}
let _bgResizeTimer=null;
/* 防抖入口：连续缩放/拖窗口时不要每一下都重建画布。 */
function _bgResize(){
 clearTimeout(_bgResizeTimer);
 _bgResizeTimer=setTimeout(_bgResizeNow, 90);
}
/* 真正干活的那个。_bgEnsureCanvas 初始化时必须直接调它（不能等防抖）。 */
function _bgResizeNow(){
 if(!_bgCanvas)return;
 // ★ 用 canvas 自己的渲染盒, 不用 innerWidth。
 //   canvas 是 position:fixed;inset:0, 在 html{zoom:1.4} 下它的
 //   getBoundingClientRect 会报 1.4 倍尺寨, 而 innerWidth 永远报 1584。
 //   用 innerWidth 会少画四成, 剩下的就是空白区。
 //   (getBoundingClientRect 返回的已经是物理像素, 不需要再乘 zoom —— 实测过)
 const rb=_bgCanvas.getBoundingClientRect();
 const _w=Math.max(1,Math.round(rb.width))||window.innerWidth||1200;
 const _h=Math.max(1,Math.round(rb.height))||window.innerHeight||800;
 // 尺寸没变就什么都不做 —— 给 width/height 赋值会清空画布，
 // 哪怕数值一样也会清（这是 canvas 的规范行为，不是浏览器 bug）。
 if(_bgCanvas.width===_w && _bgCanvas.height===_h) return;
 _bgCanvas.width=_w;
 _bgCanvas.height=_h;
 // 重建粒子
 _bgParts=[];
 const n=Math.round((_bgCanvas.width*_bgCanvas.height)/26000);
 for(let i=0;i<n;i++)_bgParts.push({
  x:Math.random()*_bgCanvas.width,y:Math.random()*_bgCanvas.height,
  vx:(Math.random()-.5)*.4,vy:(Math.random()-.5)*.4,
  r:Math.random()*2+0.6,a:Math.random()*.5+.15
 });
 _bgWaves=[];
 for(let i=0;i<3;i++)_bgWaves.push({amp:18+i*10,len:.006+i*.003,spd:.012+i*.008,yOff:i*36});
 // 立刻补画一帧，不等下一个 rAF。
 try{ if(typeof _bgPaint==='function') _bgPaint(performance.now()); }catch(e){}
}
function _hexA(hex,a){
 // #c77dff → rgba
 const h=hex.replace('#','');
 const r=parseInt(h.substr(0,2),16),g=parseInt(h.substr(2,2),16),b=parseInt(h.substr(4,2),16);
 return 'rgba('+r+','+g+','+b+','+a+')';
}
/* v1.16.0: 世代号。看门狗续命时如果旧循环其实还活着，
   两条循环会叠在一起跑（动效快一倍 + 白烧 GPU）。
   每次重启把 _bgGen +1，旧循环下一帧发现自己过期就自己停。 */
let _bgGen=0;
function _bgFrame(ts){
 const g=_bgGen;
 requestAnimationFrame(function(t){ if(g===_bgGen) _bgFrame(t); });
 _bgPaint(ts);
}

/* v1.16.0: 绘制体单独一个函数。
   原来 resize 之后只能等下一帧 rAF 才重绘 —— 给 canvas.width 赋值会立刻
   清空画布，这中间就是黑的。连续 Ctrl+滚轮缩放时每一下都触发 resize，
   于是背景一闪一闪。现在 resize 完可以同步调 _bgPaint 立刻补画一帧。 */
function _bgPaint(ts){
 const anyOn=fxState.aurora||fxState.waves||fxState.grid||fxState.nebula||fxState.contour;
 if(!anyOn||!_bgCanvas||!_bgCtx){if(_bgCtx)_bgCtx.clearRect(0,0,_bgCanvas.width,_bgCanvas.height);return}
 const W=_bgCanvas.width,H=_bgCanvas.height;
 const accent=getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()||'#c77dff';
 const inten=k=>Math.max(.2,Math.min(1.6,(fxIntensity[k]||50)/50));
 /* 动效浓度系数（v1.15.0）
    原来所有 alpha 都是写死的（.045 / .05 / .07 / .08 / .10）。
    同一个淡紫色在深色底 #08080a 上显眼，在浅色底 #f5f5f7 上
    几乎看不见（实测平均亮度差异仅 1.07 倍）。
    浅色模式要更深才能看出来。
    手动浓度滑块 fxDensity：0~200，100=默认（不改变现有观感）。 */
 const _isLight = document.documentElement.getAttribute('data-mode')==='light';
 const _modeK = _isLight ? 2.4 : 1.0;   // 浅色底需要更高 alpha 才对得上
 const _densK = Math.max(0, Math.min(2, (typeof fxDensity!=='undefined'?fxDensity:100)/100));
 const DA = a => a * _modeK * _densK;   // 浓度后的 alpha
 _bgCtx.clearRect(0,0,W,H);
 _bgCtx.globalCompositeOperation='lighter';
 // 波浪层
 if(fxState.waves){
  const t=ts*.001*inten('waves');
  _bgWaves.forEach((wv,i)=>{
   _bgCtx.beginPath();
   _bgCtx.moveTo(0,H);
   for(let x=0;x<=W;x+=6){
    const y=H*.62+i*40+Math.sin(x*wv.len+t*wv.spd*60)*wv.amp*inten('waves');
    _bgCtx.lineTo(x,y);
   }
   _bgCtx.lineTo(W,H);
   _bgCtx.closePath();
   _bgCtx.fillStyle=_hexA(accent,DA(.045-i*.012));
   _bgCtx.fill();
  });
 }
 // 极光流体
 if(fxState.aurora){
  const t=ts*.00035*inten('aurora');
  for(let i=0;i<3;i++){
   const gx=W*(.25+.25*i)+Math.sin(t+i*2)*W*.12;
   const gy=H*.28+Math.cos(t*1.3+i)*H*.1;
   const gr=Math.max(W,H)*.3;
   const g=_bgCtx.createRadialGradient(gx,gy,0,gx,gy,gr);
   g.addColorStop(0,_hexA(accent,DA(.10*inten('aurora'))));
   g.addColorStop(.5,_hexA(accent,DA(.04*inten('aurora'))));
   g.addColorStop(1,'rgba(0,0,0,0)');
   _bgCtx.fillStyle=g;
   _bgCtx.fillRect(0,0,W,H);
  }
 }
 // 粒子场
 if(fxState.particles){
  _bgCtx.fillStyle=_hexA(accent,1);
  const pi=inten('particles');
  _bgParts.forEach(p=>{
   p.x+=p.vx*pi;p.y+=p.vy*pi;
   if(p.x<-10)p.x=W+10;if(p.x>W+10)p.x=-10;
   if(p.y<-10)p.y=H+10;if(p.y>H+10)p.y=-10;
   _bgCtx.globalAlpha=p.a*pi;
   _bgCtx.beginPath();
   _bgCtx.arc(p.x,p.y,p.r,0,6.283);
   _bgCtx.fill();
  });
  _bgCtx.globalAlpha=1;
 }
 // 呼吸网格
 if(fxState.grid){
  const t=ts*.001;
  const step=52;
  _bgCtx.strokeStyle=_hexA(accent,DA(.05+Math.sin(t)*.02));
  _bgCtx.lineWidth=1;
  for(let x=0;x<W;x+=step){_bgCtx.beginPath();_bgCtx.moveTo(x,0);_bgCtx.lineTo(x,H);_bgCtx.stroke()}
  for(let y=0;y<H;y+=step){_bgCtx.beginPath();_bgCtx.moveTo(0,y);_bgCtx.lineTo(W,y);_bgCtx.stroke()}
 }
 // 星云雾
 if(fxState.nebula){
  const t=ts*.0002;
  for(let i=0;i<4;i++){
   const nx=(Math.sin(t*.7+i*1.7)*.5+.5)*W;
   const ny=(Math.cos(t*.9+i*2.3)*.5+.5)*H;
   const nr=Math.max(W,H)*(.22+i*.06);
   const g=_bgCtx.createRadialGradient(nx,ny,0,nx,ny,nr);
   g.addColorStop(0,_hexA(accent,DA(.07)));
   g.addColorStop(1,'rgba(0,0,0,0)');
   _bgCtx.fillStyle=g;
   _bgCtx.fillRect(0,0,W,H);
  }
 }
 // 等高线
 if(fxState.contour){
  const t=ts*.0006;
  _bgCtx.strokeStyle=_hexA(accent,DA(.08));
  _bgCtx.lineWidth=1.2;
  for(let i=0;i<8;i++){
   _bgCtx.beginPath();
   const cy=H*.5+Math.sin(t+i*.8)*H*.06;
   for(let x=0;x<=W;x+=8){
    const y=cy+Math.sin(x*.01+i)*30+Math.sin(x*.003+t*2)*20;
    x===0?_bgCtx.moveTo(x,y):_bgCtx.lineTo(x,y);
   }
   _bgCtx.stroke();
  }
 }
 _bgCtx.globalCompositeOperation='source-over';
}
/* v1.16.0: 背景动画的自愈启动。
   Chromium 对「被遮挡 / 后台」的窗口会节流甚至暂停 requestAnimationFrame，
   回到前台不一定会自己恢复。原来只有启动时 requestAnimationFrame 一次，
   一旦被掐就再也不动了（实测：切到后台再回来，背景彻底静止）。
   现在记录最后一次绘制时间，停了就重新点火。 */
let _bgLastPaint=0;
function _bgKick(){
 if(!_bgEnsureCanvas())return;
 _bgGen++;                        // 让旧循环下一帧自己停掉
 requestAnimationFrame(_bgFrame);
}
(function(){
 const orig=_bgPaint;
 _bgPaint=function(ts){ _bgLastPaint=Date.now(); return orig(ts); };
 _bgKick();
 setInterval(function(){
  if(!fxState.aurora&&!fxState.waves&&!fxState.grid&&!fxState.nebula&&!fxState.contour)return;
  if(Date.now()-_bgLastPaint<2500)return;   // 2.5 秒没画过 = 被掐了
  _bgKick();                                // 重新点火
 },1500);
 document.addEventListener('visibilitychange',function(){
  if(document.visibilityState==='visible'){ _bgKick(); }
 });
})();
breathingLoop();

// v1.16.0: 在第一次拉数据之前先恢复上次的筛选/模式，
// 否则 renderWall() 会先用默认值跑一轮。
_loadAppState();
_syncSafeUI();          // 恢复出来的 safe 必须立刻反映到开关上, 否则界面在骗人
try{ _syncAuthorUI(); }catch(e){}
// 目录模式恢复后要把筛选条上的高亮也点亮, 否则界面说没开、实际在过滤
try{ const _dc0=document.getElementById('lm-dir'); if(_dc0)_dc0.classList.toggle('on',dirMode); }catch(e){}
// 顶栏按钮的显隐由 <html data-page> 驱动。启动时若不切页就没人设它，
// 结果「刷新/导入/主题/多选/安全」在首页全是 display:none，只有搜索键能点。
if(!document.documentElement.getAttribute('data-page')){
 document.documentElement.setAttribute('data-page','search');
}
// 先拉来源列表(标签页要在第一次渲染前就位), 再渲染内容
loadSources().finally(function(){ renderWall();
 // 数据回来后再恢复页面/搜索框/滚动位置
 try{ _restoreAfterBoot(); }catch(e){}
});
renderFavs();renderPresets();updateSliders();
loadTheme();
// 恢复链接打开方式开关显示
(function(){const t=document.getElementById('open-mode-tog');if(t)t.classList.toggle('on',getOpenMode()==='browser');})();
// 恢复调试模式开关状态
(async function(){
 try{
  const d=await fetch('/api/debug/status').then(r=>r.json());
  const t=document.getElementById('debug-tog');
  if(t&&d.on)t.classList.add('on');
 }catch(e){}
})();
loadDraft();
loadTagFilters();loadColtagOptions();
renderPluginsUI();lmRefreshBar();
changeBgBrightness(100);

// ── 前端错误回流 (B1) ──────────────────────────────────────────────
// 以前用户说「点了没反应」, 我们手上只有服务端日志 —— 而错误发生在前端,
// 后端一片正常。这里把未捕获错误和未处理的 rejection 送到 /api/client-error,
// 落到同一个 app.log 里, 前后端能对上号。
// 注意: 只在非桌面 EXE 的浏览器环境也不影响; 上报失败静默(不能因为上报再抛错)。
(function () {
  var LOGGED = 0;
  function report(kind, msg, stack) {
    if (LOGGED >= 20) return;          // 防刷屏: 一个页面最多报 20 条
    LOGGED++;
    try {
      var body = JSON.stringify({
        msg: kind + ': ' + String(msg || '').slice(0, 800),
        stack: String(stack || '').slice(0, 4000),
        url: location.href.slice(0, 400),
        rid: window.__LAST_RID || ''
      });
      fetch('/api/client-error', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: body
      }).catch(function () {});
    } catch (e) {}
  }
  window.addEventListener('error', function (e) {
    if (e && e.message) report('error', e.message, e.error && e.error.stack);
  });
  window.addEventListener('unhandledrejection', function (e) {
    var r = e && e.reason;
    report('promise', (r && r.message) || r, r && r.stack);
  });
})();

/* ===== 手机连接（v1.6.6）=====
 * 密钥由服务端随机生成并存在 %LOCALAPPDATA%\PixivFavSearch\secret.json。
 * 只有"本机请求"才下发密钥 —— 手机自己不需要看这个面板,
 * 把密钥回给非本机请求等于扩大泄露面。
 */
let mobInfo = null;
async function mobLoad(){
 const desc=document.getElementById('mob-desc');
 const qrEl=document.getElementById('mob-qr');
 const keyEl=document.getElementById('mob-key');
 const urlEl=document.getElementById('mob-url');
 try{
  const d=await fetch('/api/mobile/info').then(r=>r.json());
  mobInfo=d;
  if(!d.ok){ if(desc)desc.textContent='连接信息读取失败'; return; }
  if(!d.is_local){
   if(desc)desc.textContent='出于安全，访问密钥只在电脑本机的设置页显示。';
   if(qrEl)qrEl.innerHTML='<div class="mob-qr-ph">—</div>';
   if(keyEl)keyEl.textContent='——';
   if(urlEl)urlEl.textContent='——';
   return;
  }
  if(keyEl)keyEl.textContent=d.access_key||'';
  const first=(d.urls&&d.urls[0])||null;
  if(urlEl)urlEl.textContent=first?first.url:'（未检测到局域网地址）';
  if(qrEl)qrEl.innerHTML=d.qr_svg||'<div class="mob-qr-ph">无</div>';
  if(desc){
   if(first){
    desc.textContent='手机连同一个 Wi-Fi，扫码或打开下面链接即可。首次用密钥访问后浏览器会记住一年，之后直接打开就行。';
   }else{
    desc.textContent='没检测到局域网地址：请确认这台电脑已连上 Wi-Fi 或网线，然后刷新本页。';
   }
   if(d.key_persisted===false){
    desc.innerHTML+=svgIco('alert','ico-xs')+' 密钥没能写入磁盘，重启后会变，请检查目录权限。';
   }
  }
 }catch(e){
  if(desc)desc.textContent='连接信息读取失败';
 }
}

// 写剪贴板: 同步路径(execCommand)优先, 再兜 async Clipboard API。
// 为什么要这么写: 在 WebView2 / 部分 Chromium 里 navigator.clipboard.writeText()
// 没有用户手势时既不 resolve 也不 reject(实测挂住 20s+), 于是 .then() 永远不执行,
// 用户点了"复制"什么反馈都没有。所以这里: ①先试同步 execCommand(有手势时立即可用);
// ②再试 async API, 但用 Promise.race 加 800ms 超时 —— 超时就算失败, 给出提示。
function _writeClipboard(txt){
 try{
  const ta=document.createElement('textarea');
  ta.value=txt; ta.setAttribute('readonly','');
  ta.style.cssText='position:fixed;left:-9999px;top:0;opacity:0';
  document.body.appendChild(ta);
  ta.select(); ta.setSelectionRange(0, txt.length);
  const ok=document.execCommand('copy');
  document.body.removeChild(ta);
  if(ok) return Promise.resolve(true);
 }catch(e){}
 if(navigator.clipboard&&navigator.clipboard.writeText){
  return Promise.race([
   navigator.clipboard.writeText(txt).then(()=>true).catch(()=>false),
   new Promise(r=>setTimeout(()=>r(false), 800))
  ]);
 }
 return Promise.resolve(false);
}

async function mobCopy(which){
 if(!mobInfo||!mobInfo.is_local){ lmToast('只能在电脑本机上复制'); return; }
 const txt = which==='key' ? (mobInfo.access_key||'')
                          : ((mobInfo.urls&&mobInfo.urls[0]&&mobInfo.urls[0].url)||'');
 if(!txt){ lmToast('没有可复制的内容'); return; }
 const label = which==='key' ? '密钥' : '完整链接';
 const ok = await _writeClipboard(txt);
 if(ok){ lmToast(label+' 已复制'); return; }
 // 复制失败时把文本选中, 用户直接 Ctrl+C 就行 —— 不给一句"失败了"再让他自己找
 _mobSelect(which);
 lmToast('已选中文本，按 Ctrl+C 复制');
}

function _mobSelect(which){
 try{
  const el=document.getElementById(which==='key'?'mob-key':'mob-url');
  if(!el) return;
  const r=document.createRange(); r.selectNodeContents(el);
  const sel=window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
 }catch(e){}
}

async function mobResetKey(){
 if(!mobInfo||!mobInfo.is_local){ lmToast('只能在电脑本机上操作'); return; }
 const ok=confirm('重置访问密钥后，所有已连接的手机都会掉线，需要重新扫码。\n\n确定重置？');
 if(!ok) return;
 try{
  const d=await fetch('/api/mobile/reset-key',{method:'POST',
   headers:{'Content-Type':'application/json'},body:JSON.stringify({confirm:true})}).then(r=>r.json());
  if(!d.ok){ lmToast('重置失败: '+(d.error||'')); return; }
  lmToast('密钥已重置，请用新二维码重新连接');
  await mobLoad();
 }catch(e){ lmToast('重置失败'); }
}

/* ===== 设置页顶部真实统计（v1.6.7）=====
 * 以前是写死 8,237 / 12 / v1.0。写死的数字不会跟着库变, 而且它是错的 ——
 * 用户第一眼看到的就是假数据。现在三个数都从接口取。
 */
async function setStatsLoad(){
 const w=document.getElementById('set-works');
 const c=document.getElementById('set-cols');
 const v=document.getElementById('set-ver');
 const px=document.getElementById('set-proxy');
 try{
  const [st, ct, ve, se] = await Promise.all([
   fetch('/api/stats').then(r=>r.json()).catch(()=>null),
   fetch('/api/coltags').then(r=>r.json()).catch(()=>null),
   fetch('/api/version').then(r=>r.json()).catch(()=>null),
   fetch('/api/settings').then(r=>r.json()).catch(()=>null)
  ]);
  if(w&&st&&typeof st.total==='number') rollNumber(w, st.total);
  if(c&&ct&&typeof ct.total==='number') rollNumber(c, ct.total);
  if(v&&ve&&ve.current) v.textContent='v'+ve.current;
  if(px&&se&&typeof se.proxy==='string') px.value=se.proxy||'（未配置，直连）';
 }catch(e){}
}


/* ============================================================
   阶段2 新增：显示模式 / 动效强度 / 清除数据 / 登录状态
   ============================================================ */

/* ---- 显示模式：light / dark / auto ---- */
function _applyColorMode(m){
  var el = document.documentElement, real = m;
  if(m === 'auto'){
    real = (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'dark';
  }
  // 分组标题右侧显示当前值（auto 时显示"跟随系统"而不是解析后的结果，
  // 否则用户选了「跟随系统」却看到写着「深色」，会以为没生效）
  var _cm=document.getElementById('cnt-mode');
  if(_cm) _cm.textContent = (m==='auto') ? '跟随系统' : (real==='light' ? '浅色' : '深色');
  if(real === 'light') el.setAttribute('data-mode', 'light');
  else el.removeAttribute('data-mode');
  try{ _applyBgForMode(); }catch(e){}
  _bgRestyle();
  var seg = document.getElementById('seg-mode');
  if(seg){
    var bs = seg.querySelectorAll('.seg-i');
    for(var i=0;i<bs.length;i++) bs[i].classList.toggle('active', bs[i].getAttribute('data-v') === m);
  }
}
function setColorMode(m){
  try{ localStorage.setItem('pfs_color_mode', m); }catch(e){}
  _applyColorMode(m);
  // 同 setMotionLevel: 分段控件的胶囊位置要重新同步, 否则停在初始位
  try{ _syncSeg(); }catch(e){}
}
function _initColorMode(){
  var m = 'dark';
  try{ m = localStorage.getItem('pfs_color_mode') || 'dark'; }catch(e){}
  _applyColorMode(m);
  if(window.matchMedia){
    var mq = window.matchMedia('(prefers-color-scheme: light)');
    var h = function(){
      var cur = 'dark';
      try{ cur = localStorage.getItem('pfs_color_mode') || 'dark'; }catch(e){}
      if(cur === 'auto') _applyColorMode('auto');
    };
    if(mq.addEventListener) mq.addEventListener('change', h);
    else if(mq.addListener) mq.addListener(h);
  }
}

/* ---- 动效强度：off / std / rich ---- */
function _applyMotionLevel(lv){
  document.documentElement.setAttribute('data-motion', lv);
  var _mm=document.getElementById('cnt-motion');
  if(_mm) _mm.textContent = (lv==='off' ? '已关闭' : lv==='rich' ? '丰富' : '标准');
  var seg = document.getElementById('seg-motion');
  if(seg){
    var bs = seg.querySelectorAll('.seg-i');
    for(var i=0;i<bs.length;i++) bs[i].classList.toggle('active', bs[i].getAttribute('data-v') === lv);
  }
}
function setMotionLevel(lv){
  try{ localStorage.setItem('pfs_motion_level', lv); }catch(e){}
  _applyMotionLevel(lv);
  // ★ v1.11.0 修: 这里以前漏了 _syncSeg()。
  // 分段控件的"选中胶囊"是 ::before + CSS 变量 --seg-i 定位的,
  // 变量只在 DOMContentLoaded 同步过一次。只切 .active 类的话,
  // 胶囊永远停在初始位置(标准), 只有文字变亮 —— 就是"看不出换成功没有"。
  try{ _syncSeg(); }catch(e){}
  try{
    if(typeof changeBounce === 'function') changeBounce(lv === 'off' ? 0 : (lv === 'rich' ? 160 : 100));
  }catch(e){}
}
function _initMotionLevel(){
  var lv = 'std';
  try{ lv = localStorage.getItem('pfs_motion_level') || 'std'; }catch(e){}
  _applyMotionLevel(lv);
  try{ _syncSeg(); }catch(e){}
}

/* ---- 清除 Pixiv 登录 ---- */
function clearCookie(){
  if(!confirm('清除 Pixiv 登录状态？\n收藏数据不受影响，但下次导入前需要重新登录。')) return;
  fetch('/api/settings/clear-cookies', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'})
    .then(function(r){ return r.json(); })
    .then(function(d){
      alert((d && d.ok) ? '已清除登录状态。请点「重新运行首次引导」重新登录。' : '清除失败：' + ((d && d.error) || '未知错误'));
      _loadLoginInfo();
    })
    .catch(function(e){ alert('清除失败：' + e); });
}

/* ---- 清空所有收藏 ---- */
function clearAllData(){
  if(!confirm('这会删除：收藏列表（bookmarks.json）+ 收藏夹分组（coltags.json）。\n会保留：手工标签、插件数据、缩略图缓存、安全隐藏名单、插件配置、登录 Cookie。\n删除前会自动备份到 backup/ 目录。\n确定继续？')) return;
  if(!confirm('最后确认：真的要清空收藏列表和收藏夹分组吗？')) return;
  fetch('/api/settings/clear-data', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'})
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(d && d.ok){ alert('已清空收藏列表与收藏夹分组（已备份到 backup/）。页面将刷新。'); location.reload(); }
      else alert('清空失败：' + ((d && d.error) || '未知错误'));
    })
    .catch(function(e){ alert('清空失败：' + e); });
}

/* ---- 登录状态 ---- */
function _loadLoginInfo(){
  var d = document.getElementById('cookie-desc');
  if(!d) return;
  fetch('/api/first-run/status').then(function(r){ return r.json(); }).then(function(s){
    if(s && s.cookies_exist){
      d.textContent = '已登录 · UID ' + (s.uid || '未知') + ' · ' + (s.cookie_count || 0) + ' 个 cookie';
    }else{
      d.textContent = '未登录 · 点「重新运行首次引导」登录';
    }
  }).catch(function(){ d.textContent = '登录状态读取失败'; });
}

document.addEventListener('DOMContentLoaded', function(){
  try{ _initColorMode(); }catch(e){}
  try{ _initMotionLevel(); }catch(e){}
  try{ _loadLoginInfo(); }catch(e){}
});


/* ============================================================
   动效层 JS：② 磁吸光斑 / ⑥ 分段滑块 / ⑧ 滚动码表
   （③④⑤ 是纯 CSS；⑨ 共享元素见下方 openViewer 包装）
   ============================================================ */

/* ⑧ 滚动码表：数字从旧值滚到新值 */
function rollNumber(el, to){
  if(!el || !isFinite(to)) return;
  if(document.documentElement.getAttribute('data-motion') === 'off'){
    el.textContent = Math.round(to).toLocaleString('en-US'); return;
  }
  var from = parseFloat(String(el.textContent || '0').replace(/[^\d.\-]/g, '')) || 0;
  if(from === to){ el.textContent = Math.round(to).toLocaleString('en-US'); return; }
  var t0 = performance.now(), dur = 620, finished = false;
  function step(t){
    var p = Math.min(1, (t - t0) / dur);
    var e = 1 - Math.pow(1 - p, 3);          /* easeOutCubic */
    el.textContent = Math.round(from + (to - from) * e).toLocaleString('en-US');
    if(p < 1) requestAnimationFrame(step); else finished = true;
  }
  requestAnimationFrame(step);
  /* 兜底：窗口最小化/后台标签页时 rAF 会被浏览器暂停，
     只靠 rAF 会让数字永远停在 0。超时后直接写终值。 */
  setTimeout(function(){
    if(!finished && el) el.textContent = Math.round(to).toLocaleString('en-US');
  }, dur + 150);
}

/* ② 磁吸光斑：只更新 --mx/--my（背景渐变位置），不动 transform —— 避免 200 张卡每帧重排 */
(function(){
  var cur = null, raf = 0, nx = 0, ny = 0;
  function flush(){
    raf = 0;
    if(!cur) return;
    cur.style.setProperty('--mx', nx.toFixed(1) + '%');
    cur.style.setProperty('--my', ny.toFixed(1) + '%');
  }
  document.addEventListener('pointermove', function(e){
    if(!cur) return;
    var r = cur.getBoundingClientRect();
    if(r.width <= 0) return;
    nx = (e.clientX - r.left) / r.width * 100;
    ny = (e.clientY - r.top) / r.height * 100;
    if(!raf) raf = requestAnimationFrame(flush);
  }, {passive:true});
  document.addEventListener('pointerover', function(e){
    var c = e.target.closest && e.target.closest('.card');
    if(c) cur = c;
  }, {passive:true});
  document.addEventListener('pointerout', function(e){
    var c = e.target.closest && e.target.closest('.card');
    if(c && c === cur && !c.contains(e.relatedTarget)) cur = null;
  }, {passive:true});
})();

/* 设置页左侧小目录：点击平滑滚动 + 滚动时高亮当前分组。

   为什么不用 scroll 监听手算：设置页有 10 个分组、滚动高度 4000px+，
   每次滚动都遍历 10 个 getBoundingClientRect 会让滚动掉帧。
   改用 IntersectionObserver，浏览器自己算。

   上一版用 rootMargin 做判定带，实测两处不准：
   · rootMargin 的百分比是相对 root 的尺寸算的，但 root（滚动容器）的
     content-box 已经扣掉了 padding，"顶部下方 70%" 在 961px 高的容器里
     约等于 670px 处 —— 判定带被推到屏幕下方，于是滚到「外观」时
     目录亮的是更靠下的「动效」。
   · 判定带本身也是错的：应该判"谁已经滚过去了"，不是"谁停在这条带里"。

   现在改成按 section 的 offsetTop 直接取"最后一个顶部越过判定线的"：
   判定线 = 滚动位置 + 吸顶标题高度（44px）。这样和视觉上吸在顶部的那个
   标题必然是同一个。
 */
let _navLock = null, _navLockTimer = null;   // 点击后的高亮锁，防止滚动归位改变选中项
function _initSetNav(){
  const nav = document.getElementById('set-nav');
  const pg  = document.getElementById('pg-settings');
  if(!nav || !pg) return;

  // 左栏顶部搜索：过滤而不是高亮。
  // 匹配「项名 + 说明」拼起来的串（转小写），不匹配的直接藏；组内全空则组名一起藏。
  // Enter 跳第一个命中项，Esc 清空并还焦点，点叉号同样是清空。
  // 只绑一次：renderForPage 每次进设置页都会调本函数，重复绑会让一个键触发 N 次。
  if(!nav.dataset.qBound){
    nav.dataset.qBound = '1';
    const qbox = nav.querySelector('.set-nav-q');
    const inp  = document.getElementById('set-nav-inp');
    const clr  = document.getElementById('set-nav-clr');
    const gl   = [...nav.querySelectorAll('.set-nav-g')];
    const all  = [...nav.querySelectorAll('a[data-sg]')];
    all.forEach(a => {
      const b = a.querySelector('.tw b'), i = a.querySelector('.tw i');
      a._q = ((b ? b.textContent : '') + ' ' + (i ? i.textContent : '')).toLowerCase();
    });
    const apply = () => {
      const q = inp.value.trim().toLowerCase();
      let hit = 0;
      all.forEach(a => {
        const ok = !q || a._q.indexOf(q) >= 0;
        a.hidden = !ok;
        if(ok) hit++;
      });
      gl.forEach(g => {
        let any = false, n = g.nextElementSibling;
        while(n && !n.classList.contains('set-nav-g')){
          if(n.tagName === 'A' && !n.hidden) any = true;
          n = n.nextElementSibling;
        }
        g.hidden = !any;
      });
      if(clr) clr.hidden = !q;
      if(qbox){
        qbox.classList.toggle('none', !!q && hit === 0);
        inp.placeholder = (q && hit === 0) ? '没有匹配的分组' : '跳到分组…';
      }
    };
    inp.addEventListener('input', apply);
    inp.addEventListener('keydown', e => {
      if(e.key === 'Escape'){ inp.value = ''; apply(); inp.blur(); }
      else if(e.key === 'Enter'){
        const first = all.filter(a => !a.hidden)[0];
        if(first) first.click();
      }
    });
    if(clr) clr.addEventListener('click', () => { inp.value = ''; apply(); inp.focus(); });
  }

  const links = [...nav.querySelectorAll('a[data-sg]')];
  const secs  = [...pg.querySelectorAll('.set-group')];
  if(!links.length || !secs.length) return;
  // v1.22.17 方案A 内测版: 数据源分组+左栏入口一起藏(等 /api/version 的 edition)
  fetch('/api/version').then(function(r){ return r.json(); }).then(function(v){
    if(v && v.edition === 'lite'){
      const _sec = document.getElementById('sg-src'); if(_sec) _sec.style.display = 'none';
      const _lk = nav.querySelector('a[data-sg="sg-src"]'); if(_lk) _lk.style.display = 'none';
    }
  }).catch(function(){});

  // 只绑一次。renderForPage 每次进设置页都会调本函数，
  // 重复 addEventListener 会让一次滚动触发 N 次回调。
  if(!pg.dataset.navBound){
    pg.dataset.navBound = '1';
  } else {
    // 已绑过：只刷新高亮，不重复建监听
    _setNavHighlight(pg, links, secs);
    return;
  }

  // ① 点击跳转：用 scrollIntoView 而不是改 hash —— 改 hash 会污染历史记录，
  //    用户按后退会退回上一个分组而不是退出设置页。
  links.forEach(a => {
    a.addEventListener('click', e => {
      const sec = document.getElementById(a.dataset.sg);
      if(!sec) return;
      e.preventDefault();
      sec.scrollIntoView({behavior:'smooth', block:'start'});
      // 立刻点亮，不等滚动结束（平滑滚动要几百毫秒，期间像没反应）
      links.forEach(x => x.classList.remove('on'));
      a.classList.add('on');
      // ★ 点击后锁住高亮，不让滚动过程中的位置计算把它覆盖掉。
      //   实测：点「高级」后平滑滚动经过「帮助与问答」时，scroll 回调计算出
      //   hit=帮助与问答并点亮它，停下后高亮停在错的一项。
      _navLock = a.dataset.sg;
      clearTimeout(_navLockTimer);
      _navLockTimer = setTimeout(() => { _navLock = null; _setNavHighlight(pg, links, secs); }, 1000);
    });
  });
  // 滚动结束就解锁（Chromium 支持 scrollend，不支持时靠上面的 1s 兜底）
  pg.addEventListener('scrollend', () => {
    if(_navLock){
      clearTimeout(_navLockTimer);
      const keep = _navLock; _navLock = null;
      _setNavHighlight(pg, links, secs);
      // 到底了仍然要保留点击选中的项
      if(keep){ const t = links.find(x=>x.dataset.sg===keep); if(t && pg.scrollTop + pg.clientHeight < pg.scrollHeight - 4) t.classList.add('on'); }
    }
  }, {passive:true});

  // ② 滚动高亮：用 rAF 节流的轻量计算。
  //    10 个 offsetTop 的读取成本远低于 10 次 getBoundingClientRect，
  //    且 offsetTop 不需要强制回流（只读布局缓存）。
  let ticking = false;
  const onScroll = () => {
    if(ticking) return;
    ticking = true;
    requestAnimationFrame(() => {
      ticking = false;
      _setNavHighlight(pg, links, secs);
    });
  };
  pg.addEventListener('scroll', onScroll, {passive:true});
  _setNavHighlight(pg, links, secs);
}

/* 判定"当前分组"：最后一个 offsetTop <= 滚动位置 + 吸顶标题高度的 section。
   吸顶标题自身高度 44px（padding 22 + 14 + 文字），留一点余量取 56px，
   这样标题刚吸住时就已经算成"当前分组"，不会慢半拍。 */
/* ===== 关于与更新 (v1.21.0) =====
   两件事: 开机自启动开关; 检查 / 就地安装新版本。
   自启动写的是 HKCU\...\Run (免管理员)。就地更新靠外部批处理 —— 运行中的
   exe 不能被自己覆盖, 详见后端 apply_update()。 */

// 系统浏览器打开外链。桌面模式下绝不能 window.open —— pywebview 没注册
// NewWindowRequested, 空窗口会掉给 Windows 外壳弹"获取打开此'about'链接的应用"。
function openExtUrl(url){
 if(!url)return;
 if(IS_DESKTOP){ _openViaBackend(url,'browser'); return; }
 window.open(url,'_blank');
}

function _setTog(el,on){
 if(!el)return;
 el.classList.toggle('on',!!on);
}

async function asLoad(){
 const tog=document.getElementById('as-tog');
 const desc=document.getElementById('as-desc');
 let d=null;
 try{ d=await fetch('/api/autostart').then(function(r){return r.json()}); }catch(e){}
 if(!d||!d.ok){
  if(tog){ tog.style.display='none'; }
  if(desc)desc.textContent='读取失败：'+((d&&d.error)||'接口无响应');
  return;
 }
 if(tog)tog.style.display='';
 if(!d.supported){
  // 开发模式写注册表会登记成 python.exe —— 开机弹一个黑框, 比没有更糟
  if(tog)tog.classList.add('dis');
  if(desc)desc.textContent='仅打包后的 exe 支持（当前为开发模式）';
  return;
 }
 if(tog)tog.classList.remove('dis');
 _setTog(tog, d.enabled);
 if(desc){
  if(d.enabled&&d.stale)desc.textContent='已开启，但登记的是旧位置，下次启动会自动改成当前位置';
  else if(d.enabled)desc.textContent='已开启 · 登录 Windows 后在托盘待命，不弹窗口';
  else if(d.registered&&!d.approved)desc.textContent='已被任务管理器禁用，点一下重新启用';
  else desc.textContent='登录 Windows 后自动在托盘待命，不弹窗口';
 }
}

async function togAutoStart(el){
 const want=!(el&&el.classList.contains('on'));
 if(el)el.classList.add('dis');
 try{
  const d=await fetch('/api/autostart',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({enabled:want})}).then(function(r){return r.json()});
  if(!d||!d.ok){ lmToast('设置失败：'+((d&&d.error)||'未知原因')); }
 else lmToast(want?'已开启开机自启动':'已关闭开机自启动');
 }catch(e){ lmToast('设置失败'); }
 if(el)el.classList.remove('dis');
 asLoad();
}

let _upState=null;

async function upLoad(){
 let d=null;
 try{ d=await fetch('/api/update/state').then(function(r){return r.json()}); }catch(e){}
 _upState=d;
 if(!d)return;
 upRender(d);
}

// 渲染单独一层: 测试能直接喂假状态(否则 upLoad 一取新数据就把注入的覆盖了)
function upRender(d){
 if(!d)return;
 const cnt=document.getElementById('cnt-ver');
 const desc=document.getElementById('up-desc');
 const row=document.getElementById('up-new');
 if(cnt)cnt.textContent='v'+(d.current||'—');
 if(desc){
  let t='当前版本 v'+(d.current||'—');
  if(d.latest)t+=' · 远端 v'+d.latest;
  if(d.frozen===false)t+=' · 开发模式无法就地更新';
  desc.textContent=t;
 }
 if(row){
  const show=!!d.update||!!d.downloaded;
  row.style.display=show?'':'none';
  if(show){
   const ttl=document.getElementById('up-title');
   const log=document.getElementById('up-log');
   const btn=document.getElementById('up-install');
   if(ttl)ttl.textContent=d.update?('发现新版本 v'+d.latest):('已下载 v'+(d.latest||''));
   if(log){
    let t=d.downloaded?('已下载 '+(d.downloadedBytes/1048576).toFixed(1)+' MB，点右侧安装（装完在托盘）'):'';
    if(d.changelog&&!t)t=d.changelog.replace(/\s+/g,' ').slice(0,160);
    log.textContent=t;
   }
   if(btn)btn.textContent=d.downloaded?'安装并重启':'下载并安装';
  }
 }
}

async function upCheck(){
 const btn=document.getElementById('up-check');
 const desc=document.getElementById('up-desc');
 if(btn){ btn.disabled=true; btn.textContent='检查中…'; }
 try{
  const d=await fetch('/api/update/check').then(function(r){return r.json()});
  if(!d||!d.ok){ if(desc)desc.textContent='检查失败：'+((d&&d.error)||'无法访问 GitHub'); lmToast('检查失败，看看是不是代理没开'); }
  else if(!d.hasUpdate){ lmToast('已是最新版本 v'+d.currentVer); if(desc)desc.textContent='当前版本 v'+d.currentVer+' · 已是最新'; }
  else lmToast('有新版本 v'+d.latestVer);
 }catch(e){ lmToast('检查失败'); }
 if(btn){ btn.disabled=false; btn.textContent='检查更新'; }
 upLoad();
}

async function upInstall(){
 const btn=document.getElementById('up-install');
 const log=document.getElementById('up-log');
 if(btn){ btn.disabled=true; btn.textContent='下载中…'; }
 const say=function(t){ if(log)log.textContent=t; };
 try{
  if(!(_upState&&_upState.downloaded)){
   say('正在下载…（约 47 MB，走设置里的代理）');
   const d=await fetch('/api/update/download',{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({url:(_upState&&_upState.downloadUrl)||''})}).then(function(r){return r.json()});
    if(!d||!d.ok){ say('下载失败：'+((d&&d.error)||'')); lmToast('下载失败'); return; }
   say('下载完成 '+(d.bytes/1048576).toFixed(1)+' MB，正在替换…');
  }
  // 这一步后端会让进程退出, 响应可能拿不到 —— 先把话说给用户, 别让他以为卡住了
  say('正在替换文件… 程序会关掉，约 30 秒后静默启动到系统托盘（右下角小图标），点它就有窗口');
  const a=await fetch('/api/update/apply',{method:'POST'}).then(function(r){return r.json()}).catch(function(){return {ok:true}});
  if(a&&a.ok===false){ say('安装失败：'+(a.error||'')); lmToast('安装失败'); }
 }catch(e){
  // 进程在这一刻退出是正常的: fetch 会抛 network error
  say('更新已开始，窗口即将重启…');
 }finally{
  if(btn){ btn.disabled=false; btn.textContent='下载并安装'; }
 }
}

function _setNavHighlight(pg, links, secs){
  if(_navLock) return;                 // 点击后的锁期间不算，否则会把点亮的项覆盖掉
  var line = pg.scrollTop + 56;
  var hit = null;
  for(var sec of secs){
    if(sec.offsetTop <= line) hit = sec.id;
    else break;
  }
  // ★ 滚到底就强制选最后一项。
  //   末尾分组往往不够高，滚到底也不能让它的 offsetTop 越过判定线，
  //   实测点「高级」滚到 3613 时高亮仍停在「帮助与问答」。
  if(secs.length && pg.scrollTop + pg.clientHeight >= pg.scrollHeight - 4) hit = secs[secs.length-1].id;
  if(!hit && secs.length) hit = secs[0].id;
  links.forEach(a => a.classList.toggle('on', a.dataset.sg === hit));
}

/* ⑥ 流体胶囊形变：分段控件的激活块位置 */
function _syncSeg(){
  var segs = document.querySelectorAll('.seg');
  for(var i=0;i<segs.length;i++){
    var seg = segs[i], items = seg.querySelectorAll('.seg-i');
    seg.style.setProperty('--seg-n', items.length || 1);
    var hit = -1;
    for(var j=0;j<items.length;j++){
      if(items[j].classList.contains('active')){ hit = j; break; }
    }
    if(hit >= 0){
      seg.style.setProperty('--seg-i', hit);
      // data-on 驱动 ::before 是否可见 —— 没有任何 active 时把胶囊藏起来,
      // 否则它会停在上一格, 看起来像"还选着上一项"
      seg.setAttribute('data-on','1');
    }else{
      seg.removeAttribute('data-on');
    }
  }
}
document.addEventListener('DOMContentLoaded', function(){
  try{ _syncSeg(); }catch(e){}
  setTimeout(function(){ try{ _syncSeg(); }catch(e){} }, 400);
});
window.addEventListener('resize', function(){ try{ _syncSeg(); }catch(e){} });

/* ⑨ 共享元素无缝展开：卡片 → 查看器 */
(function(){
  var _origOpenViewer = null;
  function wrap(){
    if(typeof window.openViewer !== 'function' || _origOpenViewer) return;
    _origOpenViewer = window.openViewer;
    window.openViewer = function(key){
      if(!document.startViewTransition ||
         document.documentElement.getAttribute('data-motion') === 'off'){
        return _origOpenViewer.apply(this, arguments);
      }
      var id = String(key).split('|').pop();
      var card = document.querySelector('.card[data-id="' + id + '"]');
      if(!card) return _origOpenViewer.call(window, key);
      card.style.viewTransitionName = 'card-media';
      document.startViewTransition(function(){ _origOpenViewer.call(window, key); });
      setTimeout(function(){ card.style.viewTransitionName = ''; }, 400);
    };
  }
  document.addEventListener('DOMContentLoaded', function(){ setTimeout(wrap, 200); });
})();

/* ===== 移动端顶栏/底栏高度动态测量（v1.8.0）=====
   为什么不能写死在 CSS 里:
     顶栏有两行（标题行 + 源标签行），源标签换行、字体回退、
     系统字号设置都会改变实际高度。写死 --mob-top:96px 实测偏小 25px,
     第一张卡片被顶栏盖住半截。
   做法: 用 ResizeObserver 盯住真实高度，回写到 :root 变量。
   桌面端不启用（元素高度不符合移动端布局, 量出来的值也没意义）。 */
(function(){
  var MQ = window.matchMedia('(max-width: 760px)');
  var ro = null;

  function measure(){
    if(!MQ.matches){
      document.documentElement.style.removeProperty('--mob-top');
      document.documentElement.style.removeProperty('--mob-bot');
      return;
    }
    var isl = document.querySelector('.island');
    var sb  = document.querySelector('.sidebar');
    if(isl){
      var h = Math.round(isl.getBoundingClientRect().height);
      // 底部边框也算进去，避免 1px 露出卡片
      document.documentElement.style.setProperty('--mob-top', (h + 1) + 'px');
    }
    if(sb){
      var hb = Math.round(sb.getBoundingClientRect().height);
      document.documentElement.style.setProperty('--mob-bot', (hb + 1) + 'px');
    }
  }

  function start(){
    var isl = document.querySelector('.island');
    var sb  = document.querySelector('.sidebar');
    if(ro) { try{ ro.disconnect(); }catch(e){} ro = null; }
    if(MQ.matches && window.ResizeObserver){
      ro = new ResizeObserver(measure);
      if(isl) ro.observe(isl);
      if(sb)  ro.observe(sb);
    }
    measure();
  }

  function boot(){
    start();
    // 源标签内容变化会撑高顶栏，这几处都重新量一次
    ['renderSourceTabs','renderPluginsUI','lmRefreshBar'].forEach(function(fn){
      var orig = window[fn];
      if(typeof orig !== 'function' || orig.__mobWrap) return;
      var wrapped = function(){ var r = orig.apply(this, arguments); setTimeout(measure, 30); return r; };
      wrapped.__mobWrap = true;
      try{ window[fn] = wrapped; }catch(e){}
    });
    setTimeout(measure, 300);
    setTimeout(measure, 1200);   // 字体/图片加载完再补一次
  }

  if(document.readyState === 'loading'){
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
  if(MQ.addEventListener) MQ.addEventListener('change', start);
  else if(MQ.addListener) MQ.addListener(start);
  window.addEventListener('orientationchange', function(){ setTimeout(start, 120); });

  /* 源标签横向滚动: 滚到最右时去掉右侧渐隐 mask, 否则最后一个标签永远被淡化 */
  function syncTabsMask(){
    var box = document.getElementById('src-tabs');
    if(!box) return;
    var atEnd = box.scrollLeft + box.clientWidth >= box.scrollWidth - 2;
    box.classList.toggle('sb-at-end', atEnd);
  }
  document.addEventListener('scroll', function(e){
    if(e.target && e.target.id === 'src-tabs') syncTabsMask();
  }, true);
  document.addEventListener('DOMContentLoaded', function(){
    var box = document.getElementById('src-tabs');
    if(box){
      box.addEventListener('scroll', syncTabsMask, {passive:true});
      new MutationObserver(function(){ setTimeout(syncTabsMask, 20); }).observe(box, {childList:true});
      setTimeout(syncTabsMask, 500);
    }
  });
})();

/* ===== 全站 details 折叠: 阶梯横入 =====
   原本只服务「帮助与问答」那 7 组, 现在接管页面里全部 details(含设置页的
   「高级动效」), 一份逻辑, 各处折叠手感一致。
   展开 300ms 撑开, 每条内容从左侧 14px 处逐条滑入 (每条隔 55ms, 动作 260ms)。
   收回 220ms 塌掉, 内容反向逐条往右退 (每条隔 30ms), 收回比展开快 --
   因为点收回的时候你已经知道里面有什么了。
   结构: 已有的 .faq-body/.faq-inner 直接沿用(绝不重新包裹); 没有的现场补一层
   .fold-body/.fold-inner, 把 summary 之后的兄弟节点按原序搬进 inner。
   条目一律取 inner.children, 不写死 class -- .set-adv 里是 .fx-row/.set-desc/.fx-dens。
   details 的原生切换被 preventDefault 接管; JS 没跑起来时 details 仍能正常开合。 */
(function(){
  var inited = false;
  function foldInit(){
    if (inited) return;
    inited = true;
    var list = document.querySelectorAll('details');
    for (var d = 0; d < list.length; d++) (function(det){
      if (det.dataset.fold === '1') return;      // 幂等: 处理过的不再包一层
      var sum = det.querySelector('summary');
      if (!sum) return;
      // 只认 details 的直接子节点, 避免碍到嵌套 details 里的包装层。
      var body = null, inner = null;
      for (var c = 0; c < det.children.length; c++){
        if (det.children[c].classList.contains('faq-body')){ body = det.children[c]; break; }
      }
      if (body) inner = body.querySelector('.faq-inner');
      if (!body || !inner){
        // 没有任何包装层的 details(设置页「高级动效」): 现场造两层, 把 summary
        // 之后的全部兄弟节点按原顺序搬进 inner, 再整体挂到 details 末尾。
        body = document.createElement('div'); body.className = 'fold-body';
        inner = document.createElement('div'); inner.className = 'fold-inner';
        body.appendChild(inner);
        while (sum.nextSibling) inner.appendChild(sum.nextSibling);
        det.appendChild(body);
      }
      if (!body || !inner) return;               // 拿不到就不接管, 让 details 走原生开合
      det.dataset.fold = '1';
      var items = [].slice.call(inner.children); // 不写死 .faq-i: .set-adv 里是 .fx-row/.set-desc/.fx-dens
      var busy = false;
      body.style.height = '0px';

      function clearInline(){
        body.style.transition = '';
        for (var i = 0; i < items.length; i++){
          items[i].style.transition = ''; items[i].style.opacity = ''; items[i].style.transform = '';
        }
      }

      sum.addEventListener('click', function(e){
        if (!body || !inner) return;             // 包装层没就不拦, 保留原生折叠
        e.preventDefault();
        if (busy) return;
        busy = true;
        var isOpen = det.hasAttribute('open');

        if (!isOpen){
          det.setAttribute('open', '');
          // 必须先 open 再量高度: details 闭合时子元素 offsetHeight 读到 0,
          // 拿它去过渡就是 0->0, 画面上表现为"啪一下出现", 完全没有动画。
          // 量 inner.offsetHeight 还不够: 子元素的上下 margin 会从 inner 塌陷出去,
          // 实测 set-adv 的 inner 报 314 而实际盒高 329, 差 15px(首尾两条的 margin)。
          // body 是 overflow:hidden 的 BFC, scrollHeight 才是真内容高, 取两者较大值。
          var H = Math.max(inner.offsetHeight, body.scrollHeight);
          // 上一次收回若没把高度彻底归零(首次收回实测残留 48px), 这里先无条件压回 0,
          // 否则这一轮的"展开"会从一个非零高度开始, 看起来像跳了一下。
          body.style.transition = 'none';
          body.style.height = '0px';
          void body.offsetHeight;          // 强制重排: 让 0px 先落地, 过渡才有起点
          body.style.transition = 'height 300ms cubic-bezier(.2,.8,.2,1)';
          body.style.height = H + 'px';
          for (var i = 0; i < items.length; i++){
            var it = items[i];
            it.style.transition = 'none';
            it.style.opacity = '0';
            it.style.transform = 'translateX(-14px)';
            void it.offsetWidth;           // 同上, 先让初始态落地
            it.style.transition = 'opacity 260ms ease ' + (55 * i + 30) + 'ms, transform 260ms cubic-bezier(.2,.8,.2,1) ' + (55 * i + 30) + 'ms';
            it.style.opacity = '1';
            it.style.transform = 'none';
          }
          setTimeout(function(){ body.style.transition = ''; body.style.height = 'auto'; busy = false; }, 360);
        } else {
          var H = Math.max(inner.offsetHeight, body.scrollHeight);
          body.style.height = H + 'px';
          void body.offsetHeight;
          body.style.transition = 'height 220ms cubic-bezier(.4,0,1,1)';
          body.style.height = '0px';
          for (var j = items.length - 1, k = 0; j >= 0; j--, k++){
            var it2 = items[j];
            it2.style.transition = 'opacity 130ms ease ' + (30 * k) + 'ms, transform 130ms ease ' + (30 * k) + 'ms';
            it2.style.opacity = '0';
            it2.style.transform = 'translateX(10px)';
          }
          setTimeout(function(){
            det.removeAttribute('open');
            clearInline();
            body.style.height = '0px';
            // 再补一帧: 首次收回时上面那行有时不生效(浏览器把 height:auto 的收尾吞掉),
            // 下一帧再压一次, 保证盒模型真的回到 0。
            requestAnimationFrame(function(){
              body.style.transition = 'none';
              body.style.height = '0px';
              void body.offsetHeight;
            });
            busy = false;
          }, 240);
        }
      });
    })(list[d]);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', foldInit);
  else foldInit();
})();

/* v1.22.16: 引导页完成时带 ?tutorial=1 → 先看一遍新手教程(只弹一次: 清掉 query 再跳) */
try{
 if(/(?:^|[?&])tutorial=1(?:&|$)/.test(location.search)){
  history.replaceState(null,'',location.pathname+location.hash);
  location.href='/tutorial';
 }
}catch(e){}
