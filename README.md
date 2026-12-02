# Minecraft 服务器管理器

Windows 桌面工具，用于部署并启动本机 Forge 与 Fabric 服务端，以及打开常用目录、检查 OptiFine 模组和查看日志。

## 运行

```powershell
python -m pip install -r requirements.txt
python run.py
```

Java 使用 `JAVA_HOME`、系统 PATH 或常见 Windows 安装路径。已有 `config.json` 里的安装路径与启动路径可以继续使用。仅在选择“刷新版本”时连接版本目录。

- **服务器部署**：选择 Forge 或 Fabric、填写游戏版本、选择空目录。阅读并确认 Minecraft EULA 后开始。下载与安装在后台执行。
- **服务器启动**：选服务端目录、类型和最大内存。Java 进程启动和 Minecraft 就绪是两个阶段，等待日志确认。停止会先发送 Minecraft 的 `stop` 指令。
- **文件管理**：打开现有目录。OptiFine 检查先列出候选，确认后才移动，并保留隔离目录里的同名文件。

## 设计与验收

| ImgGen 参考 | 原生界面 |
| --- | --- |
| [部署](docs/ui/mc-deploy.png) | 目录、版本选择、EULA、空日志与部署进度 |
| [启动](docs/ui/mc-launch.png) | Java 启动、状态、日志、停止 |
| [文件管理](docs/ui/mc-files.png) | 文件夹访问、模组检查与确认 |
| [对话框](docs/ui/mc-dialogs.png) | 目录选择、错误、检查结果与退出确认 |

图稿中的示意服务器类型和多余的重复按钮以实际支持的控件为准。

`python -B -m unittest -v` 在 Windows 通过 6 项原生 Qt 与后端测试，涵盖目录选择、EULA、合成下载、无效 JAR、保护已有目录、进程启停、模组冲突、缓存刷新。启动的测试进程是无网络 Python 夹具，真实依赖下载、Forge 安装和游戏服务器未实测。

[Fabric 官方服务端启动器](https://fabricmc.net/use/server/) · [Minecraft EULA](https://www.minecraft.net/en-us/eula)
