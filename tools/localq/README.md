# 本机视觉推理 · Qwen3.5-0.8B

独立 D 盘目录。只提供模型推理和合成双色图检查。没有评测数据、仿真器、排行榜接口或模型密钥。

- [Qwen 官方模型](https://huggingface.co/Qwen/Qwen3.5-0.8B)
- [ggml-org 官方 GGUF 发布](https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF/tree/1c0b5292de5ccd62235595d1557c0d70d46c3d9d)，使用 563,036,064 字节 Q4_0 权重及 115,923,616 字节 Q8_0 视觉投影。official.py 按公开发布的 LFS SHA-256 校验两个文件，完整校验后才在 model 子目录发布。
- Docker 可用时运行 [llama.cpp CPU server](https://github.com/ggml-org/llama.cpp/blob/master/.devops/cpu.Dockerfile)，网络 none，阻止容器出网，仅读取 model 子目录。local_proxy.py 只监听 127.0.0.1，通过 docker exec 和容器内 curl 的标准输入转交 JSON 图文任务。
- [Windows 原生备用版](https://github.com/ggml-org/llama.cpp/releases/tag/b13755) 使用 CPU x64，按 GitHub 发布 SHA-256 校验。启动参数 --offline，禁止使用任何远程 URL 输入。此方式无容器级网络隔离。
- HTTP 地址 http://127.0.0.1:18089/v1/chat/completions 。模型名 qwen35-local，单请求并发，4096 上下文含输出，建议 max_tokens 256，每图最多 256 个视觉 token，temperature 0，chat_template_kwargs.enable_thinking=false，stream=false。只支持本地 PNG/JPEG data URL，不传云端凭据。
- llama.cpp 运行缓存和进程工作区在此目录，启动仅集合必要的环境变量。没有开机自动运行或 Windows 服务。

将 tools/localq 中的脚本复制到 D 盘工作目录下名为 localq 的独立目录。建议使用 Python 3.12。首次在该目录执行 `python -B official.py` 获取权重和视觉投影，下载分片和拼接文件会同时占用空间。容器需要预先提供镜像。原生路径需要下载上述 Windows 发布版的 llama-b13755-bin-win-cpu-x64.zip，保存为 native.zip 并解压到 native/，启动脚本检查压缩包摘要。本机使用原生服务。镜像下载中断，没有完成容器验证。禁止将权重、运行缓存和凭据加入评测仓库。

准备好后可执行以下命令。机器内存较低，先运行 status.py 观察资源。已有服务时不重复启动。D 盘自带 Python 含 Pillow。

```powershell
$py='D:/anaconda/envs/feng/python.exe'
& $py -I -B status.py
# 无服务并确认 Docker 镜像就绪时
& $py -I -B launch.py docker
# 或在 Docker 镜像不可用时用原生 CPU，二选一
# & $py -I -B launch.py native
# 运行本地双色图检查，不执行 benchmark
& $py -I -B smoke.py
```

visual_smoke.json 保存两张互换左右颜色的合成图的真实模型输出、耗时和 token 数。该结果只证明图文通路，不能推断其抓取能力。
