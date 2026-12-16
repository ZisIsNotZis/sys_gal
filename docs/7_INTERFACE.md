# INTERFACE — 组件之间与对外的契约

只写"两边必须一致的东西"：种子文件、动词表、运行工件、命令行入口、错误语义。实现与内部机制在 `docs/8_DETAIL.md`；跑门的命令与工具链惯例在 `docs/9_IMPLEMENTATION.md`。

## EXPLICIT

### `seed.yml` 的形状

顶层认七个键：

| 键 | 含义 |
| --- | --- |
| `story` | 这支故事的标识（人读） |
| `date` | 世界日期（ISO 日期字符串）；有一眼里的日期，也决定过了午夜是否翻日 |
| `start_clock` | 开局时钟，从当天 00:00 起的分钟数 |
| `places` / `people` / `objects` | 三个实体区段 |
| `schedule` | 到点触发的世界效果列表，每项 `{at, effect}` |

每个实体行只允许下面列出的字段；**多写一个字段就是加载期错误**（`ValueError`，不静默丢弃）：

| 区段 | 允许的字段 | 默认与说明 |
| --- | --- | --- |
| `places` | `id`、`name`、`kind`、`parent`、`prose`、`state`、`aliases` | `kind` 默认 `place`；`parent` 缺省表示根地点 |
| `people` | `id`、`name`、`kind`、`parent`、`prose`、`identity`、`knows`、`believes`、`reads_hands`、`state`、`aliases` | `kind` 默认 `person`；`identity` 是第一人称的自我描述（进系统提示）；`knows` 是实体 id 列表；`believes` 是 `{about, says}` 列表；`reads_hands` 是 `{字形: 实体}`（谁认得出这种字） |
| `objects` | `id`、`name`、`kind`、`parent`、`prose`、`state`、`aliases` | `kind` 默认 `object` |

`state` 的键是库声明的物性（如 `marks`、`portable`、`locked`、`closed`、`door`）；lint 要求每个用到的状态键都有渲染模板。实体的 `parent` 必须解析得到，父子关系成环或指向不存在的父都是加载期错误。顶层、实体及schedule.effect均有严格白名单，多写字段即拒绝，不静默忽略。

**当前边界**：`schedule.effect` 没有加载期形状约束（这是登记过的加固项，人确认过不为脚本花太多时间）；现在由 `scripts/anti_cheat.py` 的第二检代偿——效果种类必须在 `EFFECTS` 里、不带 `actor`/`say`/`do`、`place` 必须真实存在。

### `schedule` 与效果的种类

排程到点执行的东西必须是物理或制度，不能是"命运让某事发生"。`at` 是分钟数；`effect.kind` 必须是 `library/institutions.py` 的 `EFFECTS` 之一：

| 效果 | 参数 | 做什么 |
| --- | --- | --- |
| `arrive` | `place`、`station` | 车到站，在场的人感到停了一下，并记下站名 |
| `stops` | `place` | 终点站：熄火、灯暗，给世界打上"已停"的旗标 |
| `close` | `place` | 到点关门并上锁，看得见的人听见门与锁的响 |
| `open` | `place` | 到点开门、摘锁 |
| `pickup_due` | `who`、`place` | 到点只提醒登记上的那个人来领东西 |
| `post` | `item`、`place` | 把一张纸贴到某处；看见的人只知道贴了张纸，内容要读 |
| `deliver` | `item`、`place` | 到点的送货：货车卸下东西，附近的人听见动静 |
| `stamp` | `item`、`station`、`place`（后两者可省） | 到点有人在登记本上落一行（印刷体） |
| `clean` | `place` | 到点清扫/收拾，是这一班的收尾，不归某个人的决定 |
| `remind` | `who`、`about`、`place`（后两者可省） | 到点提醒许下承诺的人；只说那件事本身 |

每个效果只准产生 P9 的原子效果；它不能替任何角色做决定。

### 动词表

工具表由 `library/concepts.py` 的 `_CONCEPTS` / `DOCS` / `PARAMS` 生成，**代码是权威**。表中"给模型看的一句话"就是模型收到的工具说明；`target` 等指称参数由引擎的 P10 解析成世界里的实体；带"（可选）"的参数可以缺省。行数与 `DOCS` 的键一一对应。

