# 按任务查看本地评测

这份记录按策略提交、任务和初态分开统计。所有实验使用本地 Qwen3-1.7B-Q8_0，均未提交官方排名。页面只收录已经导出并能复查模型调用和原生判分的回执。未运行、仿真阻塞和工具不兼容不计作策略失败。

## 3ba9b6b 扩展覆盖

[策略代码](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3ba9b6bc7ae15048aa1f1f4d3b015b4bc0ab7d08)固定，以下均为初态或种子 0。每个链接对应一局。表中的任务数按套件与任务编号去重，不能用这些开发回合估算完整套件的成功率。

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
