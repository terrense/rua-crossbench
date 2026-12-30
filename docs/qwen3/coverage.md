# 按任务查看本地评测

这份记录按策略提交、任务和初态分开统计。所有实验使用本地 Qwen3-1.7B-Q8_0，均未提交官方排名。页面只收录已经导出并能复查模型调用和原生判分的回执。未运行、仿真阻塞和工具不兼容不计作策略失败。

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
