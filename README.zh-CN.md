[English](README.md) | **简体中文**

<img src="assets/logo.svg" alt="sys_gal" width="132">

# sys_gal

[《渡船不载客》两岸修订版与模型原稿](docs/crossing.html) · [两岸复测](docs/两岸复测.md) · [早期八周双视角实验稿](docs/tide.html) · [长篇验收与失效分析](docs/长篇验收.md)

单线场景正文约 12.4 万汉字。存在停航时相见、物件状态冲突等问题，保留原稿供审读。

[离线游玩《雨停之前》](雨停之前.html) · [创作来源与验收](game/README.md)

下载单个 HTML，用浏览器打开即可。序幕选自多角色模型实验，七天续篇采用编写的对白和两个独立记忆的规则角色。

[直接读《门廊和柜台》](docs/stories.html) · [打开离线项目看板](index.html)

### 一个可复现的中文叙事模拟实验室

**`sys_gal` 用显式规则跑小小的中文小说世界——每个角色收到自己的视角，行动与误解都留在能逐字节重放、能被人核对的轨迹里。**

这是个研究原型，不是游戏。它盯的是一句话说不清的那个问题：一个角色这一步动了，是世界推着他走，还是作者在安排？只有三件事都成立，这个问题才可查——世界是客观的（事情由规则发生，不由旁白发生），信息边界是真的（角色只知道送到他手上的东西），证据是完整的（轨迹连同每次决定背后的上下文都留了下来）。

## 快速开始

```bash
git clone git@github.com:ZisIsNotZis/sys_gal.git
cd sys_gal/契约失效时请勿喂猫/v5
pip install pyyaml                    # 唯一的运行依赖
python3 -m stories.s1_last_bus.run a  # 《末班车》第 a 条路：脚本演员、确定、不花钱
sed -n '1,40p' stories/s1_last_bus/runs/a.md
```

这一局会在 `stories/s1_last_bus/runs/` 里留下四件材料：轨迹（`a.md`）、每个动作前这个人手里的全部上下文（`a.context.md`）、事件账（`a.events.json`）与摘要（`a.json`）。另外还有 `b`、`c` 两条路。

真模型运行另需安装 `zstd`。统一门禁入口使用 DeepSeek `deepseek-flash`，思考模式可选 `none` 或 `low`。凭证读取 `~/.agents/auth.json` 的 `deepseek.key`（可用 `V5_AUTH_FILE` 改路径），或环境变量 `DEEPSEEK_API_KEY`；不要打印或提交密钥。刚生成的离线工件先打包，再启动模型实验：

```bash
python3 scripts/pack_trajectory.py pack
python3 scripts/pack_trajectory.py check
python3 -m stories.s6_parcel_station.agent_run --turns 12 --thinking none --tag first-look
# 同一个共享入口；下面是另一次需要付费的实验：
python3 scripts/run_experiment.py s7_campus_12d --turns 12 --thinking low --tag campus-look
```

《末班车》《借条》《快递站》与校园故事的 `agent_run` 都接入同一入口（模块目录分别为 `s1_last_bus`、`s2_borrow_note`、`s6_parcel_station`、`s7_campus_12d`）。调用模型前自动跑完整测试、严格 lint、反作弊与打包检查，红门阻断。每次付费调用新建唯一目录 `stories/<story>/runs/agent-<时间>-<pid>-<唯一值>-<标签>/`，保存 `transcript.md`、`context.md`、`events.jsonl`、`run.json`；后者含持续保存的检查点，可用 `--resume <上一局的run.json>` 续跑，`--turns` 是包含既有前缀的总预算。结束后自动 `pack` 和 `check`。回合预算到头或世界到点都不等于故事验收，继续前必须审读轨迹。

## 现在能做成的

