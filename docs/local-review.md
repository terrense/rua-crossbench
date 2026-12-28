# 离线审查与环境清单

2026-12-29，Windows，Intel i7-9750H，约 16 GiB RAM，GTX 1650 4 GiB。只用 D 盘已有资源。模型服务运行后已关闭，旧付费队列仍暂停。单机共享资源会改变时延，两个样本无法支持泛化声明。

| 本机环境 | 已核对的接口与资产 | 实际完成的工作 |
|---|---|---|
| LIBERO 8f1084e | 本地 BDDL 和初态，双 RGB、Panda、7 维控制 | [一个初态四局](cpu-single/README.md) |
| robosuite 1.4.0 | 原生 Lift、Stack、PickPlace 和双臂任务代码，Panda 资产 | [只跑 Lift 一个种子四局](cpu-lift/README.md) |
| RoboCasa365 1.0.1，8471065f | 独立 robosuite 1.5.2。目标注册表 18 / 16 / 16。三路相机和 12 维动作，移动与躯干需要新适配 | 离线导入及 50 项注册校验。仅有 textures.partial 共 329,973,760 字节，六个包完整数为 0，未进入厨房，未评分 |
| RoboTwin 11702113 | 稀疏本地副本只含四个工作区文件。缺环境、评测脚本、完整资产、SAPIEN 和 mplib | 未运行 |
| 其他 | 已查的项目目录和现有环境中没有发现可直接运行的完整 RUABench、RoboDojo、Meta-World、RLBench 或 ManiSkill | 未运行，未申请新资源 |

## 复核已存证据

在评测仓库根目录，使用现有 Python 3.11 或更新版本。以下命令只读本地文件。

```powershell
python -I -B tools/check_single.py
```

此检查与 [CI 草案](../.github/workflows/evidence.yml) 相同。核对输入图、视频哈希、请求上下文字段、动作、预算、配对和故障前缀摘要。它不能证明物理轨迹真实，也不重新调用模型。原始双相机帧、每个控制向量、模型请求与原始回复保存在 D 盘 runs/cpu-single 和 runs/cpu-lift。日志使用 0 起始轮号，视频和 CSV 从 1 起。视频中的坐标为 0 至 999 归一化图点。

## 复核原始日志

两个版本应在独立的本地工作树中查看。按下表匹配版本并用现有依赖。评测器会核对版本与文件哈希，不能用最新源码替代旧快照。

| 案例 | RUA 提交 | CrossBench 提交 | 原始目录与输出 |
|---|---|---|---|
| 汤罐 | 91bd685 | f10288f | runs/cpu-single，docs/cpu-single |
| Lift | c6ed91d | 包含本页的本地评测提交 | runs/cpu-lift，docs/cpu-lift |

点加载 tools/setup.ps1 时不带安装参数。将 RUA_HOME 指向匹配的干净工作树，使用现有依赖路径。以下示例只做本地复核，在审查副本上执行时应同时提供对应的原始日志和视频。audit_single 会重新生成 verified.json。

```powershell
. ./tools/setup.ps1
$env:RUA_HOME = "<对应版本的本地 RUA 目录>"
$env:PYTHONPATH = "$Work\vision\pkgs;$env:RUA_HOME;$Work\testpkgs;$env:PYTHONPATH"
& $Python -B -m tools.audit_single runs/cpu-lift docs/cpu-lift
```

本轮通过 tools/localq/single_cpu.py 启动本地回环服务。bench/paired_local.py 和 bench/lift_local.py 负责评测，tools/render_local.py 负责渲染和解码核查。tools/review_menu.py 仅对本地 RUA 333821d 执行公开前缀回放，并检查原抓取候选恢复、被阻断的放置仍保留未确认负载。没有对最后补丁重新计分。

## 解释边界

退回重试只是一种候选。反事实比较使用公开观测构建的局部模型，不能判定隐藏目标或预知仿真结果。任务、初态、成功、接触和注入状态由评测端持有。受信宿主运行本地代理、选项复核、视觉预处理和机器人控制，隔离进程运行策略决策协议。尚未验证任意不受信宿主插件。没有接入远程 API、在线榜单或自建工厂场景。
