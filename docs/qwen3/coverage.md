# 按任务查看本地评测

这份记录按策略提交、任务和初态分开统计。所有实验使用本地 Qwen3-1.7B-Q8_0，均未提交官方排名。页面只收录已经导出并能复查模型调用和原生判分的回执。未运行、仿真阻塞和工具不兼容不计作策略失败。

## 各版本跑了多少不同任务

下表按套件内的任务编号去重，取下列四个版本的并集。分版本列显示成功局数 / 已判分局数。不同版本的任务不完全相同，不宜据此比较优劣。横线表示没有计分样本。

| 套件 | 已计分任务 / 目录 | 3ba9b6b | f074508 | 4e97cb3 | eef7c29 |
|---|---:|---:|---:|---:| ---: |
| LIBERO | 15 / 130 | 1 / 11 | 0 / 1 | 0 / 4 | — |
| robosuite | 9 / 14 | 2 / 5 | 0 / 1 | 0 / 3 | — |
| RoboCasa365 | 4 / 365 | 0 / 2 | — | 0 / 2 | — |
| RUABench Panda | 2 / 42 | 0 / 1 | — | 0 / 1 | — |
| RoboDojo 单局试跑 | 3 / 54 | 0 / 1 | — | 0 / 1 | 0 / 1 |
| RoboTwin | 0 / 50 | — | — | — | — |

RoboTwin 在后续版本中已有真实控制尝试，尚未得到可复核的完整回合。robosuite 的 Wipe 使用不同工具，50 个条件单列为不兼容。RUABench 另有 31 项使用其他本体。RoboDojo 单局和原生整组结果分开保存。

4e97cb3 在 LIBERO 的 31 次有记录选择中采用了 7 次原菜单外动作，robosuite 为 0 / 21，RoboCasa365 为 2 / 9，RUABench 为 1 / 7，RoboDojo 为 0 / 5。该版本的 11 局均未成功，增加动作选择并未解决接触和保持问题。

## 3ba9b6b 扩展覆盖

[策略代码](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3ba9b6bc7ae15048aa1f1f4d3b015b4bc0ab7d08)固定，LIBERO 用初态 0 或 1，robosuite 用种子 0，RoboCasa365 记录第 0 个抽样条件及其实际种子，其余条件见单局回执。每个链接对应一局。表中的任务数按套件与任务编号去重，不能用这些开发回合估算完整套件的成功率。

| 套件 | 已计分任务 | 成功 | 失败 |
|---|---:|---|---|
| LIBERO Spatial | 2 | [0](grounded/full30-0.json) | [1](grounded/full30-5.json) |
| LIBERO Object | 2 | 无 | [0](grounded/full30-1.json)、[1](grounded/full30-6.json) |
| LIBERO Goal | 1 | 无 | [0](grounded/full30-2.json) |
| LIBERO 10 | 1 | 无 | [0](grounded/full30-3.json) |
| LIBERO 90 | 1 | 无 | [0](grounded/full30-4.json) |
| robosuite | 5 | [Lift](grounded/suite30-0.json)、[Stack](grounded/suite30-51.json) | [Door](grounded/suite30-52.json)、[NutAssembly](grounded/suite30-53.json)、[NutAssemblySingle](grounded/suite30-54.json) |
| RoboCasa365 | 2 | 无 | [烤箱温度](grounded/casa30-0.json)、[水温](grounded/casa30-1.json) |
| RUABench Panda | 1 | 无 | [C-TR-01，warehouse 离线 0/100](grounded/p30-01-0-0.json) |
| RoboDojo X5 试跑 | 1 | 无 | [align_blocks，原生 0 分](grounded/dojo30-pilot.json) |

Stack 在第 99 步达到原生成功条件。夹取成功后搬运和释放均能完成，但 Door 与两种螺母装配仍失败。RoboDojo 试跑使用腕部 RGB 估计夹距，单列为开发诊断。RoboTwin 暂无可核对的计分局。Wipe 要求的工具与当前平行夹爪不兼容，50 个种子均单列。