- **七支故事已有种子与离线路径**——《末班车》的包、《借条》的笔迹、《夜市》的押金条、《夜班》的现金差额、《婚礼》的陌生签名、《快递站》的丢件责任，以及《契约失效时请勿喂猫》的十二日校园种子。脚本路径证明物理上走得到，不证明模型已经活过这些故事。后两支也可分别用 `python3 -m stories.s6_parcel_station.run`、`python3 -m stories.s7_campus_12d.run` 离线运行。
- **十条原始项与可复用动词**——实体、状态、包含、时间、事件、感知投递、心智、意愿、规则、命名解析；日常动词（`read`、`write`、`copy`、`sign`、`retell`、`shift` 等）由它们组合出来，住在 `library/` 里，不在引擎里。
- **感知，而不是全知**——每回合角色只拿到自己那一份：眼前有什么（纸上只写“上面有字”，看不到内容）、他实际收到的最近几条、他相信的事（可能错、可能旧）。"读到字"是另一个动词，内容只进他自己一个人的记忆。
- **逐字节重放**——每个状态变化都走规则的原子效果；每件事记下应用后的世界摘要；重放事件账必须逐事件对上摘要，否则抛 `ReplayMismatch`。
- **检查点与续跑**——检查点把世界状态与到这刻为止的账本前缀冻在一起；续跑接着旧的事件编号往下走，而过午夜的时钟真的翻日（18:30 走到次日 08:00，读出来是第二天，不是 `32:00`）。
- **证据一件不丢**——一局的四件原始材料打包成一件 `runs/<story>-<路>.jsonl.zst`，内容不裁剪；`unpack` 逐字节还原，`check` 拒绝缺件、过期或不一致的工件。
- **会变红的门**——结构检查、反作弊三检、打包核对与单元测试套件，外加一份编号台账（`R01…`）：每一条踩过的坑都留着一个测试，坑再出现它就变红。

真实 DeepSeek 轨迹已有守夜时的自愿照顾、童年失约的解释与回应，以及后来把“做不成”当面说清、被对方接受的协商；也暴露纸面自称、记忆选择和物理规则造成的假反转。这些是有价值的观察，尚不证明三日或十二日情感长弧成立。具体片段、因果审读与未完成项见 [`docs/5_PRODUCT.md`](docs/5_PRODUCT.md)；封存轨迹还能生成可搜索、可展开角色上下文并带明确片段书签的离线阅读器，用法与证据边界见 [`docs/7_INTERFACE.md`](docs/7_INTERFACE.md)。

## 架构

三层，以及让三层老实的那条规矩：一份事实只住在一层里。

| 层 | 拥有什么 | 不许有什么 |
| --- | --- | --- |
| `engine/` | 十条原始项、种子解析、排程与回合、重放、检查点、心智看到的那一面 | 任何故事名词、任何具体动词、任何物性 |
| `library/` | 可复用的常识：物性与规则、渲染、失败回执、制度、盘点、动词表 | 世界实例、剧情、故事名词 |
| `stories/<story>/` | 一份 `seed.yml`（地点、卡司、知识、排程）、脚本演员、这支故事的验收与运行 | 逻辑、引擎真相、对准具名角色的祈使句 |

种子只是数据：多写一个字段就是加载期 `ValueError`，不许静默丢弃。角色的意愿由规则表来裁，裁出的原子效果落进事件账；事件账是"发生了什么"的唯一账本。渲染把账本投影成每个心智自己的一面，打包器把账本与各面视图一起带走成一件工件。

```text
契约失效时请勿喂猫/
├── v1/ v2/ v3/       历史版本线（归档）
├── v4/               参考线（归档）：harness、world、长跑纪律
└── v5/               主线
    ├── engine/       十条原始项、种子解析、规则、重放——不认识故事名词
    ├── library/      物性与规则、渲染、失败回执、盘点、制度
    ├── stories/      每支故事一份 seed.yml + 脚本演员 + 验收，及其 runs/
    ├── scripts/      v5_lint.py、anti_cheat.py、pack_trajectory.py
    ├── runs/         打包后的轨迹（入 git）
    └── tests/        引擎、门禁、重放、故事验收、历史失败台账
```

