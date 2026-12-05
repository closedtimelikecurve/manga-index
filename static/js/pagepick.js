/* 本地同人志文库 前端 · pagepick.js（3.9.31）
   平铺选页：作品卡片右键「删除页面…」进入。

   为什么是覆盖层而不是新路由：它只服务于"删几页"这一个动作，进来、勾、删、退出，
   不需要滚动记忆/下拉刷新/历史回退这些路由能力；做成覆盖层也不会把 #/circle/… 的
   当前位置弄丢（关掉就回到原来那一页）。

   两块交互：
     * 网格：每行 7 格（桌面宽屏；窄屏由 CSS 降到 4/3 列），右上角圆圈是微信式
       勾选，点图片本体=看这一页；
     * 看图：叠在网格之上，左右切换，Esc/点空白关闭。
   删页是不可恢复的物理删除（用户 2026-11-16 明确要求不备份），所以按钮给二次确认。 */

'use strict';

const pp = {
  open: false, group: '', work: '', total: 0, kinds: [], ver: '',
  sel: new Set(), view: -1, busy: false,
};

function ppRoot() {
  let el = document.getElementById('ppRoot');
  if (el) return el;
  el = document.createElement('div');
  el.id = 'ppRoot';
  el.className = 'pp-root hidden';
  el.innerHTML =
    '<div class="pp-head">' +
      '<button class="pp-x" data-pp="close">✕</button>' +
      '<div class="pp-title"></div>' +
      '<div class="pp-count"></div>' +
    '</div>' +
    '<div class="pp-hint"></div>' +
    '<div class="pp-grid"></div>' +
    '<div class="pp-bar">' +
      '<button data-pp="all"></button>' +
      '<button data-pp="del" class="danger"></button>' +
    '</div>' +
    '<div class="pp-view hidden"><img alt=""><div class="pp-view-bar">' +
      '<button data-pp="prev">‹</button><span class="pp-view-no"></span>' +
      '<button data-pp="next">›</button></div></div>';
  document.body.appendChild(el);
  el.addEventListener('click', ppClick);
  document.addEventListener('keydown', ppKey);
  return el;
}

/** 打开：拉页清单 → 画网格。作品名只作标题，不参与任何解析。 */
async function openPagePicker(group, work) {
  const root = ppRoot();
  pp.open = true;
  pp.group = group; pp.work = work;
  pp.sel = new Set(); pp.view = -1; pp.busy = false;
  root.classList.remove('hidden');
  root.querySelector('.pp-title').textContent = work;
  root.querySelector('.pp-grid').innerHTML = '';
  root.querySelector('.pp-hint').textContent = t('读取页面清单…');
  ppSyncBar();
  try {
    const d = await api('/api/pages?group=' + enc(group) + '&work=' + enc(work));
    pp.total = d.total; pp.kinds = d.kinds || []; pp.ver = d.ver || '';
    ppPaint();
  } catch (e) {
    root.querySelector('.pp-hint').textContent = tf('加载失败：%1', e.message);
  }
}

function ppPaint() {
  const root = ppRoot();
  root.querySelector('.pp-hint').textContent =
    t('点图片查看，点右上角圆圈选中（每行 7 张）');
  const grid = root.querySelector('.pp-grid');
  const cells = [];
  for (let i = 0; i < pp.total; i++) {
    const video = pp.kinds[i] === 'video';
    const thumb = video ? '' :
      '<img loading="lazy" alt="" src="/api/page-thumb?group=' + enc(pp.group) +
      '&work=' + enc(pp.work) + '&n=' + i + '">';
    cells.push('<div class="pp-cell' + (video ? ' pp-vid' : '') + '" data-i="' + i + '">' +
      (thumb || '<span class="pp-vidicon">🎬</span>') +
      '<span class="pp-no">' + (i + 1) + '</span>' +
      '<span class="pp-dot" data-dot="' + i + '"></span></div>');
  }
  grid.innerHTML = cells.join('');
  ppSyncBar();
}

