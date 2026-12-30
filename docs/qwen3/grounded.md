# 本地全目录评测与复测记录

## 3ba9b6b 首批快照

此表冻结同一个策略版本最先完成的六个开发回合，使用本地 Qwen3-1.7B-Q8_0。每个分数都可回查单局证据。其余条件没有纳入这张表。

| 环境 | 已计分结果 | 条件 |
|---|---|---|
| LIBERO | [1/1](grounded/full30-0.json) | Spatial 任务 0，初态 0 |
| robosuite | [1/1](grounded/suite30-0.json) | Lift 种子 0 |
| RUABench | [0/100](grounded/p30-01-0-0.json) | 单臂 Panda，C-TR-01，warehouse 种子 0，离线 |
| RoboCasa365 | 0/2 | [烤箱温度](grounded/casa30-0.json)、[水温](grounded/casa30-1.json) |
| RoboDojo | [0/1](grounded/dojo30-pilot.json) | X5 单臂试跑，布局 0，原生分数 0 |
| RoboTwin | 未计分 | 渲染与规划环境未就绪 |

两个成功样本此前已经通过，未证明新版本在完整套件上取得增益。RoboDojo 的夹距来自视觉估计。没有官方排名或跨环境平均分。

## 同条件对照

各版均使用本地 Qwen3-1.7B-Q8_0、同一视觉模型、原生环境和外部评测器。LIBERO 每局最多 8 轮高层决策、600 步控制，固定任务顺序、初态编号和种子。记录中的提交标识对应实际运行的快照。