只有 `v5` 描述当前行为，`v4` 及更早留着是为了溯源。设计记录按层分家：里程碑与还开着的问题在 [`docs/0_ROADMAP.md`](docs/0_ROADMAP.md)，一层一个问题在 [`docs/1_PROBLEM.md`](docs/1_PROBLEM.md) 到 [`docs/9_IMPLEMENTATION.md`](docs/9_IMPLEMENTATION.md)，带拒绝分支的决定在 [`docs/adr/`](docs/adr/)，共同的词汇在 [`CONTEXT.md`](CONTEXT.md)。

## 怎么开发

所有命令都在 `契约失效时请勿喂猫/v5/` 下跑。需要：Python 3、`PyYAML`，打包另需 `zstd`。

```bash
python3 -m unittest discover -s tests -p 'test_*.py'   # 测试套件
python3 scripts/v5_lint.py --strict                    # 种子形状、状态渲染、孤儿概念、引擎盲区
python3 scripts/anti_cheat.py --verbose                # 无祈使句、无天意事件、结局不唯一
python3 scripts/pack_trajectory.py check               # 每件工件都打包过、没过期、还原一致
python3 scripts/v5_lint.py                             # 报告模式，孤儿概念只算警告
```

开发时可直接跑上面四道门，统一模型入口会自动执行；红门阻断实验。测试策略与运行纪律在 [`docs/9_IMPLEMENTATION.md`](docs/9_IMPLEMENTATION.md)，每次运行后必须做的轨迹审读见 [`AGENTS.md`](AGENTS.md)。

第一次来，从这个顺序读：[`AGENTS.md`](AGENTS.md)（工作政策）、[`契约失效时请勿喂猫/README.md`](契约失效时请勿喂猫/README.md)（这个实验）、[`CONTEXT.md`](CONTEXT.md)（词汇表）。

## 怎么参与

见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。一句话版本：跑四道门；引擎里不许出现故事名词；一份事实只有一个家；一个说法要么能被推翻，要么别说。

## 路线

**已交付**

| 里程碑（用它证明了什么来叫） | 树里的证据 |
| --- | --- |
| 规格冻结——引擎、概念库、故事阶梯与路线在写第一行代码之前就写成了文档 | `docs/1…9`、`docs/adr/` |
| 玩具世界——《末班车》从种子跑到收场，重放逐字节一致 | `stories/s1_last_bus/`、`tests/test_m1_*` |
| 库的第一次通用——《借条》换到第二个世界，两条路都走得到，而 `engine/` 里找不到任何故事名词 | `stories/s2_borrow_note/`、`tests/test_m2_*` |
| 演员试点——把脚本演员换成真模型，看这一局是被世界推动还是被作者安排 | `stories/agent_loop.py`、`v5/runs/` 里的真模型轨迹、`tests/test_m3_*` |
| 半日一局——《夜市》从 18:30 走过午夜，押金条每一种归属都真的走得到 | `stories/s3_night_market/`、`tests/test_m4_*` |
| 一日两个世界——《夜班》与《婚礼》用同一套概念各跑完一整天，量到的尺度也对得上 | `stories/s4_night_shop/`、`stories/s5_wedding/`、`tests/test_m5_*` |

**正在验证**

| 里程碑 | 它必须证明什么 |
| --- | --- |
| 《快递站》——一个丢件，几个人各自承担什么 | 已有责任协商与自主退返场；物性失败完整保留，健康的完整三日实验仍未证明 |
| 《契约失效时请勿喂猫》——十二天的校园长弧 | 已有守夜照顾、解释与被接受的明确拒绝；持续情感后果与完整十二日弧仍未证明 |

方向是这样一个实验室：一条长故事弧可以复现——你能重跑它、中途停下、接着跑、把轨迹交给别人，而对方能逐条核对你说过的每一个判断。还开着的难题（十人同场的婚礼里真正撑住戏的只有两个人、夜班的店长每条路只有一句话、一个制度动作有两个动词实现）都老实写在 [`docs/0_ROADMAP.md`](docs/0_ROADMAP.md) 里。

## 许可

GNU Affero 通用公共许可证第 3 版（AGPL-3.0-only）。版权所有 © ZisIsNotZis。见 [`LICENSE`](LICENSE)。
