# 已结束批次的离线分析

这四个脚本来自 32 局本地消融的后处理，目录改由环境变量指定。没有模型或模拟器调用。请从 CrossBench 根目录运行，使用 Python 3.11 以上。将 ABLATE_VIEW 指向独立的可写副本，保留 Git 内的原始归档。脚本会覆盖副本中的同名分析表，新增文件不会自动获得校验摘要。

| 脚本 | 需要的输入 |
|---|---|
| diagnose.py | ABLATE_VIEW 下的 verified.json 和 replay.json，生成干预、候选和区域对照表 |
| decode.py | ABLATE_VIEW 下的视频及元数据，使用本地 imageio_ffmpeg 解码 |
| gate.py | ABLATE_VIEW、ABLATE_RAW 原始回合目录，以及可导入实测版 RUA 的 Python 环境和 NumPy、Pillow |
| postcheck.py | ABLATE_VIEW、ABLATE_RAW、ABLATE_WORK 本机原始采样、日志和运行清单。此脚本针对该批握手中断和续跑，不用于新实验。重新导出后须检查日志中的路径信息 |

原始回合没有随 Git 上传。仅验证已发布的档案可执行 python -I -B tools/check_ablate_archive.py。
