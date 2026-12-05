# 排序语义（唯一事实源说明）

> 2026-11-12 起。**排序出问题时先看这份，再看代码**。
> 体检命令：`python scripts/check_sort_integrity.py`（只读，P0 命中退出码 1）。

## 一句话

比较器都没问题，出错的地方是**排序键的来源**。所以本项目对每一个排序档位只认一个
"事实字段"，不再让任何一处现算、回退或猜测。

## 三个键

| 档位 | 键 | 事实源 | 谁的错历史 |
|---|---|---|---|
| 社团「最近入库」 | `arrivals.circle` 的 `MAX(at)` | `arrivals` 事件表（只增不删） | 2026-10-27 742/742 同序；2026-11-11 G4 5 个社团落后 25~47 天 |
| 社团「创建时间」 | `circles.created_at` | 分区第一次被扫到的时刻（`INSERT OR IGNORE` 只写一次） | 整树复制后被批量刷新 → 全库同一天 |
| 分区内「新→旧」 | `works.added_at` | 首次见到该作品的扫描时刻 | 搬目录/改名被当成新作品 → 重置到今天 |

## `arrivals`：为什么是事件表而不是"记账"

2026-11-12 之前，「最近入库」是 `library_index.json` 里按社团名记的一份**有状态累加器**
`groups{name:{n, at}}`：作品数涨了才推进 `at`。它有三个必漏的口子（都真实发生过）：

1. **改名 / 换归属**：key 与 path 同时变 → 认领失败 → 当新作品入库 → `at` 跳到今天；
2. **账本 n 对不上**：手工删行、外部库导入、合并社团都会让 `n` 与 DB 行数分叉；
3. **补历史 `added_at` 之后账本追不上**：`at` 只在 `n` 增加时前进，
   `max()` 又单调不回退 → 实测 5 个社团（OrangeMaru / K.Y.HIRO / GSUS / 23.4ド / 風味本舖）
   落后真实入库时间 **25~47 天**。

现在的规则：

* `arrivals(circle, work, at, src)`，主键 `(circle, work)`，**每部作品一条**；
* 唯一写入方是扫描末尾的 `_scan_sync_arrivals`——一条 `INSERT ... SELECT ... FROM works`
  把「作品 → 事件」整体对齐（works 有四处写入方，逐条写必漏）；
* 运行时只读：`updated_at = MAX(arrivals.at)`（`meta_arrival.group_seed`）；
* 删作品**不删事件**（用户明确要求"删作品别乱动排序"）；
* 改名/搬目录走认领，事件跟着作品换 key（`_move_work_row` 一并搬）。

## `added_src`：一个值是事实还是猜测

`works.added_at` 有两种来历，长相无法区分，必须用一列记下来：

| 值 | 含义 | 能不能当入库时间 |
|---|---|---|
| `first_seen` | 扫描时盖的章（库里原本没有这部作品） | 能 |
| `backfill` | 首建库/修补时抄的文件 `mtime` | 不能（只说明内容生成时间） |
| `NULL` | 旧库未迁移 | 当 `backfill` |

2026-11-11 之前靠 `added_at == mtime` 两个数相等去猜，猜错过两次：
形状会骗人（同一次扫描盖章刚好等于 mtime）、形状会消失（值被别的流程改写）。

## `born` 兜底只在"这个分区是手工新建的"时生效

`backfill` 行的 `added_at` 不可信，此时用 `circles.created_at`（分区首次登记时间）兜底，
但必须同时满足（`group_order._born_is_late`）：

1. `born` 明显晚于**整库基线**（`MIN(circles.created_at)`，`meta_arrival.library_baseline`）；
2. **同一天登记的分区不超过 3 个**（`meta_arrival.born_batch_size`）。

原因：整库首次建立或整树复制时，几百个分区的 `created_at` 是**同一天批量写入**的
（真库实测"同一天登记"的分布是 288 / 238 / 94 / 38 / 16 / 11 / 5 / 5 / 3 …，738 个分区
只落在 33 个自然日），拿它兜底会把几十上百个社团压成同一个值，排序退化成名称序——
正是 2026-10-27 那次病。只有**孤零零新建**的分区（1~3 个/天），成立时间才是
"这个社团新出现"的证据（2026-10-29 WASABI 那三个新分区就是这一档）。

