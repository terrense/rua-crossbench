# LIBERO 全量配对运行 · Full 01

本目录保存[暂停时的 13 个配对](../diagnosis/README.md)。另有未配对的直连 1 局，仅计入诊断。[已完成配对](pairs.json) · [累计核验](summary.json) · [锁定配置](protocol.json)。最终成绩以全部配对结束后的复核为准。尚未向第三方排行榜提交。

## 参评实现

唯一参评主库为 [terrense/ros2-multimodal-robot-collab @ ca42ca4](https://github.com/terrense/ros2-multimodal-robot-collab/tree/ca42ca4356a0a4260bcabf80f2dce0bdcf87eb09/agent_harness/manipulation)。本次增加的是独立开发分支 `codex/isolated-rua-policy` 的能力。原始版本 `1e33bea` 没有这些完整能力。此轮没有另测原始版。主库版本及工作树在运行和恢复时核验。旧的 bench/pair.py、bench/guest.py、vendor/upstream 只为保留早期复现而存在，当前入口不加载它们。

| 保持一致 | RUA | Flash 直连 |
|---|---|---|
| Flash 4.1、温度 0.1、非思考、整数 JSON、每请求 600 输出 token | 每轮提案与选择各一次 | 每轮直接选择一次 |
| Panda 双 RGB 原生 256、公开标定、腕图校正、同一套 OSC 技能 | ClosedLoop、HostedModelPolicy、ToolClient、ExecutionLedger | 相同技能的直接调用 |
| 当前指令、当前传感器、最近两个动作 | 加同局已验证恢复记忆及候选的几何推演 | 无恢复库和推演 |
| 每回合独立环境、官方初态、相同控制步数 | 每局新建记忆 | 无跨局历史 |

直连组也有共享视觉前端和动作原语。实验比较两个系统配置，推理预算不同，不能把差异单独归因于记忆或反事实模块。每轮候选由模型提出和选择，几何模型只从观测构建，不克隆物理世界。持物证据不证明语义正确、放置成功或任务完成。工具仅支持固定腕部姿态下的顶抓、运送、相对位移、开合和等待，复杂关节操作能力受限。

## 评测口径

采用 [LIBERO 锁定源码](https://github.com/Lifelong-Robot-Learning/LIBERO/tree/8f1084e3132a39270c3a13ebe37270a43ece2a01) 和 [OpenVLA 评测脚本](https://github.com/openvla/openvla/blob/main/experiments/robot/libero/run_libero_eval.py)。130 份任务与 130 份初态矩阵逐文件哈希。每个任务使用连续 0–49 初态，seed 0，先执行 10 个空动作稳定，20 Hz，每个实际控制步检查 LIBERO 成功谓词及 done 一致性。无故障注入，无操作演示。模拟器在模型推理期间暂停。

| 套件 | 任务 | 每题初态 | 运动步 / 局 | 两组共计 |
|---|---:|---:|---:|---:|
| Spatial | 10 | 50 | 220 | 1,000 |
| Object | 10 | 50 | 280 | 1,000 |
| Goal | 10 | 50 | 300 | 1,000 |
| Long / LIBERO-10 | 10 | 50 | 520 | 1,000 |
| 另列 LIBERO-90 | 90 | 50 | 400 | 9,000 |

先轮转四套所有题目，再换初态。四套结束再跑 90 题。相邻配对切换先运行的一方。每对校验相同初始双图和本体读数。因 Object 任务 0 初态 0 曾用于开发，另行标识。早期结果受顺序影响，不能假设已覆盖各种难度。格式错误最多修正两次，耗尽以失败计入。断网、余额不足、隔离失败或请求不一致中止队列，不能按任务失败记分。恢复时重新计算同一初态的观测，只有输入请求哈希完全一致才复用该位置已经记录的回答。保留失败样本，禁止从多个回答挑出成功轨迹。

## 运行与核验

Windows 使用 PowerShell 7、已配置的 Python 依赖和 WSL2 Ubuntu 隔离客体。先按仓库的 [安装说明](../../tools/setup.ps1) 准备锁定版 LIBERO。在独立目录克隆主库并检出 [锁定提交](../../bench/rua.lock)。新机器可以将 Work、Python、Rua 指向 D 盘对应目录。不要在运行过程中修改锁定文件。密钥通过隐藏输入或本次进程的环境变量传入，勿粘入脚本或命令行。

```powershell
# 在 rua-crossbench 根目录执行。此机器现有 Work 下的 primary 是真实主库工作树。
./tools/full.ps1 -Preflight
./tools/full.ps1 -Reserve 5
```

当前实验已作为单个隐藏后台进程启动。先查看 `runs/libero-full01/index.html`、`worker.log`、`worker.pid` 和 `status.json`。不要并行重启同一目录。若需要主动暂停，可在运行目录放一个 PAUSE 空文件，下一局前检查。恢复前确认旧进程已结束，移走自己创建的 PAUSE 文件。脚本使用 Windows 锁避免重复运行，检查 D 盘空间并按最近查询的账户余额留出余量。余额回写会滞后，这不是精确的金额上限。机器重启后需重新提供密钥。没有安装自启动服务。

```powershell
. ./tools/setup.ps1
$env:RUA_HOME = "$Work/primary"
# 已有协议时，以下命令在本机后台续跑。与前台运行二选一。
& $Python -B -m tools.background runs/libero-full01 --reserve 5
# 以下为离线只读核验，无模型调用。汇总只包含已经闭合的配对。
& $Python -B -m tools.audit_full runs/libero-full01
```

审计重建模型请求、候选、局部记忆、选择和传感器前缀，检查首帧、步数、动作范围、图片哈希及隔离探针。这是本地一致性审计，未取得服务端签名。另做的[诊断回放](../diagnosis/README.md)已复核 27 局物理控制。主库本地测试 121 项通过，依赖 ROS 2 的 1 项跳过。评测仓库 49 项通过，含 WSL 集成测试。

[DeepSeek 价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)按缓存命中、未命中、输出分别计费。每百万 token 低峰 0.02、1、4 元，高峰为两倍。快照只含按配对计算的低峰估价。观察到四套后，分别按每套样本均值乘 500 加总。LIBERO-90 尚无样本时根据 400 步上限折算。任务长度、无效输出和缓存命中都会改变实际账单。

## 公开对照及其他环境（以下记录描述原始阶段，未在本次继续下载或跑分）

[OpenETA v1](https://openmoss.ai/OpenETA/v1.html) 的描述性基线为 56/400，四套各 100 局。[OpenVLA](https://github.com/openvla/openvla#libero-simulation-benchmark-evaluations) 分套微调结果为 76.5% ± 0.6%。两者的训练、工具和评测条件不同，仅作外部参考。尚未在同机复现这些分数。

* [SmolVLA](https://huggingface.co/lerobot/smolvla_libero/tree/1611e7bf8e0769ca05e39c7604fdee32a96dd82d) 有独立的离线输入适配、权重哈希与处理器校验。权重和 CPU 依赖准备中。尚未运行同协议评测。
* [RoboCasa](https://robocasa.ai/leaderboard) 已核对 50 个榜单任务及 [官方评测入口](https://github.com/robocasa-benchmark/openpi/blob/main/examples/robocasa/main.py)。独立环境安装完毕，约 10.99 GB 资源下载中。需要三路相机、移动底座和 12 维动作适配，未计分。
* [RoboTwin](https://github.com/RoboTwin-Platform/RoboTwin/blob/11702113eb0ef07d57222e2de88770d020b925c5/env_cfg/eval/all_tasks.yml) 已获取 50 任务清单。锁定 mplib 0.2.1 缺少 Windows 二进制轮子，本机 WSL 缺 CUDA 编译器，尚未验证 Linux GPU 运行路径。
* [RoboDojo](https://robodojo-benchmark.com/doc/usage/install-and-download/) 和 [RUABench](https://ruabench.github.io/docs/installation-issues.html) 留待满足 Isaac 运行条件的机器。自建 RUA-FactoryBench 未参与本轮。
