# 本地全目录评测与复测记录

## 同条件对照

两版都使用本地 Qwen3-1.7B-Q8_0、同一视觉模型、原生环境和外部评测器。LIBERO 每局最多 8 轮高层决策、600 步控制，固定任务顺序、初态编号和种子。记录中的提交标识对应实际运行的快照。

| 策略 | 测试条件 | 原生结果 | 控制步 | 本地推理请求 |
|---|---|---|---:|---:|
| [d99667e](https://github.com/terrense/ros2-multimodal-robot-collab/tree/d99667e84acadab1b7795978f85e491ee5519091) | LIBERO Spatial 0，初态 0 | [失败](grounded/full31-0.json) | 201 | 18 |
| [3dd894d](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3dd894d9f85f0cf72a3bbc4bb7467105ebc699d8) | LIBERO Spatial 0，初态 0 | [成功](grounded/full25-0.json) | 150 | 5 |
| 3dd894d | robosuite 1.4 Lift，种子 0 | [成功](grounded/suite25-0.json) | 54 | 3 |

第一版把启动时的半开夹爪当作可以放置的信号。第一次接近接收面在 31 步后受阻。后续抓取曾把末端抬到 226 mm，横移 11 步后夹距由 7 mm 降到 4 mm，驱动报告失去夹持。第二版要求先有抓取或视觉持物证据，并按实测速度限制薄物体横向加速。第二版直接抓取、放置，第 150 步原生完成信号为真。

这是一次回归修复。[更早的版本](spatial.md)也通过过这个初态。两处修改一同部署，不能分离各自的因果效应。本次成功的两次选择均已有对应菜单动作，仍不能证明新增抓点带来了成功率增益。其余初态和任务继续单独计分。起始画面、移动轨迹回放、环境重置和连通性测试均不进入成功率分母。

## 移动目标回放

使用 11 段公开 RGB-D 轨迹，每 10 个控制 tick 采样一次。在 96 个原始匹配之外，另有两处漏检存在指槽障碍，系统拒绝两次重获。在另外 456 个附加遮挡样本中，原探测器丢失 404 次，二次匹配恢复 163 次。恢复位置与未遮挡探测中心的最大距离为 3.988 mm。这个比较没有真实物体位姿标注。复查命令为 `python -m agent_harness.scripts.replay_public_contacts CAPTURE_DIRECTORY`。

## 目录与预算

| 评测环境 | 范围 | 计分边界 |
|---|---|---|
| LIBERO | Spatial、Object、Goal、10、90 共 130 项，逐项核对 50 个原生初态，共 6,500 局 | 不重复计算合并套件。环境的完成标志和最后一条控制记录必须一致。 |
| RUABench | [原生目录](https://ruabench.github.io/docs/evaluation-protocol.html)共 73 项。单臂 Panda 夹爪 42 项，三场景各 5 个本地种子，共 630 个离线条件 | 双臂及灵巧手的 31 项不进入 Panda 分母。本地种子未认证为官方封存布局。按原生里程碑计分，另报完成状态。 |
| robosuite 1.4 | 14 个单臂环境，种子 0 至 49 | 13 个适配平行夹爪，Wipe 的 50 项标记为工具不兼容。多物体环境按原生成功判据判分，部分奖励单列。 |
| RoboCasa365 | 365 项，两个场景分布，每项 50 个种子，共 36,500 局 | 317 个任务沿用登记预算。48 项缺少登记预算，单列 750 步开发上限。需要移动底盘的任务另分组。 |
| RoboTwin、RoboDojo | 双臂接口和相机诊断 | 只接通相机或模型服务时，不计任务分。 |

表中为目录规模。各环境的控制能力和指标不同，不把不同套件合并为一个成功率。只有原生运行完成、控制轨迹完整且模型请求能核对的局才计分。基础设施错误、接口不兼容、待跑、有效失败分别记录。

## 复现

将冻结的 CrossBench 与 RUA 加入对应仿真环境的 Python 路径，配置本地 `RUA_MODEL_URL`、`RUA_MODEL_NAME`、`RUA_CLIP_DIR`。使用独立目录隔离版本和模型，首次执行前检查提交与工作树。命令中的 RUA 和 DRIVER 取实际快照提交。LIBERO 和 robosuite 用 8 轮决策，RoboCasa365 用 6 轮，Panda 用 14 轮。使用不同的仿真环境分别运行。

```sh
python -m bench.live.libero_sweep --directory "$OUT/libero" --revision "$RUA" --driver-revision "$DRIVER"
python -m bench.live.suite_sweep --verify-native --seeds $(seq 0 49) --horizon 1000 --directory "$OUT/suite" --revision "$RUA" --driver-revision "$DRIVER"
python -m bench.live.robocasa365.sweep --task-set all --splits pretrain target --samples 50 --sample-seed 0 --fallback-horizon 750 --directory "$OUT/casa" --revision "$RUA" --driver-revision "$DRIVER"
```

三种入口均可用 `--plan-only` 检查目录，`--limit N` 限制本批新增进程数，`--resume` 续跑同一计划。只有显式指定 `--retry-errors` 才重新执行未计分异常。每个目录保存 `plan.json`、`episodes.jsonl` 和批次结束后的 `coverage.json`。冻结配置变化后另建目录。保留失败记录，禁止用不同版本补齐同一分母。

RUABench 使用 [原生执行说明](../../bench/live/ruabench/README.md)。小规模历史子集继续可用。全量资源通过 `python -m bench.live.ruabench.catalog_assets LOCAL_GIT_OBJECTS ASSET_ROOT` 从固定数据提交的 Git 对象库解析公开文件和 LFS 指针，按完整清单逐文件核验。仿真许可仅由已获授权的子进程设置。

## 首批未完成任务

`d99667e` 在五个不同套件各取任务 0、初态 0 的开发批次为 0/5。除了上文列出的 Spatial，另四局均耗尽 8 次决策。[Object](grounded/full31-1.json) 在 350 步内完成两次抓放动作，未满足原生终止条件。[Goal](grounded/full31-2.json) 在 194 步中出现空闭、受阻及闭合未确认。[LIBERO-10](grounded/full31-3.json) 运行 461 步，[LIBERO-90](grounded/full31-4.json) 运行 96 步。单纯增加抬升次数不能解决完整任务。

`3dd894d` 的 [RoboCasa365 首局](grounded/casa25-0.json) 在 pretrain 分布使用种子 1654615998。调整烤箱温度任务在 163 步后失败。6 轮中出现三次抓取受阻，五次参数拒绝和一次回退。当前接口可以请求平移与抓取角度，对保持接触后的任意轴转动支持不足。该局没有进入有效的旋钮操作阶段，尚不能将失败单独归因于旋转能力。

双臂平台的原生环境检查另行记录。RoboDojo 在双 X5 场景完成重置、服务握手和三路相机采集。RoboTwin 加载了 ALOHA，关闭 OIDN 后可在 Windows 采集双腕图，原始降噪路径仍报错。两个 [XPolicyLab 适配器](../../bench/live/xpolicy/README.md) 目前只控制显式选择的一侧，另一侧保持。没有计分回合，不能视为通过双臂评测。

## 核对运行进度

运行 `python tools/sweep_status.py RUN_DIRECTORY [RUN_DIRECTORY ...]` 读取已写入的完整记录。工具只读计划与回执，分开列出已计分局、有效失败、跳过原因与待跑数量。正在写入的半行不会被计入分母。遇到重复、跨计划或与冻结条件不符的回执会报错。该工具不替代原生评分器。