| 动词 | 给模型看的一句话 | 参数 | 声明它的故事（`used_by`） |
| --- | --- | --- | --- |
| `announce` | 对同一处的所有人高声说一句；看不看得见都听得见，传不到别的屋子 | `text` | s5_wedding、s6_parcel_station |
| `call` | 对着一部接通的电话说话：另一头听得到声音，两头互相看不见 | `text` | s4_night_shop、s5_wedding、s6_parcel_station |
| `copy` | 用同处的复写工具将原件复写到本人手持空白纸；多张候选时必须明确选纸，不消耗封套或有内容的容器 | `target`，`paper`（可选） | s2_borrow_note、s4_night_shop、s7_campus_12d |
| `prepare` | 花五分钟，用同处可用的固定设备准备本人直接手持的一份匹配食材；同一实体转成可消费单份，交付须另做 | `target`、`with` | s2_borrow_note、s7_campus_12d |
| `count` | 数一数眼前的东西有几份；封着口的地方数不到 | `target` | s4_night_shop、s5_wedding、s6_parcel_station |
| `erase` | 用橡皮擦掉铅笔写的字，会留下擦痕 | `target` | s2_borrow_note、s7_campus_12d |
| `examine` | 把眼前的东西看到能看清细节的程度（不读内容） | `target` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `give` | 把手里的东西递给眼前的某个人 | `target`、`to` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `hail` | 冲一个你说不出名字的人喊话，只能靠他穿什么、长什么样来指他 | `who`、`text` | s5_wedding、s6_parcel_station |
| `impound` | 以制度身份把一件东西收走，并在登记本上记下一行 | `target` | s3_night_market、s4_night_shop |
| `knock` | 敲某间屋子的门；里面的人会听见 | `target` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `lock` | 用钥匙把门或容器锁上 | `target` | s4_night_shop、s6_parcel_station |
| `move` | 走到另一个地方 | `target` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `open` | 打开容器或一扇门；普通门内侧可推开，显式 `egress_blocked` 才封闭内侧；不移动任何人 | `target` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `place` | 把手里的东西放下（放到某处或某个容器里） | `target`、`to` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `promise` | 对同处另一人答应一件事；`at` 接受世界本地 ISO 日期时间、`+N` 分钟或原绝对分钟；到点仅本人获提醒，不自动履约 | `to`、`text`、`at` | s4_night_shop、s6_parcel_station |
| `read` | 读出纸上的字；只有你自己知道内容 | `target` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `recognize` | 盯着纸上的字迹看：你能认出是谁的字吗 | `target` | s2_borrow_note、s7_campus_12d |
| `retell` | 转述本人实际收到的完整原文或完整引文，每次仅缩短这一版本；不共享全局话题跳数；私下收件人必须同处 | `to`（可选）、`text`、`about`（可选） | s5_wedding、s6_parcel_station |
| `shift` | 在交接记录上落一行，并把钥匙交给接班的人 | `target`、`to`、`key`（可选） | s4_night_shop、s6_parcel_station |
| `sign` | 在签到本这类登记簿上记下一行；只有写下的才算数 | `target`、`text` | s5_wedding、s6_parcel_station |
| `speak` | 说一句话：不带 to 就是当众说，在场的人都听得见；带 to 就只对那个人说，旁人只看见你们在低声说话 | `to`（可选）、`text` | s1_last_bus、s2_borrow_note、s3_night_market、s5_wedding、s7_campus_12d |
| `take` | 把东西拿到手里 | `target` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `touch` | 碰一下，什么也不会改变 | `target` | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `unlock` | 用钥匙打开某把锁 | `target` | s2_borrow_note、s4_night_shop、s6_parcel_station、s7_campus_12d |
| `wait` | 短等一分钟；可在时间调度模式自愿 `until=世界日期时间或+N`，有实际新感知可提前唤醒 | `until`（可选） | s1_last_bus、s2_borrow_note、s7_campus_12d |
| `write` | 在某张纸上添一笔字（用你手里的笔） | `target`、`with`（可选）、`text` | s2_borrow_note、s3_night_market、s4_night_shop、s5_wedding、s7_campus_12d |

