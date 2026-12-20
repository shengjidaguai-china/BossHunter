BossHunter portable package (Windows x64)
=========================================

首次使用
--------
1. 解压本目录到任意位置（例如 D:\BossHunter）。
2. 双击 scripts\start_windows.ps1（或在文件上右键 > 使用 PowerShell 运行）。
3. 工作台会在浏览器中打开：http://127.0.0.1:8686

无需安装 Python、Node.js、Git，也无需运行 npm/pip 命令——运行所需的
Python、依赖、前端资源与 Node.js（patchright 自带）已全部包含在内。

数据保存
--------
配置（config.yaml）、岗位数据（data/）和 AI 凭据（单独存放的隐藏文件
.config.credentials.yaml）都保存在本目录，关闭、再次启动及版本更新后
都会保留。升级版本时解压新包后，把旧目录的 config.yaml、data/ 和
.config.credentials.yaml 复制到新目录即可；如果没有复制凭据文件，
请在新包的工作台中重新配置 AI 服务商与 API Key。

Chrome
------
岗位采集需要 Chrome 及远程调试。启动器会自动启动一个专用 Chrome
窗口（独立用户目录，不影响日常使用的 Chrome）。请在浏览器中手动
登录招聘平台并完成 AI 配置——所有发送都需人工确认。

常见问题
--------
- 提示"使用 PowerShell 运行"被阻止：右键脚本 > 属性 > 勾选"解除锁定"，
  或在 PowerShell 中执行：
  powershell -ExecutionPolicy Bypass -File scripts\start_windows.ps1
- 提示端口 8686 被占用，或提示端口已被其他 BossHunter 实例/服务占用：
  启动器不会复用无法确认属于本目录的工作台。请关闭占用 8686 的实例或
  程序后重试；如需改用其他端口，可运行：
  powershell -ExecutionPolicy Bypass -File scripts\start_windows.ps1 -Port 8787
- 启动失败或工作台未就绪：查看本目录下的 workbench.log 获取后端日志，
  排查后再重试。
- 提示找不到 Chrome：安装 Chrome 后重新运行启动器。
- 双击后窗口一闪而过：请按上述方式在 PowerShell 中运行，查看错误信息。
