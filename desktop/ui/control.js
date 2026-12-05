/* control.js —— 控制台页。数据全部经 window.pywebview.api（Python 进程内回调），
 * 不用 fetch：控制台是 file:// origin，而面板没有任何 CORS 头，跨源请求会被 WebView2 拦掉。
 *
 * 轮询策略：3 秒一次 overview()。它一次返回三个实例的全部状态，
 * 逐实例轮询会让三个请求落到不同时刻，"运行中/启动中"会在界面上左右横跳。
 */
'use strict';

var S = {
  insts: [],
  cur: 'local',
  busy: '',
  timer: 0,
  api: null
};

/* 界面偏好（`_state/console_prefs.json`，由 settings.js 的 applyPrefs 填进来）。
   这里只做只读消费：轮询间隔与日志行数原本是写死的 3000 / 200，用户抱怨过
   "日志刷得太快看不清" 与 "高刷屏上状态更新太慢"，所以交给设置面板。
   初值给的是 DEFAULTS 的同一份数——settings.js 拿不到后端时界面也不会变成 0 秒轮询。 */
var PREFS = { pollSeconds: 3, logLines: 200, fontScale: 1, compact: false };

function prefsGet(key, dflt) {
  var v = PREFS ? PREFS[key] : undefined;
  return (v === undefined || v === null) ? dflt : v;
}

var $ = function (id) { return document.getElementById(id); };

function api() {
  if (!S.api) { S.api = window.pywebview.api; }
  return S.api;
}

function toast(msg, kind) {
  var el = $('toast');
  el.textContent = msg;
  el.className = 'toast ' + (kind || '');
  clearTimeout(el._t);
  el._t = setTimeout(function () { el.className = 'toast hidden'; }, kind === 'bad' ? 6000 : 3200);
}

function findSid(sid) {
  for (var i = 0; i < S.insts.length; i++) {
    if (S.insts[i].id === sid) { return S.insts[i]; }
  }
  return null;
}

var STATE_TEXT = {
  running: '运行中', starting: '启动中', foreign: '端口被占', stopped: '未启动'
};

function renderList() {
  var box = $('list');
  box.innerHTML = '';
  S.insts.forEach(function (it) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'item' + (it.id === S.cur ? ' on' : '');
    b.onclick = function () { select(it.id); };
    b.innerHTML =
      '<div class="row1"><span class="dot ' + it.state + '"></span>' +
      '<span class="name">' + esc(it.label) + '</span>' +
      '<span class="port">' + it.port + '</span></div>' +
      '<div class="desc">' + esc(it.desc) + '</div>';
    box.appendChild(b);
  });
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function renderMain() {
  var it = findSid(S.cur);
  if (!it) { return; }
  $('title').textContent = it.label;
  $('sub').textContent = it.host + ':' + it.port + '  ·  ' + it.url;
  var badge = $('badge');
  badge.textContent = STATE_TEXT[it.state] || it.state;
  badge.className = 'badge ' + it.state;

  var chips = [];
  chips.push('<span>版本 <b>' + esc(it.version || '—') + '</b></span>');
  chips.push('<span>' + (it.safe ? '占位图模式' : '完整图') + '</span>');
  if (it.importOnly) { chips.push('<span>仅导入</span>'); }
  if (it.authRequired) { chips.push('<span>需令牌</span>'); }
  if (it.owned) { chips.push('<span>本控制台拉起</span>'); }
  $('meta').innerHTML = chips.join('');

  $('btn-probe').className = 'ghost' + (it.safe ? '' : ' hidden');
  var running = it.state === 'running';
  var disabled = !!S.busy;
  $('btn-open').disabled = disabled || !running;
  $('btn-start').disabled = disabled || running;
  $('btn-restart').disabled = disabled || !running;
  $('btn-stop').disabled = disabled || !running;
  $('btn-probe').disabled = disabled;
}

function select(sid) {
  S.cur = sid;
  renderList();
  renderMain();
  loadLogs();
}

function poll() {
  api().overview().then(function (r) {
    if (!r || !r.ok) {
      $('verdict').textContent = (r && r.message) || '读取状态失败';
      return;
    }
    S.insts = r.instances || [];
    S.busy = r.busy || '';
    $('verdict').textContent = S.busy ? S.busy : (r.verdict || '');
    $('shared').textContent = r.shared || '';
    /* 角色跟着每次轮询刷新：overview 里带 role，省一条独立请求去问。
       applyRole 在 devpanel.js 里（同一页面、先解析后执行），带 typeof 兜底。 */
    if (r.role && typeof applyRole === 'function') { applyRole({ role: r.role }); }
    renderList();
    renderMain();
  });
}

function loadLogs() {
  /* 行数从偏好取：3.9.46 之前是写死的 200，现在可在设置里调到 50–800。
     后端 `instances.tail()` 自己也会夹到 1..800，这里是第一道，省一次无效开销。 */
  api().logs(S.cur, Number(prefsGet('logLines', 200)) || 200).then(function (r) {
    var pre = $('log');
    if (!r || !r.ok) {
      pre.textContent = (r && r.message) || '读日志失败';
      return;
    }
    $('logpath').textContent = r.path || '';
    pre.textContent = (r.rows && r.rows.length) ? r.rows.join('\n') : '（这个实例还没有输出）';
    pre.scrollTop = pre.scrollHeight;
  });
}

function act(fn, label) {
  var it = findSid(S.cur);
  if (!it) { return; }
  $('verdict').textContent = label + ' ' + it.label + '…';
  fn(S.cur).then(function (r) {
    toast((r && r.message) || label + '已发出', r && r.ok ? 'ok' : 'bad');
    poll();
    setTimeout(loadLogs, 600);
  });
}

function bind() {
  $('btn-refresh').onclick = function () { poll(); loadLogs(); };
  $('btn-open').onclick = function () {
    api().open_panel(S.cur).then(function (r) {
      toast((r && r.message) || '已打开', r && r.ok ? 'ok' : 'bad');
    });
  };
  $('btn-start').onclick = function () { act(api().start, '正在启动'); };
  $('btn-stop').onclick = function () { act(api().stop, '正在停止'); };
  $('btn-restart').onclick = function () { act(api().restart, '正在重启'); };
  $('btn-probe').onclick = function () {
    api().verify_safe(S.cur).then(function (r) {
      toast((r && r.message) || '探针无结果', r && r.ok ? 'ok' : 'bad');
    });
  };
}

/* 轮询间隔可调（设置面板），改完要重启定时器才换得掉。 */
function restartPoll() {
  var sec = Number(prefsGet('pollSeconds', 3)) || 3;
  clearInterval(S.timer);
  S.timer = setInterval(function () { poll(); loadLogs(); }, sec * 1000);
  return sec;
}

function start() {
  bind();
  poll();
  loadLogs();
  restartPoll();
}

window.addEventListener('pywebviewready', start);
/* 兜底：某些情况下 pywebviewready 早于脚本解析完成（spike4 里见过 apiAtLoad=undefined） */
document.addEventListener('DOMContentLoaded', function () {
  setTimeout(function () {
    if (window.pywebview && window.pywebview.api && !S.timer) { start(); }
  }, 300);
});
