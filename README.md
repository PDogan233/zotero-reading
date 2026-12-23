# Zotero Reading

与本地Agent阅读论文，默认在首次完整分析及每轮重要讨论后把报告保存为Zotero原生子笔记。有新解释或修正就更新同一份，没有实质变化不重复写；可随时选择只讨论或暂停。每篇维护一份专用报告，保留其他笔记。程序不自行调用模型API，不后台监听聊天。

首轮分析和最终报告包含总结与动机、挑战与解决方法、优点与缺点三个模块。总结与动机明确说明前人做过什么、已有方法的具体不足、本文解决什么及实际验证范围。中文平实、直接、完整，保留必要解释，避免术语堆砌和刻意凝练。可联合阅读同文献下正文与补充PDF，证据保留原文关键摘录及独立页码链接。

阅读日期下面的“核心贡献或理念”先固定放完整、忠实的摘要中文译文，保留作者主张、限定、条件和数值；随后用简短自然语言衔接前人已做内容与本文贡献，不强制拆成“已有工作/本文新增”两栏。译文与代理归纳分别定位，原文未变的译文可复用。后文三个模块展开方法、证据和评价，旧单段core_idea及已保存笔记继续兼容；升级不会自动重写历史报告。

## 安装与运行

推荐独立zotero-reading-0.6.1-skill.zip：把实际文件路径交给本地Agent，说“根据这个ZIP中的zotero-reading/INSTALL.md，为当前Agent安装zotero-reading并完成初始化检查”。Agent解压、确认原生技能目录并安装；支持Windows上的Codex、Claude Code、DeepSeek Harness及已明确技能目录的其他本地Agent。专用.cmd只是可选入口。安装后说“根据zotero-reading帮我看《论文标题》并生成阅读报告”。缺Python、Zotero设置或目录不明时Agent确认所需操作。详见随包INSTALL.md和README.md。

在[正式发行版](https://github.com/PDogan233/zotero-reading/releases/latest)下载完整skill.zip。仓库中的skills/zotero-reading是供构建的技能源目录，直接复制该子目录不包含完整运行时；安装使用Release附件。

需要Python 3.10+、Zotero 10+及一个能执行本地命令、读取PDF的Agent。打开Zotero并启用本机通信。

当前使用本机个人文库，默认中文及UTC+8日期筛选；群组文库尚未实现。

```sh
python -m pip install '.[pdf]'
zotero-reading paths
zotero-reading probe
zotero-reading find '论文标题'
zotero-reading start ABCDEFGH
```

也可不安装，直接在源码目录运行`python scripts/zotero_notes.py`，传相同参数；Windows提供`zotero-report.ps1`。源码已为所需版本时重读本项目规则继续，不因找不到全局安装而停住阅读。安装版才用run.ps1 skill-update；更新器不覆盖私人源码项目。

标题分析指令由Agent转换为find/start，再读PDF与规则。用户采用此默认流程后，Agent每轮重要讨论后整理本轮变化、检查证据并调用autosave，无需反复说保存；只讨论时用manual暂停。首次真实写入仍需Zotero授予权限，安装/更新不触发文献写入。脚本本身不解析或监听聊天。

可以说“这篇先不保存，只讨论”“恢复这篇自动保存”或“以后都改为手动保存”。内部对应save-mode auto/manual，可对单篇--session选择；manual下明确保存本次仍可save。未读来源、未核对的草稿、未归纳重要问答会阻止自动保存，失败保留本地内容并说明原因。

新建会话放在数据目录的`sessions/<主文献key>/`。`--data-dir`或环境变量`ZOTERO_READING_HOME`可指定数据目录；paths显示实际位置。pip安装版默认使用系统用户数据目录，源码版默认使用项目目录。

## 可选的个人文库知识库

安装后，可以对 agent 说「用我的 Zotero 建一个个人知识库」或「在我的文库里找几篇用这项方法的论文」。开启 Zotero 本机通信后，agent 可以从当前个人文库创建便携快照。先用题名、摘要、标签和分类，有阅读报告时一并纳入。也可以把自己的知识库目录放在私人同步文件夹，各机按需刷新本机缓存。操作见技能的 `references/knowledge-base.md`。

## 可选的新文献推荐

对 Agent 说「根据我的 Zotero 知识库，推荐最近尚未收录的优质论文」。结合 Google Scholar、出版方及其他学术源核对证据和影响力，radar inventory/check 从本机个人文库查重与统计期刊，radar record 保存已推荐的私人历史。详情见技能 references/paper-radar.md。不自动导入 Zotero、不写阅读报告、不自行后台定时。

## 按指令更新

0.3.0起，说“检查zotero-reading有没有新版本”只查询；“把zotero-reading更新到最新正式版”才下载和替换。入口为run.ps1 skill-update check/apply，保持原ZOTERO_READING_HOME；发行文件有本地修改时先停止并确认，更新前备份、普通失败尝试恢复旧版，已有阅读成果不改写。

默认公开来源为PDogan233/zotero-reading，更新器查询其最新正式Release；没有正式附件时会说明原因并保留旧版。旧0.2.1先用完整0.3.0包升级一次。发布者见[GitHub发布指南](docs/RELEASING.md)。本版不做后台或自动更新。

也可以说“从GitHub仓库PDogan233/zotero-reading更新到最新正式版，保留原数据目录”。更新后可在原对话要求Agent重读新版SKILL.md及阅读规则并继续；客户端无法发现更新时再刷新或新开会话。规则更新不会自动重写已有报告或Zotero笔记。

## 接续与迁移

start会取回已有程序报告到existing-note.html，供Agent复盘；同时保留本地未保存草稿。只靠Zotero笔记可恢复已保存的阅读成果，完整未保存讨论需要迁移本地sessions。

首次阅读完整核对纳入来源；复盘先读已有笔记和本地报告，再按当前问题回查原文，复用未变化来源的已核实成果。PDF变化、新增材料、证据不足或全面重审时扩大阅读；不为更新开篇重写整篇报告，也不跳过未读来源检查。

用户要求批量升级旧报告时，先区分纯格式修改、局部内容补充与内容重审。格式修改由脚本处理，局部补充只读取所缺材料；复用已有译文和正文，按报告与来源哈希跳过已完成项。具体要求由Skill中的旧报告增量升级指南按需提供。摘要标签只出现一次，不因跨页或引用链接添加“（续）”。文档更新本身不自动改写文库笔记。

同一文库在另一电脑且条目key、PDF指纹一致时，可用`rebind <会话> --dry-run`核对，再显式rebind刷新本地服务和文件路径。不同账户的历史key映射目前需要人工或Agent核对，不能原样重用旧标识。

详见[迁移指南](docs/MIGRATION.md)，阅读规则见[prompts/reading-workflow.md](prompts/reading-workflow.md)。技能源文件位于skills/zotero-reading；独立skill发布包会包含程序脚本和规则。

## 验证与许可

`python -m unittest discover -s tests -v`运行隔离测试，不访问真实Zotero服务。许可证为MIT；发行包仅包含程序、技能、测试与公共文档，不包含PDF、阅读记录或授权缓存。
