# 台式机接续 · 2026-12-29

三库均保留原有历史。交接后先在各自主线创建开发分支，避免将参评策略、第三方试卷和自建基准混进同一工作区。

| 仓库 | 入口与职责 |
|---|---|
| [RUA](https://github.com/terrense/ros2-multimodal-robot-collab) | 参评策略、技能、记忆与反事实。从 main 建 `codex/gpu-isaac-harness` |
| [CrossBench](https://github.com/terrense/rua-crossbench) | 第三方环境、公开接口、隔离、故障和判分。从 main 建 `codex/gpu-isaac-eval` |
| [FactoryBench](https://github.com/terrense/aubo-rua-mujoco-bench/tree/bf92ee495e1fc8ef8c648b1c599b1abe1a0e1c67) | MuJoCo 1.0 自建工业工作站。先读 AGENTS.md、PROJECT_CHARTER.md 和 EXPERIMENT_LOG.md。保留独立判分与传感器隔离约定 |

## 首先检查本地记录

在有两个仓库读取权限的设备上将三库各自克隆到空目录。已有克隆应先核对未提交改动与分支。直接从 GitHub 接续，不需要合并此前的临时 bundle 提交。在 CrossBench 根目录用 Python 3.11+ 执行以下命令，无需连接模型。

```shell
python -I -B tools/check_single.py
python -I -B tools/check_ablate_archive.py
```

用浏览器打开本地 `docs/ablate32-full/index.html` 查看四路复盘。所有数据仅供离线审计，不能作为策略输入。日志保留首轮握手中断、续跑和失败。完整模拟器状态、账本、原始 RGB 流、模型权重、付费 API 原文和密钥均不随本批日志分发。复核归档不等于重新运行物理仿真。

## 两条版本线

- [32 局本地消融](ablate32-full/README.md) 使用 RUA `3c827acc077f67e060825838532bc37d7b0e5ef7` 与 [这份运行清单](ablate32-full/manifest.json)。为了复现实测，用独立工作树锁定该 SHA，设置 `RUA_HOME`，核对策略摘要和评测器哈希。合入日志的后续提交没有参加该批实测。此协议为限步开发对照，推理期间仿真暂停。
- 旧的全量通道 [bench/rua.lock](../bench/rua.lock) 锁定历史 RUA `ca42ca4356a0a4260bcabf80f2dce0bdcf87eb09`。测试 `tests/test_full.py::TestFull::test_checkout_and_boundary` 需要这个版本。请单独切出历史工作树验证该通道，保留锁定检查。
- 本批新增 [后处理脚本](../tools/ablate_analysis) 支持离线复核，部分脚本还需要原始数据。运行目录按本机环境配置，旧启动器中的 D 盘默认值要重新检查。`tools/localq/vk.py` 和 `vkfast.py` 是历史 Vulkan 试验，未参与本轮 CPU 运行。

## GPU 工作顺序

先检查现有驱动、显存、磁盘和软件版本。对 RoboDojo、RUABench、RUA-Arena 分别核对上游版本、许可、实际开放接口和官方评分路径，逐一验证隔离后再扩大。尚无这三个框架在本机的有效排名记录。不得给策略发送种子、答案、未来状态、故障标记、评分或私有环境句柄。反事实比较只允许从自身传感器构建的观测模型。不同任务、协议、计时和控制方式分开统计。

当前优先排查跨帧身份漂移、原位重试未进复选、薄边持物误判和接近路径预测。跨局记忆应在独立训练样本上建立并冻结，不用既有测试日志训练再报告同批成绩。后续如果要整合两个 benchmark 的公共能力，先统一公开协议，保留上游原生判定、独立真值和仓库历史。未经授权不要使用付费接口、上传榜单或改动历史。