/** 勾选/取消一页：只改一个 class + 计数，不重绘网格（几十张图重绘会闪）。 */
function ppToggle(i) {
  if (pp.sel.has(i)) pp.sel.delete(i); else pp.sel.add(i);
  const dot = ppRoot().querySelector('[data-dot="' + i + '"]');
  if (dot) dot.classList.toggle('on', pp.sel.has(i));
  ppSyncBar();
}

function ppSyncBar() {
  const root = ppRoot();
  const n = pp.sel.size;
  root.querySelector('.pp-count').textContent = n ? tf('已选 %1 页', n) : '';
  root.querySelector('[data-pp="all"]').textContent =
    n >= pp.total && pp.total ? t('取消全选') : t('全选');
  const del = root.querySelector('[data-pp="del"]');
  del.textContent = n ? tf('删除所选（%1）', n) : t('删除所选');
  del.disabled = !n || pp.busy;
}

/** 看图：叠一层原图；左右切换、Esc 关闭。 */
function ppShow(i) {
  if (i < 0 || i >= pp.total) return;
  const root = ppRoot();
  pp.view = i;
  const box = root.querySelector('.pp-view');
  box.classList.remove('hidden');
  box.querySelector('img').src = '/page?group=' + enc(pp.group) + '&work=' + enc(pp.work) +
    '&n=' + i + '&v=' + enc(pp.ver);
  box.querySelector('.pp-view-no').textContent = (i + 1) + ' / ' + pp.total;
}

function ppHideView() {
  ppRoot().querySelector('.pp-view').classList.add('hidden');
  pp.view = -1;
}

function ppClose() {
  pp.open = false;
  ppHideView();
  ppRoot().classList.add('hidden');
}

function ppKey(e) {
  if (!pp.open) return;
  if (e.key === 'Escape') { pp.view >= 0 ? ppHideView() : ppClose(); return; }
  if (pp.view < 0) return;
  if (e.key === 'ArrowRight') ppShow(pp.view + 1);
  if (e.key === 'ArrowLeft') ppShow(pp.view - 1);
}

function ppClick(e) {
  const act = e.target.closest('[data-pp]');
  if (act) {
    const a = act.dataset.pp;
    if (a === 'close') ppClose();
    else if (a === 'all') ppAll();
    else if (a === 'del') ppDelete();
    else if (a === 'prev') ppShow(pp.view - 1);
    else if (a === 'next') ppShow(pp.view + 1);
    return;
  }
  if (e.target.closest('.pp-view')) { ppHideView(); return; }   // 看图态点空白即关
  const dot = e.target.closest('.pp-dot');
  if (dot) { ppToggle(Number(dot.dataset.dot)); return; }
  const cell = e.target.closest('.pp-cell');
  if (cell) ppShow(Number(cell.dataset.i));
}

function ppAll() {
  const all = pp.sel.size >= pp.total;
  pp.sel = all ? new Set() : new Set(Array.from({ length: pp.total }, (_, i) => i));
  ppRoot().querySelectorAll('.pp-dot').forEach((d) => {
    d.classList.toggle('on', !all);
  });
  ppSyncBar();
}

async function ppDelete() {
  const n = pp.sel.size;
  if (!n || pp.busy) return;
  if (!confirm(tf('删除选中的 %1 页？将从压缩包内物理移除，不可恢复。', n))) return;
  pp.busy = true;
  ppSyncBar();
  try {
    const r = await api('/api/delete-pages', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group: pp.group, work: pp.work, pages: [...pp.sel] }),
    });
    showToast(r.message || tf('已删除 %1 页', n));
    ppClose();
    await refresh(true);
  } catch (e) {
    showToast(tf('%1失败：%2', t('删除'), e.message));
    pp.busy = false;
    ppSyncBar();
  }
}