| 策略 | 测试条件 | 原生结果 | 控制步 | 本地推理请求 |
|---|---|---|---:|---:|
| [d99667e](https://github.com/terrense/ros2-multimodal-robot-collab/tree/d99667e84acadab1b7795978f85e491ee5519091) | LIBERO Spatial 0，初态 0 | [失败](grounded/full31-0.json) | 201 | 18 |
| [3dd894d](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3dd894d9f85f0cf72a3bbc4bb7467105ebc699d8) | LIBERO Spatial 0，初态 0 | [成功](grounded/full25-0.json) | 150 | 5 |
| 3dd894d | robosuite 1.4 Lift，种子 0 | [成功](grounded/suite25-0.json) | 54 | 3 |
| [ce18a9d](https://github.com/terrense/ros2-multimodal-robot-collab/tree/ce18a9db77d78b4439e7216dc8a01d6862131979) | LIBERO Spatial 0，初态 0 | [成功](grounded/full26-0.json) | 150 | 5 |

第一版把启动时的半开夹爪当作可以放置的信号。第一次接近接收面在 31 步后受阻。后续抓取曾把末端抬到 226 mm，横移 11 步后夹距由 7 mm 降到 4 mm，驱动报告失去夹持。第二版要求先有抓取或视觉持物证据，并按实测速度限制薄物体横向加速。第二版直接抓取、放置，第 150 步原生完成信号为真。

这是一次回归修复。[更早的版本](spatial.md)也通过过这个初态。两处修改一同部署，不能分离各自的因果效应。本次成功的两次选择均已有对应菜单动作，仍不能证明新增抓点带来了成功率增益。其余初态和任务继续单独计分。起始画面、移动轨迹回放、环境重置和连通性测试均不进入成功率分母。

## 移动目标回放

使用 11 段公开 RGB-D 轨迹，每 10 个控制 tick 采样一次。在 96 个原始匹配之外，另有两处漏检存在指槽障碍，系统拒绝两次重获。在另外 456 个附加遮挡样本中，原探测器丢失 404 次，二次匹配恢复 163 次。恢复位置与未遮挡探测中心的最大距离为 3.988 mm。这个比较没有真实物体位姿标注。复查命令为 `python -m agent_harness.scripts.replay_public_contacts CAPTURE_DIRECTORY`。

## 目录与预算

| 评测环境 | 范围 | 计分边界 |
|---|---|---|
| LIBERO | Spatial、Object、Goal、10、90 共 130 项，逐项核对 50 个原生初态，共 6,500 局 | 不重复计算合并套件。环境的完成标志和最后一条控制记录必须一致。 |
| RUABench | [原生目录](https://ruabench.github.io/docs/evaluation-protocol.html)共 73 项。单臂 Panda 夹爪 42 项，三场景各 5 个本地种子，共 630 个离线条件 | 双臂及灵巧手的 31 项不进入 Panda 分母。本地种子未认证为官方封存布局。按原生里程碑计分，另报完成状态。 |
| robosuite 1.4 | 14 个单臂环境，种子 0 至 49 | 13 个适配平行夹爪，Wipe 的 50 项标记为工具不兼容。多物体环境按原生成功判据判分，部分奖励单列。 |
| RoboCasa365 | 365 项，两个场景分布，每项 50 个种子，共 36,500 局 | 317 个任务沿用登记预算。48 项缺少登记预算，单列 750 步开发上限。需要移动底盘的任务另分组。 |
| RoboTwin、RoboDojo | 双臂接口和相机诊断、RoboDojo 单臂试跑 | 只接通相机或模型服务时，不计任务分。 |

表中为目录规模。各环境的控制能力和指标不同，不把不同套件合并为一个成功率。只有原生运行完成、控制轨迹完整且模型请求能核对的局才计分。基础设施错误、接口不兼容、待跑、有效失败分别记录。

## 复现

将冻结的 CrossBench 与 RUA 加入对应仿真环境的 Python 路径，配置本地 `RUA_MODEL_URL`、`RUA_MODEL_NAME`、`RUA_CLIP_DIR`。使用独立目录隔离版本和模型，首次执行前检查提交与工作树。命令中的 RUA 和 DRIVER 取实际快照提交。LIBERO 和 robosuite 用 8 轮决策，RoboCasa365 用 6 轮，Panda 用 14 轮。使用不同的仿真环境分别运行。

```sh
python -m bench.live.libero_sweep --directory "$OUT/libero" --revision "$RUA" --driver-revision "$DRIVER"
python -m bench.live.suite_sweep --verify-native --seeds $(seq 0 49) --horizon 1000 --directory "$OUT/suite" --revision "$RUA" --driver-revision "$DRIVER"
python -m bench.live.robocasa365.sweep --task-set all --splits pretrain target --samples 50 --sample-seed 0 --fallback-horizon 750 --directory "$OUT/casa" --revision "$RUA" --driver-revision "$DRIVER"
```

三种入口均可用 `--plan-only` 检查目录，`--limit N` 限制本批新增进程数，`--resume` 续跑同一计划。只有显式指定 `--retry-errors` 才重新执行未计分异常。每个目录保存 `plan.json`、`episodes.jsonl` 和批次结束后的 `coverage.json`。冻结配置变化后另建目录。保留失败记录，禁止用不同版本补齐同一分母。

RUABench 使用 [原生执行说明](../../bench/live/ruabench/README.md)。小规模历史子集继续可用。全量资源通过 `python -m bench.live.ruabench.catalog_assets LOCAL_GIT_OBJECTS ASSET_ROOT` 从固定数据提交的 Git 对象库解析公开文件和 LFS 指针，按完整清单逐文件核验。仿真许可仅由已获授权的子进程设置。

## 首批未完成任务

`d99667e` 在五个不同套件各取任务 0、初态 0 的开发批次为 0/5。除了上文列出的 Spatial，另四局均耗尽 8 次决策。[Object](grounded/full31-1.json) 在 350 步内完成两次抓放动作，未满足原生终止条件。[Goal](grounded/full31-2.json) 在 194 步中出现空闭、受阻及闭合未确认。[LIBERO-10](grounded/full31-3.json) 运行 461 步，[LIBERO-90](grounded/full31-4.json) 运行 96 步。单纯增加抬升次数不能解决完整任务。

`3dd894d` 的 [RoboCasa365 首局](grounded/casa25-0.json) 在 pretrain 分布使用种子 1654615998。调整烤箱温度任务在 163 步后失败。6 轮中出现三次抓取受阻，五次参数拒绝和一次回退。当前接口可以请求平移与抓取角度，对保持接触后的任意轴转动支持不足。该局没有进入有效的旋钮操作阶段，尚不能将失败单独归因于旋转能力。

双臂平台的原生环境检查另行记录。RoboDojo 在双 X5 场景完成重置、服务握手和三路相机采集。RoboTwin 加载了 ALOHA，关闭 OIDN 后可在 Windows 采集双腕图，原始降噪路径仍报错。两个 [XPolicyLab 适配器](../../bench/live/xpolicy/README.md) 目前只控制显式选择的一侧，另一侧保持。最初的连通性检查没有计分。后续 RoboDojo 单臂试跑另列，不能视为通过双臂评测。

## 核对运行进度

运行 `python tools/sweep_status.py RUN_DIRECTORY [RUN_DIRECTORY ...]` 读取已写入的完整记录。工具只读计划与回执，分开列出已计分局、有效失败、跳过原因与待跑数量。正在写入的半行不会被计入分母。遇到重复、跨计划或与冻结条件不符的回执会报错。该工具不替代原生评分器。

## 转腕与抬升反馈

[ce18a9d](https://github.com/terrense/ros2-multimodal-robot-collab/tree/ce18a9db77d78b4439e7216dc8a01d6862131979) 加入受限的原地转腕和按工具类型收紧的参数重试。[Spatial 复测](grounded/full26-0.json)和 [3dd894d](grounded/full25-0.json) 同在第 150 步完成，控制流的 SHA-256 相同。两局都没有请求转腕。这个对照只能检查已有动作的回归，不能证明已学会操作旋钮。

[25ae1c6](https://github.com/terrense/ros2-multimodal-robot-collab/tree/25ae1c62f392a65e554e43d17bfa63b15adafe11) 在抬升中观察最近三次夹距。若夹距快速收窄，暂时停止手臂运动，保持闭夹命令，稳定后分两步恢复。夹空、受阻、超时检查照常生效。公共记录保留首次制动的高度及夹距、制动步数和最终状态。仅靠夹距不能确认物体身份，注入传感器序列的单元测试不计入成功率。

## 双臂评测范围

RoboDojo 的 X5 原生配置有 54 项，每项 3 个种子。90 组各 50 局，72 组各 25 局，共 6,300 局。布局文件数不等于回合数。单局试跑与原生批次分开，未完成的资产、缺少控制记录和原生异常都不得计分。当前适配器只能主动控制一侧，夹距依赖腕部 RGB 估算。

## RUABench 本地离线计分

[3dd894d 的原生回执](grounded/p25-01-0-0.json)对应 C-TR-01、warehouse、种子 0。原生评测器在 160 秒仿真时限结束后判定失败，汇总复核得分 **0/100**。目标拦截未达标。此版本有 1 个有效条件，另外 629 个没有结果。没有计算总体平均分。

这局运行 14 轮决策、306 步控制和 48 次本地推理。3 次抓取尝试中，第一次闭夹后丢失夹持信号，第二次在横移途中受阻，第三次横移超时。第一抓开始抬升时末端高度 24 mm，夹距 34 mm。升至 48 mm 时夹距 36 mm，随后五个读数依次为 31、25、16、7、2 mm，最终高度 76 mm。无法仅从这些读数确定是否曾抓住目标包裹。

7 轮使用了动作比较，其中 3 次执行菜单外平移，3 次抓取均来自已有候选。另 7 轮退回菜单。19 次参数拒绝中，15 次不满足平移长度或零转角约束，4 次为不接受偏移的工具提供了非零值。参数拒绝数按模型调用统计，每轮可能出现多次。后续的参数重试和夹距制动尚未在这一条件上证明提分。

## 制动版匹配复测

| 策略 | 条件 | 结果 | 控制步 | 推理请求 |
|---|---|---|---:|---:|
| [25ae1c6](https://github.com/terrense/ros2-multimodal-robot-collab/tree/25ae1c62f392a65e554e43d17bfa63b15adafe11) | robosuite 1.4 Lift，种子 0 | [成功](grounded/suite27-0.json) | 54 | 3 |
| 25ae1c6 | LIBERO Spatial 0，初态 0 | [成功](grounded/full27-0.json) | 150 | 5 |

两局与各自的 3dd894d 对照具有相同的控制序列哈希，都未触发制动。结果支持已通过样本没有退化。评估制动是否有效还需要在同一版本下完成发生夹距骤缩的场景和未筛选的初态。

## 受阻恢复与跨环境回归

[25ae1c6 的 RoboCasa365 复测](grounded/casa27-0.json)使用与首局相同的任务、分布和种子。197 步后仍未满足原生成功条件。首次下探受阻，接下来两次横移受阻、一次横移超时。6 轮决策中没有转腕命令。增加动作类型没有直接解决接近障碍的问题。

[6dc164d](https://github.com/terrense/ros2-multimodal-robot-collab/tree/6dc164d8e69c250fd6377c8c06e4d6e91b63f664) 对平移受阻和夹取失败使用不同的恢复条件。若公开读数显示上次抓取在横移阶段受阻、末端净位移不超过 5 mm、水平残差至少 20 mm 且夹爪仍然张开，则在下一轮跳过距失败接近点 12 mm 内的同路径抓取，向模型提供水平受阻位置。存在运动跟踪、夹持变化或持物证据时不应用这项规则。[robosuite Lift](grounded/suite28-0.json) 的种子 0 仍在 54 步通过。

可用 `python -B tools/check_grounded.py` 复核本页逐局记录的内部一致性。它检查提交和哈希格式、推理模型、预算消耗、控制回执与原生终止状态。原生成功可能发生在技能执行中，允许最后一个动作尚未写回完成回执。工具不重跑环境、不验证外部源文件的字节内容，也不合并各局成绩。

## RoboDojo 单臂试跑

对接原生 X5 评测器。两局均选 `align_blocks`，种子和布局编号均为 0。每局只主动驱动左臂，另一侧保持。动作通过 WebSocket 发送，分别核对策略侧命令计数和环境侧已应用动作。夹距由腕部 RGB 估算，未使用关节实测值。这些单局试跑不进入 6,300 局原生批次的分母。

| 策略 | 原生分数 | 实际控制步 | 推理请求 | 抓取尝试 |
|---|---:|---:|---:|---|
| [25ae1c6](grounded/dojo27-pilot.json) | 0 | 53 | 13 | 6 次，均在横移阶段受阻 |
| [6dc164d](grounded/dojo28-pilot.json) | 0 | 53 | 13 | 6 次，均在横移阶段受阻 |

两局的首帧分别检出 2 和 1 个区域。相同任务与布局不保证相同的视觉输入。第一轮之后末端都停在相同的测量位置，后续横移水平残差约为 197 mm。第二局每帧的手部重叠信号均为真，估计夹距为 89 mm，这个冲突使第一次恢复改动未能阻止重复操作。

[c47670e](https://github.com/terrense/ros2-multimodal-robot-collab/tree/c47670eebe77c82aaa05f93559f57bd0e018ac04) 允许在夹爪张开时独立判断横移停滞。以第 2 至第 5 次动作的结束位置、下一帧的夹距和上一段末端位置为输入，两个旧记录各有 4 个可复查时刻。仅回放判定函数时，旧版共触发 0/8，新版 8/8。相邻时刻相关，这组对照只能验证规则触发。

## 五套首局的配对复测

固定每个套件的任务编号 0、初态编号 0、同一模型、驱动和预算。每个版本各 5 局。方括号链接对应原生记录，数字是实际控制步数。

| 套件 | d99667e | 6dc164d | 6dc164d 的关键记录 |
|---|---|---|---|
| Spatial | [失败，201](grounded/full31-0.json) | [成功，150](grounded/full28-0.json) | 原生任务完成，控制哈希与 3dd894d 相同 |
| Object | [失败，350](grounded/full31-1.json) | [失败，427](grounded/full28-1.json) | 首次抓放动作完成，任务未完成，随后出现受阻和夹空 |
| Goal | [失败，194](grounded/full31-2.json) | [失败，333](grounded/full28-2.json) | 决策耗尽时最后一个动作是抓取 |
| 10 | [失败，461](grounded/full31-3.json) | [失败，461](grounded/full28-3.json) | 两版的控制哈希相同 |
| 90 | [失败，96](grounded/full31-4.json) | [失败，326](grounded/full28-4.json) | 两次夹空后多次原地闭夹，后续抓放未完成任务 |

初版 0/5，复测 1/5。唯一成功的 Spatial 样本曾在更早的版本中通过。每个套件只选了一个首局，未覆盖的 6,495 局没有成绩。不能将本表的成功比例外推为 LIBERO 全量表现。

## 开爪重叠冲突修正后的闭环结果

[第三次 RoboDojo 试跑](grounded/dojo29-pilot.json)使用 `c47670e`、相同布局与 6 轮决策。环境确认执行 55 步，16 次推理，原生评分 **0**。这次首次观测到一个区域。四次抓取均在横移阶段受阻，两次菜单外平移到达。第 3 和第 5 轮的两个平移分别实际移动约 51 mm 和 54 mm。后一次抓取的水平残差约为 161 mm，此前停在首次受阻位置时约为 197 mm。控制器仍未到达下探阶段。不能把移动到新位置计为成功抓取，也不能从这个单局推断整体提分。

同一版本的 [robosuite Lift](grounded/suite29-0.json) 和 [LIBERO Spatial](grounded/full29-0.json) 各复测原有开发条件一次，分别在第 54 和第 150 步成功，控制哈希均与 `3dd894d` 相同。这两局只用于回归检查。

## 再测 RUABench 移动包裹

[第二份 C-TR-01 回执](grounded/p29-01-0-0.json)来自 `c47670e`。相同的 warehouse 场景、种子 0、14 轮决策和 600 步控制预算，原生复核仍为 **0/100**。两局均在离线开发模式下运行。逐次推理的 token 统计不完整。

| 版本 | 已执行控制步 | 推理请求 | 参数拒绝次数 | 回退菜单轮数 | 原生分 |
|---|---:|---:|---:|---:|---:|
| [3dd894d](grounded/p25-01-0-0.json) | 306 | 48 | 19 | 7 | 0 |
| [c47670e](grounded/p29-01-0-0.json) | 352 | 42 | 13 | 5 | 0 |

两版的首次平移分别为 40 和 100 mm，首抓位置也不同。第二局先出现夹空和下探受阻。第 8 轮开始抬升时夹距 33 mm，末端高度 25 mm。在高度 59 mm、夹距 23 mm 时开始制动。7 步制动后高度 62 mm、夹距 9 mm，抬升被判受阻。第 9 轮重新抬起两步后，夹距降到 2 mm，负载信号消失。制动虽然触发，未能保住夹持。动作轨迹不同，无法估计单独启用制动的因果效应。

[后续控制器 3ba9b6b](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3ba9b6bc7ae15048aa1f1f4d3b015b4bc0ab7d08) 对明确发出零运动指令的制动采样单独计数。每次抬升最多 8 次这样的采样不计入停滞次数，原有夹空、动作预算和总时限检查持续生效。单元测试包含继续收窄、稳定后恢复和长期停住三种情况。以上两次得分均来自这项调整之前。

## 3ba9b6b 的初始回归与夹爪接口复测

[robosuite Lift](grounded/suite30-0.json) 和 [LIBERO Spatial](grounded/full30-0.json) 分别在 54 和 150 步通过。与先前版本一样，两局均为已通过的开发样本。

| 任务 | c47670e，旧适配器 | 3ba9b6b，更新后的适配器 |
|---|---|---|
| AdjustToasterOvenTemperature | [失败，197 步](grounded/casa29-0.json) | [失败，197 步](grounded/casa30-0.json) |
| AdjustWaterTemperature | 首次执行前出现夹爪驱动错误，不计分 | [失败，47 步](grounded/casa30-1.json) |

两次测试均使用 RoboCasa365 的 pretrain 分布和种子 1654615998。第二项的初始夹距约为 41 mm，策略要求等待，旧驱动没有可沿用的二值夹爪命令。新驱动对原生复位附近的夹距进行[有限近似](../../bench/live/robocasa365/README.md#neutral-jaw-at-reset)。第一步等待后夹距为 43 mm，随后模型交替张爪和等待，没有操作水龙头。两项均有原生控制记录，当前版本为 0/2。新旧两次使用的策略与驱动同时变化，无法单独估计驱动对得分的影响。

### RUABench 第三次同条件复测

[3ba9b6b 的 C-TR-01 记录](grounded/p30-01-0-0.json)使用相同本地种子和 14 轮预算。原生复核 **0/100**。共执行 208 步、调用模型 46 次。9 次动作比较中 7 次执行菜单外平移，17 次参数拒绝，5 轮回退。

唯一的抓取从第 12 个控制步开始使用运动估计。第 47 步接近阶段交接时最近测量相距 2 步，完整水平修正为 67 mm。第 59 步发现可见编号冲突，闭夹前终止。其余 13 轮均为移动。这个条件中控制器能够跟踪并拒绝错误编号，策略没有重新找到可用目标。由于没有执行抬升，无法用这一局判定停顿计数修正能否降低掉落率。

### RoboDojo 第四次试跑

[3ba9b6b 的 X5 回执](grounded/dojo30-pilot.json)核对了 16 次模型请求、53 个策略命令和 53 步环境实际动作，原生评分 **0**。4 次抓取、2 次移动均受阻。此次出现了切换接近路线的尝试，未再现上一版两次平移到达。两局都没有执行到抬升，不能把轨迹差异归因于新抬升控制器。

### 尚未覆盖的条件

本记录中的 RoboDojo 均为单臂试跑。RoboTwin 的原生 Windows 渲染路径在相机取图时报错，WSL 中 Vulkan 只枚举出 CPU 设备，运动规划依赖也尚未就绪。关闭降噪得到的诊断画面没有计分。RUABench 还有 31 项不属于单臂 Panda 平行夹爪目录。RoboCasa365 的移动底盘与 robosuite 的专用擦拭工具仍需适配。
