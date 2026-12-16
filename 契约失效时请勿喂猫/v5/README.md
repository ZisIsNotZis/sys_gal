# v5 — 重写的世界模型

v5 不是 v4 的续集，是同一实验室的**重造**：引擎只保留十条原始项，世界由库里的概念表达，故事只是使用它们的一份种子。代码在 `engine/`、`library/`、`stories/`；规矩与知识不在本文件里，按主题指过去：

| 想知道什么 | 读哪里 |
| --- | --- |
| 引擎、库、种子各拥有什么；按需具体化；谁做的决定 | `../../docs/6_ARCHITECTURE.md` |
| 种子形状、动词表、运行工件、命令行、错误语义 | `../../docs/7_INTERFACE.md` |
| 十条原始项、时钟、检查点、盘点、反作弊的内部 | `../../docs/8_DETAIL.md` |
| 跑之前必跑的门、测试策略、跑与打包的纪律 | `../../docs/9_IMPLEMENTATION.md` |
| 里程碑、工作包、决定了什么、还开着什么 | `../../docs/0_ROADMAP.md` |
| 故事阶梯、场景清单、覆盖矩阵、已知结论 | `../../docs/5_PRODUCT.md`、`../../docs/4_USECASE.md` |

## 目录

```text
v5/
├── engine/     # 十条原始项；不认识任何故事名词
├── library/    # 概念：物性 + 规则 + 渲染 + 失败；按需增长
├── stories/    # 每支故事：seed.yml + 演员/脚本 + 验收 + runs/
├── scripts/    # v5_lint.py、anti_cheat.py、pack_trajectory.py
├── runs/       # 打包后的轨迹工件（入 git）
└── tests/      # 引擎、门禁、重放、故事验收、历史失败台账
```

## 两条门禁口径的限定（别按名字读它们）

写在前面，因为两处都不符合名字给人的期待，而且都**已经物化为断言**，不会再凭印象变：

- **孤儿检查数的是声明，不是使用。**`scripts/v5_lint.py::check_concepts` 判据是
  `set(rule.used_by) & story_dirs()`，即「声明里那个故事目录名存在」。它**不是**
  `docs/2_GOAL.md` 第 3 类说的「至少被两支故事真的用到」。两点后果：
  (1) 多写一个世界名永不减分；(2) `used_by` 与真事件账相差很大（#553 量：35 个动词里
  31 个不一致）。真实覆盖看 `tests/test_concept_evidence_scope.py`。
- **`--strict` 不改孤儿判决。**`check_concepts(fails, warns, strict)` 收了 `strict`
  却从不读它，所以「声明两支、只实现一支」在 `--strict` 下仍然只是 warn。
  模块 docstring 里「--strict 孤儿概念也算失败」与代码不符；要修得动签收字节，
  当前决定是**不改**，而在 test 层钉住现状：`tests/test_orphan_gate_scope.py`
  （真库 + 两个最小库 + 「多写世界名不减分」）。

## 有多少动词在多个世界由模型实际使用

`scripts/concept_general.py` 现在把「轨迹」拆成两列：**模型局**（`unit` 以 `agent-`
开头的 45 个包，含接续档和长篇实验，只有成功的库动作计入覆盖）与**脚本局**（`unit` 是一个字母的 24 个包）。脚本局是作者写进
`scenario.py` 的路，只证明作者能写到那个世界；模型局才是那个世界的人物自己走到的。

只认模型局时（含校园恢复档）：**通用 22/35**，不是混算的 29/35。

- **`erase`/`impound`/`shift` 模型局 0 次**：三个概念的全部证据都是脚本局。
- **10 个动词模型局只在一个世界**（`call`/`consult`/`consume`/`copy`/`hail`/`introduce`/
  `knock`/`lock`/`prepare`/`retell`）：模型层面它们仍是方言。
- **s3_night_market / s4_night_shop / s5_wedding 没有任何模型局**。所以
  「《夜班》与《婚礼》同一套概念两边成立」这类主张到今天只有脚本证据。
- 独占贡献：s6 与 s7 各撑 14 个，s2 撑 2 个（`recognize`/`unlock`），**s1 撑 0 个**。

**快递站和校园共同用到 20 个动词**。另两个动词在其他组合里成立。回归与反向控制见
`tests/test_concept_general_model.py`（14 tests，含分类器负向夹具）。

## 角色行动能否追溯到当时的感知

