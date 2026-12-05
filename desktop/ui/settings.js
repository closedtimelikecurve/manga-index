/* settings.js —— 控制台设置面板（外观 / 行为 / 启动 / 关于）。
 *
 * 与 devpanel.js 的分工：那边全是「要开发者口令才给动的破坏性操作」；这边全是
 * **不需要口令**的界面偏好——主题色、字号、轮询间隔、日志行数、关窗行为、自启哪些实例。
 * 判据见 `desktop/prefs.py` 的模块 docstring：做错了最坏是"看着别扭"，点「恢复默认」即可。
 *
 * 两条要注意的：
 *   1. **外观项在保存前就生效**（点色板当场换色）。设置面板最常被用来"试哪个颜色好看"，
 *      要先点保存才看得见的话，这个功能就废了。所以「取消」要把打开前那份还原回去。
 *   2. **不抄默认值**。所有可选档、默认值都从 `prefs_info()` 下发，前端只渲染。
 *      抄一份的后果是两处漂移，表现为"点了恢复默认，界面还是上次的样子"。
 */
'use strict';

var ST = {
  values: null,      /* 正在编辑的那份（打开时从后端取） */
  meta: null,        /* 可选档位、默认值、实例表、壳信息 */
  saved: null        /* 打开时的快照：取消时还原 */
};

function $(id) { return document.getElementById(id); }

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* ---------------------------------------------------------------- 应用 */

function accentOf(id) {
  var list = (ST.meta && ST.meta.accents) || [];
  for (var i = 0; i < list.length; i++) {
    if (list[i].id === id) { return list[i]; }
  }
  return list[0] || { accent: '#ff3df2', accent2: '#b06bff' };
}

function applyPrefs(v) {
  if (!v) { return; }
  PREFS = v;                                  /* control.js 里的全局缓存，轮询间隔读它 */
  var acc = accentOf(v.accent);
  var root = document.documentElement.style;
  root.setProperty('--accent', acc.accent);
  root.setProperty('--accent2', acc.accent2);
  /* 缩放用 zoom 而不是改 font-size：整页（含代码块、表格、日志）等比放大才不破版。
     缩放加在 `documentElement` 上：`zoom` 会把"视口"一并按比例换算，所以 CSS 里的
     `height:100%` 与两个 `position:fixed; inset:0` 的遮罩框都还能正好铺满——
     加在 `#app` 上就看不见遮罩了（fixed 元素不吃祖先的 zoom 布局），
     加在 `body` 上则要自己反算宽高，多一处会漂的算术。 */
  var z = Number(v.fontScale) || 1;
  document.documentElement.style.zoom = z;
  document.documentElement.style.setProperty('--z', z);
  document.body.className = v.compact ? 'compact' : '';
  if (typeof restartPoll === 'function') { restartPoll(); }
}

/* ---------------------------------------------------------------- 渲染 */

function segHtml(key, list, cur, label) {
  var out = '<div class="seg" data-key="' + esc(key) + '">';
  list.forEach(function (v) {
    out += '<button type="button" data-val="' + esc(v) + '"' +
           (Number(v) === Number(cur) ? ' class="on"' : '') + '>' + esc(label(v)) + '</button>';
  });
  return out + '</div>';
}

function swatchHtml(values) {
  var out = '<div class="swatches">';
  ((ST.meta && ST.meta.accents) || []).forEach(function (a) {
    out += '<button type="button" class="swatch' + (a.id === values.accent ? ' on' : '') +
           '" data-accent="' + esc(a.id) + '" title="' + esc(a.name) + '"' +
           ' style="--sw1:' + esc(a.accent) + ';--sw2:' + esc(a.accent2) + '">' +
           '<span>' + esc(a.name) + '</span></button>';
  });
  return out + '</div>';
}

function autoHtml(values) {
  var rows = ((ST.meta && ST.meta.instances) || []);
  var out = '<div class="checks">';
  rows.forEach(function (it) {
    var on = (values.autoStart || []).indexOf(it.id) >= 0;
    out += '<label class="check"><input type="checkbox" data-auto="' + esc(it.id) + '"' +
           (on ? ' checked' : '') + '><span>' + esc(it.label) +
           ' <b class="mono">' + esc(it.port) + '</b></span></label>';
  });
  return out + '</div>' +
    '<div class="tip">控制台启动时自动拉起的实例。默认全不勾：装上新版不该凭空多出两个进程。</div>';
}

