/* 本地同人志文库 前端 · extlib.js
   外部库（另一个磁盘目录，结构与主库一致：社团/作品.zip）
   3.7.0：从「折叠目录树 + 逐个导入」改成**封面墙**——和主库一样先看社团封面、
   再进社团看作品封面，点封面直接读（不导入也能读），长按/右键才谈导入。

   为什么不复用主库的卡片委托（menu.js 的 `#grid` 监听）：那里 `.circle-card` 一律
   当主库社团、`.card` 一律走 openReader(group, work)（打主库的 /api/pages）。
   外部库作品没有 works 行，走那条路必然 404，所以外部库的卡片用独立 data 属性，
   由本文件的委托处理，menu.js 里 `state.view === 'extlib'` 时提前退出。 */
'use strict';

let extlibData = null;          // { root, groups:[{name,cover,size,mtime,pending,works:[…]}], unidentified, total }
let extlibGroupData = null;     // 当前社团数据（含页数）：{ name, works:[{name,size,pages,exists}] }
let extlibFilter = '';          // 本页筛选词（不写 localStorage：外部库是临时浏览）
let extlibFilterScope = '';     // 筛选词所属视图（'' = 封面墙，否则社团名）：换视图即清空
let extlibBound = false;

/* 封面 / 页面 URL 在 core.js（extlibCoverUrl / extlibPageUrl）：阅读器要拼外部库页地址，
   而 reader.js 在加载顺序上早于本片，共用工具必须待在更底层的分片里。 */

function extlibMatch(...fields) {
  const q = extlibFilter.trim().toLowerCase();
  if (!q) return true;
  return q.split(/\s+/).every(t => fields.some(f => String(f || '').toLowerCase().includes(t)));
}

/* ---------- 视图一：社团封面墙 ---------- */
function extlibCircleCard(g) {
  const cover = g.cover
    ? '<img loading="lazy" src="' + extlibCoverUrl(g.name, g.cover, g.mtime) + '" alt=""' +
      ' onerror="this.closest(\'.circle-cover\').classList.add(\'noimg\')">'
    : '<div class="ph">📦</div>';
  return '<div class="circle-card" data-extlib-group="' + esc(g.name) + '"' +
           ' title="' + esc(tf('进入社团：%1（%2 部）', g.name, g.works.length)) + '">' +
           '<div class="circle-cover" data-nocopy>' + cover +
             (g.pending ? '<span class="rd-badge new">' + esc(tf('待导入 %1', g.pending)) + '</span>' : '') +
           '</div>' +
           '<div class="circle-meta">' +
             '<div class="circle-name">' + esc(g.name) + '</div>' +
             '<div class="circle-sub">' + esc(tf('%1 部作品 · %2', g.works.length, fmtBytes(g.size))) + '</div>' +
           '</div>' +
         '</div>';
}

function extlibUnkCard(list) {
  return '<div class="circle-card" data-extlib-group="_未识别" title="' + esc(t('未识别（需手工命名）')) + '">' +  // i18n:data `_未识别` 是真实目录名，不译
           '<div class="circle-cover" data-nocopy>' +
             '<div class="ph">❓</div></div>' +
           '<div class="circle-meta">' +
             '<div class="circle-name">' + esc(t('未识别（需手工命名）')) + '</div>' +
             '<div class="circle-sub">' + esc(tf('%1 部作品 · %2', list.length, t('待归档'))) + '</div>' +
           '</div>' +
         '</div>';
}

function renderExtlibWall() {
  const d = extlibData;
  $('#viewHead').innerHTML =
    // 3.9.42：封面墙此前没有返回键——从顶栏「📂 外部库」进来后只能靠再点一次顶栏或浏览器后退。
    // 这里不能用 id=btnBack：menu.js 的 #viewHead 委托对 `state.view === 'extlib'` 一律
    // 跳 `#/extlib`（那是"社团页→封面墙"的返回），封面墙自己再点就是原地不动。
    '<button class="back" id="btnExtlibHome" title="' + esc(t('退出外部库，回到首页')) + '">← ' +
      esc(t('返回')) + '</button>' +
    '<h2>📂 ' + esc(t('外部库')) + ' <small id="extlibMeta"></small></h2>' +
    '<div class="view-acts">' +
      '<button id="btnExtlibReload" title="' + esc(t('重新扫描外部库目录')) + '">⟳ ' +
        esc(t('重新扫描')) + '</button>' +
    '</div>' +
    '<div class="extlib-bar">' +
      '<input id="extlibFilter" type="search" value="' + esc(extlibFilter) + '"' +
        ' placeholder="' + esc(t('筛选社团 / 作品…')) + '">' +
      '<span class="sub">' + esc(t('另一个磁盘目录：点封面直接阅读，长按（右键）作品可导入主库。')) + '</span>' +
    '</div>';
  const meta = $('#extlibMeta');
  if (meta) {
    meta.textContent = tf('%1 个社团 · %2 部作品', d.groups.length, d.total) +
      (d.unidentified && d.unidentified.length ? tf(' · 未识别 %1', d.unidentified.length) : '');
  }
  $('#btnExtlibHome').addEventListener('click', () => { location.hash = '#/'; });
  $('#extlibFilter').addEventListener('input', e => { extlibFilter = e.target.value; renderExtlibCards(); });
  $('#btnExtlibReload').addEventListener('click', () => loadExtlib(true));
  renderExtlibCards();
}

