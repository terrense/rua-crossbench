# 本地 Qwen3.5-0.8B · 汤罐开发初态

付费队列保持暂停。使用 [本机图文服务](../../tools/localq/README.md)，Windows 原生 llama.cpp CPU、Q4_0 模型与 Q8_0 投影，模型别名 qwen35-local。Docker 下载中断，未使用容器。每次请求仅到回环地址，策略在 WSL 受限客体运行。推理期间仿真暂停。模型只返回动作 ID，没有额外的文字解释。

初试在提案时连续两次输出同一个候选，未执行物理动作。加入互异候选格式后从相同初态重试。以下数据只用于诊断。两组都使用双 RGB、相同几何前端和六种技能，RUA 每步发起两次请求，直接策略一次。提前停止不能换算成榜单成绩。

第一轮使用主库 6db7730 和评测仓库 6e50452。RUA 的清单记录提交前的父版本，两个进程实际加载的源内容摘要完全相同。第一轮 RUA 筛选非负分的备选，部分步骤只剩一个选项，该选择不能归功于模型。修订版取消了这项最终强制选择，改为提案前检查持物和近期失败，并保留多种操作。

## 第一轮 RUA

11 次动作，255 个仿真步。开发上限前未触发官方成功。达到技能目标 2 次，受阻 5 次，步数不足 3 次，越界 1 次。

| 步 | 控制步 | 两个备选 | 选择 | 执行阶段 | 回执 | 末端开度 mm | 推理秒 |
|---:|---|---|---|---|---|---:|---:|
| 1 | 0–37 | grasp_4 / grasp_5 | grasp_4 | descend | blocked | 80 | 28.1 |
| 2 | 37–71 | grasp_2 / grasp_3 | grasp_2 | transit | blocked | 80 | 34.3 |
| 3 | 71–145 | grasp_2 / grasp_3 | grasp_3（筛后唯一） | lift | reached | 62 | 33.4 |
| 4 | 145–164 | grasp_3 / grasp_4 | grasp_3 | transit | blocked | 78 | 31.9 |
| 5 | 164–181 | grasp_4 / grasp_5 | grasp_4 | transit | blocked | 79 | 29.8 |
| 6 | 181–224 | grasp_5 / grasp_4 | grasp_5 | lift | reached | 53 | 33.3 |
| 7 | 224–251 | grasp_4 / grasp_3 | grasp_4 | descend | blocked | 79 | 25.1 |
| 8 | 251–252 | grasp_4 / grasp_2 | grasp_4 | guard | out_of_bounds | 79 | 26.1 |
| 9 | 252–253 | grasp_2 / grasp_3 | grasp_2 | guard | insufficient_budget | 79 | 24.3 |
| 10 | 253–254 | grasp_2 / release_2 | grasp_2 | guard | insufficient_budget | 79 | 24.2 |
| 11 | 254–255 | grasp_2 / grasp_3 | grasp_2 | guard | insufficient_budget | 79 | 37.6 |

## 第一轮直接策略

16 次动作，264 个仿真步。开发上限前未触发官方成功。达到技能目标 3 次，受阻 2 次，步数不足 11 次，越界 0 次。

| 步 | 控制步 | 两个备选 | 选择 | 执行阶段 | 回执 | 末端开度 mm | 推理秒 |
|---:|---|---|---|---|---|---:|---:|
| 1 | 0–58 | — | grasp_2 | lift | reached | 42 | 15.8 |
| 2 | 58–137 | — | grasp_2 | lift | reached | 62 | 17.0 |
| 3 | 137–162 | — | grasp_2 | transit | blocked | 79 | 18.3 |
| 4 | 162–180 | — | grasp_2 | transit | blocked | 79 | 22.6 |
| 5 | 180–228 | — | grasp_2 | lift | reached | 62 | 18.7 |
| 6 | 228–254 | — | grasp_3 | descend | insufficient_budget | 66 | 20.5 |
| 7 | 254–255 | — | grasp_2 | guard | insufficient_budget | 67 | 18.8 |
| 8 | 255–256 | — | grasp_2 | guard | insufficient_budget | 70 | 22.3 |
| 9 | 256–257 | — | grasp_2 | guard | insufficient_budget | 73 | 24.1 |
| 10 | 257–258 | — | grasp_2 | guard | insufficient_budget | 76 | 27.7 |
| 11 | 258–259 | — | grasp_2 | guard | insufficient_budget | 77 | 21.4 |
| 12 | 259–260 | — | grasp_2 | guard | insufficient_budget | 78 | 21.0 |
| 13 | 260–261 | — | grasp_2 | guard | insufficient_budget | 78 | 20.9 |
| 14 | 261–262 | — | grasp_2 | guard | insufficient_budget | 78 | 19.1 |
| 15 | 262–263 | — | grasp_2 | guard | insufficient_budget | 78 | 17.3 |
| 16 | 263–264 | — | grasp_2 | guard | insufficient_budget | 78 | 20.8 |

## 修订版 RUA

3 次动作，145 个仿真步。中途停止，未计分。达到技能目标 3 次，受阻 0 次，步数不足 0 次，越界 0 次。

| 步 | 控制步 | 两个备选 | 选择 | 执行阶段 | 回执 | 末端开度 mm | 推理秒 |
|---:|---|---|---|---|---|---:|---:|
| 1 | 0–58 | grasp_2 / grasp_3 | grasp_2 | lift | reached | 42 | 35.7 |
| 2 | 58–137 | grasp_2 / grasp_3 | grasp_2 | lift | reached | 62 | 37.6 |
| 3 | 137–145 | move_x- / move_x+ | move_x- | move | reached | 62 | 42.3 |

第三步前有持物迹象。修订版限制可能主动丢掉已夹物的再次抓取，模型提出两个相反的平移方向并选择 x 负向。移动后夹爪开度仍为 62 mm。出现系统盘无可用空间的告警，推理进程已停止。三步没有证明模型认对了目标，更没有完成入筐。

![初始](frames/tiny-0.png) ![首次抓取后](frames/tiny-1.png) ![再次抓取后](frames/tiny-2.png) ![移动后](frames/tiny-3.png)

每帧重新生成区域编号。相同编号未必对应同一物体。reached 只表示达到技能的运动和开度门槛。旧版超预算时一条拒绝消耗一个中性控制步。第一轮有 16 次动作或连续 3 次同一失败动作的开发上限，修订版也会在连续 2 次预算不足时提前结束。

使用当前主库分支在新的 D 盘目录运行单局开发测试，需先启动服务并设置 RUA_HOME 与 PYTHONPATH。运行 `python -B -m bench.local_trial runs/postmortem/new-dev --index 0 --policy rua`。直接策略可另选空目录并用 `--policy bare`。此命令不读取云端密钥。

## 复测后的离线修正

首个抓取后夹爪开度 42 mm，抬升 214 mm，腕图像素指标 200，没有达到 240 的持物阈值。第二个抓取位置与初态的番茄酱区域相符，目标汤罐仍在右侧。不能将此段记成目标恢复。

[RUA 后续修订 fe062b6](https://github.com/terrense/ros2-multimodal-robot-collab/commit/fe062b6b36704eff1814a508fa85b6cd19ad8d61)将首个回执标为 uncertain。在这次观测上限制再次抓取，仍可开爪、移动、等待或运输，不把冲突信号写为恢复正例。固定前缀验证通过。此版本未重开模型测试。