新增通用动作：`recall(query)` 仅检索本人原始感知与原有信念；`reflect(statement, source)` 留一句有来源的私有立场，完整感知原文及其中完整引文均可，改写与他人私话不行；`gesture(kind, to?)` 仅做六种固定外显手势，不给别人情感结果；`consult(target, question)` 仅查询种子限定的私人白名单，额度经事件扣减，未知问题不扣。

`used_by` 是声明，不等于运行使用。七支故事的种子都已存在；lint 分开报告声明、已实现目录与已打包轨迹里有成功事件的故事数。历史事件也不证明当前实现已经由模型走过。

### 运行工件契约

一次运行留下四件原始材料，每一个工件都是证据，不是缓存：

| 路 | 四件 | 各是什么 |
| --- | --- | --- |
| 脚本局 | `<路>.md` / `<路>.context.md` / `<路>.json` / `<路>.events.json` | 故事视图、逐回合上下文、事件账 + 摘要、事件账（按事件逐行） |
| 模型局 | `agent-<时间>-<pid>-<标签>/transcript.md` / `context.md` / `run.json` / `events.jsonl` | 同上四件的角色，目录一局一个，绝不覆盖 |

- `transcript.md`：故事视图，带 `[世界]` / `[脚本]` / `[角色]` 标记；脚本动作只证明"物理上做得到"，不代表角色的意愿。
- `context.md`：决策开始时的可见上下文、实际保留会话与工具表、原始工具调用；动作结算时间另存。低思考模式的私有推理只在会话检查点保留以便协议续接，不在阅读视图展示或分析。旧工件的 `context` 可能是动作后状态，应以实际请求的 `prompt.block` 为前因。
- `events.jsonl` / `.events.json`：可重放的事件账，每件带应用后的世界摘要。**形状不是统一的**：脚本局一行一个事件对象，模型局一行一个 JSON 数组（`replay_run.py` 两种都吃）。
- `run.json`：模型局保存 `summary/spend/items/digest/status/failure/sessions/checkpoint/provenance`。检查点包含世界、完整事件前缀、逐角色会话、决策游标、`perception_cursors` 和等待调度状态。每人上次请求后的新增感知至少曝光一次，不被固定六条窗口冲掉；Provider失败不推进曝光游标，旧检查点首次回填本人历史并记录迁移。来源按运行段追加代码摘要和配置种子原文。续跑保留累计用量，新增量需减去前段，不把重现的前缀再算一次支出；未知价格不猜。脚本局的 `<路>.json` 是 `{events, summary}`。

**打包形态**：事实的家是 `runs/<story>-<路>.jsonl.zst`，格式 `v5-run-pack-1`，一行一条记录：先一条 `pack` 元记录（`story`、`unit`、`dir`、`files[{name, role, bytes, sha256}]`，`role` 是 `context` / `events` / `run` / `transcript`），再逐件全文记录。压缩**不裁剪内容**，展开回来与原始四件逐字节相同。

`pack_trajectory.py check` 判四类失败，各自点名故事与路：原始四件没有工件（未打包）、工件比原始文件旧（跑完忘了打包）、展开后与原文不逐字节一致（含原始件缺件与多出未打包件）、运行没有 `context.md`（不是证据）。

### 命令行入口