## 新版本如何安排任务

对已完成或仍在运行的评测目录执行 `python tools/sweep_status.py RUN --save-coverage prior.json`。快照只保存计分过的任务标识。将 `--prior-coverage prior.json` 传给下一版 LIBERO、robosuite 或 RoboCasa365 扫描，三个此前未覆盖任务穿插一个旧任务。任一队列用尽即继续使用另一队列。每个任务取过一次之后才开始下一个初态或分布。

原始任务、种子、初态、预算和判分规则保持不变。快照摘要和新顺序写入冻结计划，恢复时需传入同一快照。任务是否曾成功、奖励、评测器状态都不会传给策略。统计时分开报告已计分任务数、至少成功一次的任务数和单局结果。

完整范围和历史对照见[本地评测记录](grounded.md)。

## 3ba9b6b 后续四项

| 条件 | 原生结果 | 步数 |
|---|---|---:|
| LIBERO Goal 1 | [失败](grounded/full30-7.json) | 464 |
| LIBERO 10 任务 1 | [失败](grounded/full30-8.json) | 434 |
| LIBERO 90 任务 1 | [失败](grounded/full30-9.json) | 160 |
| LIBERO Spatial 2 | [失败](grounded/full30-10.json) | 264 |

合并同版本前一张表，LIBERO 的 11 个不同任务中仅 Spatial 0 成功，robosuite 的 5 个不同任务中 2 个成功。两者均为每项单个初态。成功局此前的覆盖、停止规则和未运行的初态限制了这些结果的解释范围。

## f074508 首次跨环境检验

