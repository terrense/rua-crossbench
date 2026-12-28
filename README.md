# RUA CrossBench

**LIBERO-Object　/　字母汤罐入筐**　 · 　Panda　 · 　MuJoCo　 · 　DeepSeek V4.1 Flash

**同一初态的四次真实调用实验，全部用尽 280 个控制步，官方判分均未通过。** 两个干扰回合都出现了自主重试，两个系统都继续抓错了物体。没有使用人工动作、目标位置标签或隐藏故障标志。这里只报告单个开发初态的观察，未参加榜单。

| 真实模型视频 | 正常工况 | 首次抓取屏蔽闭合 |
|---|---|---|
| RUA + Flash | [9 次决策 · 41.75 s](docs/flash01/clean-rua.mp4) | [8 次决策 · 38.80 s](docs/flash01/diagnostic-rua.mp4) |
| Flash 直连 | [8 次决策 · 40.10 s](docs/flash01/clean-bare.mp4) | [8 次决策 · 41.15 s](docs/flash01/diagnostic-bare.mp4) |

[实验记录与结论](docs/flash01/README.md)　·　[33 次决策和输入图](docs/flash01/decisions.md)　·　[隔离边界](docs/isolation.md)　·　[评测口径](docs/protocol-sources.md)　·　[早期人工调试](docs/log.md)

[![第 64 步，RUA 的首次抓空后重试，橙色选点仅在回放时显示](docs/flash01/retry.jpg)](docs/flash01/diagnostic-rua.mp4)

*干扰组第 2 次决策。图中前后开度和橙色准星是录像叠加信息。[原始主视图](docs/flash01/evidence/diagnostic-rua/input/01-0.png) · [原始腕部图](docs/flash01/evidence/diagnostic-rua/input/01-1.png)*

下载仓库后用浏览器打开 [docs/flash01/steps.html](docs/flash01/steps.html) 逐步检查。GitHub 在线浏览可直接使用 [Markdown 记录](docs/flash01/decisions.md)。视频定格展示模型当轮所见、公开理由和实测耗时，动作画面按 20 Hz 原速播放。

## 测什么

