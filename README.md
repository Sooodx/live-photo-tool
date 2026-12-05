<div align="center">

# 🎞️ Live Photo Tool · 动态照片工作室

**把相机 / 手机拍摄的高清视频，在浏览器里实时调色、卡点剪辑，一键导出原生 Apple Live Photo & 三星 / 安卓 Motion Photo。**

100% 本地自托管处理 · 零云端上传 · WebGL2 60 fps 实时 3D LUT 调色 · 一行 Docker 秒启

[简体中文](README.md) · [English](README_EN.md)

[![CI](https://github.com/Sooodx/live-photo-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/Sooodx/live-photo-tool/actions/workflows/ci.yml)
[![Docker Pulls](https://img.shields.io/docker/pulls/siuux/live-photo-tool?logo=docker&label=Docker%20Hub)](https://hub.docker.com/r/siuux/live-photo-tool)
[![Docker Image Version](https://img.shields.io/docker/v/siuux/live-photo-tool/latest?logo=docker&label=image)](https://hub.docker.com/r/siuux/live-photo-tool)
[![Platforms](https://img.shields.io/badge/platform-amd64%20%7C%20arm64-blue?logo=linux)](https://hub.docker.com/r/siuux/live-photo-tool)
[![React 19 + FastAPI](https://img.shields.io/badge/stack-React%2019%20%2B%20WebGL2%20%2B%20FastAPI%20%2B%20FFmpeg-6366f1)](#技术栈与目录结构)

<br />

<img src="assets/workspace-grading.png" alt="Live Photo Tool 剪辑调色工作区：4K 实时 GPU 分屏对比、LUT 色卡与自适应音频波形时间轴" width="100%" />

<sub>在浏览器内实时预览 4K 视频 3D LUT 分屏调色、自适应音频波形时间轴与封面帧选择</sub>

</div>

---

## 为什么做这个工具？

用微单、运动相机或手机拍了一段绝佳的 4K 视频（甚至灰片 Log 素材），想裁出最动人的 2–3 秒做成 **实况 / 动态照片** 放进手机相册、发小红书或朋友圈，常常会遇到这些麻烦：

- 手机转实况 App 往往 **暴力压缩画质**、带水印或需要付费订阅；
- 几乎不支持导入自己的 **`.cube` 3D LUT** 与专业曲线调色；
- **iOS 与安卓 / 三星格式不互通**，导出的文件传到手机后经常变成静态图；
- 商业在线工具需要把原始大视频上传到第三方服务器，既慢又担心隐私。

**Live Photo Tool** 就是为此而生的**本地浏览器工作室**：视频全程留在你的电脑或 NAS 里，用 WebGL2 跑出 60 fps 专业级实时调色，再用 FFmpeg 原画质渲染并注入官方规范的配对元数据。

---

## 30 秒快速体验

已发布 `linux/amd64` 与 `linux/arm64`（支持 Apple Silicon / 树莓派 / NAS）多架构镜像，一行命令即可启动：

```bash
docker run -d --name live-photo-tool \
  -p 8080:8080 \
  -v $(pwd)/my-luts:/app/luts/user \
  siuux/live-photo-tool:latest
```

启动后在浏览器打开 **`http://localhost:8080`**，拖入 `.mov` 或 `.mp4` 视频即可开始创作：

<p align="center">
  <img src="assets/import-dropzone.png" alt="拖放导入视频界面" width="88%" />
</p>

> 需要自定义端口、上传大小限制或使用 `docker-compose.yml` 部署，请见下方 [Docker Compose 部署](#docker-compose-部署)。

---

## 核心亮点

### 🎨 WebGL2 60 fps 实时调色与所见即所得
- **3D LUT 引擎与可视化色卡**：内置 4 款可直接商用的 Rec.709 风格 LUT，同时支持导入任意 `33³` 或 `65³` `.cube` 文件（如 V-Log / S-Log / F-Log 还原 LUT），以当前封面帧实时渲染缩略图色卡并持久化保存，换片复用、随时删除。
- **精细色彩与色调控制**：支持 LUT 强度、色温、色调、饱和度、曝光、对比度，以及带**实时亮度直方图**的可拖拽五点色调曲线；WebGL2 预览矩阵与后端 FFmpeg 渲染严格对齐。参数支持点击数值精确输入、双击单项重置与按组一键复位。
- **两种无损对比模式**：按住 `B` 瞬时切换全屏原片，或按 `V` 开启可左右拖拽的**分屏滑块对比（Split Wipe）**。

### ✂️ 波形时间轴与帧级剪辑
- **自适应音频波形**：后端对原声音轨做自适应峰值归一化 + 非线性压缩，即便是环境音偏小的实拍素材也能清晰看见声音起伏，方便听声卡点。
- **高效剪辑体验**：FFmpeg 自动生成流畅代理与缩略图胶片条；时间轴支持非选区遮罩、`1.5s` / `3.0s` 动态照片推荐时长预设、`Ctrl/⌘ + 滚轮` 指针锚点缩放与滚轮横向平移，并可自由拖拽调整预览区、时间轴与调色面板比例。

### 📱 原生双平台动态照片 & 静音导出
<p align="center">
  <img src="assets/export-dialog.png" alt="导出动态照片弹窗：支持 Apple Live Photo、安卓三星 Motion Photo 与静音导出" width="88%" />
</p>

- **Apple Live Photo**：高画质 HEIC 封面 + MOV 短片打包为 ZIP，自动写入配对的 `apple_desktop:ContentIdentifier` XMP 与 `com.apple.quicktime.content.identifier` 元数据，导入 iOS / macOS 照片即可直接识别为实况照片。
- **安卓 / 三星 Motion Photo**：输出单个内嵌 MP4 的高画质 JPG，完整构建 **Samsung SEF v107** Footer 与 **Google Motion Photo Container XMP**，原生兼容三星相册、Google Photos 与主流社交平台。
- **导出前真机级预览**：切至「动态照片预览」可就地切换 `Apple LIVE` / `Android MOTION` 风格，长按画面或按住空格预览动效；还支持一键 **FFmpeg 精确校验**，提前核对最终编码画面与声音。
- **静音导出与实时进度**：支持在时间轴或导出弹窗一键开启**静音导出（移除音轨）**；异步导出实时展示视频编码、封面生成与封装进度，并支持随时中途取消。

---

## 快捷键速查

| 快捷键 | 编辑模式 | 动态照片预览模式 |
| :--- | :--- | :--- |
| `Space` | 播放 / 暂停 | 按住播放动态效果，松开回到封面 |
| `←` / `→` | 逐帧微调（按住 `Shift` 步进 `0.5s`） | — |
| `I` / `O` / `C` | 设为入点 / 设为出点 / 设为封面帧 | — |
| `B`（按住） | 全画面对比原片 | — |
| `V` | 开关分屏对比（Split Wipe） | — |
| `Ctrl` / `⌘` + 滚轮 | 以指针为中心缩放时间轴 | — |
| `Esc` | — | 停止预览并返回封面 |

---

## 手机导入小贴士

- **Apple Live Photo（ZIP）**：解压得到同名的 `.heic` 和 `.mov` 后，在 macOS「照片」中同时拖入，或通过 AirDrop / iCloud 照片一同导入 iPhone，相册会自动合成为一张实况照片。
- **安卓 / 三星 Motion Photo（JPG）**：**请务必以「原文件 / 原图」方式传输**（如数据线、局域网直传、网盘原文件或微信“文件”发送）；普通聊天发图会重新压缩 JPEG 并剥离尾部内嵌视频。
- **时长建议**：选区可覆盖整段素材，但 iOS / 安卓相册通常对 **1.5–3.0 秒** 的动态照片兼容性最佳。

---

## 内置风格 LUT

调色面板默认选择「原片」，并内置 4 款 CC0 1.0 协议的 Rec.709 SDR 风格 LUT（青橙电影、柔和人像、暖调复古、高反差黑白），开箱即用。Log 或 HDR 素材建议导入对应机型的 Rec.709 还原 `.cube` LUT。详见 [内置 LUT 来源、版本和许可证](backend/luts/builtin/README.md)。

---

## Docker Compose 部署

克隆仓库后，在根目录直接启动即可持久化会话缓存与个人 LUT 库：

```bash
git clone https://github.com/Sooodx/live-photo-tool.git
cd live-photo-tool
docker compose up -d
```

也可直接拉取预构建镜像（将 [docker-compose.yml](docker-compose.yml) 中的 `build: .` 替换为 `image: siuux/live-photo-tool:latest`）。

### 目录挂载与环境变量

| 配置项 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `./workspace:/app/workspace` | — | 视频会话与临时代理目录，关闭页面或超期后自动清理 |
| `./my-luts:/app/luts/user` | — | 持久化 LUT 库；网页上传的 `.cube` 存于 `uploads/`，也可手动放入 `.cube` 后刷新选用 |
| `MAX_UPLOAD_SIZE_GB` | `4` | 单个视频最大上传体积（GB） |
| `SESSION_TIMEOUT_HOURS` | `1` | 无活动会话自动清理超时（小时） |
| `PORT` | `8080` | 服务监听端口 |

---

## 本地开发与测试

环境要求：`uv`、Python 3.11、`ffmpeg`、`ffprobe`、Node.js ≥ 22.13 与 `pnpm`（版本见 `frontend/package.json`）。

**前后端热更新启动（两个终端）：**

```bash
# 终端 1：后端 FastAPI（端口 8080）
cd backend && uv sync && uv run uvicorn app.main:app --reload --port 8080

# 终端 2：前端 Vite（端口 5173，自动代理 /api）
cd frontend && pnpm install && pnpm dev
```

**运行自动化测试套件：**

```bash
# 后端 API 集成测试（38 项，含真实 FFmpeg 渲染、波形、LUT 与双格式封装校验）
cd backend && uv sync --all-groups && uv run pytest -v

# 前端类型检查与色彩/曲线引擎单元测试（14 项）
cd frontend && pnpm exec tsc --noEmit && pnpm test
```

---

## 技术栈与目录结构

- **前端**：React 19 · TypeScript · Vite 7 · Tailwind CSS v4 · WebGL2（自研 3D LUT / 色彩矩阵 / 五点曲线着色器与直方图计算）
- **后端**：Python 3.11 · FastAPI · Uvicorn · Pydantic v2 · `uv` · FFmpeg / FFprobe · `pillow-heif`
- **交付**：Docker 多阶段构建，单容器同时托管前端静态资源与后端 API，支持 `amd64` / `arm64`。

<details>
<summary>查看仓库目录结构</summary>

```text
live-photo-tool/
├── assets/                 # README 展示截图
├── backend/
│   ├── app/
│   │   ├── main.py         # FastAPI 入口与静态资源托管
│   │   ├── config.py       # 环境变量和运行目录
│   │   ├── schemas.py      # Pydantic v2 请求/响应模型
│   │   ├── routers/        # 会话、LUT 与媒体渲染/导出 API
│   │   └── services/       # FFmpeg、Live/Motion Photo 封装、LUT 与会话管理
│   ├── luts/builtin/       # 内置 CC0 风格 LUT 及许可证
│   ├── luts/user/          # 本地用户 LUT 库（运行时创建）
│   └── tests/              # 真实 FFmpeg/HEIF 集成测试
├── frontend/
│   ├── src/
│   │   ├── components/     # 监看器、分屏对比、波形时间轴、调色面板、导出弹窗
│   │   ├── engine/         # WebGL2 3D LUT、色彩矩阵、色调曲线与 .cube 解析器
│   │   └── hooks/          # 会话、进度流、快捷键与渲染调度 Hooks
│   └── package.json
├── Dockerfile
└── docker-compose.yml
```

</details>

---

如果这个项目帮到了你的摄影或日常分享工作流，欢迎点一个 **Star ⭐** 支持一下！也欢迎提 Issue 或 PR 一起完善更多玩法。