| 入口 | 用法 | 产出 |
| --- | --- | --- |
| 故事脚本局 | `python3 -m stories.<story>.run [路…]` | 该故事每条路四件原始材料，写进 `stories/<story>/runs/`；不给路时用这支故事的默认路径 |
| 故事模型局底层 | `stories.<story>.agent_run.play_agents(...)` | 末班车、借条、快递站与校园提供入口；当前授权的真实实验使用下一行集中入口，保留低层接口供 MockProvider 和回归 |
| 当前集中实验入口 | `python scripts/run_experiment.py <story> --turns N --thinking none [--until-clock 分钟] [--resume 旧目录/run.json]` | 先过四道门，使用 Qwen4-35B-A3B，逐回合写四件检查点；每段新目录，结束自动打包并检查；支持末班车、借条、快递站和校园 |
| 兼容故事入口 | `python -m stories.<story>.agent_run Qwen4-35B-A3B N [--thinking none]` | 上述四故事均转交同一集中门禁，不存在绕过检查的旧模型 CLI；旧 Copilot 授权与价格不沿用 |
| 已观察错误的显式呈现修正 | 集中入口加 `--resume 旧目录/run.json --presentation-repair 更正.json` | 仅地点/物件描述覆盖；追加独立 `maintenance` 事件与 `[呈现更正]`，只通知实际收过旧描述的人。旧事件、会话、记忆前缀及物品位置不改，仍从旧种子完整重放；不是角色决定或机构排程 |
| 有限生活资源条件扩展 | 集中入口加 `--resume 旧目录/run.json --affordance-repair stories/s7_campus_12d/preparation_supplies.json` | 用最早种子完整重放验证旧CP后，显式追加配置已登记的六份待冲调食材和两台固定设备；只放在既有公共地点，无自动补货、演员动作、记忆灌入或强制唤醒。故事视图单列`[生活资源条件扩展]`，旧食物承诺不追认；这是新资源条件，不冒充原场景已有食物 |
| 结构检查 | `python3 scripts/v5_lint.py [--strict]` | 状态键渲染、孤儿概念、引擎盲区、种子严格性、脚本动词的机械检查；`--strict` 让孤儿概念也失败 |
| 反作弊三检 | `python3 scripts/anti_cheat.py [--verbose]` | 无具名祈使句、无天意事件、结局不唯一；`--verbose` 打印每条路走到哪个结局 |
| 轨迹打包 | `python3 scripts/pack_trajectory.py pack\|check\|unpack [路径]` | `pack` 幂等打包；`check` 四类失败非零退出；`unpack` 展开并逐件自校验 |
| 回放一局 | `python3 scripts/replay_run.py <unpack 目录> [--seed run.json\|stories/<story>/seed.yml]` | 在初始世界上逐事件重演，每条事件的 `note.digest_after` 必须等于重演后的 `world.digest()`。种子默认取 `run.json` 内嵌的 `configured_seed_text`（当时那份）；没有内嵌种子才退到仓里的 `seed.yml`，并明说“可能不是当时那份”。不符则非零退出并点名首个不符事件；零事件不算通过。`replay_run.py` 不在四道门里，要单独跑 |

### 错误语义