实测三种规则的对比（真库 738 个有作品的分区，`G5` = at 与 created_at 相等、`ties` = 并列数）：

| 规则 | G5 | 并列 | Top-20 重合 | 最大位次漂移 |
|---|---:|---:|---:|---:|
| born 无条件兜底（2026-10 之前） | 577 | 297 | 18/20 | 698 |
| 只看基线 | 352 | 337 | 19/20 | 489 |
| 基线 + 批量判据（现在） | 139 | 163 | 19/20 | 434 |
| 完全不用 born | 127 | 163 | 20/20 | 0 |

"完全不用 born"数字最好看，但它会把 2026-10-29 那三个手工新建的分区压回 10-22
——那正是用户报的障。现在这一档是"保留该行为、砍掉批量噪声"的折中。

## 名称口径：服务端下发一个 `sortName`，两端只准比它

时间戳相同时由名称补位，而**批量导入/整树复制必然造成同秒并列**——不是边缘情况，
是常态（真库 23 个社团内部秒级并列，ココアリック 52 部里 46 部同秒）。补位口径有分歧
就必然"换端顺序就变"。

| 角色 | 名称比较 | 状态 |
|---|---|---|
| 服务端（`panel/paths.py::sort_name`，NFKC + `lower()` + 数字段补零到 12 位） | 序列化成 `sortName` 字段下发 | **权威**；`sort_groups` 的初始序也用它 |
| 网页 | `sortKeyOf()` → 按码位比 `sortName`（`<` / `>`），不再 `localeCompare` | 3.8.1 收敛 |
| APP | `SortName.of()` / `Api.Group.nameSortKey`（`compareTo` 码位序） | 3.8.1 收敛 |

注意：**用户能看到顺序的只有两个端**（网页、APP）。服务端不是第三个"端"，它只是产出数据的那一侧；
它自己那份初始序（`sorted(groups, key=sort_name)`）同样要按这把键排，否则序列化出去就是错的。

为什么是"压成一个字符串"：`natural_key` 返回的是**列表**（数字段转 int），网页和 APP 没法
直接用；而只要把数字段补零成定宽，**字符串的码位序就等价于自然序**（`2.zip` < `10.zip`）。
于是两端只需一条纪律：比字符串。历史上那三处各说各话的实现（服务端 `natural_key` 建序 /
网页 `localeCompare` 拼音 / APP `String.compareTo` 码位）随之收敛。

两条实现约束（改的时候别踩）：

1. 用 `lower()` 而不是 `casefold()`——`ß` 在 casefold 下变 `ss`，与 JS `toLowerCase()`、
   Kotlin `lowercase()` 不一致，两端又会分叉；
2. 补零宽度 12 位（`SORT_NUM_WIDTH`）：覆盖到 10^12，够用；超宽会退回字典序。
   码位序在 BMP 之外（emoji、扩展 B 区汉字）与 UTF-16 代理对序不同，这类名字极少，
   且同一端内自洽。

并列（两个名字归一后相同）由调用方再按原名兜底，服务端 `sort_groups` 与两端的补位都这么做；
网页作品列表的「名称」倒序用**比较器取反**而不是 `reverse()`，否则归一后同名的并列项
会被一起翻转。契约测试：`tests/test_sort_contract.py::test_sort_name_reproduces_natural_order_as_plain_string`
/ `test_sort_name_is_served_to_clients` / `test_clients_never_compare_raw_names`。

## 入库时刻不并列：两条写入口都必须顺延（3.8.4 / 3.9.7）

`works.added_at` 有两个写入口，**两处都要顺延**，否则同一症状换个入口就复发：

| 写入口 | 谁 | 3.8.4 时 | 现在 |
|---|---|---|---|
| 外部库导入 | `routes/extlib.py::_stamp_added` | 顺延 1 秒 | 调 `services/db_sync.next_added_at` |
| 扫描发现新作品 | `services/db_sync._scan_sync_works` | **漏了**，仍是裸 `int(time.time())` | 同函数 + 批内 `seq` 递增 |

