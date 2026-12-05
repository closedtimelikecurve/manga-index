/* devpanel.js —— 控制台的开发者权限与四个开发者面板。
 *
 * 与 control.js 的分工：那边只管"看状态 + 起停 + 开窗"（用户权限就够）；
 * 这边只管"要开发者权限才给动的"（参数 / 配置 / 备份 / 设备）。
 *
 * 两条纪律：
 *   1. **前端禁用按钮不是权限**。这里每个动作点下去都会再走一次 Python 侧 `_need(dev=True)`，
 *      失败就把 message 弹出来——DevTools 里直接调 api 也一样被拦。
 *   2. **不可逆的动作必须二次确认**（恢复备份、吊销设备、全部降级）。确认框复用同一个
 *      `ask()`，不做 hover 提示那种一眼看不见的提醒。
 *
 * 用 `var` + 函数声明（不用箭头函数/const）：控制台跑在系统 WebView2 上，虽然新版都支持，
 * 但这里没有任何构建步骤，保持与 control.js 同一套写法，省得以后有人以为能上 babel。
 */
'use strict';

var D = {
  role: 'user',
  hasSecret: false,
  tab: 'args',
  gateMode: 'unlock',
  onOk: null,
  loaded: {}
};

function $(id) { return document.getElementById(id); }

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* ---------------------------------------------------------------- 权限 */

function applyRole(r) {
  if (!r) { return; }
  D.role = r.role || 'user';
  if (typeof r.hasSecret === 'boolean') { D.hasSecret = r.hasSecret; }
  var btn = $('btn-role');
  btn.textContent = D.role === 'dev' ? '开发者' : '用户';
  btn.className = 'role ' + (D.role === 'dev' ? 'dev' : 'user');
  btn.title = D.role === 'dev' ? '点击退出开发者模式' : '点击解锁开发者权限';
  $('dev').className = 'dev' + (D.role === 'dev' ? '' : ' hidden');
  if (D.role === 'dev' && !D.loaded[D.tab]) { loadTab(D.tab); }
}

function onRoleClick() {
  if (D.role === 'dev') {
    api().lock().then(function (r) {
      applyRole(r);
      toast('已回到用户权限', 'ok');
    });
    return;
  }
  gateOpen(D.hasSecret ? 'unlock' : 'set');
}

function gateOpen(mode) {
  D.gateMode = mode;
  $('gate-title').textContent = mode === 'set' ? '设置开发者口令' : '解锁开发者权限';
  $('gate-hint').textContent = mode === 'set'
    ? '口令只存哈希（_state/console_dev.json），忘了就删掉这个文件重设。它挡的是误触，不是有心人。'
    : '解锁只在本次运行有效，关掉控制台就回到用户权限。';
  $('gate-input').value = '';
  $('gate-err').textContent = '';
  $('gate-ok').textContent = mode === 'set' ? '设置并进入' : '解锁';
  gateEye(false);              // 每次打开都回到遮蔽态：明文只在用户当次按住/点开时有效
  $('gate').className = 'mask';
  setTimeout(function () { $('gate-input').focus(); }, 60);
}

/* 口令框的明文切换。为什么值得一个按钮：口令是"自己想的四个字"，敲错一位只会
   得到「口令不对」——遮蔽态下用户没法自查。这里只改 type 属性，不碰取值，
   也不把它记到任何地方（关掉对话框就复位）。 */
function gateEye(on) {
  var inp = $('gate-input'), btn = $('gate-eye');
  inp.type = on ? 'text' : 'password';
  btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  btn.textContent = on ? '🙈' : '👁';
  var label = on ? '隐藏口令' : '显示口令';
  btn.title = label;
  btn.setAttribute('aria-label', label);
}

function gateEyeToggle() {
  gateEye($('gate-input').type === 'password');
  $('gate-input').focus();
}

function gateClose() { $('gate').className = 'mask hidden'; }

function gateSubmit() {
  var text = $('gate-input').value;
  var call = D.gateMode === 'set' ? api().set_secret(text) : api().unlock(text);
  call.then(function (r) {
    if (!r || !r.ok) {
      $('gate-err').textContent = (r && r.message) || '失败';
      return;
    }
    D.hasSecret = true;
    gateClose();
    applyRole(r);
    toast(r.message || '已进入开发者模式', 'ok');
    poll();
  });
}

