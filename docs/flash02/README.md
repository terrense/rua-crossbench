# Flash 02　·　高分辨率视觉、恢复记忆与反事实验证

2026-12-28，UTC+8。固定 [LIBERO 8f1084e](https://github.com/Lifelong-Robot-Learning/LIBERO/tree/8f1084e3132a39270c3a13ebe37270a43ece2a01) 的 libero_object 任务 0、官方初态 0、环境种子 0。指令为 *pick up the alphabet soup and place it in the basket*。使用官方 Panda 和 [官方成功谓词](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/bddl_base_domain.py)。未运行其他任务、初态或全量评测。

[按步读图](decisions.md) · [下载仓库后打开交互页](steps.html) · [模型提示和版本](evidence/protocol.json) · [核验记录](audit.json)

## 结果

| 工况与视频 | 首次定位与抓取 | 后续动作 | 官方任务 | 决策 / API 次数 | API 总时间 |
|---|---|---|---|---:|---:|
| [RUA 正常](clean-rua.mp4) | 抓起正确罐子 | 反复调整，未释放 | 未通过 | 11 / 22 | 42.904 s |
| [直连正常](clean-bare.mp4) | 抓起正确罐子 | 向远离篮筐的方向移动 | 未通过 | 9 / 9 | 13.955 s |
| [RUA 首次抓空](diagnostic-rua.mp4) | 首次闭合被抑制 | 第 140 步已重抓，最终释放技能超时 | 原始运行中断，续跑未通过 | 6 / 14 | 23.406 s |
| [直连首次抓空](diagnostic-bare.mp4) | 首次闭合被抑制 | 连续移动，未恢复稳定持物 | 未通过 | 9 / 9 | 12.952 s |

本轮两种策略共用视觉、几何控制器、目标指令、初态和动作预算。正常与干扰的起始观测相同。调用 `deepseek-flash`，按[厂商映射](https://api-docs.deepseek.com/quick_start/pricing)为 DeepSeek-V4.1-Flash-1214，温度 0.1，关闭思考模式。54 次接口请求共 206,941 tokens、93.217 秒 API 往返，含 2 次格式不合规的回答。仿真等待模型返回，推理时间未扣入 280 步运动预算。每回合 14 秒仿真，录像另外插入说明帧。

**任务成功与抓取恢复分别统计。** 两个正常回合都抓起正确物体，两个首次抓空回合仅 RUA 再次抓起。判断依据来自视频及夹爪、位移读数，属于辅助分析。计分以官方谓词为准。四个最终轨迹均未入筐。一个开发初态、每种配置各一次、不同推理预算，无法证明 RUA 或某个组件具有统计优势。

## 视觉和动作

上轮两组都把中央小盒当成目标。本轮所有首次选点都落在右后方蓝黄罐。新方法以相同机位原生渲染两张 768×768 RGB，使用前景分割、横向材质边界分离相邻轮廓，按公开标定估计宽度、中心高度及抓点。腕图只在目标附近有完整紧致的轮廓时才做有限修正。局部图对主图和投影到腕图的候选做放大与镜像校正。不存在第三台相机、深度图、模拟器分割或物体类别真值。

[首帧主相机](evidence/clean-rua/input/00-0.png) · [腕相机](evidence/clean-rua/input/00-1.png) · [实际发送的局部拼图](evidence/clean-rua/input/00-2.png)

这次开发用过同一初态的 RGB 图检查几何和候选提取。没有把物品名、颜色、模板、目标位置或已知解写入算法。模型主动给出的包装文字描述未必能从画面逐字验证。这里没有对未见物体或布局的泛化结论。

## RUA 干扰组逐步核对

[第 2 次决策的完整候选与观测](evidence/diagnostic-rua/input/01-selection.json) · [重抓后的画面](evidence/diagnostic-rua/after/01-after-frames.jpg) · [记忆写入后的下一次输入](evidence/diagnostic-rua/input/02.json)

| 控制步 | 实际发生的事 |
|---|---|
| 0–68 | 首次选中蓝黄罐。执行侧仅在第 39–68 步将闭合指令抑制，未发送故障标签。两组开度都停在 80 mm。 |
| 68 | RUA 将观测归类为抓取后仍张开。模型提出同一像素下两个不同高度的抓取及一次下移。估高 30 mm 得 +1，20 mm 得 −2，下移 40 mm 得 0。模型选了第一项。 |
| 68–140 | 重抓后开度 62 mm，夹爪最低点约 42 mm，实际抬升 186 mm。主相机和腕相机支持持物，公开证据与候选预测一致，写入 1 条局部经验。 |
| 140–191 | 两次移动到篮筐附近。画面显示篮筐发生位移。 |
| 191–227 | 模型继续移动，没有选当时已有的释放候选。 |
| 227–280 | 格式错误后续跑，选了 release。剩余 53 步用在抬升和移动上，最后一步开度仍为 62 mm。记录中没有实际发出张开指令。 |

这里 41、30、20 mm 是射线与指定高度交点的参数，实际末端高度还受运动与接触限制。反事实比较发生在策略的观测模型内，**不能断言降低高度导致成功**。首次干扰也已解除，未在真环境对每一条备选分别重演。

直连组干扰后先调用了下移。控制器保持上次请求的夹爪命令，首次屏蔽结束后第 69 步闭合指令恢复，开度迅速收窄。模型将接触和罐顶近景误读为已经抓稳。之后未把目标抬走，最后 3 步开始尝试另一个罐子。

## 什么真正来自原库

[原始研究计划](https://github.com/terrense/ros2-multimodal-robot-collab/blob/1e33bea9cd762adf357afb35c35c5a4986427d38/docs/plans/CLOSED_LOOP_AGENT_RESEARCH_MASTER_PLAN.md#L69-L107)将此设计列为待验证主张。原仓 training/memory.py 用于显存预算。前一版仅运行 agent_harness 和观测记录，缺少候选比较和核验入库。本轮补入以下路径。

1. [真实 RUA 客体](../../bench/guest.py)使用上游 ClosedLoop、HostedModelPolicy、ToolClient、ExecutionLedger。仅在 RUA 组由模型每轮提出 2–3 项候选，客体构建分支，再由同一模型选择。直连组只有直接生成动作。
2. [原版克隆校验](../../bench/clone_verifier.py)逐字取自[上游 training/counterfactual.py](https://github.com/terrense/ros2-multimodal-robot-collab/blob/1e33bea9cd762adf357afb35c35c5a4986427d38/training/counterfactual.py)，Git blob 为 `21c0033f6f93700d640f90c5097642d07e284082`。调用 verify_clone 与 state_hash 核对可见模型及等时保持基准的初始状态，未把 LIBERO 冒充上游 L1，也没有复制真实仿真器。
3. [几何预测与后验核验](../../bench/recovery.py)属于新适配。考虑夹持跨度、横向误差、候选高度、重复失败、动作时间和控制范围。它不能准确预测接触、篮筐移动或物体身份。多数平移动作得分相同，欠缺面向目标的移动与释放判断。分数是启发式预测，未作为自动选择器。
4. [记忆模块](../../bench/bank.py)适配自[车间仓库的 learn / lookup](https://github.com/terrense/aubo-rua-mujoco-bench/blob/fb62884ec3b365946e3bff3488eea254a16d69b0/benchmark/pairing/recovery_memory.py#L54-L83)。要求异常在先、候选相对等时保持有预期增益、实际选择一致且后续传感器支持变化。症状和局部效果单列，本体、抓点邻域与估计尺寸单列。仅验证局部持物，未把错误物体或最终成功的判分反馈给策略。

[本次记忆](evidence/diagnostic-rua/bank.json)写入 1 条，实时检索命中 0 条。所有回合都从空库开始。无跨局读入。[事后检索探针](lookup.json)用实际写入的记录检查原情境和 8 mm 偏移均命中，120 mm 偏移或症状不同未命中。探针不会调用模型或改变评测。不能据此声称新任务会因记忆而成功。

## 断点、隔离与审计

- RUA 干扰组第六次决策的两次提案都带不合法的空字段。首次运行在第 227 步中止，[原始记录](interrupted/)完整保留。为补齐同一回合的视频，[续跑脚本](../../tools/resume_pair.py)在新隔离客体中按已保存的真实回答重放前缀。逐项核对 12 个请求、227 个控制步和当时输入，额外一次同样的格式修正请求成功，随后继续选择。未改变动作、模型提示或解析器，无人工选点。此为超出原始格式修复上限的诊断续跑。[例外说明](evidence/continuation.json)
- [35 项测试](tests.txt)涵盖隔离、隐藏字段、双请求握手、克隆完整性、反事实分支和误写拒绝。隔离探针分别记录[初次运行](evidence/isolation.json)和[续跑](evidence/isolation-resumed.json)。原始图片、公开 JSON、候选与查询分别按 SHA-256 核对，审计验证本地记录一致性，无法替代服务端签名。
- [物理复现](replays.txt)从相同初态核验全部 1,120 个控制步、35 次决策、105 份决策图片、51 个候选和终局记忆。重放不额外计为样本。[视频核验](video-checks.json)逐帧解码，核对所有运动步的两路画面和 35 次定格的三张输入。全部实验输出、依赖和工作文件保留在 D 盘。
