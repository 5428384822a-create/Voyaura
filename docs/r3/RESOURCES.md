# R3 资源与实际能力

- ComfyUI：`Comfy-Org/ComfyUI`，固定commit `892d255e7ad412fb318edad0a06b4e7b667f9ccc`。官方仓库许可文件随安装代码保留；未修改/重分发其二进制。
- checkpoint：`Comfy-Org/stable-diffusion-1.5`，revision `9cfd069101959ca3828bf9c04a4419870832b74f`，文件 `v1-5-pruned-emaonly-fp16.safetensors`，2,132,696,762字节；SHA256 `e9476a13728cd75d8279f6ec8bad753a66a1957ca375a1464dc63b37db6e3916`；许可 `creativeml-openrail-m`，使用者需遵循其使用限制。模型权重不进入Git/发行包。
- PyTorch `2.11.0+cu128`、torchvision `0.26.0+cu128`；真实CUDA验证GPU为RTX5060 Laptop 8GB；已安装环境固定在 `infra/models/r3-comfy-windows.lock`。该锁为版本锁，模型权重另做SHA256校验；不宣称锁文件所有下载均有pip哈希锁。
- 工作流只用核心节点，缩放最长边512、SD1.5 VAEEncode/KSampler20步/VAEDecode/SaveImage，不下载LoRA。默认关闭付费API节点/自定义节点。风格目录是prompt配方；只实测“水彩明信片”路径及固定模型，效果不能等同于所有风格已达到专业美术标准。
- 公共摄影：`web/public/discover/hangzhou.webp`，摄影Takashishin，CC BY4.0；原作链接在 `web/public/discover/credits.html`。验收照片添加了明确测试EXIF，视频由该摄影合成1.2秒，均为软件测试材料，不是用户相册/真实到访证据。截图与导出作品应保留此来源说明。
- Windows工具仅从原项目复制公共二进制及必需DLL到本轮独立工具目录，未复制配置/密码/媒体/数据库；文件哈希见native-tools.json。Redis/MinIO/FFmpeg等独立实例未替换原项目服务。

原始公开资源：<https://github.com/Comfy-Org/ComfyUI>；<https://huggingface.co/Comfy-Org/stable-diffusion-1.5>；<https://github.com/redis-windows/redis-windows>；<https://min.io/>；<https://www.gyan.dev/ffmpeg/builds/>。工具和模型下载、许可证遵从须与本项目源码许可分别处理。