/* ---------------------------------------------------------------- 二次确认 */

function ask(text, onOk) {
  D.onOk = onOk;
  $('cf-text').textContent = text;
  $('confirm').className = 'mask';
}

function confirmClose() { $('confirm').className = 'mask hidden'; D.onOk = null; }

function confirmOk() {
  var fn = D.onOk;
  confirmClose();
  if (fn) { fn(); }
}

/* ---------------------------------------------------------------- 标签页 */

function tabSwitch(name) {
  D.tab = name;
  ['args', 'config', 'backup', 'device'].forEach(function (t) {
    $('pane-' + t).className = 'pane' + (t === name ? '' : ' hidden');
  });
  var tabs = document.querySelectorAll('.tab');
  for (var i = 0; i < tabs.length; i++) {
    tabs[i].className = 'tab' + (tabs[i].getAttribute('data-tab') === name ? ' on' : '');
  }
  loadTab(name);
}

function loadTab(name) {
  D.loaded[name] = false;
  if (name === 'args') { loadArgs(); }
  else if (name === 'config') { loadConfig(); }
  else if (name === 'backup') { loadBackups(); }
  else { loadDevices(); }
}

/* ---------------------------------------------------------------- 启动参数 */

function loadArgs() {
  api().launch_args(S.cur).then(function (r) {
    var box = $('pane-args');
    if (!r || !r.ok) {
      box.innerHTML = '<div class="empty">' + esc((r && r.message) || '读取失败') + '</div>';
      return;
    }
    D.loaded.args = true;
    var srcText = { custom: '自定义命令生效中', override: '参数覆盖生效中', 'default': '内置默认' }[r.source] || r.source;
    box.innerHTML =
      '<div class="row"><label>生效来源</label><div class="field">' +
        '<span class="pill">' + esc(srcText) + '</span>' +
        '<div class="tip">内置默认：<span class="mono">' + esc(r['default'].join(' ')) + '</span></div>' +
      '</div></div>' +
      '<div class="row"><label>参数覆盖</label><div class="field">' +
        '<input id="arg-input" type="text" value="' + esc(r.override.join(' ')) + '">' +
        '<div class="tip">空格分隔，例如 <span class="mono">--safe-images</span>。端口由实例身份决定，不接受 --port；留空即恢复默认。</div>' +
      '</div></div>' +
      '<div class="row"><label>自定义命令</label><div class="field">' +
        '<input id="arg-custom" type="text" value="' + esc(r.custom.join(' ')) + '">' +
        '<div class="tip">整行替换上方参数，等价于任意代码执行——只在明确知道要传什么时用。</div>' +
      '</div></div>' +
      '<div class="btns">' +
        '<button id="arg-save" class="primary" type="button">保存参数</button>' +
        '<button id="arg-clear" class="ghost" type="button">清空全部覆盖</button>' +
      '</div>';
    $('arg-save').onclick = function () {
      var argv = $('arg-input').value.split(/\s+/).filter(Boolean);
      actDev('set_args', [S.cur, argv], '参数已保存');
    };
    $('arg-clear').onclick = function () {
      ask('清空「' + S.cur + '」的参数覆盖与自定义命令？下次启动恢复内置默认。', function () {
        api().set_args(S.cur, []).then(function () {
          api().set_custom(S.cur, []).then(function () {
            toast('已清空，重启实例后生效', 'ok');
            loadArgs();
          });
        });
      });
    };
  });
}

/* ---------------------------------------------------------------- 配置 */