`tests/test_trace_grounding.py` 量 s7_campus_12d（13 条 run / 12586 事件 / 2791 可判 /
不可感知 0 / 三变异 13/13 红），`tests/test_trace_grounding_s6.py` 量 s6_parcel_station
（4 条可回放 run / 4713 事件 / 985 可判 / 不可感知 0 / 封祖先容器 4/4 红）。
两套都是「用 `engine.core.apply_atom` 逐事件回放 + 逐事件比 `note.digest_after`，
再问一句『动手那一刻 target 在手上或看得见吗』」。

`tests/test_trace_grounding_s1.py`（13 tests）把同一条判据搬到**另一个模型族**上：
《末班车》唯一一次真模型局（`github_copilot/gpt-6-luna`，2026-10-23，9 个动作全部
`decided_by: agent`）用仓里今天的 `stories/s1_last_bus/seed.yml` 回放 **10/10 闭合**、
**3 可判 / 不可感知 0**。所以第 4 类不是 s6/s7 的方言，跨族也成立。

同一份文件也钉住了反面：s2《借条》的四条模型局的 `run.json` **都没有嵌入种子**，
而仓里今天的 `stories/s2_borrow_note/seed.yml` 回放它们**首条就 digest 不符**
（matched=0）。**能不能回放取决于仓里种子是不是当时那份，不取决于世界** —— s1 的
种子没变过，s2 的变过。这一条让 s2 的 4 条模型局不能进第 4 类的分母。

三条读这几套测试前必须知道的事实：

- **仓里现存的 `seed.yml` 不是那些 run 当时用的。** 当时那份只存在 `run.json` 的
  `configured_seed_text` / `configured_seed_sha256` 里，要流式取（部分文件超过 700 MB）。
  `scripts/replay_run.py` 自带了这一读取（默认就走它）；`tests/trace_grounding.py::find_string`
  也按块查找。回归测试直接从已提交的压缩包读取所需成员，校验摘要后使用。
- **s6 六条里只有 5 条有种子**，第 6 条（`first-contact`）是旧格式、连 `provenance`
  键都没有。
- **s6 有一条（`parcel-morning-continuity`）永久不可回放**：它 2026-11-12 02:07 起跑，
  528 个事件后引擎把 `counter_pen` 放进了它自己（`{"e":"counter_pen","op":"move","to":"counter_pen"}`），
  而拒绝自环的守卫是 02:22/02:33 才有的。这条 run 后半段是在畸形世界上跑的，
  任何基于它的叙事结论都要打问号。

## 如何独立回放一条世界轨迹

`pack_trajectory.py check` 绿只说明包能展开回四件、跟原文逐字节对得上；它**不证明**
事件账能在一个初始世界上重演。回放是单独一步：

```text
python3 scripts/pack_trajectory.py unpack --no-clobber runs/<story>-<路>.jsonl.zst <临时目录>
python3 scripts/replay_run.py <临时目录>  # 无内嵌种子时显式传 --seed <种子.yml>
```

**不要用默认 `unpack` 恢复。** 默认行为不变：不给目录时使用包内路径；有无显式目录，
都会覆盖同名文件。`--no-clobber` 必须显式给不含 `..` 的目录，不使用包内目录。解包前核对包内清单并
检查所有目标；任何同名条目都算冲突（包括字节相同的文件、目录或链接），有一个也整包不写。
无冲突才创建文件，且逐件排他创建。用新建、由你独占的临时目录；这不是跨文件事务，
不能防并发改目录、失败或中断留下部分新文件；也不验证模型局封签或独立的完成代摘要。

该模式在 stdout 输出一行 JSON：`pack`、`destination` 与 `status`。
退出码 `0` 为 `ok`（`written` 是件数），`3` 为 `conflict`（`written: 0`，`conflicts` 逐项列出
`path`、`kind`、`existing_bytes`、`existing_sha256`；非普通文件的长度和摘要为 `null`，
普通文件无法读取时摘要为 `null` 并附 `read_error`）。`1` 为 `error`（包或 I/O 错误，
不保证没有已新建的文件），`2` 为参数用法错误。

在初始世界上逐事件重演原子效果，每条事件 `note.digest_after` 必须等于重演后的
`world.digest()`；任何一条不符就非零退出并点名首个不符的事件，零事件不算通过。

**种子默认取 `run.json` 里内嵌的 `configured_seed_text`**（模型局起跑时记下的当时那份，
`scripts/run_experiment.py` 与 `scripts/run_courtyard_pilot.py` 都写）。仓里的
`stories/<story>/seed.yml` 是**今天**的种子，不一定是那一局当时用的：没有内嵌种子时
脚本会退到它，但会先明说“仓里那一份，可能不是当时那份”，回放不出来就报不一致而不是假装成功。