function renderExtlibCards() {
  const d = extlibData;
  const box = $('#grid');
  if (!box || !d) return;
  box.className = 'grid';
  const groups = d.groups
    .filter(g => extlibMatch(g.name, (g.works || []).map(w => w.name).join(' ')))
    .sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
  let html = groups.map(extlibCircleCard).join('');
  if (d.unidentified && d.unidentified.length) {
    html += extlibUnkCard(d.unidentified);
  }
  box.innerHTML = html || '<div class="sub" style="grid-column:1/-1;padding:10px">' +
    esc(t('外部库里没有作品')) + '</div>';
}

/* ---------- 视图二：社团内的作品封面墙 ---------- */
function extlibWorkCard(gname, w) {
  const cover = w.hasCover === false
    ? '<div class="ph">🖼</div>'
    : '<img loading="lazy" src="' + extlibCoverUrl(gname, w.name, (w.mtime || 0) + '-' + (w.pages || 0)) + '" alt=""' +
      ' onerror="this.closest(\'.cover-wrap\').classList.add(\'noimg\')">';
  const pages = w.pages ? '<span class="pages">' + esc(tf('%1 页', w.pages)) + '</span>' : '';
  const flag = w.exists
    ? '<span class="extlib-flag">' + esc(t('已在主库')) + '</span>' : '';
  // 页脚水印（服务端 OCR 结果）：封面左下角标一枚，与主库卡片同一套样式
  const wm = w.wm
    ? '<span class="wm-badge" title="' + esc(t('内页底部带站点水印，可用「重新获取」换源')) + '">' + esc(t('含水印')) + '</span>' : '';
  return '<div class="card' + (w.exists ? ' is-exists' : '') + '" data-extlib-work="' + esc(w.name) + '"' +
           ' title="' + esc(t('点击阅读；长按导入主库')) + '">' +
           '<div class="cover-wrap" data-nocopy>' + cover + pages + flag + wm + '</div>' +
           '<div class="meta">' +
             '<div class="title">' + esc(w.name) + '</div>' +
             '<div class="circle-sub">' + esc(fmtBytes(w.size)) + '</div>' +
           '</div>' +
         '</div>';
}

function renderExtlibGroupBody() {
  const box = $('#grid');
  if (!box || !extlibGroupData) return;
  box.className = 'grid';
  const list = (extlibGroupData.works || [])
    .filter(w => extlibMatch(w.name))
    .slice()
    .sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
  const meta = $('#extlibMeta');
  if (meta) meta.textContent = tf('%1 部作品 · 待导入 %2', (extlibGroupData.works || []).length,
    (extlibGroupData.works || []).filter(w => !w.exists).length);
  box.innerHTML = list.length
    ? list.map(w => extlibWorkCard(extlibGroupData.name, w)).join('')
    : '<div class="sub" style="grid-column:1/-1;padding:10px">' + esc(t('没有匹配的作品')) + '</div>';
}

function renderExtlibGroupView(name) {
  extlibGroupData = null;
  $('#viewHead').innerHTML =
    '<button class="back" id="btnBack">← ' + esc(t('全部社团')) + '</button>' +
    '<h2>🏢 ' + esc(name) + ' <small id="extlibMeta">' + esc(t('读取中…')) + '</small></h2>' +
    // 3.9.42：页头动作统一收到右上角（与封面墙的「重新扫描」同一位置），
    // 筛选框留在下面一行——它比按钮常用，且宽度可变。
    '<div class="view-acts">' +
      '<button id="btnExtlibImportAll">' + esc(t('导入全部')) + '</button>' +
    '</div>' +
    '<div class="extlib-bar">' +
      '<input id="extlibFilter" type="search" value="' + esc(extlibFilter) + '"' +
        ' placeholder="' + esc(t('筛选作品…')) + '">' +
      '<span class="sub">' + esc(t('按文件时间由新到旧')) + ' · ' +
        esc(t('同一部作品可先读再决定是否导入。')) + '</span>' +
    '</div>';
  $('#extlibFilter').addEventListener('input', e => { extlibFilter = e.target.value; renderExtlibGroupBody(); });
  $('#btnExtlibImportAll').addEventListener('click', () => importGroup(name));
  $('#grid').className = 'grid';
  $('#grid').innerHTML = '<div class="sub" style="grid-column:1/-1;padding:10px">' + esc(t('读取中…')) + '</div>';
  loadExtlibGroup(name);
}