3.8.4 那次只修了导入：「导入全部」一次插多部，`int(time.time())` 让它们全撞在同一秒，
真库实测两个社团都是 `15:24:21`，排序退化成名称补位。3.9.7 用户又从**扫描**这条路撞上同一个病
（一批 5 部搬进主库后重扫，5 行 added_at 全同秒）——所以规则收进
`services/db_sync.next_added_at()` 一处，批量调用方拿返回值自己 +1
（只在**真 INSERT** 时消耗号，被认领/被 UPDATE 的行不占）。

历史数据用 `scripts/repair_added_ties.py` 拆（默认最近 30 天，`--since-days 0` 全库）：
同秒的组按 `key` 字典序排，第一条保留原值、其余依次 +1 秒并避开已被占用的秒。
它顺带把 `arrivals` 里**落后**的事件时间对齐（`--sync-arrivals`）——事件表常规写法是
`at=MIN(...)`（只往更早修正，防洗版把社团顶上去），顺延不会自动进去；
而 `arrivals.work` 存的是**完整 key** 不是作品名，按作品名 UPDATE 会静默改 0 行，
留下 G4「记账落后于 DB（新作品没顶上）」。

## 换源替换不算入库（3.9.8）

用户报障：「源文件替换不能被算入入库排序」。换源替换 5 部之后，那 5 个社团集体挤到
「最近入库」最前面，而它们本来排在很后面。

成因不在替换本身（`deref_watermark._swap` 按原 key 更新，压根不碰 `added_at`），而在
**替换后那一次扫描**：盘上文件名只差**大小写写法**（`(C107)` → `(c107)`、`[BLVEFO9 …]`
→ `[blvefo9 …]`、`@MTコミック` → `@mtコミック`）。Windows 文件系统不区分大小写，
SQLite 的 `path = ?` 区分，于是 `_adopt_work_path` 认领落空 → 当新作品 INSERT →
`added_at` 盖成扫描那一刻 → 社团上浮。

修法：`_adopt_work_path` 用 `path = ? COLLATE NOCASE`（同一个物理文件，只改写法不算改名）。
历史数据用 `scripts/repair_replace_added.py` 还原：同社团 + 名字归一（去空白/连字符、
忽略大小写）相同 + 事件表里有更早的 `at` → 把它写回 `works.added_at` 与该作品自己的
事件行（事件表"永不删除"，认领失败只是多出一条假事件，旧的那条还在）。

实测那批 5 部还原后：Be HighTension↑↑↑ 11-12 15:24:22 / BLVEFO9 15:24:21 / 南浜屋 01:27
—— 正是用户期望的「最近导入的那两个社团在最前面」。

## 外部库导入：移动，不是复制（3.8.4）

导入本身是**移动**：`shutil.move` 之后源目录空了就删掉空壳社团；主库已有同名同体积副本时
把这份重复删掉（旧实现当"跳过"，用户看到"导入成功、外部库还在"）；同名不同体积视为冲突，
保留源文件并报错。

## 金标准向量：换端顺序就变，这件事怎么被机器抓住

`tests/fixtures/sort_vectors.json` 是**两端口 + 服务端共用的判据**：同一份输入，三处代码
必须给出同一个顺序。三份代码各自演化时，分叉在这里立刻红，而不是等用户报"排序又乱了"。

| 谁 | 怎么跑 | 结果 |
|---|---|---|
| 服务端 `sort_groups` / `sort_name` | `tests/test_sort_vectors.py`（pytest 直接调用） | 每次 `pytest tests/` 都跑 |
| 网页 `sortGroups` / `sortWorks` | `tests/js/sort_vectors_check.mjs`（node 的 vm 沙箱里加载**真的** core.js），由 `tests/test_sort_vectors_web.py` 拉起 | 每次 `pytest tests/` 都跑（没有 node 时 skip，不会假装通过） |
| APP `SortName` / `sortCircles` / `sortWorksList` | APP 目前没有测试基础设施（无 `src/test`、本机 gradle 缓存无 junit） | 用工信替代：`tests/test_sort_vectors.py` 钉住 `SortName.kt` 的三步归一与两处补位的源码形状 |

