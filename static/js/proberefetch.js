/* 本地同人志文库 前端 · proberefetch.js
   3.9.1：搜索下载器的「换源替换」模式 —— 外部库作品菜单点「重新获取」后进来。

   上一版（3.9.0）是"后台自动搜一轮、自己挑一个源换掉"，用户明确否掉了这个交互：
   挑哪个源应该由人说了算。现在的分工是——
     * 这里：把**日文裸标题**填进词条框、显示"当前包"的页数/分辨率/体积，
       用户自己切站点、搜、勾选一部，点「下载并替换」；
     * 服务端（services/extlib_refetch.start_pick）：只负责下载 → 校验 → 替换，
       质量不如原包时先问一句（needForce），损坏包（读不出页）一律不放行。

   3.9.3：替换过程加了与搜索下载器同款的任务看板（.cj-head / .cj-bar / .cj-stats /
   .cj-grid 同一套外壳），下载阶段画字节进度；页数不再作为拒绝理由（用户要求取消
   页数限制），只在统计行里写出"原包 N 页 / 新包 M 页"。

   为什么单列一片：probe.js 已经 350+ 行，替换流程有自己的一整套状态机
   （启动 / 轮询 / 二次确认 / 跳回外部库）。classic script，与其他分片共享同一全局词法环境。 */
'use strict';

let exrfTimer = null;          // 替换任务轮询（与 probe 的爬取任务彼此独立）
let exrfJob = null;            // 最近一次任务快照（看板数据源）

/** 头部横幅：替换目标 + 当前包元信息 + 任务看板。 */
function probeRefetchBanner() {
  const r = probe.replace;
  if (!r) return '';
  const meta = [r.wh && r.wh[0] ? r.wh[0] + '×' + r.wh[1] : '',
    r.pages ? tf('%1 页', r.pages) : '',
    r.size ? fmtBytes(r.size) : ''].filter(Boolean).join(' · ');
  // 文案分两套字面量（t('字面量') 是 i18n 抽取的口径，别拼三元进实参）
  const metaText = r.metaErr
    ? t('当前包规格读取失败（面板可能还是旧进程，重启后可见）')
    : tf('当前包：%1', meta || t('读取中…'));
  return '<div class="probe-replace" id="probeReplace">' +
    '<div class="pr-head">🔄 ' + esc(t('换源替换')) + '：' + esc(r.group) + ' / ' + esc(r.work) + '</div>' +
    '<div class="pr-meta">' + esc(metaText) + '</div>' +
    '<div class="probe-monitor' + (exrfJob ? '' : ' hidden') + '" id="probeRefetchJob">' +
      (exrfJob ? exrfJobHtml(exrfJob) : '') +
    '</div>' +
    '<div class="pr-state hidden" id="probeRefetchState"></div>' +
    // 完成后的出路：**不自动跳走**（3.9.13 用户报障"替换成功后直接强制退出界面"），
    // 由用户自己点这一下回列表——他可能想先看清新名字、或者再挑一个源
    '<div class="pr-actions hidden" id="probeRefetchActions"></div>' +
    '</div>';
}

/** 完成后在横幅里挂一个「返回外部库」。 */
function exrfActions() {
  const box = $('#probeRefetchActions');
  if (!box) return;
  box.classList.remove('hidden');
  box.innerHTML = '<button class="btn-pill" onclick="probeRefetchBack()">' +
    esc(t('返回外部库')) + '</button>';
}

function probeRefetchBack() {
  const r = probe.replace;
  if (!r) return;
  location.hash = '#/extlib/' + enc(r.group);
}

/* ---------- 任务看板（与搜索下载器同一套 .cj-* 外壳，只有一部作品，所以固定一张卡） ---------- */

function exrfPhaseText(j) {
  if (!j.running) return (j.ok ? '✅ ' : '⚠ ') + t(j.ok ? '已重新获取' : '重新获取失败');
  if (j.phase === 'download') return '⬇ ' + t('下载中');
  if (j.phase === 'verify') return '🔍 ' + t('校验中');
  if (j.phase === 'replace') return '📦 ' + t('替换中');
  return '🔄 ' + t('处理中…');
}

/** 进度条：下载占 8~80%（按字节），校验 84%，替换 94%，完成 100%。 */
function exrfPct(j) {
  if (!j.running) return j.ok ? 100 : 84;
  if (j.phase === 'replace') return 94;
  if (j.phase === 'verify') return 84;
  if (j.phase === 'download') {
    return (j.bytes && j.bytes_total)
      ? Math.min(80, 8 + Math.round(j.bytes * 72 / j.bytes_total)) : 8;
  }
  return 4;
}

function exrfBytesText(j) {
  if (!j.bytes) return '';
  const total = j.bytes_total ? ' / ' + probeBytesText(j.bytes_total) : '';
  const pct = j.bytes_total ? ' · ' + Math.min(100, Math.round(j.bytes * 100 / j.bytes_total)) + '%' : '';
  return probeBytesText(j.bytes) + total + pct;
}

