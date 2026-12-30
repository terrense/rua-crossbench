# RUA CrossBench

[按不同任务查看进度和逐局证据](docs/qwen3/coverage.md) · [覆盖范围与预算](docs/qwen3/grounded.md#目录与预算)

[本地全目录计划、原生判分与复测记录](docs/qwen3/grounded.md)

[第 38–40 轮实测与失败分析](docs/qwen3/coverage.md#放置指令与低位受阻)新增 12 个有原生判分的回合，均未成功。RoboTwin [同条件复测](docs/qwen3/coverage.md#robotwin-同配置移动复测)中，夹距缺测由 35 步中的 12 步降至 48 步中的 2 步。两次运行都中断，未计分。所有记录均为本地开发实验。

[早期同版本快照](docs/qwen3/grounded.md#3ba9b6b-首批快照)使用 RUA `3ba9b6b` 和本地 Qwen3-1.7B。LIBERO Spatial 和 robosuite Lift 各通过一个旧样本。RUABench C-TR-01 离线 0/100，RoboCasa365 两局均失败，RoboDojo 单臂试跑失败，RoboTwin 尚未计分。当前只报告已复核的开发回合。

[五套 LIBERO 首局对照](docs/qwen3/grounded.md#五套首局的配对复测)中，`d99667e` 为 0/5，`6dc164d` 为 1/5，仅 Spatial 通过。每套只有一局，不能估计全量成功率。[RoboDojo 单臂试跑](docs/qwen3/grounded.md#robodojo-单臂试跑)中，`c47670e` 两次执行菜单外平移并到达，四次抓取仍在横移阶段受阻，原生得分为 0。

本地 Qwen3-1.7B 复测中，RUA `25ae1c6` 通过了 [robosuite Lift](docs/qwen3/grounded/suite27-0.json) 和 [LIBERO Spatial 任务 0](docs/qwen3/grounded/full27-0.json) 的原有样本，两局均未触发新制动。此前版本 `3dd894d` 的 [RUABench C-TR-01](docs/qwen3/grounded/p25-01-0-0.json) 得分为 0/100，[RoboCasa365 首局](docs/qwen3/grounded/casa25-0.json) 失败。各版本和套件分开统计，均未提交官方排名。

[LIBERO Spatial 全部 10 项与失败分解](docs/qwen3/spatial.md)

本地 Qwen3-1.7B 跑完 LIBERO Spatial 全部 10 个任务。每项固定同一初态，两版均为 1/10，仅任务 0 通过。两轮共 20 局，均已单独回放核验。新版提出 9 个菜单外抓点，7 个进入最终比较，0 个被执行。[逐项对照与接触证据](docs/qwen3/spatial.md#paired-retest)另列 4 局针对失败的诊断，不计入这两轮。

[RUABench 移动抓取](docs/qwen3/spatial.md#moving-object-check-on-ruabench)在 6 次决策内完成跟随和抬升，但抓到的可见编号与指令不符，0/100。[另三局 14 次决策的复测](docs/qwen3/spatial.md#extending-only-the-decision-limit)也均为 0/100，其中一版连续三次在闭夹前拦截编号冲突。最终版 [robosuite Lift](docs/qwen3/episodes/suite24.json) 第 54 步通过，[RoboCasa365](docs/qwen3/episodes/casa02.json) 未通过。所有结果均为本地开发测试。

[Qwen3-1.7B 本地复测](docs/qwen3/README.md) · [抓取复测与失败分析](docs/qwen3/retest.md) · [逐局结果](docs/qwen3/episodes.csv) · [抬升与物体位移核验](docs/qwen3/lift-audit.json)

较早一轮使用本地 Qwen3-1.7B。RUA `1bddfbc` 在 LIBERO Spatial 的 3 个条件中通过 2 个，均为任务 0 的不同初态。任务 1 搬运时未能到达放置点。robosuite Lift 在第 54 步成功。RUABench 仍为 0/100，[RoboCasa365 首局](docs/qwen3/episodes/casa01.json) 也未通过。各环境使用的提交、决策预算和原生结果见[配对记录](docs/qwen3/retest.md)。这些是本地开发样本，未提交官方排名。

[早期完整 RUA 跨环境复测](docs/live-rua/README.md) · [逐局记录](docs/live-rua/episodes.csv) · [复现协议](docs/live-rua/PROTOCOL.md) · [夹持曲线](docs/live-rua/lift-profile.svg)

早期配置 [RUA 3ee5e7d](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3ee5e7dbab4ef4533730c73c7c00a4c394740264) 的本地开发样本中，RUABench C-TR-01 离线得分为 0/100，LIBERO Spatial 通过 0/2，robosuite Lift 通过 2/2。抬升高度达标后仍可能失去夹持，未提交官方成绩。

## 2026-12-29 · 本地 Qwen 与 RUA 的 32 局配对消融

[实验日志与失败分析](docs/ablate32-full/README.md) · [逐局结果](docs/ablate32-full/cases.csv) · [四组回放](docs/ablate32-full/index.html) · [录像目录](docs/ablate32-full/videos) · [RUA 实测提交](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3c827acc077f67e060825838532bc37d7b0e5ef7)

在 LIBERO 汤罐与黑碗两个任务的新初态 10、31 上，直连 0/8，完整 RUA、关闭恢复记忆、关闭反事实各 1/8。仅汤罐 31 正常局通过，16 个受扰回合均未恢复成功。使用原生判定和本地步数限制，未提交排行榜。不同批次的协议、初态和版本必须分开读。

克隆后在浏览器打开 `docs/ablate32-full/index.html`，保留同目录下的输入图和视频。用 `python -I -B tools/check_ablate_archive.py` 离线检查证据，不需要模型、GPU 或仿真器。台式机继续开发前请读 [交接说明](docs/desktop-handoff.md)。

## 历史实验 · 动作与感知复核 · 本地 CPU

[完整报告](docs/recheck-report.md) · [LIBERO 放置修复四局](docs/release-object/index.html) · [修复前的四局](docs/recheck-object/index.html) · [Lift 四局](docs/recheck-lift/index.html) · [逐轮 CSV](docs/release-object/steps.csv)

同一初态下分别运行正常和首次闭爪受扰。LIBERO 的这组直连 0/2、RUA 2/2。Lift 的对照双方均为 2/2。两项实验使用不同 RUA 提交，均为调试样例，不能用来估计全量成绩。模型推理期间物理暂停。报告区分已实测的控制器、后续的离线修正、基准判定和协议测试。

## 早期 CPU 对照

[汤罐对照报告](docs/cpu-single/README.md) · [离线双视频复盘页](docs/cpu-single/index.html) · [逐轮记录](docs/cpu-single/steps.csv) · [实际运行入口](bench/paired_local.py)

参评对象是独立 RUA 主库中锁定的本地策略以及同模型直连基线。CrossBench 持有官方 LIBERO 环境、传感器转接、故障与评分。LIBERO 实验使用初态 8，原生 256×256 双 RGB 加同源裁剪，Qwen3.5 0.8B 在本机 CPU 推理。每组 2 局，只检验开发流程。RUA 额外使用短语提取、视觉检索和候选比较。模型调用次数也不同，不能单独归因于记忆模块。

打开本地复盘页时请保留同级 videos 和 inputs 目录。CI 草案只检查已保存记录的完整性、公开输入字段及配对关系。真实物理环境、隔离和模型推理需独立复现。

| 单初态实测 | 直连正常 | RUA 正常 | 直连受扰 | RUA 受扰 |
|---|---|---|---|---|
| [LIBERO-Object](docs/cpu-single/README.md) | 未通过 | 未通过 | 未通过 | 未通过 |
| [robosuite Lift](docs/cpu-lift/README.md) | 通过 | 未通过 | 未通过 | 未通过，故障未触发 |

[Lift 双视频复盘](docs/cpu-lift/index.html) · [环境可用性和复核步骤](docs/local-review.md) · [CPU 启动器](tools/localq/single_cpu.py)

两项运行的预算、环境与策略提交不同，各自进行同条件组内对照。每项各有一次初始布局。预置故障但未闭爪的局不进入恢复率分母。

## 历史付费实验

**付费评测已暂停 · [27 局诊断](docs/diagnosis/README.md) · [逐局统计](docs/diagnosis/episodes.csv) · [交互回放源码](docs/diagnosis/index.html) · [本地 Qwen](tools/localq/README.md)**

13 个完整配对两组均未通过，另有 1 局直连。开发用例、人工指定技能试验和原始评分完全分开。新 RUA 分支未替换原始版本锁。

**历史协议 · [LIBERO 全量双组对照](docs/libero-full01/README.md)**

参评代码锁定在 [RUA 主库 ca42ca4](https://github.com/terrense/ros2-multimodal-robot-collab/tree/ca42ca4356a0a4260bcabf80f2dce0bdcf87eb09/agent_harness/manipulation)。DeepSeek 4.1 Flash 直接调用共享技能，与同一模型接入 RUA 后逐初态配对。常用四套共 4,000 局，另列 90 题 9,000 局。**这是队列规模，当前仅完成部分配对。** 参见 [快照](docs/libero-full01/summary.json) · [已完成配对](docs/libero-full01/pairs.json) · [冻结协议](docs/libero-full01/protocol.json) · [运行入口](tools/full.ps1)。

主库包含模型策略、视觉前端、控制器、反事实比较和恢复记忆。评测仓库管理官方环境、隔离、请求代理、回合预算、日志和判分。开发期间的故障实验与当前无干扰评测分开。

## 历史开发记录 · Flash 02

**LIBERO-Object · 字母汤罐入筐**　/　DeepSeek V4.1 Flash　/　Panda + MuJoCo

同一开发初态的四个回合中，两组首次都选中了正确的罐子。首次闭合被屏蔽时，RUA 对比三个候选后重新抓起罐子，记录了一条由后续传感器支持的局部恢复经验。**四次都未完成入筐。** 这是小规模工具型系统联调，尚未提交排行榜。

| 实测视频 | 正常工况 | 首次抓空 |
|---|---|---|
| RUA + Flash | [提起后反复移动 · 138.5 秒](docs/flash02/clean-rua.mp4) | [重抓成功，放置超时 · 85.4 秒](docs/flash02/diagnostic-rua.mp4) |
| Flash 直连 | [抓对后移偏 · 68.2 秒](docs/flash02/clean-bare.mp4) | [未恢复持物 · 69.1 秒](docs/flash02/diagnostic-bare.mp4) |

[本轮实验报告](docs/flash02/README.md)　·　[35 次决策与实际输入](docs/flash02/decisions.md)　·　[隔离边界](docs/isolation.md)　·　[评测口径](docs/protocol-sources.md)

[![第 68 步的反事实比较与模型选择](docs/flash02/recovery.jpg)](docs/flash02/diagnostic-rua.mp4)

*模型上一轮抓取后仍看到 80 mm 的开度。这里比较同一个观测模型的三个副本，只有模型选中的动作发送到机器人。第 227 步的模型格式错误发生在重抓完成后。该回合按原输入重建前缀并续跑，单列为诊断。*

下载仓库后打开 [交互复盘页](docs/flash02/steps.html)，保留其旁边的 evidence 目录。可切换双相机原图、执行后画面、RGB 拼图、候选分支、模型回复和记忆。橙色准星只在回放时叠加。视频保留 20 Hz 运动段，另插入便于阅读的定格。

## 历史协议的设计 · Flash 02

```text
LIBERO ── sensor allowlist ── RGB × 2 + proprioception ── public broker
  ▲                                                         │
  │                               ┌─────────────────────────┴───────────┐
  │                               │                                     │
  │                       RUA isolated guest                     Direct isolated guest
  │                       generate options                       one model action
  │                       clone observed model                          │
  │                       compare and choose                            │
  │                               └─────────────────────────┬───────────┘
  └───── bounded OSC_POSE skills ◄────── validated action ───┘
  │
  └───── official success predicate ──► independent evidence & replay
```

- [环境](bench/env.py) 固定官方任务 0、初态 0、种子 0。禁止隐藏状态、故障标志、物体位姿、接触真值、判分或其他回合进入策略。
- [视觉](bench/rgb.py) 使用 768×768 双 RGB，根据轮廓、材质边界与公开相机标定估计候选和中心高度。第三张图仅包含前两张的局部裁剪。[控制器](bench/arm.py) 在接近时可依据腕图限制性微调抓点。没有示范步骤、目标坐标表或固定恢复动作。
- [RUA](bench/guest.py) 使用固定的 [agent_harness](vendor/upstream/sources.json) 快照。模型提出候选，在[策略自己的观测模型](bench/recovery.py)上逐项比较，然后模型选择。[恢复记忆](bench/bank.py)仅在后续可测证据支持时写入。各回合冷启动。
- [模型代理](bench/visual_api.py) 只发送现场可见读数、目标指令、历史、技能说明和三张图。直连与 RUA 共用相同视觉和动作能力。直连每次选择用一次生成，RUA 每次用两次生成，额外的格式重试另计。这是系统比较，不能将差异单独归因于记忆。
- 每步检查官方 `done` 与 `check_success()`。同步推理，280 个控制步及 12 次决策上限。采用较高分辨率、工具与独立干扰条件，不能当作标准排行榜成绩。

## 历史协议的复现方法

在新开的 Windows PowerShell 中进入仓库。所需环境包括 WSL2 Ubuntu 24.04、Python 3.11 和可用的 Windows OpenGL，详见[基础依赖](requirements-windows.txt)及[隔离说明](docs/isolation.md)。脚本只为当前进程设置工作目录与缓存环境变量。

```powershell
. .\tools\setup.ps1
# 其他机器在新空目录首次安装时改用
# . .\tools\setup.ps1 -Install -Work D:\libero-fresh -Python D:\anaconda\envs\feng\python.exe
$env:CROSSBENCH_RUN_WSL = '1'
& $Python -B -m unittest discover -s tests -v
& $Python -B tools/check_pair.py docs/flash02/evidence
& $Python -B tools/replay_pair.py docs/flash02/evidence/clean-rua docs/flash02/evidence/clean-bare docs/flash02/evidence/diagnostic-rua docs/flash02/evidence/diagnostic-bare
& $Python -B tools/probe_recall.py docs/flash02/evidence/diagnostic-rua
New-Item -ItemType Directory -Force runs | Out-Null
& $Python -B tools/step_report.py docs/flash02 --portable runs/viewer.html
```

以上不调用云端。重放要求渲染驱动、浮点与图像编码结果一致。离线审计针对本次归档锁定输入及断点记录，其他实验需单独冻结协议。

新建一轮同初态配对可运行 `& $Python -B -m bench.pair runs/new-pair`，会调用付费服务，控制台密钥输入不回显。使用 `& $Python -B tools/film.py runs/new-pair/clean-rua runs/clean-rua.mp4` 生成单个回合的视频。新输出不会覆盖已存在的实验。本次中断使用的恢复脚本只适用于保留了原始工作文件的本机。

## 历史

- [Flash 01](docs/flash01/README.md) 使用 256×256 双相机、无候选分支和本局测量记录。对应的旧入口为 `bench.run`。回放与审计请切换到 [e7720ef](https://github.com/terrense/rua-crossbench/tree/e7720efa29ff3d9ec1c6d9141051f2a6e04b3412)。
- [最初的人工联调](docs/log.md) 用于确认技能可行性，未计入模型结果。