function loadConfig() {
  api().config_info().then(function (r) {
    var box = $('pane-config');
    if (!r || !r.ok) {
      box.innerHTML = '<div class="empty">' + esc((r && r.message) || '读取失败') + '</div>';
      return;
    }
    D.loaded.config = true;
    var c = r.config || {};
    box.innerHTML =
      '<div class="row"><label>根目录</label><div class="field">' +
        '<input id="cfg-root" type="text" value="' + esc(c.root || '') + '">' +
        '<div class="tip">改它会触发整库重扫（几万文件），保存后请自己决定何时重启。</div>' +
      '</div></div>' +
      '<div class="row"><label>端口</label><div class="field">' +
        '<input id="cfg-port" type="text" value="' + esc(c.port || '') + '">' +
        '<div class="tip">这只影响 config.json 里记录的默认端口，不是当前监听端口。</div>' +
      '</div></div>' +
      '<div class="row"><label>名称</label><div class="field">' +
        '<input id="cfg-name" type="text" value="' + esc(c.name || '') + '">' +
      '</div></div>' +
      '<div class="btns">' +
        '<button id="cfg-save" class="primary" type="button">保存配置</button>' +
        '<button id="cfg-token" class="danger" type="button">轮换主令牌</button>' +
      '</div>' +
      '<div class="tip">主令牌不在这里显示（避免它出现在截图与日志的常规视野里）。轮换后设备令牌不受影响。</div>';
    $('cfg-save').onclick = function () {
      var patch = {
        root: $('cfg-root').value.trim(),
        port: $('cfg-port').value.trim(),
        name: $('cfg-name').value.trim()
      };
      actDev('set_config', [patch], '配置已保存');
    };
    $('cfg-token').onclick = function () {
      ask('轮换主令牌？所有还在用主令牌的客户端会当场掉线（已扫码的手机不受影响）。', function () {
        api().rotate_token().then(function (res) {
          if (!res || !res.ok) { toast((res && res.message) || '失败', 'bad'); return; }
          ask('新主令牌（只显示这一次，关掉就拿不回来了）：\n' + res.token, function () {});
          $('cf-title').textContent = '新主令牌';
          $('cf-ok').className = 'primary';
        });
      });
    };
  });
}

/* ---------------------------------------------------------------- 备份 */

function fmtSize(n) {
  var v = Number(n) || 0;
  if (v >= 1048576) { return (v / 1048576).toFixed(1) + ' MB'; }
  if (v >= 1024) { return (v / 1024).toFixed(0) + ' KB'; }
  return v + ' B';
}