[策略](https://github.com/terrense/ros2-multimodal-robot-collab/tree/f074508d7e784e694556df4397498b4695c8fcd1)与[调度器](https://github.com/terrense/rua-crossbench/tree/9d8d6dc12fe55253d1d1978f2084b5886251d96d)均按提交冻结。两项都选了此前批次没跑过的任务，不能直接与前一版相减。

| 条件 | 原生结果 | 过程 |
|---|---|---|
| robosuite NutAssemblyRound，种子 0 | [失败，318 步](grounded/arena31-0.json) | 6 次下降受阻，2 次横移受阻。没有完成闭夹。 |
| LIBERO Object 2，初态 0 | [失败，438 步](grounded/spread31-0.json) | 首次空夹，随后完成一次抬升和松爪。原生判据未满足，后五次接近均受阻。 |

两局都预测要搬运物体，均没有请求原地闭夹。不能据此判断原地闭夹的效果。控制器到达抬升目标也不能证明拿对了物体。

## 重复下降的诊断

在三段装配记录里，夹爪多次停在同一高度附近。水平误差较小，垂直方向仍离目标有数十毫米。仅凭位置残差无法确定障碍物的身份。下一版 [4e97cb3](https://github.com/terrense/ros2-multimodal-robot-collab/tree/4e97cb3f06e6d95bedf0b88908d436d603a41dfc) 使用最近六次动作的开放夹距与位姿回执，对重复受阻的路径保留短期记忆。

按已记录的动作逐步回放，只允许使用当时已产生的回执。在 PegsArena 的公开相机与工作面标定下，NutAssembly 的第 8 次、NutAssemblySingle 的第 5 和第 7 次、NutAssemblyRound 的第 8 次提议会被排除。回放没有生成替代轨迹，不能记为任务成功。

## 模型有没有选到菜单外

用 `python tools/grounded_summary.py` 重算已发布的脱敏回执。工具按策略、环境、驱动、权重和协议分组，拒绝同一条件在一组里重复计数。只统计显式记录了 `novel` 的选择。一次闭环决策可能产生多个控制步。

| 策略 | 环境 | 选择了原动作菜单外的动作 | 有记录的选择 |
|---|---|---:|---:|
| 3ba9b6b | LIBERO | 2 | 76 |
| 3ba9b6b | robosuite | 2 | 26 |
| 3ba9b6b | RoboCasa365 | 0 | 10 |
| 3ba9b6b | RUABench | 7 | 9 |
| 3ba9b6b | RoboDojo 单局试跑 | 2 | 6 |
| f074508 | LIBERO | 0 | 8 |
| f074508 | robosuite | 0 | 8 |

菜单外动作包括平移和旋转。一次新动作仍可能未接触目标或未完成控制，因此这张表只描述选择偏好。不同任务上的比例不能替代同条件的成功率比较。

## 全目录核对

在 4e97cb3 的调度前核对中，LIBERO 的 6,500 个条件、robosuite 的 700 个目录条目和 RoboCasa365 的 36,500 个条件在重排前后逐项匹配。三个环境第一轮分别包含 130、14、365 个不同任务编号。robosuite 仍将 Wipe 的 50 个条件计入工具不兼容。RoboCasa365 的样本编号与环境实际种子分别保留。

RoboTwin 通过了全部 50 个任务类和两个分布的配置检查。5 个 cuRobo 扩展在 Windows 上编译及导入成功，左右臂通过 WSL 的 MPLib 计算时间参数。公开相机在 Windows 上使用独立的 Intel OIDN 降噪通路。原生场景 adjust_bottle 的直接种子 0 返回初始物体不稳定。按上游评测入口的种子映射，候选 100000 成功复位并提供三路 RGB。预检没有执行策略，也没有计分。双臂环境中当前策略控制右臂，另一臂保持，夹距来自视觉估计。

## 4e97cb3 扩展到更多任务

| 套件与任务 | 原生结果 | 条件 |
|---|---|---|
| RoboDojo cover_blocks | [0 分，84 步](grounded/dojo32-cover_blocks-0.json) | 单臂开发试跑，种子 0，腕部 RGB 估计开度 |
| RoboCasa365 CheesyBread | [失败，101 步](grounded/kitchen32-0.json) | pretrain，抽样编号 0 |
| RoboCasa365 CloseBlenderLid | [失败，82 步](grounded/kitchen32-1.json) | pretrain，抽样编号 0 |
| RoboTwin adjust_bottle | 未计分 | demo_clean 首次策略调用因无法确认双指开度而拒绝，发出 0 条控制命令 |

RoboTwin 的这次运行保留在未计分栏。复查公开首帧后确认，右腕画面只有一根夹指，头部相机视野不含右手。下一版允许显式启用受限的起始观察动作。启动期的日志须保留缺测状态。看不见手指时不得用夹爪的目标值代替观测。

## 原生时间线和控制失败

[RUABench C-TR-02](grounded/p32-02-0-0.json) 的 warehouse、种子 0、离线运行经原生复核为 0/100。4e97cb3 在仿真第 6.95 秒用完 14 轮决策，共发出 139 个控制步。15 次观察中只有 1 次出现候选区域，没有可抓点。14 次移动都到位，此后环境继续到第 138.9 秒。首次目标进入工作范围的事后测算约为第 26.35 秒。这一时间只用于复盘。新策略在有效深度、空爪和静止高位条件下可以等候，每一帧都消耗控制步，并在看到候选时退出。新配置为 24 轮规划、最多 3,200 个控制步，其中最多 900 步可用于起始观察。各任务原生终止规则仍生效。

| 4e97cb3 的新任务 | 原生结果 | 控制记录 |
|---|---|---|
| [NutAssemblySquare](grounded/arena32-0.json) | 未成功，303 步 | 8 次抓取在移动或下降阶段被阻止 |
| [PickPlace](grounded/arena32-1.json) | 未成功，303 步 | 6 次抓取受阻，2 次移动到位 |
| [PickPlaceSingle](grounded/arena32-2.json) | 未成功，204 步 | 4 次抓取受阻，4 次移动到位 |

三个任务均为 robosuite 的种子 0。PickPlace 的部分下降只差 6–9 mm，但多次停在相近位置。尚不能从误差量单独判定是目标定位偏差、接触阻挡还是控制器跟踪误差。没有把到达预抓位置计为抓取成功。

## 资产和相机验证

RoboDojo 的 11,137 段安装包共 28,109,590,306 字节。对 3,762 个去重文件完成读回哈希检查。安装后核对 6,948 个非布局路径的文件大小和 8,070 个布局的哈希，原生目录识别出 54 项任务、162 组和 6,300 个评测回合。目录验收未运行策略。上游相机架材质引用了一张安装包未附的法线贴图，部分材质仍包含网络引用。

RoboTwin 的以下 3 项均为单局诊断。环境实际执行了控制命令，但都没有完整原生判分，因此成功率栏保持空白。

| 任务与分布 | RUA / 驱动 | 原生执行的命令 | 中断证据 |
|---|---|---:|---|
| adjust_bottle · clean | c3de591 / 9c56790 | 8 | 首次获得双指估计后移动，下一帧夹距缺失 |
| beat_block_hammer · randomized | eef7c29 / fca271d | 9 | 适配器和控制器对静止确认标志的类型处理不一致，移动请求被拒 |
| blocks_ranking_rgb · clean | eef7c29 / b75e73c | 11 | 静止确认成功，模型选出抓取。进入移动段后第二指在头部图像上仅有 24/71 个边界点获得支持，腕部图像也缺少第二指证据 |

最后一局保留了发生拒绝的同一帧。第一指在腕部 RGB 上匹配得分 0.978，第二指在头部 RGB 上的得分为 0.292。驱动没有将上一帧估计或夹爪目标当作当前测量。两种分布的计划包括 100 个单局检查和另外 100 组各 100 回合的原生预算。当前使用 Windows 渲染适配和单活动右臂，尚不能报告双臂成绩。

## LIBERO 的下一组观察

| 子套件和任务号 | 4e97cb3，初态 0 | 抓取或转运阶段 |
|---|---|---|
| [Goal 2](grounded/spread32-0.json) | 未成功，188 步 | 4 次抓取受阻，另有空夹和开度未确认 |
| [10 号套件的 2](grounded/spread32-1.json) | 未成功，349 步 | 2 次抓取受阻，6 次空夹 |
| [90 号套件的 2](grounded/spread32-2.json) | 未成功，346 步 | 首次抬升到位，随后在转运中失去夹持信号 |
| [Object 2](grounded/spread32-3.json) | 未成功，438 步 | 与 [f074508 的同一条件](grounded/spread31-0.json) 分开计数 |

90 号套件第 2 项的首轮闭夹开度为 9 mm，抬升末端为 7 mm。首次转运后只有 5 mm，视觉身份由支持转为不确定。这里可以判定夹持证据消失，单靠开度无法确认是否抓到了正确物体。

## 遮挡后的视觉复核

驱动 08f038e 在恰有一侧指尖缺测时，尝试独立匹配同一活动连杆的近端滑座轮廓。两指分别估计，补测结果还须通过 3 mm 一致性检查。回放 14 个公开画面时，已有 5 个测量不变，8 个仍拒绝，前述缺测帧恢复为 89.34 mm。错位、翻转、空白等 50 个合成对照均被拒绝。没有独立夹距真值。这是离线诊断，不能用于修改已中断的原生结果。

## 随机化条件复测

使用 eef7c29 / 08f038e 在另一项任务 blocks_ranking_size（randomized）复测。官方可行性检查跳过了不稳定的初始种子。控制器在第 10 个控制步完成静止确认，随后规划器请求一次 40 mm 移动。环境应用第 11 个命令后，视觉证据再次不足，原生评测中断，仍未计分。离线恢复单帧没有解决连续控制中的遮挡。至此共尝试了 4 个不同的 RoboTwin 任务。

## 完整资产安装后的 RoboDojo 复测

[第三个任务 arrange_largest_number](grounded/dojo35-arrange_largest_number-0.json) 使用 eef7c29 / fca271d，种子 0，单活动左臂。原生记录显示 145 个控制步、6 次决策，最终 0 分。前两次抬升均为空夹，另一次移动受阻。第 5 次决策抬升到位，腕部 RGB 估计夹距为 51 mm。第 6 次决策在转运第 11 步被阻止，横向还差 286 mm，夹距估计最低为 50 mm，没有发出松夹。夹距变化很小，证据不足以把这次失败归因为掉落。

## 移动遮挡与任务覆盖复测

下表新增的是互不相同的任务。前三行可复核本地原生判分，后两行只记录可核对的控制，均未参加官方排名。RUA 为 246e5ae 或 458cb3e，驱动分别为 720138a 和 1c32c46。上述旧四版统计不含本节。

| 任务 | 版本 | 实际控制步数 | 本地判分 | 主要观察 |
|---|---|---:|---|---|
| [LIBERO Spatial 3](grounded/spread38-0.json) | 246e5ae | 233 | 失败 | 首抓到位误差为 3、1、0 mm，闭夹仅剩 3 mm。另有四次在抓前平移受阻 |
| [robosuite PickPlaceMilk](grounded/arena38-0.json) | 246e5ae | 75 | 失败 | 八次决策均无候选区域，八次移动未发生抓取 |
| [RoboCasa365 CloseCabinet](grounded/kitchen38-0.json) | 246e5ae | 60 | 失败 | 首帧有两个区域，随后五次决策均无区域 |
| [RoboTwin click_alarmclock，clean](diagnostics/twin38-click_alarmclock-demo_clean.json) | 246e5ae | 39 | 中断 | 初始定位 10 步，4 段遮挡中 3 段确认恢复，17 步用于恢复。未服从左臂要求，使用了右臂 |
| [RoboTwin click_bell，randomized](diagnostics/twin39-click_bell-demo_randomized.json) | 458cb3e | 35 | 中断 | 使用指定左臂，首帧得到两个区域。3 段遮挡中 2 段确认恢复，14 步用于恢复 |

截至上述结果，LIBERO、robosuite 和 RoboCasa365 已判分任务分别为 16、10 和 5 项。RoboTwin 已尝试 6 种任务，尚无完整得分。两个 RoboTwin 试跑任务、随机化和版本不同，不能据控制步数或观测恢复次数推断成功率变化。诊断文件按活动侧核对控制与会话日志，保留缺测和原始日志的 SHA-256。夹距仅为公开 RGB 估计，没有独立实测真值。

第二轮把完整相机视场和投影标定一同传给控制器。此前被裁切或放大至超过筛选上限的主体在 10 张相同输入中从 0 张检出变成 10 张检出，但其中 3 张也出现了手指候选。两轮末段均出现 7 步未重获稳定夹距的情况，控制器拒绝继续。视觉反馈仍有缺口。

RUABench 的 W-U15 在渲染首帧超过 300 秒时退出，仿真时间为零。它没有参与 RUA 成功率计算。新驱动采用原生批量采集器的 900 秒首帧等待设置，后续仿真时限、动作预算和计分器均保持原样。

## 选臂与遮挡后的动作

[RoboDojo 的第 4 个不同任务](grounded/dojo39-arrange_largest_number_random-0.json) 在种子 0 实际执行 55 步，原生结果为失败。两侧开度都允许选臂，首帧有 11 个可用区域，但主体未确定，因此保留了左臂。第一对决策都尝试到了工作区正 Y 方向 299 mm 的同一地点，均停在负 Y 方向 119 mm 处。六次决策全部受阻。下一版将两臂基座到每个候选的距离差提供给模型，在目标未确定时优先考虑较近区域。未改变得分判据。

复核 robosuite 的 4 份公开复位画面后，新的中性色检测使 PickPlaceMilk 候选区域数由 0 变为 1，PickPlace 由 2 变为 3，另两项维持 4 和 1。这是同帧感知检查，没有重新计分。RoboTwin 的后续修订同时使用活动连杆完整外轮廓、边缘方向和跨相机证据，并拦截先前在相近位姿上引起遮挡的抓取角度。