function exrfLine(j) {
  return [probeSiteLabel(j.site || probe.site), 'aid ' + (j.aid || ''),
    probeElapsedText(j.elapsed || 0)].filter(Boolean).join(' · ');
}

function exrfStatsHtml(j) {
  const bits = [];
  if (j.pagesOld) bits.push(tf('原包 %1 页', j.pagesOld));
  if (j.pagesNew) bits.push(tf('新包 %1 页', j.pagesNew));
  if (j.sizeNew) bits.push(fmtBytes(j.sizeNew));
  // 字节进度只在下下载阶段有意义；校验/替换/结束后留着只会让人误以为还在传
  const bytes = (j.running && j.phase === 'download') ? exrfBytesText(j) : '';
  if (bytes) bits.push(bytes);
  // message 只在卡片 note 里出现一次，统计行不再重复
  return bits.length ? esc(bits.join(' · ')) : '';
}

function exrfBadgeText(j) {
  if (!j.running) return j.ok ? t('已重新获取') : t('重新获取失败');
  if (j.phase === 'download') return t('下载中');
  if (j.phase === 'verify') return t('校验中');
  if (j.phase === 'replace') return t('替换中');
  return t('处理中…');
}

function exrfCardHtml(j) {
  const src = safeCoverUrl(!j.cover ? ''
    : (String(j.cover).startsWith('/') ? j.cover
      : '/api/crawl/probe/cover?u=' + encodeURIComponent(j.cover)));
  const cover = src
    ? '<img class="probe-cover" alt="" src="' + esc(src) + '" onerror="this.classList.add(&#39;err&#39;)">'
    : '<div class="probe-cover ph">🎴</div>';
  return cover + '<div class="probe-meta">' +
    // aid 是站点参数名，不进词典（与 probejob.js 的写法一致）
    '<div class="probe-title">' + esc(j.titleNew || ('aid ' + (j.aid || ''))) + '</div>' +
    '<div class="cj-sub"><span class="cj-badge" id="exrfBadge">' + esc(exrfBadgeText(j)) + '</span>' +
      '<span class="cj-note" id="exrfNote">' + esc(exrfNoteText(j)) + '</span></div>' +
    '</div>';
}

function exrfNoteText(j) {
  if (j.running) return j.phase === 'download' ? (exrfBytesText(j) || j.message || '')
    : (j.message || '');
  return j.message || '';
}

function exrfJobHtml(j) {
  return '<div class="cj-head">' +
      '<b id="exrfPhase">' + esc(exrfPhaseText(j)) + '</b>' +
      '<span class="sub" style="margin-left:8px" id="exrfLine">' + esc(exrfLine(j)) + '</span>' +
    '</div>' +
    '<div class="cj-bar"><i id="exrfBar" style="width:' + exrfPct(j) + '%"></i></div>' +
    '<div class="cj-stats" id="exrfStats">' + exrfStatsHtml(j) + '</div>' +
    '<div class="cj-grid">' +
      '<div class="probe-card cj-card" id="exrfCard">' + exrfCardHtml(j) + '</div>' +
    '</div>';
}

/** 就地更新（不重建 DOM，封面图不会重新加载）。 */
function exrfPaint() {
  const j = exrfJob;
  const box = $('#probeRefetchJob');
  if (!box || !j) return;
  box.classList.remove('hidden');
  if (!box.querySelector('#exrfCard')) { box.innerHTML = exrfJobHtml(j); return; }
  const ph = $('#exrfPhase');
  if (ph) ph.textContent = exrfPhaseText(j);
  const line = $('#exrfLine');
  if (line) line.textContent = exrfLine(j);
  const bar = $('#exrfBar');
  if (bar) bar.style.width = exrfPct(j) + '%';
  const stats = $('#exrfStats');
  if (stats) stats.innerHTML = exrfStatsHtml(j);
  const badge = $('#exrfBadge');
  if (badge) badge.textContent = exrfBadgeText(j);
  const note = $('#exrfNote');
  if (note) note.textContent = exrfNoteText(j);
}

/** 阶段文案条（用于"启动失败"这类没有任务快照的提示）。 */
function exrfShow(text, ok) {
  const el = $('#probeRefetchState');
  if (!el) return;
  el.textContent = text || '';
  el.classList.toggle('hidden', !text);
  el.classList.toggle('ok', !!ok);
  const btn = $('#probeStart');
  if (btn) btn.disabled = !!text && !ok;
}

