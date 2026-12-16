# ffmpeg-base

为 macOS 和 Windows 应用提供 FFmpeg SDK，包含共享库、开发文件、`ffmpeg`、`ffprobe` 和 CMake 配置。

[Releases](https://github.com/lazyreno/ffmpeg-base/releases) · [问题反馈](https://github.com/lazyreno/ffmpeg-base/issues)

## 支持范围

| 项目 | 配置 |
|---|---|
| FFmpeg | 8.1.2 |
| 构建形式 | 共享库和命令行工具 |
| 许可模式 | GPL |
| 库组件 | avcodec、avformat、avutil、swscale、swresample、avdevice、avfilter |
| 外部依赖 | 包含 libx264、libx265、libvpx、libaom、libopus 等，完整列表见 [组件配置](config/ffmpeg-profile.json) |

| 平台 | 架构 | 最低系统目标 |
|---|---|---|
| macOS | arm64、x86_64 | macOS 11.0 |
| Windows | x86_64 | Windows 7（6.1） |
| Windows | arm64 | Windows 10（10.0） |

表中为构建声明的最低系统目标，应用的实际支持范围仍需结合运行库、驱动及实机验证确认。各平台的组件和能力记录在 SDK 的 `components.json` 中。

## 获取 SDK

从 Releases 选择对应平台的 ZIP，同时下载同名 `.sha256` 文件。文件名格式为：

```text
ffmpeg-sdk-8.1.2-v<SDK版本>-<平台>-<架构>.zip
```

`8.1.2` 为 FFmpeg 版本，`v<SDK版本>` 为独立的 SDK 发布版本。平台和架构组合为 `macos-arm64`、`macos-x86_64`、`windows-x86_64`、`windows-arm64`。

下载后，在 macOS 使用 `shasum -a 256 文件名.zip`，或在 Windows PowerShell 使用 `Get-FileHash 文件名.zip -Algorithm SHA256`。将输出与同名 `.sha256` 文件的第一列比较，一致后解压。

| 路径 | 内容 |
|---|---|
| `include/`、`lib/` | 头文件和链接库 |
| `bin/` | ffmpeg、ffprobe 及运行时共享库 |
| `cmake/` | CMake 包配置和 `FFmpeg::` 导入目标 |
| `components.json` | 本平台构建包含的组件和能力 |
| `manifest.json` | SDK 版本、源码及目标平台信息 |
| `licenses/` | FFmpeg 和外部依赖的许可文本 |

## 使用方法

将以下配置加入已有应用的 `CMakeLists.txt`，将 `my_app` 替换为实际目标名：

```cmake
find_package(FFmpeg CONFIG REQUIRED)
target_link_libraries(my_app PRIVATE
    FFmpeg::avformat
    FFmpeg::avcodec
    FFmpeg::avutil)
```

其他组件按需链接，例如 `FFmpeg::swscale`、`FFmpeg::swresample`、`FFmpeg::avdevice` 和 `FFmpeg::avfilter`。配置应用时指定 SDK：

```bash
cmake -S . -B build -DFFmpeg_DIR="/path/to/ffmpeg-sdk/cmake"
cmake --build build --config Release
```

应用打包时，应部署所需的运行时共享库及依赖，文件位于 SDK 的 `bin/`。Windows 将 DLL 放到应用可加载的位置；macOS 按应用包结构处理动态库路径和签名。

也可以直接使用随包工具。以下以 macOS 为例，路径替换为实际解压目录：

```bash
sdk_dir="/path/to/ffmpeg-sdk"
"$sdk_dir/bin/ffmpeg" -version
"$sdk_dir/bin/ffprobe" -version
```

CMake 同时提供 `FFmpeg_RUNTIME_DIR`、`FFmpeg_FFMPEG_EXECUTABLE` 和 `FFmpeg_FFPROBE_EXECUTABLE`，供应用定位运行库和工具。

FFmpeg 和各依赖的许可文本随包保存在 `licenses/`。
