/* 排序金标准向量的**网页端**校验器（第 5 步契约 · 方案 B）。
 *
 * 做法：把 static/js/core.js 丢进 node 的 vm 沙箱（它是不依赖模块的 classic script，
 * 只需要 window/document/localStorage 三个桩），然后拿 tests/fixtures/sort_vectors.json
 * 里的每组向量去调**真正的** sortGroups / sortWorks，逐组比对期望顺序。
 *
 * 为什么值得这么做：网页那份比较器是纯 JS，不跑一遍就只能靠"读代码觉得对"。
 * 这份脚本让"网页端排出来的序"变成可以断言的事实。
 *
 * 用法：node tests/js/sort_vectors_check.mjs [--vectors <path>]
 * 退出码：0 = 全部一致，1 = 有分叉。
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'));
const repo = path.resolve(here, '..', '..');

const argv = process.argv.slice(2);
const vi = argv.indexOf('--vectors');
const vectorsPath = vi >= 0 ? argv[vi + 1] : path.join(repo, 'tests', 'fixtures', 'sort_vectors.json');

const store = {};
const sandbox = {
  window: {},
  document: {
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    removeEventListener: () => {},
  },
  localStorage: {
    getItem: k => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: k => { delete store[k]; },
  },
  navigator: { language: 'zh-CN' },
  location: { hash: '', href: 'http://127.0.0.1/' },
  console,
  setTimeout,
  clearTimeout,
  fetch: () => Promise.reject(new Error('no network in vector check')),
};
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(repo, 'static', 'js', 'core.js'), 'utf8'), ctx, {
  filename: 'core.js',
});

const vectors = JSON.parse(fs.readFileSync(vectorsPath, 'utf8'));
const fail = [];
const cmp = (a, b) => (a === b ? 0 : a < b ? -1 : 1);

function check(label, got, expect) {
  const g = JSON.stringify(got);
  const e = JSON.stringify(expect);
  if (g !== e) fail.push(`${label}\n    期望 ${e}\n    实际 ${g}`);
}

/* 1) 名称键：按 (sortName, 原名) 的码位序必须排出 names 给的顺序 */
const names = vm.runInContext(
  'names => names.slice().sort((a, b) => cmpStr(sortNameFallback(a), sortNameFallback(b)) || cmpStr(a, b))',
  ctx,
)(vectors.names);
check('名称序列 names', names, vectors.names);

/* 2) 社团：三种维度 × 正倒序 */
for (const [i, v] of vectors.groups.entries()) {
  store.circle_sort = v.mode;
  store.circle_sort_asc = v.asc ? '1' : '0';
  const items = v.items.map(x => ({
    name: x.name,
    updatedAt: x.updatedAt,
    createdAt: x.createdAt,
    workCount: x.workCount,
  }));
  const got = vm.runInContext('items => sortGroups(items).map(x => x.name)', ctx)(items);
  check(`社团 #${i} mode=${v.mode} asc=${v.asc}`, got, v.expect);
}

/* 3) 作品：时间 / 大小 / 名称 × 正倒序 */
for (const [i, v] of vectors.works.entries()) {
  store.work_sort = v.mode;
  store.work_sort_asc = v.asc ? '1' : '0';
  const got = vm.runInContext('items => sortWorks(items, x => x).map(x => x.name)', ctx)(v.items);
  check(`作品 #${i} mode=${v.mode} asc=${v.asc}`, got, v.expect);
}

if (fail.length) {
  console.log(`FAIL 网页端排序与金标准分叉（${fail.length} 处）`);
  for (const f of fail) console.log('  !! ' + f);
  process.exit(1);
}
console.log(
  `ok 网页端 ${vectors.groups.length} 组社团 / ${vectors.works.length} 组作品 / ` +
  `${vectors.names.length} 个名字与金标准一致`,
);
process.exit(0);