同一条公开指令 `pick up the alphabet soup and place it in the basket`。固定 [LIBERO 上游版本](https://github.com/Lifelong-Robot-Learning/LIBERO/tree/8f1084e3132a39270c3a13ebe37270a43ece2a01)，`libero_object` 的任务 0、初态 0、环境种子 0。正常回合与指定干扰回合分开报告。该初态已用于调试，不能作为未见样本。

| 评测系统 | 决策输入 | 常规工况 | 禁止首次闭合 |
|---|---|---|---|
| RUA + DeepSeek Flash | 双路 RGB、夹爪与末端读数、最近两步、完整本局动作前后测量与最近变化 | 未通过 | 未通过 |
| DeepSeek Flash 直连 | 同样的传感器与最近两步，无 RUA 记忆 | 未通过 | 未通过 |

两组共享模型参数、系统说明、图像、无类别候选点、技能和预算。固定相机由公开的安装参数标定。模型可忽略视觉候选点，自行选像素和高度。两组都有同一个几何控制器，属于带工具的系统比较。直连组也能使用工具，不能把分差单独归因于 RUA 记忆。这里没有纯端到端 VLA 的成绩。

### 数据流与隔离

```text
LIBERO reset / step ──► 主视图 + 腕部 RGB、末端位姿、指间开度
       │                       │
       │                   公开观测投影 ──► 隔离客体（RUA 或直连）
       │                       │               │
       │                   可信请求代理 ◄──── 核对公开历史与请求
       │                       │
       │                   DeepSeek 图文接口
       │                       │
       │                   客体解析 + 宿主复核
       ◄── OSC_POSE ◄── 单次技能调用、闭环位姿控制
       │
       └── 官方 done 和 check_success() ──► 独立记录与离线复核
```

- [环境](bench/env.py) 仅复制两路 256×256 RGB、末端位姿和夹爪读数，禁止物体真值、分割、奖励、故障位、目标谓词和裁判结果进入策略。模型还能看到公开指令、剩余步数和自己的历史。宿主只在执行结束后关闭客体。
- [视觉](bench/vision.py) 用亮度、饱和度与轮廓估计候选点。数字是当前画面内的索引。它们可能漏掉物体、把相邻物体连成一块，也不提供语义类别。放大与标记不会增加原始分辨率。
- [动作](bench/arm.py) 提供 `grasp`、`release`、`open`、`close`、`move`、`wait`。控制器知道怎样抓一个指定点，不知道要抓哪个物体、应该放在哪里或失败后该怎么做。每次技能都由策略独立选择。技能执行期间仍逐个控制步检查官方判分。
- [RUA](bench/guest.py) 真实运行固定版本的 [agent_harness](vendor/upstream/sources.json)，适配了模型传输与仿真后端。本轮记忆仅依赖本回合可见读数，不开启跨回合经验库或反事实搜索。客体没有主机盘、环境对象、凭据、网络或评分接口。隔离以可信宿主为前提，详见[威胁模型与局限](docs/isolation.md)。
- [模型代理](bench/provider.py) 使用 [DeepSeek 官方 Flash 别名](https://api-docs.deepseek.com/quick_start/pricing) `deepseek-flash`，按[视觉接口](https://api-docs.deepseek.com/guides/vision/)发送两个 PNG。真实跑分需记录返回的模型名。每次只要一个动作和一句公开依据。

### 计分口径

沿用上游 [LIBERO 成功谓词](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/bddl_base_domain.py)，每步交叉检查 `done` 和 `check_success()`。采纳常见 VLA 试跑设置，先执行 10 步张爪静置，再给 280 个控制步，20 Hz。另设本地上限 12 次决策，仿真在模型推理期间暂停。API 错误单列，避免当作零分。干扰回合在第一次 grasp 内屏蔽闭合指令，策略收不到故障标签，裁判不改分。

**本地调用官方判分函数并不代表榜单认证。** 当前单初态、工具、决策预算与附加干扰皆须披露。全量测试和任何对外提交均未启动。

## 复现

Windows x64、PowerShell、WSL2 Ubuntu 24.04、Python 3.11、可用的 Windows OpenGL。先看 [基础解释器依赖](requirements-windows.txt)。WSL 需具备项目所用的命名空间、只读挂载、seccomp 和标准 Python 3.12 环境。隔离探针失败即中止。

在**新开的 PowerShell** 中进入仓库。以下脚本会重定向当前进程的缓存和用户目录，退出该窗口即可恢复。

```powershell
# 本机已有 D 盘环境
. .\tools\setup.ps1

# 其他机器首次部署时改用下面这条，指定一个新的空工作目录和已有的基础解释器
# . .\tools\setup.ps1 -Install -Work D:\libero-fresh -Python D:\anaconda\envs\feng\python.exe

$env:CROSSBENCH_RUN_WSL = '1'
& $Python -B -m unittest discover -s tests -v

# 从仓库的已记录动作重新构建输入并执行真实物理仿真，不调用云端模型
& $Python -B -m bench.replay docs/evidence/rig1/clean-operator docs/evidence/rig1/diagnostic-operator docs/evidence/rig2/clean-operator
```

校验依赖相同的渲染后端、数值和软件版本，跨设备可能有像素或动力学差异。离线重放不构成独立新样本。

### 再现本轮或新建一轮配对

```powershell
# 无 API 的本轮审计、四组物理复现和单文件复盘页
& $Python -B tools/audit_requests.py docs/flash01/evidence
& $Python -B -m bench.replay docs/flash01/evidence/clean-rua docs/flash01/evidence/clean-bare docs/flash01/evidence/diagnostic-rua docs/flash01/evidence/diagnostic-bare
& $Python -B tools/step_report.py docs/flash01 --portable runs/viewer.html

# 以下会产生新的 API 费用。一次只跑此任务、此初态。交互时输入密钥，不回显。已有目录会拒绝覆盖。
& $Python -B -m bench.run runs/pair01 --condition both

# 仅在四个回合都完整结束后执行
foreach ($episode in 'clean-rua','clean-bare','diagnostic-rua','diagnostic-bare') {
    & $Python -B -m bench.replay "runs/pair01/$episode"
    & $Python -B tools/film.py "runs/pair01/$episode" "runs/pair01/$episode.mp4"
}
```

`--condition clean` 仅运行无干扰配对。两种条件都运行时封顶 48 次生成请求，按服务端计费。首次 HTTP 失败会中止，保留已生成记录，不自动切换模型。每个回合重新建客体和环境。原始输入、帧和回包保存在本机 `runs/`。对外同步前先审查。视频中说明帧为额外定格，仿真片段为原速。

调试入口 `--operator` 会禁用 DeepSeek，在指定的 `input/NN.operator` 路径等待操作者逐步提供一条 JSON 动作。它有独立标记，调试者可以看见宿主信息，永远不计入比赛。