function loginHtml(login) {
  login = login || {};
  if (!login.supported) {
    return '<div class="tip warn">开机自启只对打包版（Index Desktop.exe）有效。' +
      '源码态是 python 进程，写进启动项下次登录只会闪一个黑框，所以这里不提供。</div>';
  }
  var out = '<label class="check"><input type="checkbox" id="set-login"' +
    (login.on ? ' checked' : '') + '><span>开机自启（登录 Windows 后自动启动控制台）</span></label>';
  if (login.stale) {
    out += '<div class="tip warn">启动项里那条指向的不是当前这份程序：' +
      '<code>' + esc(login.value || '') + '</code>。挪过位置或装了两份都会这样——' +
      '取消再勾一次就会改写成现在的路径。</div>';
  }
  return out;
}

function aboutHtml(shell) {
  var ports = (shell && shell.ports) || {};
  var rows = [
    ['版本', shell && shell.version],
    ['端口', '本地 ' + (ports.local || '—') + ' / 远程 ' + (ports.remote || '—') +
             ' / 测试 ' + (ports.test || '—')],
    ['程序目录', shell && shell.appDir],
    ['状态目录', shell && shell.stateDir],
    ['偏好文件', ST.meta && ST.meta.path]
  ];
  var out = '<table class="about">';
  rows.forEach(function (r) {
    out += '<tr><th>' + esc(r[0]) + '</th><td class="mono">' + esc(r[1] || '—') + '</td></tr>';
  });
  return out + '</table>' +
    '<div class="btns"><button id="set-reveal" class="ghost" type="button">打开状态目录</button></div>' +
    '<div class="tip">排障时第一句要问的就是版本与端口——从这里直接抄，比去翻 exe 属性快。</div>';
}

function bodyHtml(values, meta) {
  var scales = (meta && meta.fontScales) || [0.9, 1, 1.15, 1.3];
  var pct = function (v) { return Math.round(Number(v) * 100) + '%'; };
  return '' +
    '<div class="set-group"><h3>外观</h3>' +
      '<div class="row"><label>主题色</label><div class="field">' + swatchHtml(values) +
        '<div class="tip">只改控制台自己的强调色（按钮、徽章、选中态），不动面板页。</div>' +
      '</div></div>' +
      '<div class="row"><label>界面缩放</label><div class="field">' +
        segHtml('fontScale', scales, values.fontScale, pct) +
        '<div class="tip">高分屏上控制台文字偏小的时候用。</div>' +
      '</div></div>' +
      '<div class="row"><label>紧凑</label><div class="field">' +
        '<label class="check"><input type="checkbox" id="set-compact"' +
          (values.compact ? ' checked' : '') + '><span>收紧间距，一屏放更多行</span></label>' +
      '</div></div>' +
    '</div>' +
    '<div class="set-group"><h3>行为</h3>' +
      '<div class="row"><label>轮询间隔</label><div class="field">' +
        '<input id="set-poll" class="num" type="text" value="' + esc(values.pollSeconds) + '">' +
        '<div class="tip">秒，2–15。改小更跟手但更费 CPU；它决定状态与日志多久刷一次。</div>' +
      '</div></div>' +
      '<div class="row"><label>日志行数</label><div class="field">' +
        '<input id="set-lines" class="num" type="text" value="' + esc(values.logLines) + '">' +
        '<div class="tip">50–800。日志窗口只保留尾部这么多行，多了会拖慢渲染。</div>' +
      '</div></div>' +
      '<div class="row"><label>关窗</label><div class="field">' +
        '<label class="check"><input type="checkbox" id="set-tray"' +
          (values.closeToTray ? ' checked' : '') +
          '><span>关闭窗口时收进托盘（服务继续跑）</span></label>' +
        '<div class="tip">取消勾选后，点窗口的关闭按钮等于退出应用：先停三个实例再退出。</div>' +
      '</div></div>' +
      '<div class="row"><label>通知</label><div class="field">' +
        '<label class="check"><input type="checkbox" id="set-notify"' +
          (values.notify ? ' checked' : '') + '><span>托盘弹出气泡提示（启停结果、收进托盘）</span></label>' +
      '</div></div>' +
    '</div>' +
    '<div class="set-group"><h3>启动</h3>' +
      '<div class="row"><label>开机自启</label><div class="field">' +
        loginHtml(meta && meta.login) +
      '</div></div>' +
      '<div class="row"><label>静默启动</label><div class="field">' +
        '<label class="check"><input type="checkbox" id="set-min"' +
          (values.startMinimized ? ' checked' : '') +
          '><span>登录自启时直接收进托盘，不弹控制台窗口</span></label>' +
        '<div class="tip">只影响开机自启那一次；手动双击图标永远是正常开窗。</div>' +
      '</div></div>' +
      '<div class="row"><label>自动拉起</label><div class="field">' + autoHtml(values) + '</div></div>' +
    '</div>' +
    '<div class="set-group"><h3>关于</h3>' + aboutHtml(meta && meta.shell) + '</div>';
}

