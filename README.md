# CodexBridge · 协作空间

在 Codex 桌面端左侧打开 **协作空间**，把多个本地项目编成一个空间，再按需求派工、看方案、定向返工和验收。空间名、项目和关联目录都由你选择。

[产品说明](docs/PRD.md) · [原帖与 GitHub 调研](docs/调研.md) · [对话指令](.agents/skills/bridge/SKILL.md)

## 已安装时如何使用

1. 在 Finder 按 `⌘⇧G`，输入 `~/Applications`，双击 **协作空间.app**。也可以在终端运行下面的命令。
2. 在新开的 Codex 窗口中点击左侧 **协作空间**。启动器会尝试自动打开这个入口。原先从 Dock 打开的普通窗口保留原样。
3. 第一次进入会直接看到创建页。输入空间名称，搜索并勾选需要的 Codex 项目。点开项目旁的目录数量，取消不需要的目录，点 **创建空间**。
4. 在看板中点 **新建需求**，写业务目标和共同验收条件。为每个执行目标添加任务范围。有硬依赖时勾选前置任务。点 **保存需求** 只保存草稿，不调用模型。
5. 点击需求卡，选择 **只读规划** 或批量规划，检查仓库和指令后确认发送。看完方案，再按项目或批次执行。项目详情里可查看测试、工作区差异文件、风险和历史，也可以单独调整方案或返工。
6. 所有项目自测通过后，登记真实联测结果和证据。联测通过后再点 **确认验收**。验收不触发 Git 提交、合并或发布。
7. 点击左上角 **协作空间** 返回总览。可新建第二个空间，或在 **空间设置** 中改名、增减项目。右上角 × 返回原生界面。退出增强实例时先等派发完成，在该窗口按 `⌘Q`。

```sh
open "$HOME/Applications/协作空间.app"
```

举例来说，可以建一个“搬站平台”空间，关联流量、服务端、迁移和前端项目。若流量项目附加了前端目录，同时你又勾选了独立前端项目，就在流量项目下取消前端目录。一个空间内同一仓库只归属一个项目，不同空间可以复用它。

## 安装与部署

本工具是单机 macOS 应用。安装范围仅为当前用户。无需管理员权限、Node 前端依赖、独立 Web 服务或数据库服务。

### 1. 确认环境

- 官方桌面应用位于 `/Applications/ChatGPT.app`，可以打开 Codex 工作界面。增强窗口使用独立的桌面配置，首次使用若出现登录提示，在该窗口自行登录。
- Python 3.9 或更高、Git、已安装并配置好的 Codex CLI。运行时只依赖 Python 标准库。使用 nvm 的机器请在能运行 `codex` 的终端安装。
- 实测组合为 macOS 27.3、ChatGPT 26.1218.51550、Codex CLI 0.175.0、Python 3.9.6。CLI 需支持 `app-server --stdio` 和实验性的 `project/list`。桌面 DOM 随版本可能变化。

```sh
cd "$HOME/Desktop/LLM_Project/CodexBridge"
test -x /Applications/ChatGPT.app/Contents/MacOS/ChatGPT
python3 --version
git --version
command -v codex
codex --version
python3 -B space_cli.py catalog
```

最后一条只请求项目清单，不发模型任务。它会显示本机项目名和路径，请勿将输出公开分享。如果从其他目录安装，把 `cd` 目标换成实际源码根目录。

如果还没安装 Codex CLI 且使用 npm，可运行 `npm install --global @openai/codex`。使用 `codex login status` 检查登录状态，需要登录时运行 `codex login`，然后重新检查清单。公司受管环境请沿用已有安装渠道和认证设置。

### 2. 安装并启动

```sh
python3 -B install.py --launch
```

仅安装时去掉 `--launch`。安装器将运行代码和静态资源复制到 `~/Applications/协作空间.app`，记录安装时使用的 Python 和 Codex 命令所在目录。安装完成后可关闭安装终端，运行不依赖源码目录。不要删除安装时选用的 Python 和 Codex 环境。

安装器只替换带有本工具标识的同名应用。不会改动官方应用包、全局 Git 配置、全局 Skill 或登录项。开发调试时也可以从源码根运行 `python3 -B desktop.py` 或双击 `启动协作空间.command`，这种方式需要保持终端运行。

### 3. 验证启动

```sh
tail -n 20 "$HOME/Library/Logs/CodexBridge/desktop.log"
python3 -B space_cli.py spaces
```

日志出现“「协作空间」已挂载”表示已找到左侧入口。打开新建空间或空间设置后，日志应显示读取到的项目数。第一次 `spaces` 为空是正常的。正式安装不会预置演示需求，也不会接管旧会话。

### 4. 更新和卸载

更新前让正在执行的任务收尾，在增强窗口按 `⌘Q` 退出该实例。取得新代码后回到源码根目录，再运行 `python3 -B install.py --launch`。桌面端更新或更换 nvm、Python 版本后也可这样重新安装。空间数据保存在应用包外。

卸载时先退出增强窗口，再运行以下命令。启动器会移到废纸篓，空间、独立桌面配置和日志保留。也可以从 Finder 手动将用户应用目录中的“协作空间”移到废纸篓。

