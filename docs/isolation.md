# Flash 02 策略隔离

本轮入口是 [bench/pair.py](../bench/pair.py)。运行时隔离继续使用旧版的 WSL2 启动器和独立临时文件系统。策略拿不到任务目录、其他实验、真实仿真句柄、外网、裁判、故障开关或密钥。上游 agent_harness 的来源摘要继续核对，新增公开模块为 reason、recovery、bank、clone_verifier。宿主读取两路 RGB、末端位姿和指间开度，按公布的相机标定构造轮廓、局部图与持物估计，记录技能期间公开末端位置的最低点和实际抬升幅度。动作历史、指令、步数预算也属于公开协议。

模型请求由可信宿主发送。RUA 提案和选择的可见内容由隔离客体和宿主独立计算并要求完全一致，返回动作再次比对。直连组只使用两条近期记录和本轮视图，RUA 额外获得本回合已观察转移、失败记录、当前匹配的已验证持物记忆和基于观测的分支比较。每局结束后只发送结束消息，不透露终局分数。写入的 bank.json 为离线复核用，不向其他回合导入。详见[本轮方法与边界](flash02/README.md)。

限定的威胁模型是假设宿主、隔离启动器、固定策略包和供应商请求代理可信。局部视觉估计和启发式短期模型都可能出错。断点恢复只重放同一前缀。测试和审计不能证明系统抵抗所有侧信道。

---

# Flash 01 的历史实现

以下描述 [客体程序](../bench/guest.py)、[隔离启动器](../bench/jail.py) 和 [离线测试](../tests/test_guest.py)。**宿主负责生成公开观测、代理模型请求、执行动作和判分。策略客体只通过消息交互。** 这条边界是否有效，也取决于宿主如何构造观测和实际发给模型的提示。

## 两组究竟比较什么

| 项目 | `bare` | `rua` |
|---|---|---|
| 当前输入 | 公开帧 `{seq, data}` | 相同格式 |
| `history` | 最近两条公开帧与已发动作 | 相同格式与长度 |
| `memory` | 无 | 本局全部动作的前后测量及最近两步变化 |
| 动作解析 | [`interpret(raw)`](../bench/protocol.py) | 同一解析器，再由上游策略检查能力、由工具客户端提交 |
| 执行账本 | 无 | 客体内临时 SQLite，回合结束后销毁 |

两组共用 `pack()` 生成的代码包。`bare` 直接请求一次决策并转发合法动作。`rua` 同时引入运行时和更长的测量历史。因此，两组分差只能反映这套组合的效果。要归因于记忆，还需在同一个 RUA 运行时中单独开关 `memory`，固定宿主模型、提示、预算和初态。

## 哪些代码来自上游