function paint() {
  var v = ST.values || {};
  $('set-body').innerHTML = bodyHtml(v, ST.meta || {});
  bindBody();
}

/* ---------------------------------------------------------------- 交互 */

function pickAccent(id) {
  ST.values.accent = id;
  var box = $('set-body');
  var all = box.querySelectorAll('[data-accent]');
  for (var i = 0; i < all.length; i++) {
    all[i].className = 'swatch' + (all[i].getAttribute('data-accent') === id ? ' on' : '');
  }
  applyPrefs(ST.values);            /* 当场生效：这个面板就是拿来试颜色的 */
}

function pickScale(val) {
  ST.values.fontScale = Number(val);
  var box = $('set-body');
  var all = box.querySelectorAll('.seg[data-key="fontScale"] button');
  for (var i = 0; i < all.length; i++) {
    all[i].className = (Number(all[i].getAttribute('data-val')) === ST.values.fontScale) ? 'on' : '';
  }
  applyPrefs(ST.values);
}

function collect() {
  var box = $('set-body');
  var v = ST.values;
  v.compact = !!$('set-compact').checked;
  v.closeToTray = !!$('set-tray').checked;
  v.notify = !!$('set-notify').checked;
  v.startMinimized = $('set-min') ? !!$('set-min').checked : !!v.startMinimized;
  v.pollSeconds = Number($('set-poll').value) || v.pollSeconds;
  v.logLines = Number($('set-lines').value) || v.logLines;
  var arr = [];
  var boxes = box.querySelectorAll('[data-auto]');
  for (var i = 0; i < boxes.length; i++) {
    if (boxes[i].checked) { arr.push(boxes[i].getAttribute('data-auto')); }
  }
  v.autoStart = arr;
  if ($('set-login')) { v.runAtLogin = !!$('set-login').checked; }
  return v;
}

function bindBody() {
  var box = $('set-body');
  var acc = box.querySelectorAll('[data-accent]');
  for (var i = 0; i < acc.length; i++) {
    acc[i].onclick = (function (id) {
      return function () { pickAccent(id); };
    })(acc[i].getAttribute('data-accent'));
  }
  var segs = box.querySelectorAll('.seg button');
  for (var j = 0; j < segs.length; j++) {
    segs[j].onclick = (function (val) {
      return function () { pickScale(val); };
    })(segs[j].getAttribute('data-val'));
  }
  $('set-compact').onchange = function () {
    ST.values.compact = !!$('set-compact').checked;
    applyPrefs(ST.values);
  };
  var login = $('set-login');
  if (login) { login.onchange = onLoginToggle; }
  var rev = $('set-reveal');
  if (rev) {
    rev.onclick = function () {
      api().reveal_state().then(function (r) {
        toast((r && r.message) || '已打开', r && r.ok ? 'ok' : 'bad');
      });
    };
  }
}