```sh
python3 -B install.py --uninstall
```

## 工作方式与数据

| 位置 | 用途 |
| --- | --- |
| `~/Applications/协作空间.app` | 当前用户安装的启动器及代码副本 |
| `~/Library/Application Support/CodexBridge/.bridge/spaces.json` | 首次保存后生成的空间、需求、绑定线程、回执和证据。备份前先停止派发 |
| `~/Library/Application Support/CodexBridge/Desktop/` | 增强窗口独享的桌面配置。可能含登录状态，请勿共享 |
| `~/Library/Logs/CodexBridge/desktop.log` | 启动和挂载诊断。调试源码时日志在终端 |

- [启动器](desktop.py) 通过 [CDP 管道](cdp_pipe.py) 启动独立桌面实例，在应用主窗口的隔离上下文中挂载[侧栏入口](desktop/inject.js)和[可交互看板](desktop/board.js)。不监听公网或本机 TCP 调试端口。保持官方 `app.asar` 原样。
- [项目目录](project_catalog.py) 来自本机 Codex。多目录项目可选择单个目录或整个已关联集合。非 Git 根目录可关联用于查看，派工前会验证独立 Git 根。目录不匹配、仓库被占用、工作区含未确认修改或回执过期时拒绝继续。
- [任务控制](desktop_api.py) 通过 [App Server](transport.py) 分别启动或恢复执行线程。规划只读，实施仅申请选定仓库的写权限，最多同时运行 4 个执行线程。命令沙箱禁止联网和提权，可能影响依赖下载及临时文件。模型调用仍需正常网络和授权，外部插件及钩子有自己的权限。
- 看板定时读取任务快照。刷新按钮复核实际工作区，联测和验收时再次校验。上游返工会使已声明依赖的任务进入待复核，原联测结论失效。自测是执行线程的回执，跨项目联测目前由人或可信测试系统完成后登记。看板不接受任意 shell 命令。
- 旧单工程命令的 `.bridge/state.json` 与 Markdown 快照不会自动导入新空间。对话和新看板共同使用 `space_cli.py`，不要把旧版本的 `bridge.py board` 当成空间数据源。

## 在对话中精确派工

在本仓库内可用 `$bridge`。先读取空间及目标名称。多个空间可以各自拥有 F1，遇到同名空间请使用空间 ID。下方命令只查询或预览，请替换为实际空间名、需求和项目目标。

```sh
python3 -B space_cli.py --help
python3 -B space_cli.py list --space '版本交付'
python3 -B space_cli.py show F1 @web --space '版本交付'
python3 -B space_cli.py plan F1 @web --space '版本交付'
python3 -B space_cli.py plan F1 @web --note '只读追问，列出相关测试路径' --space '版本交付'
python3 -B space_cli.py revise F1 @web '只补充空结果回归测试' --space '版本交付'
```

仅在确定要真实派发时为 `plan`、`run`、`revise` 加 `--send`。正在执行的轮次不能插入指令，等回执后再定向追加。

若只读派发受阻，且用户已明确确认有独立的本地访问证据，可用 `confirm-access F1 @web --space '版本交付' --evidence '实际核查依据' --confirm` 单独登记。该操作只更新当前需求下的一个项目，保留原阻塞历史，不再读取项目或重新派发。看板单列人工确认数。人工确认不能作为模型回执、实施方案、依赖完成或联测通过的依据。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 原窗口看不到入口 | 从用户应用目录启动“协作空间”，切换到它启动的新窗口，展开左侧栏。普通实例没有注入 |
| 日志停在等待侧栏 | 确认已进入 Codex 主界面并展开侧栏。核对桌面版本和 `desktop/inject.js` 的导航锚点。不要为此退出其他正在工作的窗口 |
| 项目为空、项目读取失败 | 在源码目录执行 `python3 -B space_cli.py catalog`，确认本机 Codex 项目已建立、CLI 能运行且支持 `project/list`。环境路径变化后重装 |
| 重复目录或任务不能执行 | 展开多目录项目选择归属。检查目录是否为 Git 根、当前是否有任务占用，以及工作区是否包含未确认改动。保留用户修改，先审查差异 |
| 提交被 UserPromptSubmit 钩子拦截 | 任务停在提交阶段。保留阻塞记录，请项目管理员核对该项目是否允许 Codex 提交此类任务。获准后只重试该目标 |
| 项目内有嵌套工作树 | 只读规划可核对同仓登记的子工作树。独立嵌套仓、变动的子模块和含嵌套工作树的写入仍会被拦截 |
| 连接中断或回执超时 | 先查看详情、原线程和工作区，确认上轮结果。不要重复下发写入。启动器异常结束留下的运行中标记暂不自动解除 |

## 开发验证

```sh
python3 -B -m unittest discover -v
python3 -B smoke_desktop.py
```

第一条执行离线测试。第二条会短暂启动独立的真实桌面窗口，使用临时 Git 仓库、模拟项目清单与固定回执，自动验证点击、创建空间、派工、返工、验收和退出恢复。不会向业务项目派工。