/* ---------- 数据加载 ---------- */
async function loadExtlib(force) {
  try {
    const d = await api('/api/extlib/list' + (force ? '?refresh=1' : ''));
    extlibData = d;
    if (state.view !== 'extlib') return;           // 过期结果：已经离开
    extlibGroupData ? renderExtlibGroupBody() : renderExtlibWall();
  } catch (e) {
    const box = $('#grid');
    if (box) box.innerHTML = '<div class="sub" style="grid-column:1/-1;padding:10px">' +
      esc(tf('读取失败：%1', e.message)) + '</div>';
  }
}

async function loadExtlibGroup(name) {
  try {
    const d = await api('/api/extlib/group?name=' + enc(name));
    if (state.view !== 'extlib' || state.extlibGroup !== name) return;   // 竞态守卫
    extlibGroupData = d.group;
    renderExtlibGroupBody();
  } catch (e) {
    const box = $('#grid');
    if (box) box.innerHTML = '<div class="sub" style="grid-column:1/-1;padding:10px">' +
      esc(tf('读取失败：%1', e.message)) + '</div>';
  }
}

/* ---------- 导入 ---------- */
async function extlibImport(body, question) {
  if (!confirm(question)) return;
  try {
    const r = await api('/api/extlib/import', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    showToast(r.message || t('已导入'));
    loadExtlib(true);
  } catch (e) { showToast(tf('导入失败：%1', e.message)); }
}

function importWork(group, work) {
  return extlibImport({ group, work }, tf('把「%1」导入主库？\n\n社团：%2', work, group));
}

async function importGroup(group) {
  const g = extlibGroupData && extlibGroupData.name === group ? extlibGroupData
    : (extlibData?.groups || []).find(x => x.name === group);
  const pending = g ? (g.works || []).filter(w => !w.exists).length : 0;
  await extlibImport({ group },
    tf('把社团「%1」的 %2 部作品全部导入主库？\n（已在主库的会自动跳过）', group, pending));
  if (state.view === 'extlib' && state.extlibGroup === group) loadExtlibGroup(group);
}

/* ---------- 删除（不可还原；只动外部库，主库不受影响） ----------
   与主库删除同一口径：文件直接删除、不进回收站，所以必须二次确认。 */
async function extlibDelete(body, question) {
  if (!confirm(question)) return;
  try {
    const r = await api('/api/extlib/delete', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    showToast(r.message || t('已删除'));
    if (state.view === 'extlib' && state.extlibGroup === body.group) {
      if (!body.work) { location.hash = '#/extlib'; return; }   // 整个社团没了 → 回封面墙
      loadExtlibGroup(body.group);                              // 只删了一部 → 留在社团页
    }
    loadExtlib(true);
  } catch (e) { showToast(tf('删除失败：%1', e.message)); }
}

function extlibDeleteWork(group, work) {
  return extlibDelete({ group, work },
    tf('从外部库删除「%1」？\n\n社团：%2\n（文件直接删除，不可还原；主库里的同名作品不受影响）', work, group));
}

function extlibDeleteGroup(group) {
  return extlibDelete({ group },
    tf('删除外部库里的整个社团「%1」？\n\n该社团下的全部作品将被直接删除，不可还原。', group));
}

/* ---------- 规范化命名（3.9.34）----------
   外部库的文件名一直来自下载站原始形态（汉化组前置、`[無修正]` 后置、`｜` 当分隔符），
   而导入主库是 move——脏名字会跟着进主库。这里给外部库自己一个"治"的入口。 */
async function extlibNormalize(group, work) {
  const q = work
    ? tf('把「%1」的文件名规范成统一格式？（只改名字，不移动位置）', work)
    : tf('把社团「%1」里所有作品的文件名规范成统一格式？（只改名字，不移动位置）', group);
  if (!confirm(q)) return;
  try {
    const r = await api('/api/extlib/normalize', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(work ? { group, work } : { group }),
    });
    showToast(r.message || t('已规范化'));
    if (state.view === 'extlib' && state.extlibGroup === group) loadExtlibGroup(group);
    loadExtlib(true);
  } catch (e) { showToast(tf('规范化失败：%1', e.message)); }
}

/* ---------- 重新获取（换源替换）----------
   3.9.1 起不再后台自动搜："挑哪个源"是人的判断，不该由相似度替他做。现在只做一件事：
   带着作品跳到「搜索下载器」，词条按**日文裸标题**填好，站点与源由用户自己选。
   替换目标用 rg/rw 带过去，下载成功后服务端直接替换原包（原包进 _rescue 可回滚）。 */
const _JP_KANA = /[ぁ-ゖァ-ヺー]/;

/** 从作品名取「日文裸标题」（与服务端 `services/extlib_refetch.search_term` 同口径）。
 *
 *  **为什么网页这边也要解析一遍**：进搜索下载器的那一刻搜索框就得有词条，不能等接口——
 *  面板还停在旧进程时 `/api/extlib/refetch/term` 是 404，用户看到的就是一个空框
 *  （3.9.1 当天实测）。服务端那份仍会异步补：`djc_parse` 更准，还带当前包规格。
 */
function jpBareTitle(work) {
  const raw = String(work || '').replace(/\.(zip|cbz|rar|cbr|7z)$/i, '');
  // 剥掉成对括号标记：社团 [..] / 汉化组 【..】 / 作者与原作 (..)
  let s = raw.replace(/\[[^\]]*\]/g, ' ')
    .replace(/【[^】]*】/g, ' ')
    .replace(/（[^）]*）/g, ' ')
    .replace(/\([^)]*\)/g, ' ')
    .replace(/\s+/g, ' ').trim();
  if (!s) s = raw.trim();                          // 全在括号里：退回原名，至少不空
  // 两端的装饰引号不是内容；带着去搜站点会把引号当字面量
  s = s.replace(/^[「『"'“”]+/, '').replace(/[」』"'“”]+$/, '').trim() || s;
  // 只按中日双语分隔符切：顿号与逗号在日文标题里就是正文（`先生、みんなには…`）
  const parts = s.split(/[｜|/／]+/).map(x => x.trim()).filter(Boolean);
  if (!parts.length) return s;
  const kana = parts.filter(p => _JP_KANA.test(p));
  // 全有或全无假名 = 本来就是一串日文/中文，原样用；混排（中文｜日文）只取含假名那段
  if (!kana.length || kana.length === parts.length) return s;
  return kana.reduce((a, b) => (b.length > a.length ? b : a));
}

function refetchWork(group, work) {
  // 词条直接进 hash：页面第一帧就填好，不依赖异步接口（见上面 jpBareTitle 的说明）
  location.hash = '#/probe?kind=author&site=wnacg&term=' + enc(jpBareTitle(work)) +
    '&rg=' + enc(group) + '&rw=' + enc(work);
}

/* ---------- 卡片交互（本页自持委托；menu.js 在 extlib 视图提前退出） ---------- */
function extlibGridClick(e) {
  if (state.view !== 'extlib') return;
  const card = e.target.closest('[data-extlib-group]');
  if (card) { location.hash = '#/extlib/' + enc(card.dataset.extlibGroup); return; }
  const work = e.target.closest('[data-extlib-work]');
  if (work && state.extlibGroup) {
    openReader(state.extlibGroup, work.dataset.extlibWork, { ext: true });
  }
}

function extlibBind() {
  if (extlibBound) return;
  const grid = $('#grid');
  if (!grid) return;
  extlibBound = true;
  grid.addEventListener('click', extlibGridClick);
}

/* ---------- 入口（router 调用） ---------- */
function renderExtlib(groupName) {
  hideEmpty(); hideGridEmpty();
  extlibBind();
  const scope = groupName || '';
  if (scope !== extlibFilterScope) { extlibFilter = ''; extlibFilterScope = scope; }   // 换视图不带旧筛选词
  state.extlibGroup = scope;
  if (groupName) {
    renderExtlibGroupView(groupName);
    return;
  }
  extlibGroupData = null;
  if (extlibData) renderExtlibWall();
  else {
    $('#viewHead').innerHTML = '<h2>📂 ' + esc(t('外部库')) + '</h2>';
    $('#grid').className = 'grid';
    $('#grid').innerHTML = '<div class="sub" style="grid-column:1/-1;padding:10px">' + esc(t('扫描中…')) + '</div>';
  }
  loadExtlib();
}