向量的三类内容：

- `names`：19 个刁钻名字按 `(sortName, 原名)` 升序排好的序列（全角/半角、`①`、`2.zip` vs `10.zip`、
  NFD 的 `が` vs NFC 的 `が`、BMP 之外的 📕 与 𠮷）；
- `groups` / `works`：三种维度 × 正倒序，含"同秒并列"、"缺 `added_at` 沉底"、"名称档倒序连并列一起翻"。

补位是 **(sortName, 原名) 两段**，不是只比 `sortName`：归一后同名的两项（`ＡＢＣ` / `abc`）
光比 `sortName` 分不出先后，服务端若只比一段，同一秒并列时那两项的顺序就与两端相反。

还有一个更基本的自洽要求：**下发的值必须就是排序用的那个值**。`sort_groups` 的时间档
按 `int(round(...))` 比较，所以 `createdAt` / `updatedAt` 也必须下发整秒——曾经把
`circles.created_at` 的亚秒小数原样吐出去，客户端就会看到"这一项比前一项大 0.2 秒，
却排在后面"（真库 SAKURAYA）。`test_served_times_match_the_sort_key` 钉住这条。

## 体检项（P0 命中即代码有 bug）

| 项 | 含义 |
|---|---|
| W1 | `added_at <= 0`（网页 `added_at \|\| 0` → 永远沉底） |
| W3 | `added_at` 越界（未来时间 / 早于 2000 年） |
| W4 | `key != group_name + "/" + name`（`_stamp_added_at` 查不到） |
| W6 | 落盘的快照与 DB 对不上 |
| G4 | 记账值落后于 DB 真实最大入库时间 |
| G9 | 整社作品都没有 `added_at` |
| G10 | 作品有 `added_at` 却没有对应的事件（事件表是唯一依据，缺一条就是错序） |
| G11 | 库里有作品但 `arrivals` 是空的（旧库未迁移） |

非 P0 但要看趋势：G3（记账缺失）、G5（`at == created_at`）、G6（记账作品数偏小）、
G7（大面积并列）、T1（记账序 vs 真实序漂移）。

`--no-mirror` 时镜像类检查（W6/G3/G4/G5/G6/G7/G8/T1）标 `{"skipped": true, "note": …}`
——CI 里跑临时库没有记账镜像，跳过就写跳过，**不假装通过**。

## 守卫的守卫：这些结论怎么才不会被悄悄撤掉

上面所有结论都依赖四样东西，任何一样被删掉，`pytest` 仍会全绿（只是少跑几条用例），
而"排序稳了"就不再成立。所以它们各自有测试，并且被闸门看着：

| 守卫 | 谁在守 |
|---|---|
| 判据 `tests/fixtures/sort_vectors.json` | `tests/test_sort_vectors.py`（服务端）、`tests/js/sort_vectors_check.mjs`（网页真跑 `core.js`）、`tests/test_sort_vectors.py::test_sort_name_kt_*`（APP 源码契约） |
| 数据级不变量（五条） | `tests/test_sort_invariants.py`：`added_at` 有来源、事件与作品一一对应、`updatedAt == MAX(at)`、下发值都 int 且 desc 单调、连扫两次同序 |
| 体检脚本 | `tests/test_sort_integrity_gate.py` 用 `--no-mirror` 真跑它，注入 W1/G10/G11 三种缺陷要求判失败；生产库存在时只读跑一遍要求 P0 为空 |
| 以上三样本身 | `scripts/gate_sort.py`（F010）接进 `scripts/quality_gate.py`：判据四段不许空、必须被三处消费、体检脚本 P0 不许缩水、必须支持 `--no-mirror`、必须被测试真的调用 |

想撤掉其中任何一条，得同时改测试和闸门——那就不再是"悄悄"了。