/* 开机自启**当场写注册表**，不等「保存」。
 *
 * 理由：注册表可能被组策略 / 杀软 / 权限拦下来，那种失败必须当场看见。混进"保存设置"
 * 里的话，用户只会看到一句"设置已保存"，然后登录时什么也没发生——这种"看起来生效了"
 * 比功能不存在更伤信任。失败就把勾选框弹回去，别留一个骗人的对勾。
 */
function onLoginToggle() {
  var box = $('set-login');
  if (!box) { return; }
  var want = !!box.checked;
  box.disabled = true;
  api().set_run_at_login(want).then(function (r) {
    box.disabled = false;
    var login = (r && r.login) || {};
    if (!r || !r.ok) {
      box.checked = !want;
      toast((r && r.message) || '设置开机自启失败', 'bad');
      return;
    }
    ST.values.runAtLogin = !!login.on;
    box.checked = !!login.on;
    toast(r.message || '已设置', 'ok');
    paint();                       /* stale 提示要跟着消失 / 出现 */
  });
}

/* ---------------------------------------------------------------- 开关 */

function setOpen() {
  api().prefs_info().then(function (r) {
    if (!r || !r.ok) { toast((r && r.message) || '读取设置失败', 'bad'); return; }
    ST.meta = r;
    ST.values = r.values || {};
    ST.saved = JSON.parse(JSON.stringify(ST.values));
    paint();
    $('settings').className = 'mask';
    $('set-ok').focus();
  });
}

function setClose(restore) {
  if (restore && ST.saved) {
    /* 取消：把试出来的配色与缩放还原成打开前那份，别让"试一下"变成"擅自改了设置" */
    ST.values = ST.saved;
    applyPrefs(ST.saved);
  }
  $('settings').className = 'mask hidden';
}

function setSave() {
  var patch = collect();
  api().set_prefs(patch).then(function (r) {
    if (!r || !r.ok) { toast((r && r.message) || '保存失败', 'bad'); return; }
    ST.values = r.values || patch;
    ST.saved = JSON.parse(JSON.stringify(ST.values));
    applyPrefs(ST.values);
    toast(r.message || '设置已保存', 'ok');
    setClose(false);
    poll();
    loadLogs();
    reloadMeta();               /* 注册表那条可能被这次保存改写过：刷新“已失效”提示 */
  });
}

/* 重新拉一次 meta（只更新登录状态那一段，不打断用户正在看的其它项）。 */
function reloadMeta() {
  api().prefs_info().then(function (r) {
    if (r && r.ok) { ST.meta = r; }
  });
}

function setReset() {
  var go = function () {
    api().reset_prefs().then(function (r) {
      if (!r || !r.ok) { toast((r && r.message) || '恢复默认失败', 'bad'); return; }
      ST.values = r.values || {};
      ST.saved = JSON.parse(JSON.stringify(ST.values));
      applyPrefs(ST.values);
      paint();
      toast('已恢复默认设置', 'ok');
    });
  };
  /* 复用 devpanel.js 那个二次确认框：重置会连带把自启清空，值得多问一句 */
  if (typeof ask === 'function') {
    ask('恢复默认设置？主题色、缩放、间距、轮询间隔、自启选择都会回到出厂值。', go);
  } else {
    go();
  }
}

function setBind() {
  $('btn-settings').onclick = setOpen;
  $('set-cancel').onclick = function () { setClose(true); };
  $('set-ok').onclick = setSave;
  $('set-reset').onclick = setReset;
  /* 点遮罩空白处 = 取消（与对话框外面的直觉一致）；点对话框本体不算 */
  $('settings').onclick = function (e) {
    if (e.target === $('settings')) { setClose(true); }
  };
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && $('settings').className.indexOf('hidden') < 0) { setClose(true); }
  });
}

/* 启动时静默套用一次：主题色与缩放要在第一屏就生效，不能等用户点开设置。 */
function setStart() {
  setBind();
  api().prefs_info().then(function (r) {
    if (r && r.ok) {
      ST.meta = r;
      ST.values = r.values || {};
      applyPrefs(ST.values);
    }
  });
}

window.addEventListener('pywebviewready', setStart);
document.addEventListener('DOMContentLoaded', function () {
  setTimeout(function () {
    if (window.pywebview && window.pywebview.api && !ST.meta) { setStart(); }
  }, 340);
});