内嵌种子不是每件包都有。54 件紧凑工件实测（HEAD `19142fb`，当时先展开到独占临时目录，再回放）：

| 口径 | 整条闭合 | 完全闭合包里的事件 |
| --- | --- | --- |
| 默认（内嵌种子，没有就退仓里 `seed.yml`） | **34 / 54** | 23,316 / 24,889 = 93.7% |
| 显式 `--seed stories/<story>/seed.yml` | **13 / 54** | 469 / 24,889 = 1.9% |

那两个数的关系是可拆的：34 = 21（真用内嵌种子闭合）+ 13（s1/s3/s5 的仓里种子恰好就是当时那份），
事件 23,316 = 22,847 + 469 分毫不差。所以 **21 是“用当时那份种子验过”的数，13 是“碰巧相同”的数**；
一个只看总数的读者会把两者混为一谈，读的时候要分开。

余下 20 件按当时版本分为以下几类：

- **15 件没有内嵌种子且仓里种子不是当时那份**（s2 除 `…-luna` 与 `…-pressure2` 以外的 6 条、
  s4 全 4 条、s6 的 `a`/`first-contact`/`b`、s7 的 `a`/`b`）。这些**不是永远回放不了**：该故事 seed.yml 的历史版本里有一版能让它们逐事件闭合
  （s2/s4 都是根提交 `2e84584f` 那版，s6 是 `e6729d8d` 那版，s7 是 `4ab5e831` 那版，三者在 HEAD 祖先里）。
  `git show <c>:契约失效时请勿喂猫/v5/stories/<story>/seed.yml > /tmp/s.yml` 再用 `--seed /tmp/s.yml` 即可，
  已用本文这个入口逐件复核过：15/15 EXIT 0。但**入口默认不去找历史版本**：历史版本不是“当时那份”的证明，
  只是“能重演”的版本，要人来定它能不能当证据。
- **1 条永久不可回放**：`s6_parcel_station-…-parcel-morning-continuity`（引擎在中间拒绕自环，
  `exit 2`）。这条上面已经写过原因。
- **2 条零事件**（`campus-encounter`、`outside-evidence-diagnostic`）：包里就没有事件账，
  它们不构成回放证据，也不算通过（`exit 2`）。

另有两件**没有内嵌种子、历史版本也无一版闭合**（s2 的 `…-luna` 与 `…-pressure2`）：那两条的
初始种子从未进过 git，只能重打包或明写不可回放。

## 复核历史脚本

本次补交的《末班车》送包路径和校园两条路径，使用补交前的种子，分别闭合 25、210 和 111 个事件。当前校园种子改了旧诺的措辞，食饮描述也已调整。保留历史包，以免把今天的感知写回过去。要复核校园路径，可在 v5 目录执行以下命令。第二条路径将文件名中的 `-a` 改成 `-b`。

```sh
tmp=$(mktemp -d)
git show 3a4ef7e:契约失效时请勿喂猫/v5/stories/s7_campus_12d/seed.yml > "$tmp/seed.yml"
python3 scripts/pack_trajectory.py unpack --no-clobber runs/s7_campus_12d-a.jsonl.zst "$tmp/route"
python3 scripts/replay_run.py "$tmp/route" --seed "$tmp/seed.yml"
```

《渡船不载客》使用独立的日期、决策和投递记录，请用 `python3 scripts/read_crossing.py` 重放并重建阅读页。上面的 54 件历史读数不包含它。

## 校园故事里，谁透露了签字真相？

[来源测试](tests/test_signature_provenance.py) 检查有事件的 21 份模型归档与两条脚本路径。模型归档包含续跑，共享前缀，不能视作 21 次独立实验。按每份档案分别扫描，15 份有知情人表达真相，累计命中 241 处。匹配范围包括口述、书写、张贴和转述，计数不等于独立对白数。

在这批事件账中，检测器未发现原台账或通知书直接揭示真相，也未发现无来源的记忆。另有一个例外渠道。方老师可以阅读陈默写的经手说明，六份接续的模型档案和一条脚本路径有此现象。测试逐一核对人物与档案，保留反例。检测依赖关键词和可见事件，无法排除所有同义表达。

## 本地验证

从本目录运行[实现与验收说明](../../docs/9_IMPLEMENTATION.md)开头的四条命令。安装 PyYAML 和 zstd，或者在 Linux、Python 3.14 及以上使用随附的 zstd 适配器。无需下载原始会话或调用模型。