- **拒绝回执**：`Receipt` 是 `{ok, what, reason, hints, texts, note, event, interrupted}`。拒绝时 `ok=false`，`reason` 是"为什么不成"，`hints` 是"眼前有什么可用"；世界状态一个原子都不改，账本里落一条 `kind="refused"` 的事件（`note` 带 `reason`、`hints`、`requested`、`digest_after`）。
- **指称失败也是可行动的回执**：解析不到时给"这里没有一样东西叫「…」"+ 眼前能看见的清单；知道但不在眼前时给"你知道它，但它不在眼前"；某个动词自己的前提不成立时给它自己的可行清单（例如写：手上能写的、眼前能写的）。
- **没有登记的动词**是 `KeyError`，不是拒绝回执；工具表由库生成，模型看不到未登记的动词。
- **`DecisionParseError`** 是工具结构、调用数或参数 schema 无效：整次不执行，记录 raw/usage/实际请求，给本人完整协议反馈事务；不会偷偷执行第一项。provider 重试预算耗尽是终局 `provider_failed`，保留失败边界与可恢复前缀，不伪装成等待。
- **观测停止不是世界结局**：`turn_limit` 是预算边界，`observation_boundary` 是观察窗口，`world_endpoint` 才是种子终点；三者都不证明故事质量。只有所有人明确暂停、无可行动者时才推进至最近唤醒或制度事件；预算用尽不冒充人物睡着。
- **费用时段暂停**：集中实跑入口给provider挂载北京时间空闲时段守卫，每次实际请求与重试前检查；高峰前预留两分钟。拒绝新增请求时记`off_peak_pause`、`resume_after`和尚未提交的上下文，保留原游标、会话、感知曝光和人物行动机会，不生成失败人物回合，也不快进故事时间。已有传输尝试的未知费用仍标未知。2026假日依据与保守跨年行为见`stories/paid_window.py`；提醒负责在下一空闲窗口续作，守卫本身不长时间阻塞进程。
- **自主安静**：`wait(until="有新动静")` 只等本人实际新感知，保留定时短等的权利；全员如此等待、且无未来事件时存为 `quiescent`，不借观察窗快进，不称成功、死锁或故事终点。等待与曝光游标分别保存。
- **称呼不是认证**：`introduce(name,to可选)`明确自报一个自选称呼，实际发声固定为“我叫X。”。普通`speak/announce`在句首“我叫／我姓”保留自报称呼，“我是X”只保留自述称谓，显示“自称是X的人”，不认证姓名、职业或权限。允许一个逗号分隔的固定问候或短称谓前缀；引用、转述、否定、疑问、明确立即撤回不登记，不猜第二身份，也不声称穷尽中文反讽。只有同处看见实际发声者且听到全文的人得到本地绑定；隐蔽发声、电话、旁听不清均不借此定位身体或揭隐藏真名。同名仍歧义，不改变本人身份，不扫描旧历史追补。
- **可见描述可操作**：完整人物显示、可见位置与直接持物可组成指称；人物整体优先于描述中偶然嵌入的地点或物名。隐藏物、旧外观、未知真名不能参与匹配，仍有多人符合就拒绝。
- **物件歧义也要求澄清**：多个物件同时匹配时不再沿用按内部ID排序取第一个的旧策略，拒绝并列出实际可见完整名称；不向角色显示内部ID或私有人名。唯一的完整名称仍可操作。此为明确的指称契约变更，相关旧兼容测试同步改验澄清与保密；不靠任意选取物件掩盖种子缺少“柜台”等真实目标的问题。
- **电话选择**：唯一合法可达端支持 `call(text)`，多端须通过可选 `target` 选择。当前电话契约包含绑定人物的随身虚拟端，不模拟拨号或接听选择；校园先前写成固定旧院座机的散文须显式更正，不靠它声称人物一直在旧院。
- **会话工作窗不等于完整审计档案**：当前每人的API请求只保留最近三轮完整事务（九条消息）加当前system/user；检查点的`history`也是这个工作窗。全量历史请求留在`sessions/items`，世界记忆亦不裁剪，可回想；不能因工件有全文便声称模型当次看到了全文。新增感知游标只保证曝光一次，不保证多年或跨日保持。
- **空的可见持有列表也明确呈现**：每回合始终有`【手里】`；列表为空时写“没有可见持有物”。这是当前感知，不能据此断言没有被隐私规则遮住的物品；不删除开局背景、旧会话或成功动作回执，也不替人物判断别人是否吃饱或履约。
- **本人动作回执窗**：实际请求另从已有事件前缀投影本人成功且确有状态原子的intent，只取该事件给本人的remember原文及其感知时间。同实体按真实原子分内容（marks变更或创建）、搬运、其他状态各留最近事件，避免后来放下纸就抹掉本人曾写字；复合事件去重，共享至多32事件。拒绝、打断、纯读纸、recognize与别人的动作不入。明确标为历史回执，不查询当前世界替本人更新物品位置、认证笔迹或判断债清、材料获批及关系改变。旧检查点可直接重建，无需新增或改写世界记忆。
- **本人收到的用尽或移除回执**：另保留最近16个他人成功intent中含destroy、且确实给本人留下remember的事件，只呈现本人当时得到的原话及其时间。本人消费仍走本人动作回执，拒绝、打断、仅说吃了、私有或缺席未收感知均不进入；不从已删除实体补名字，不查询当前库存或推断饱腹，不替人物改信念。旧检查点从原事件重建，不追改历史模型请求。
- **私人反思的开局依据**：reflect可逐字引用本人identity中的开局背景，或至少8字且唯一对应的连续片段，canonical明确标初始world.date；无日期不编造。不看他人identity，不重读新seed来追补旧经历，不扩retell/recall来源；歧义、拼接与改写仍拒绝。背景不认证当前债务、权限变化或关系事实，反思仍只是本人主观记录。
- **本人参与的定向对话窗**：至多保留最近48条本人实际发送或收到的定向交流原文、当时时间。须同时满足库的定向交流声明、成功intent、实际attention与本人remember；公开喊话、旁听不清的声音、空电话不进入。旧检查点仅能借当前动词声明与原有接收证据回填，不推测缺失收件人。原话不等于事实，也不自动总结信任或原谅。
- **本人和开局日期**：动态glance明确本人姓名；开局经历中的“明天”等相对日期标注以世界开局日期理解，跨日不滑动。旧检查点缺字段时仍按旧格式读，不改写历史请求。
- **电话投递回执**：有效拨出可仍为ok；对端无人实际接收时本人回执明确说明，不从话语里喊的人名改路由。真实投递也仅确认声音送达，不泄漏远端未知身份或位置，不保证回应。
- **等待选择**：新定时`wait(until=...)`默认`wake_on=direct`，只有本人实际收到的定向交流、当地来人、自己财物变化或世界事件可提前唤醒；`wake_on=any`明确选择全部新感知。`until="有新动静"`默认any。旧检查点缺此字段时记迁移并保留any，所有环境感知仍保存并在实际醒来时曝光。纯物理唤醒标记`wake_attention`不增加交互调度优先权。
- **有界交互机会**：集中入口可显式加`--interaction-priority`，定向回执实际接收者优先获得自主决定，具体短活动可有限继续；连续优先最多三次后回到独立公平轮转。公开闲聊不自续，重复同一动作不再赚自续机会。等待、个人预算与最早可行动时间仍生效；模式与焦点写检查点，续跑不得无声关闭。它不保证二十分钟承诺可达，也不自动替人物履约。
- **有界到期机会**：`--deadline-priority`须同时启用时间调度与交互优先。本人成功定时等待后登记一个到期机会，实际可行动时按最早到期/FIFO调度，仍受连续三次优先后公平轮转限制；同一演员在两次公平轮转之间至多使用一次到期优先。任何实际请求会消费旧机会，Provider失败不消费。它减少醒来后被闲聊挤走的延迟，不保证绝对准时、自动赴约或替人履约。
- **实际退场**：`leave_scene`仅能从种子登记的公开、畅通场景出口进入本人的私有场外位置，随身物品跟随；`reenter_scene`只能沿实际离场票据返回原出口并重查通行。退场后不再收到场内普通声音，已有真实电话仍按通道投递；不代表睡眠或自动返场。旧检查点通过显式`--presence-repair 配置.json`接入缺失出口与空场外位置，严格before检查、整包预演、独立maintenance，不移动演员、物品或改写旧感知。
- **话语形式实验**：`--speech-style baseline|everyday`默认baseline；everyday仅附加一般短句、停顿与暂不接话的表达许可，不指定人物、关系、情绪或结局。模式入provenance，离线测试不等于真实模型已改善；与其他运行修复一起启用时不得报告为单因素因果结果。
- **空间及有限额度呈现**：放置回执按每位目击者实际可见目的地呈现；普通内侧门提示可尝试开启，仍由规则决定。私人顾问剩余次数仅本人可见；普通可写纸误用登记动词时提示write，不自动落款或赋予登记效力。
- **放置的物理容量**：`place`只允许本人所在地点、同处可见且获准感知物品的人手，或显式closed:false的容器及surface:true的表面；closed:true仍拒绝。名字、已有children、portable或可写属性不授容纳能力，敞门看得见不等于跨屋可触及。拒绝仅给实际可见合法目的地，不移动、不耗时；旧非法历史仍原样重放，不借修规则搬回物件。
- **有限单份消费**：`consume(target)`自愿吃喝完本人直接持有的一份已声明consumable:true资源，耗时两分钟；只抽象一份内容，不模拟包装余物、分份、烹饪、饥饿或心情。严格状态模板拒绝count批次、字据、工具、封闭容器或带子物对象，用尽后不能再交付或使用，不自动补货。旧校园资源通过显式consumable物性迁移接入，不追认之前说“吃了”；《借条》新增的一份真实饮用水属于新初始条件，旧注释不能算旧实体已存在。
- **主动查看容器与表面**：`examine`细节、成功open及已开容器的重复open提示，统一呈现本人此刻实际可见的一级内容，用本人指称而不枚举未知真名。仅显式closed:false或surface:true的可见object有此内容视图；封闭物、不可见房间和私有内容不暴露。“未见物品”不宣称绝对空，glance不扩成完整盘点，也不提前读字。
- **显式物件可供性迁移**：集中入口的`--affordance-repair 配置.json`只用于resume，独立于prose-only呈现更正。全部须匹配当前严格seed、位于已有公开地点且无内容：可新增固定公共object、有限可携空白单页或固定复写垫；可把现有object的accepts单调扩为种子同值，或把固定公共物件缺失的surface设为true。每类有独立严格状态模板，禁止私有祖先和附加属性，before必须匹配，全部先在隔离世界预演。追加独立maintenance与实际可见者的更正感知，spec全文及摘要入provenance；旧事件、会话、marks、位置与排程不改。新增资源是明确改变实验条件，不追认旧世界已有，不自动补货或代做行动。
- **完整检查点的保真性能**：run.json使用紧凑JSON空白格式，其余可读视图不压缩；全部字段与值、会话、私人续接字段及每回合保存频率不减。刷新仍核对原目录所属run_id，原子替换run.json最后提交。
- **重复归属解析的精确缓存**：每回仍完整调用原read_ownership_text；只有与同一路径、同一run_id上次成功写出的全文相同，才省略JSON解析。外部改动（包括相同size/mtime）、坏正文或身份改变仍完整解析并拒绝异常。缓存只在四件提交成功后更新，不进payload/检查点，不跳读取权限失败或改变恢复流程；代价是一份当前完整文本常驻内存，不是无限历史缓存。
- **Windows写盘故障边界**：短暂PermissionError有界重试；预算耗尽立即停止Provider，在唯一recovery目录保存同一逻辑运行的完整四件与`artifact_failed`状态，并保留临时件和摘要。所有权检查读锁失败也不覆盖未知原目录。恢复件再次写失败仍保留现有证据，不清理唯一副本。监控使用`stories.artifact_io.read_snapshot_text`短时读取，避免普通长持有文件句柄阻止原子替换；恢复完整证据后从最新完整检查点续，不凭散落的单条工具结果伪造会话。
- **离线阅读入口**：`python3 scripts/story_reader.py 已封存目录/run.json --output 独立目录 --title 故事书名与处境`生成无网络依赖的index.html。输入必须是模型局（一局一个子目录）`unpack`出来的封存`run.json`：克隆里没有`stories/*/runs/**`，要从入 git 的工件还原，两条命令（在 `契约失效时请勿喂猫/v5` 下，`zstd` 先入`PATH`）：
  ```
  python3 scripts/pack_trajectory.py unpack runs/<story>-<路>.jsonl.zst <临时目录>
  python3 scripts/story_reader.py <临时目录>/run.json --output <runs 外的目录> --title 书名与处境
  ```
  **喂错输入不再撞解码错误**：直接拿`.jsonl.zst`（zstd/gzip/xz/bzip2/zip 魔数）或散文`.md`/`.txt` 当输入，阅读器抛一条带说明的`ValueError`（消息含`unpack`与扩展名或压缩格式，提示先`unpack`再读`run.json`），不再落到`UnicodeDecodeError`/`JSONDecodeError`上——那两个都是`ValueError`子类，单看`assertRaises(ValueError)`会绿在解码失败上。**脚本局（`runs/<story>-<a|b|c|d|e>.jsonl.zst`）没有`run.json`**，`unpack`出来的是`{events, summary}`，本阅读器不吃，它只接受封存检查点；那几条路要读就用`unpack`出的`<路>.md`，那是完整的散文轨迹。指向旧`D:/vibe/diagnostics/readers/*.html`的链接是机器外产物，克隆里不存在。可重复加`--bookmark "片段名字=YYYY-MM-DD HH:MM"`定位范围内第一条不早于该时的真实记录，跳转清除冲突筛选，不能新增对白或上下文。输出须在runs之外且不覆写已有HTML，拒绝running检查点；可按角色、日期、类型和原词筛选、切换全部重复记录，展开本人动态上下文与工具结果。仅投影可观察白名单，不嵌完整sessions/system或私有推理；失败发言和整批拒绝不当成对白，原话不作事实认证。它是阅读与定位器，完整保留会话及工具表仍查context.md，不替代四件无损证据。
