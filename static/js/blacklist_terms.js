/* 本地同人志文库 前端 · blacklist_terms.js
   3.9.30：词条名单编辑器（维护菜单入口）从 panel.js 拆出并**块化**。

   来由（用户 2026-11-15）：以前黑名单弹窗是两个 textarea，内置项渲染成一段只读文字
   「内置：xxx、yyy」——想删一条内置词（比如让 `XXの個人サークル` 不再被当汉化组）
   只能改代码。现在三份名单（汉化组关键词 / 黑名单 / 豁免）全部是普通数据：
   一条一个胶囊，点文字就地改、点 ✕ 删、底下输入框回车即加。

   后端：GET/POST /api/blacklist（`group` / `custom` / `exempt` 三个数组）。
   兼容：旧版 APP 只传 custom/exempt，服务端对**没传的键不动**，不会把汉化组表清空。 */
'use strict';

/* 名单容器 id → 数据键。顺序即界面顺序：判定在前，豁免最后（优先级最高）。 */
const BL_BOXES = [['blGroup', 'group'], ['blCustom', 'custom'], ['blExempt', 'exempt']];

let blData = { group: [], custom: [], exempt: [] };
let blBusy = false;

/** 当前名单里某个数据键的数组（找不到按空数组）。 */
function blList(key) {
  if (!Array.isArray(blData[key])) blData[key] = [];
  return blData[key];
}

/** 渲染一个名单容器：一条一个胶囊，文字可点（改）、✕ 可点（删）。 */
function blRender(boxId) {
  const pair = BL_BOXES.find(g => g[0] === boxId);
  const box = document.getElementById(boxId);
  if (!pair || !box) return;
  const list = blList(pair[1]);
  box.innerHTML = list.length
    ? list.map((w, i) =>
        '<span class="alias-chip term-chip">' +
        '<i data-bl-edit="' + pair[1] + '" data-i="' + i + '">' + esc(w) + '</i>' +
        '<b data-bl-del="' + pair[1] + '" data-i="' + i + '" title="' + esc(t('删除')) + '">✕</b>' +
        '</span>').join('')
    : '<span class="sub">' + esc(t('（空）')) + '</span>';
}

function blRenderAll() { BL_BOXES.forEach(g => blRender(g[0])); }

/** 输入框 → 加入名单。空格 / 逗号 / 顿号 / 换行都算分隔（一次可贴一批）。 */
function blAdd(boxId) {
  const pair = BL_BOXES.find(g => g[0] === boxId);
  const inp = document.getElementById(boxId + 'In');
  if (!pair || !inp) return;
  const list = blList(pair[1]);
  const words = String(inp.value || '').split(/[\s,，、\n]+/).map(x => x.trim()).filter(Boolean);
  if (!words.length) return;
  words.forEach(w => { if (list.indexOf(w) < 0) list.push(w); });
  inp.value = '';
  blRender(boxId);
  inp.focus();
}

/** 就地编辑：把胶囊换成输入框，回车提交、Esc 取消、失焦提交。
 *  改成已有词条时按"删除本条"处理（名单里不该出现重复项）。 */
function blEditInline(key, idx, chip) {
  const list = blList(key);
  const old = list[idx];
  if (old === undefined || !chip) return;
  const inp = document.createElement('input');
  inp.className = 'term-edit';
  inp.value = old;
  chip.replaceWith(inp);
  inp.focus();
  inp.select();
  let done = false;
  const commit = save => {
    if (done) return;
    done = true;
    const v = String(inp.value || '').trim();
    if (save && v && v !== old) {
      const dup = list.indexOf(v);
      if (dup >= 0) list.splice(idx, 1);
      else list[idx] = v;
    }
    blRenderAll();
  };
  inp.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); commit(true); }
    else if (e.key === 'Escape') commit(false);
  });
  inp.addEventListener('blur', () => commit(true));
}

/** 打开编辑器：拉三份名单 → 块化渲染。 */
async function openBlacklistEditor() {
  if (blBusy) return;                 // 连点两次只发一个请求（原先会两个弹窗同时盖上来）
  blBusy = true;
  closeAllModals();
  let d;
  try { d = await api('/api/blacklist'); }
  catch (e) { showToast(tf('%1失败：%2', t('读取'), e.message)); return; }
  finally { blBusy = false; }
  blData = { group: d.group || [], custom: d.custom || [], exempt: d.exempt || [] };
  blRenderAll();
  document.getElementById('blModal').classList.remove('hidden');
}

/* 弹窗内所有点击走委托：删除 / 就地改 / 「＋」添加，三类按钮共用一处；
   点遮罩（事件源就是遮罩本身）关闭弹窗。 */
document.getElementById('blModal').addEventListener('click', e => {
  if (e.target === e.currentTarget) { e.currentTarget.classList.add('hidden'); return; }
  const del = e.target.closest('[data-bl-del]');
  if (del) {
    blList(del.getAttribute('data-bl-del')).splice(+del.getAttribute('data-i'), 1);
    blRenderAll();
    return;
  }
  const ed = e.target.closest('[data-bl-edit]');
  if (ed) {
    blEditInline(ed.getAttribute('data-bl-edit'), +ed.getAttribute('data-i'), ed.parentElement);
    return;
  }
  const add = e.target.closest('[data-add]');
  if (add) blAdd(add.getAttribute('data-add'));
});

/* 输入框回车 = 「＋」。 */
BL_BOXES.forEach(([boxId]) => {
  const inp = document.getElementById(boxId + 'In');
  if (inp) inp.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); blAdd(boxId); }
  });
});

document.getElementById('blCancel').addEventListener('click', () =>
  document.getElementById('blModal').classList.add('hidden'));

document.getElementById('blSave').addEventListener('click', async () => {
  try {
    const r = await api('/api/blacklist', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group: blData.group, custom: blData.custom, exempt: blData.exempt }),
    });
    showToast(r.message || t('已保存'));
    document.getElementById('blModal').classList.add('hidden');
    refresh(true);
  } catch (e) { showToast(tf('%1失败：%2', t('保存'), e.message)); }
});