来源为 [terrense/ros2-multimodal-robot-collab 的固定提交](https://github.com/terrense/ros2-multimodal-robot-collab/tree/1e33bea9cd762adf357afb35c35c5a4986427d38)。本仓只使用 [清单](../vendor/upstream/sources.json) 中的代码子集。`pack()` 校验清单摘要、提交号和各文件的 Git blob 标识，再打包 `agent_harness` 的 Python 文件及本仓的 `guest.py`、`protocol.py`。校验用于发现快照漂移，信任起点仍是本地固定的清单和启动代码。

1. `SnapshotBuilder` 用客体接收时的单调时钟创建快照。`ClosedLoop` 配合 `Budgets` 驱动逐轮决策。快照新鲜度检查仅覆盖客体内的时间，无法据此判断相机曝光至模型看见画面的完整延迟。
2. `HostedModelPolicy` 真实执行。适配器将 `hosted_model.chat` 重定向到宿主消息通道。宿主返回模型原文，公共解析器检查动作和参数，再转换为 `robot.<skill>` 与 `arguments` 供上游策略校验。构造函数中的 `provider="deepseek"` 仅用于初始化上游接口。实际模型身份、原始请求与调用耗时须以宿主记录为准。
3. `CapabilityRegistry` 注册公共技能。`ToolClient` 单工作线程调度，`ExecutionLedger` 记录提交和执行。`BrokerBackend.execute` 核对动作与已解析结果一致后发给宿主。回执中的 `COMPLETED` 只确认消息发出，`physical_effect_verified=None`。夹爪是否碰到工件仍需后续观测。
4. [`LOOP_RECEIPTS_RECOVERY`](../vendor/upstream/agent_harness/agent/conditions.py) 在上游启用回执、新鲜度检查和能力列表。适配器仅转发公开负载，去掉内部回执，快照标识、时间戳和注册表元数据也留在客体内部。该配置名本身不能证明模型实施了恢复。

本路径使用仿真后端，未启动 ROS 2 或真机驱动，也未启用跨回合记忆检索、自动重试、反事实分支仿真、训练更新或借裁判真值挑选动作。

## 记忆如何复算

`bench.guest.memory(history, view)` 是本仓适配函数。传入本局从第 0 帧开始的全部 `{frame, action}` 记录和当前公开帧。宿主可独立重算并与每次 `ask.memory` 比对。

- `experience` 逐步保存动作、动作前和下一次读到的 `xyz_mm` 与 `opening_mm`。图像哈希不参与变化判断。
- `recent` 对最近两步计算后值减前值。任一必需读数缺失或格式错误时，相应差值和 `unchanged` 为 `null`。
- `unchanged=true` 只说明两次采样的末端坐标和夹爪开度均相同。它无法证明物体未动、动作失败或必须重试。函数不生成故障名称、操作建议或成功标签。

## 如何隔离，哪些仍需核验

[启动器](../bench/jail.py) 在 WSL2 Ubuntu 内以特权启动固定脚本，创建私有挂载、PID、IPC、UTS、网络命名空间和临时根目录。系统运行库只读挂载。降权到 UID/GID 65534、关闭额外文件描述符、限制资源并安装 seccomp 过滤器后，才从管道接收代码包。每次启动新客体都使用独立的临时文件系统。这里没有把整个项目、Windows 盘符、运行结果目录或凭据挂入客体。

宿主先发 `policy` 与 `budget`。客体确认就绪后，每步依次交换公开帧、`ask`、`raw`、`act`。宿主以 `{"end":true}` 终止，消息不携带成绩。协议拒绝多余的顶层字段、重复 JSON 键、浮点数和非有限数。客体检查帧号连续性。

**边界限制**　`Jail.send` 只要求 `data` 是字典，无法判断内部测量的来源。宿主须逐项限制公开字段，检查图像及实际模型请求，避免把真值、种子、故障表、得分或路径编码进去。隔离探针覆盖已列出的通道，无法证明所有侧信道均被消除，也无法约束外部模型服务如何保留数据。

## 离线复现

在 D 盘仓库根目录打开 PowerShell。下列命令使用本机验证过的 Python 路径。其他机器可替换为已有宿主解释器。完整测试要求 `wsl.exe` 可启动名为 `Ubuntu` 的 WSL2 发行版，且具备 Ubuntu 24.04 x86-64、Python 3.12、`libseccomp.so.2` 和启动器所用的 Linux 工具。无需模型密钥或仿真资产。

```powershell
$env:CROSSBENCH_RUN_WSL = '0'
& D:/anaconda/envs/feng/python.exe -B -m unittest discover -s tests -p test_guest.py -v

$env:CROSSBENCH_RUN_WSL = '1'
& D:/anaconda/envs/feng/python.exe -B -m unittest discover -s tests -p test_guest.py -v
```

首次验证时，第一条测试命令通过 6 项并跳过 4 项 WSL 集成测试，第二条通过全部 10 项。集成测试将标准错误日志写入 `runs/guest-test-*`。两组各接收 24 轮固定的模拟 `move` 回包，检查历史、记忆、动作一致性及提前结束。两次隔离探针还检查部分文件路径不可见、网络套接字受限、只读运行库、进程执行限制、回合间临时文件清除，以及线程和 SQLite 可用性。

这些数字是通信和隔离测试结果。测试没有调用真实模型、执行 LIBERO 物理任务或测量故障恢复率。