/** 词条与元信息从服务端补（词条框已有内容就不覆盖——用户可能自己改过）。 */
async function probeRefetchInit() {
  const r = probe.replace;
  if (!r || r.loaded) return;
  r.loaded = true;
  try {
    const d = await api('/api/extlib/refetch/term?group=' + enc(r.group) + '&work=' + enc(r.work));
    if (state.view !== 'probe' || probe.replace !== r) return;
    r.pages = d.pages;
    r.size = d.size;
    r.wh = d.wh;
    const box = $('#probeTerm');
    // 服务端用同一套规则解析，通常与本地一致；不一致且用户没动过才覆盖
    if (d.term && box && probeTermUntouched(box.value, r.work)) {
      box.value = d.term;
      probe.term = d.term;
      probeUpdateHash();
    }
    const ban = $('#probeReplace');
    if (ban) {
      ban.outerHTML = probeRefetchBanner();
      if (r.done) exrfActions();      // 重建横幅会把「返回外部库」冲掉，补回来
    }
  } catch (e) {
    // 词条已经由 refetchWork 写进 hash 并填好了，这里只是拿不到"当前包规格"：
    // 不打断用户，在横幅上说明原因（多半是面板没重启，新端点还是 404）。
    r.metaErr = true;
    const ban = $('#probeReplace');
    if (ban) {
      ban.outerHTML = probeRefetchBanner();
      if (r.done) exrfActions();      // 重建横幅会把「返回外部库」冲掉，补回来
    }
  }
}

/** 输入框里的词条是否还是"没被人动过"的本地解析结果。 */
function probeTermUntouched(value, work) {
  const cur = String(value || '').trim();
  return !cur || cur === jpBareTitle(work);
}

/** 刷新页面 / 从别处回到本页：服务端任务可能还在跑，直接接上看板与轮询。
 *  否则一按 F5 就只剩一个空横幅，用户不知道那部还在不在换。 */
async function probeRefetchResume(r) {
  if (exrfTimer) return;
  try {
    const st = await api('/api/extlib/refetch/status');
    const jb = st && st.job;
    if (!jb || jb.group !== r.group) return;
    // 改名后的任务：work 仍是发起时的旧名，磁盘与列表里已是 workNow / nameNew。
    // 三个名字任意一个对得上都算这一部，否则刷新后接不上看板。
    if (jb.work !== r.work && jb.workNow !== r.work && jb.nameNew !== r.work) return;
    exrfJob = jb;
    exrfPaint();
    if (jb.running) { exrfPoll(); return; }
    // 已经跑完（含"占用中待落地"）：把结果和「返回外部库」摆出来，不留一个空横幅。
    // **不要在这里写 r.done**：用户重新点「重新获取」就是想再换一次，历史任务的
    // ok=true 不该把按钮锁死（3.9.15）；只有本页自己跑完的任务由 exrfDone 停手。
    if (jb.ok) exrfActions();
  } catch (_e) { /* 旧进程没有该端点：忽略 */ }
}

/** 下载并替换：`force` 只在用户确认"质量不如原包也要换"时传。 */
async function probeRefetchStart(force) {
  const r = probe.replace;
  if (!r) return;
  if (r.done) {                     // 名字可能已经换过了，再用旧名发起只会 404
    showToast(t('这一部已经换好了，返回外部库看看'));
    return;
  }
  const w = probe.works.find(x => probe.sel.has(x.aid));
  if (!w) { showToast(t('先勾选要替换的源')); return; }
  if (exrfTimer) { showToast(t('替换进行中，请稍候')); return; }
  exrfShow(t('正在启动…'));
  try {
    const d = await api('/api/extlib/refetch/pick', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group: r.group, work: r.work, site: probe.site, aid: w.aid,
        title: w.title || '', pages: w.pages || 0, token: w.token || '',
        cover: w.cover || '', force: !!force }),
    });
    if (!d.ok) { exrfShow(t('启动失败') + '：' + (d.message || '')); return; }
    exrfShow('');
    exrfJob = d.job || null;
    exrfPaint();
    exrfPoll();
  } catch (e) {
    exrfShow(tf('启动失败：%1', e.message));
  }
}

function exrfPoll() {
  if (exrfTimer) clearInterval(exrfTimer);
  exrfTimer = setInterval(async () => {
    if (!probe.replace) {          // 用户离开了替换页：别让轮询继续跑（也不能去写 null 的属性）
      clearInterval(exrfTimer);
      exrfTimer = null;
      return;
    }
    let j = null;
    try { j = (await api('/api/extlib/refetch/status')).job; } catch (_e) { return; }
    if (!j) return;
    exrfJob = j;
    exrfPaint();
    if (j.running) return;
    clearInterval(exrfTimer);
    exrfTimer = null;
    exrfDone(j);
  }, 1200);
}

function exrfDone(j) {
  const r = probe.replace;
  if (j.ok) {
    // 看板已经写着"✅ 已重新获取 + 结果"，toast 再提示一次就够，不再往 pr-state 里塞。
    // 3.9.13：**不再自动跳回外部库**——用户报障"替换成功后直接强制退出界面"，
    // 结果（尤其"已改名为…"）都还没看清就被踢走了。留在本页，由他自己点返回。
    showToast(j.message || t('已重新获取'));
    exrfActions();
    if (r) r.done = true;                // 已换过：旧名字可能已经不存在，别再用它发第二次
    const btn = $('#probeStart');
    if (btn) btn.disabled = true;
    // 名字/文件都变了，外部库列表的缓存作废，下次进去重新拉
    extlibData = null;
    extlibGroupData = null;
    return;
  }
  if (j.needForce && confirm(tf('%1\n\n仍要替换吗？', j.message))) {
    probeRefetchStart(true);
    return;
  }
  showToast(j.message || t('重新获取失败'));
}
