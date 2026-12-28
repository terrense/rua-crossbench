# LIBERO 仿真评测协议与来源

本文核对上游代码和榜单说明，仅涉及仿真。表中的数字是评测设置，不代表本项目已执行的次数或获得的成绩。

## 分母取决于评测入口

[LIBERO 原仓](https://github.com/Lifelong-Robot-Learning/LIBERO)共有 130 个任务。VLA 文献常用 Spatial、Object、Goal 和 LIBERO-10（Long）四套，每套 10 个任务。四套合计 40 个任务，未包含 LIBERO-90。

| 参考实现 | 每任务回合数 | 覆盖四套时每个种子的分母 | 关键设置 |
|---|---:|---:|---|
| [原仓 lifelong/evaluate.py](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/libero/lifelong/evaluate.py#L225-L266) | 20 | 脚本按指定任务评测 | 20 个并行环境，5 步全零动作，步数上限取实验配置 |
| [OpenVLA](https://github.com/openvla/openvla#libero-simulation-benchmark-evaluations) 与 [openpi 的 π₀ 系列示例](https://github.com/Physical-Intelligence/openpi/blob/main/examples/libero/main.py) | 默认 50 | 2,000 | 每套 500 次。OpenVLA 论文对三个种子取均值，四套分别微调 |
| [LeRobot 文档](https://huggingface.co/docs/lerobot/en/libero#recommended-evaluation-episodes) | 推荐 10 | 400 | 建议三个种子。配对比较使用相同种子，启用固定初态，每任务整批运行 |

结果应同时给出成功数、计划回合数、实际完成数及异常数。任务子集只报告该子集的分母。完整等量采样时，四套成功率的算术平均等于总成功数除以总回合数。不同训练数据、每套独立模型与单一通用模型应分别注明。

## 对齐 OpenVLA 和 openpi

- **初态**　先 `reset()` 再 `set_init_state(initial_states[episode_idx])`。默认按序使用任务自带的[初态文件](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/libero/libero/benchmark/__init__.py#L147-L154)第 0 至 49 项。初态索引与随机种子分别记录。[OpenVLA 主程序](https://github.com/openvla/openvla/blob/main/experiments/robot/libero/run_libero_eval.py)默认全局种子为 7，[环境工厂](https://github.com/openvla/openvla/blob/main/experiments/robot/libero/libero_utils.py#L16-L53)固定环境种子为 0。[openpi 客户端](https://github.com/Physical-Intelligence/openpi/blob/main/examples/libero/main.py#L41-L88)默认给 NumPy 和环境传入 7。
- **时序和判分**　两个示例都先执行 10 步 `[0,0,0,0,0,0,-1]` 让物体稳定，随后四套动作上限依次为 220、280、300、520 步。策略阶段以 [LIBERO 的 `done = self._check_success()`](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/libero/libero/envs/bddl_base_domain.py#L744-L753) 为成功依据。示例同步等待策略，仿真步数不能直接解释为在线推理耗时。
- **图像和动作**　两者从 256×256 原始主视图开始，沿高、宽两轴翻转一次，等效旋转 180°。[OpenVLA](https://github.com/openvla/openvla/blob/main/experiments/robot/libero/run_libero_eval.py#L173-L203)逐步预测，模型夹爪输出需二值化并翻转符号。[openpi](https://github.com/Physical-Intelligence/openpi/blob/main/examples/libero/main.py#L103-L143)也旋转腕图，使用本体状态，每次默认取动作块前 5 步送入环境。如果上游包装器已完成变换，应避免再次翻转。
- **动作尺度**　[原仓环境](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/libero/libero/envs/env_wrapper.py#L10-L45)默认使用 20 Hz 的 `OSC_POSE`。[原仓依赖](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/requirements.txt)指定 robosuite 1.4.0，其[相对控制配置](https://github.com/ARISE-Initiative/robosuite/blob/v1.4.0/robosuite/controllers/config/osc_pose.json)把前六个分量各自的 ±1 映射为平移目标增量 ±0.05 m 或轴角目标增量 ±0.5 rad。实际位移取决于动力学。第七维控制 [Panda 夹爪](https://github.com/ARISE-Initiative/robosuite/blob/v1.4.0/robosuite/models/grippers/panda_gripper.py#L42)，−1 张开，+1 闭合。其他版本与绝对控制模式应核对各自配置。

## 榜单和可比性

在 [LIBERO 项目主页](https://libero-project.github.io/)及原仓公开说明中，未查到原作者运营、明确接收工具型智能体或真值辅助策略的统一投稿榜。

[HuggingFaceVLA 的 LIBERO 榜](https://huggingface.co/spaces/HuggingFaceVLA/libero-vla-leaderboard)是独立维护的社区榜。[贡献说明](https://huggingface.co/spaces/HuggingFaceVLA/libero-vla-leaderboard/blob/main/app.py#L571)推荐使用 LeRobot，经 GitHub issue 提交结果，并提及展示模型及视频。页面示例仅运行 Spatial，每任务一次，未明示接受 RUA、外部 API 或真值辅助。另一个 [VLA Leaderboard](https://vlaleaderboard.com/benchmark/libero)汇集各论文报告的数字，行间协议可能不同。

建议把工具型智能体的感知、规划和控制作为完整系统披露，列明可读传感器及工具权限。凡使用物体真值位姿、隐藏目标谓词或模拟器状态查询来指导动作的实验，单列为特权信息诊断。能在本地调用环境，不代表获准进入外部榜单。