- **私人选择局部诊断**：`scripts/run_courtyard_pilot.py`复用共享回路，仅改变初始实验条件，不计第八世界。当前沿用主线内网模型。加 `--detail` 只给陈默具体的漏雨经历，续跑必须沿用同一条件。[短篇选读与运行方法](短篇创作.md)。首次每人至多12次，18:30观察界限；`--resume 已封存run.json --turns 24 --until 1140`最多累计24次、观察不晚于19:00。续跑须同一试点seed正文/hash及演员顺序，原四件与pack一致、完整检查点可恢复且从原种子重放一致；所有正常门及额外种子门照常先过。预算与停顿不伪装自然结局，未知过去不在续跑时补写。
- **历史场外证据定位诊断（依赖旧模型，当前停用）**：`python scripts/diagnose_evidence.py 已封存run.json --step 回合号`先过四门，再克隆该回合原请求、工具表和参数，只追加固定的证据定位问题。仅允许DeepSeek Flash及none/low；调用前落盘预注册、来源与请求摘要，最多一次decide（保留既有有界transport重试），不按答案重抽。独立唯一四件明确标为outside_story_diagnostic，事件为空，无世界提交或检查点；失败也保存，写盘中断走完整私有payload恢复。可读视图不展示隐藏推理。能定位证据不等于原话蓄意撒谎，亦不证明修复后的故事行为；原请求没有的精确时刻不得作为预设答案补入。
- **物理接触与地点区划**：看得见允许观察，物理操作要求目标同处；收押的登记本及交班的记录、接班人也须实际可接触，书写工具须直接在本人手里。门只可从该房间内侧或直接parent外侧操作；直接父子地点才相邻，跨层须逐段移动，不以可见祖先代替门口。房门封闭、私有来源及在飞动作仍按原前提复核。旧事件重放保持原原子效果，不把旧时接受的跨处操作追认为健康物理。
- **脚本区间与终局失败**：有排程的脚本runner与模型runner一样，在动作期间按原时刻处理world并完整保留items，context取动作开始，回执取实际完成/中断时刻。required模式已收到无工具响应仍是terminal readiness失败，但不重抽已付文字；完整私有响应、可见原文与已知usage留在失败证据。非重试HTTP、已收协议失败和真正耗尽分别记原因，未知用量不造零；low/auto的已付parse拒绝仍可继续下一回合。
- **既述公共布景的前向补全**：`add_empty_container`仅允许配置种子中已登记、旧场景散文已提名的固定空闭柜；`add_public_excerpt`仅允许把原世界、原种子与配置种子共同支持的公开印刷原文逐字摘录成固定公告。先以最早记录的seed_text/hash重放完整旧日志，核每步digest及完整世界快照，不能以新配置冒充旧初值。两操作只创建登记物件并留下人可审的maintenance，不注入人物记忆、知识、台词或唤醒；后续仍靠正常glance/read。原有迁移操作的通知语义不变。当前校园修复清单为`stories/s7_campus_12d/public_fixture_repair.json`，原失败不追认。
- **被打断**不是"没成"：动作在飞时前提被抽走（期限到了、门关了、东西没了），回执 `interrupted=true`，账本落一条 `kind="interrupted"` 的事件；本人知道没做完，在场的人只看见动作停在半路。
- **世界终点**由排程的 `stops` 效果表达：给世界打上 `stopped` 旗标，并让在场的人听到"终点站到了，司机熄了火"这一句；`advance_idle` 见到旗标就停。结局文字由故事从世界事实拼出，不由引擎分配目标。

## CONFIRMED

- **种子拒绝被忽略的字段**：顶层、实体及 `schedule.effect` 均有白名单，排程的 `actor/say/do` 加载即拒绝；不能把人物决定藏在机构排程里。

## INFERRED

- **四件工件按文件名判角色**（我读 `pack_trajectory.py` 的 `role_of` 得到的推论）：`context.md`/`*.context.md` → context，`events.jsonl`/`*.events.json` → events，`run.json`/`*.json` → run，其余 → transcript。所以一局里如果多放一个别的 `.json`，它会被当成 run 件打包；命名本身就是契约的一部分。
- **脚本局与模型局的四件不是同一种目录形状**（推的）：脚本局平铺在 `runs/` 里以路名为前缀，模型局一局一个子目录。打包器把两者都归成"一个 unit"，因此"路"这个名字对脚本局是前缀、对模型局是目录名。