function fmtTime(t) {
  var d = new Date((Number(t) || 0) * 1000);
  if (!d.getTime()) { return '—'; }
  var p = function (x) { return (x < 10 ? '0' : '') + x; };
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
    ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

function loadBackups() {
  api().backups().then(function (r) {
    var box = $('pane-backup');
    if (!r || !r.ok) {
      box.innerHTML = '<div class="empty">' + esc((r && r.message) || '读取失败') + '</div>';
      return;
    }
    D.loaded.backup = true;
    var rows = r.rows || [];
    if (!rows.length) {
      box.innerHTML = '<div class="empty">还没有备份快照。</div>';
      return;
    }
    var html = '<table><tr><th>快照</th><th>时间</th><th>大小</th><th></th></tr>';
    rows.forEach(function (it) {
      var name = it.file || it.name || '';
      html += '<tr><td class="mono">' + esc(name) +
              (it.note ? '<div style="color:var(--muted)">' + esc(it.note) + '</div>' : '') +
              '</td>' +
              '<td class="mono tight">' + esc(fmtTime(it.at)) + '</td>' +
              '<td class="mono tight">' + esc(fmtSize(it.size)) + '</td>' +
              '<td class="tight"><button class="danger" data-restore="' + esc(name) + '" type="button">恢复</button></td></tr>';
    });
    box.innerHTML = html + '</table>' +
      '<div class="tip">恢复前服务端会先自动快照当前库，所以这一次恢复本身可以撤销；恢复后会强制全量重扫。</div>';
    var btns = box.querySelectorAll('[data-restore]');
    for (var i = 0; i < btns.length; i++) {
      btns[i].onclick = (function (name) {
        return function () {
          ask('用快照「' + name + '」覆盖当前 meta.db？服务端会先自动备份现状。', function () {
            toast('正在恢复，可能需要几十秒…', 'ok');
            api().restore_backup(name).then(function (res) {
              toast((res && res.message) || (res && res.ok ? '已恢复' : '失败'), res && res.ok ? 'ok' : 'bad');
              if (res && res.ok) { poll(); }
            });
          });
        };
      })(btns[i].getAttribute('data-restore'));
    }
  });
}

/* ---------------------------------------------------------------- 设备 */

function loadDevices() {
  api().devices().then(function (r) {
    var box = $('pane-device');
    if (!r || !r.ok) {
      box.innerHTML = '<div class="empty">' + esc((r && r.message) || '读取失败') + '</div>';
      return;
    }
    D.loaded.device = true;
    var rows = r.rows || [];
    if (!rows.length) {
      box.innerHTML = '<div class="empty">还没有配对设备。手机扫码后才会出现在这里。</div>';
      return;
    }
    var html = '<table><tr><th>设备</th><th>权限</th><th></th></tr>';
    rows.forEach(function (it) {
      var id = it.deviceId || '';
      var isDev = it.role === 'dev';
      html += '<tr><td>' + esc(it.name || '未命名设备') +
              '<div class="mono" style="color:var(--muted)">' + esc(id) + '</div></td>' +
              '<td class="tight"><span class="pill' + (isDev ? ' dev' : '') + '">' +
              (isDev ? '开发者' : '用户') + '</span></td>' +
              '<td class="tight">' +
              '<button data-role="' + esc(id) + '" data-to="' + (isDev ? 'user' : 'dev') + '" type="button">' +
              (isDev ? '降为用户' : '升为开发者') + '</button> ' +
              '<button class="danger" data-revoke="' + esc(id) + '" type="button">吊销</button>' +
              '</td></tr>';
    });
    box.innerHTML = html + '</table>' +
      '<div class="btns"><button id="dev-demote" class="danger" type="button">全部降成用户权限</button></div>' +
      '<div class="tip">用户权限的设备调不动删作品/删社团/恢复备份/改配置这些端点（服务端 403）。' +
      '升级前签发的设备默认按开发者算，想收紧就在这里逐台降级或一次全降。</div>';
    var roleBtns = box.querySelectorAll('[data-role]');
    for (var i = 0; i < roleBtns.length; i++) {
      roleBtns[i].onclick = (function (id, to) {
        return function () { actDev('set_device_role', [id, to], '权限已更新'); };
      })(roleBtns[i].getAttribute('data-role'), roleBtns[i].getAttribute('data-to'));
    }
    var revokeBtns = box.querySelectorAll('[data-revoke]');
    for (var j = 0; j < revokeBtns.length; j++) {
      revokeBtns[j].onclick = (function (id) {
        return function () {
          ask('吊销设备 ' + id + '？它下次请求会立刻 401，其它设备不受影响。', function () {
            api().revoke_device(id).then(function (res) {
              toast((res && res.message) || '已吊销', res && res.ok ? 'ok' : 'bad');
              loadDevices();
            });
          });
        };
      })(revokeBtns[j].getAttribute('data-revoke'));
    }
    $('dev-demote').onclick = function () {
      ask('把所有已配对设备降成用户权限？手机端会立刻失去删除与恢复能力。', function () {
        api().demote_devices().then(function (res) {
          toast((res && res.message) || '已降级', res && res.ok ? 'ok' : 'bad');
          loadDevices();
        });
      });
    };
  });
}

/* ---------------------------------------------------------------- 开发者动作外壳 */

function actDev(method, args, okLabel) {
  var p = api()[method].apply(api(), args);
  p.then(function (r) {
    toast((r && r.message) || (r && r.ok ? okLabel : '失败'), r && r.ok ? 'ok' : 'bad');
    if (r && r.ok) { loadTab(D.tab); }
  });
}

/* ---------------------------------------------------------------- 绑定 */

function devBind() {
  $('btn-role').onclick = onRoleClick;
  $('gate-cancel').onclick = gateClose;
  $('gate-ok').onclick = gateSubmit;
  $('gate-eye').onclick = gateEyeToggle;
  $('gate-input').onkeydown = function (e) { if (e.key === 'Enter') { gateSubmit(); } };
  $('cf-cancel').onclick = confirmClose;
  $('cf-ok').onclick = confirmOk;
  var tabs = document.querySelectorAll('.tab');
  for (var i = 0; i < tabs.length; i++) {
    tabs[i].onclick = (function (name) {
      return function () { tabSwitch(name); };
    })(tabs[i].getAttribute('data-tab'));
  }
}

function devStart() {
  devBind();
  api().role_info().then(function (r) {
    if (r && r.ok) { applyRole(r); }
  });
}

window.addEventListener('pywebviewready', devStart);
document.addEventListener('DOMContentLoaded', function () {
  setTimeout(function () {
    if (window.pywebview && window.pywebview.api && !D.role) { devStart(); }
  }, 320);
});
