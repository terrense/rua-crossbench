# 复现与审计

本目录记录开发样本。主评测使用自然语言输入、CLIP 视觉定位、候选生成、反事实比较、选择、工具调度、执行账本及恢复记忆，最后由机械臂逐帧执行。评测端给出公开标定和传感器，不向 RUA 提供目标姿态、实例编号、成功谓词、未来状态或动作轨迹。环境名与初态编号仅供驱动选择实例。不同平台各自判分，不合并成总分。

## 固定版本

| 项目 | 复现用版本 |
|---|---|
| RUA | [基线](https://github.com/terrense/ros2-multimodal-robot-collab/tree/bc1b3fb9b7cd3adb2c19e5f9464b9d678089a2e0) · [运动与开度](https://github.com/terrense/ros2-multimodal-robot-collab/tree/7fce6a15182a56bbff9f0919e3739fa12e3a4b4f) · [恢复与可选深度](https://github.com/terrense/ros2-multimodal-robot-collab/tree/22308f48edfa1f30dfc5230984766e859f1351a3) · [缓启动](https://github.com/terrense/ros2-multimodal-robot-collab/tree/8f55c4f405d9f894f7cdc290f4070de7914f4d8a) · [回访检查](https://github.com/terrense/ros2-multimodal-robot-collab/tree/f7f23568fdedf71547982e04e9e42e56f44e5136) · [默认速度](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3ee5e7dbab4ef4533730c73c7c00a4c394740264) |
| 原生环境 | [RUABench](https://github.com/RLinf/RUABench/tree/136e2f3a9f2f96f3555da96b5bf4e19ed114d116) · [LIBERO](https://github.com/Lifelong-Robot-Learning/LIBERO/tree/8f1084e3132a39270c3a13ebe37270a43ece2a01) · robosuite 1.4.0 |
| 视觉 | [CLIP ViT-B/32](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/6b7c523703ae26e39be4b03774966f8571c7f523) 量化 ONNX，RUA 对两个编码器和分词器逐文件校验 |
| 语言 | Qwen2.5-3B-Instruct Q4_K_M，GGUF SHA-256 为 `5ee4f07cdb9beadbbb293e85803c569b01bd37ed059d2715faa7bb405f31caa6` |
| 模型服务 | llama.cpp b13741，CPU，温度 0，最多 80 个输出 token，单并发，JSON Schema。服务与驱动使用本地回环连接。受运行库和数值差异影响，复跑不保证逐步相同 |

按 [episodes.csv](episodes.csv) 选择样本，再从同名 JSON 读取 `rua` 与 `driver`，分别检出两个仓库的对应提交。驱动字段标记可复现的驱动源码版本。部分记录生成时工作树还有无关文件。本批配对使用的 LIBERO 驱动逐字节一致。表中的复现提交包含当时使用的驱动。随后增加的通用原生预算验证与格式调整不追溯替换已测版本。BF16 早期诊断基于拆分前工作树，未固定干净提交，保留为诊断，排除在 Q4 配对比较之外。

## 启动

使用已准备好的模型文件和与各环境隔离的 Python。RUA 侧无需安装评测器。下例的环境变量引用本地文件，按运行系统指定路径。

```sh
llama-server -m "$GGUF" --device none -ngl 0 -t 5 -tb 6 -c 8192 -np 1 \
  --host 127.0.0.1 --port 18876 --alias Qwen2.5-3B-Instruct-Q4 --no-webui
```

**RUABench** 按 [Windows 原生驱动说明](../../bench/live/ruabench/README.md) 准备依赖、资产和已获许可的 Isaac Sim 5.1。采用 offline、单 Panda、warehouse、C-TR-01、seed 0。模型最多 6 轮，策略最多 600 个控制指令。原生环境保留 20 Hz 控制和 200 Hz 物理仿真、32,000 物理步和 160 秒仿真时间。策略发出 finish 后评测器继续计时。Windows 使用独立兼容副本，保留官方判分逻辑，并以原始检出再次验证原始输出和汇总。只有验证通过的原生结果才记分。

**LIBERO 和 robosuite** 使用 Linux、Python 3.10、MuJoCo 3.3.2、robosuite 1.4.0 和软件渲染。准备好对应版本的 LIBERO、其官方初始化文件和本机依赖。设置 `RUA_CLIP_DIR` 指向已核验编码器目录。WSL 与模型服务位于不同回环网络时，可在模型所在系统运行驱动或使用本机转发。每个命令均需全新的输出目录。

```sh
export PYTHONPATH="$CROSSBENCH:$RUA_HOME:$LIBERO_ROOT"
export MUJOCO_GL=osmesa PYOPENGL_PLATFORM=osmesa LIBGL_ALWAYS_SOFTWARE=1
export RUA_MODEL_URL=http://127.0.0.1:18876/v1/chat/completions
export RUA_MODEL_NAME=Qwen2.5-3B-Instruct-Q4 RUA_MAX_TURNS=6
RUA_RUN_DIR="$NEW_LIB_DIR" python -B -m bench.live.libero \
  --suite libero_spatial --tasks 0 --trials 0 --seed 0 --horizon 600
RUA_RUN_DIR="$NEW_SUITE_DIR" python -B -m bench.live.suite_osc \
  --task Lift --instruction "Lift the cube above the table." --seeds 0 --horizon 200
```

两路 256×256 RGB 和手部测量以 20 Hz 输入。LIBERO 使用 5 步零控制预热，以原生 `done` 判定。robosuite 在 10 步开爪预热后以原生 `_check_success()` 和稀疏奖励交叉核验，`done` 仅指超时。Lift 达到高度即可通过，不能证明持续持握或放置。模型推理时暂停物理推进。任务终止、控制预算和模型轮数分别记录。

## 覆盖与可视化

\`python -I -B tools/panda_coverage.py "$RUABENCH_HOME"\` 校验公开任务目录的哈希，按 RUA 提交和原生检查点分别统计唯一任务与模式组合。无效启动不计入。额外的 LIBERO 抽查使用 \`--tasks 1 --trials 1 --seed 0\`，模型和步数预算不变。Lift 的种子 1 对照仅把上面命令中的 \`--seeds 0\` 改为 \`--seeds 1\`，保持其他参数一致。运行 \`python -I -B tools/plot_live.py\` 可从已校验的分局 JSON 重新绘制控制时间线。

## 记录的边界

* 保留完整本地轨迹、推理与驱动日志。公开文件仅包含白名单内的测量、动作类型、次数、调用用量、判定和源文件摘要。无图像、原始指令、机器路径、联系方式、模型权重或可回放动作流。
* RUABench 的原生 token 统计可能为 `partial`，未归属的控制帧不补零，不以此计算成本排名。动作状态 `reached`、视觉 `supported` 和环境成功是不同的信号。
* 运行 `python -I -B tools/check_live.py` 校验每局 JSON、CSV 中的摘要、空分规则、指令与已确认步数、开度采样和用量。该检查无法从公开摘要重算物理分，原生再验证需要保留的本地文件。
* 新记录在独立文件中生成。执行 `python tools/export_live.py --help` 查看参数。RUABench 传入包含 `runs` 与 `agent` 的目录，其他环境传入分局目录的父目录。单次运行只导出一个回合。审核后使用 `python -I -B tools/check_live.py --write` 更新索引，再执行无参数校验。
