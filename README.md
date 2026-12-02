# AstrBot 多平台内容解析器

<p align="center">
  <img src="https://raw.githubusercontent.com/Qfxaile/astrbot_plugin_multi_parser/main/logo.png" alt="AstrBot 多平台内容解析器" width="180">
</p>

<p align="center">自动识别聊天消息中的内容链接，并发送作品信息、图文、视频或音频。</p>

<p align="center">
  <a href="https://github.com/Qfxaile/astrbot_plugin_multi_parser/releases"><img src="https://img.shields.io/badge/version-v2.1.0-2f6f5e" alt="Version v2.1.0"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-%3E%3D3.10-3776ab" alt="Python 3.10+"></a>
  <a href="https://astrbot.app/"><img src="https://img.shields.io/badge/AstrBot-plugin-4c78a8" alt="AstrBot Plugin"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2f6f5e" alt="MIT License"></a>
</p>

<div align="center">
  <img src="https://count.getloli.com/get/@Qfxaile-astrbot_multi_parser?theme=moebooru" alt="访问次数">
</div>

<p align="center">
  <a href="#功能与支持">功能与支持</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#配置">配置</a> ·
  <a href="#登录管理">登录管理</a> ·
  <a href="#常见问题">常见问题</a>
</p>

> [!NOTE]
> 本项目是 AstrBot 第三方社区插件，不属于 AstrBot 官方项目，也不受相关内容平台赞助、认可或维护。

## 功能与支持

- 无需命令，直接发送受支持的链接或分享卡片即可触发解析。
- 支持常见视频、直播、图文、文章、帖子及短链接。
- 图片保持源文件质量，不主动缩放或转码。
- 支持普通消息、阈值合并与始终合并三种图文发送策略。
- 发送视频前探测体积，超限或发送失败时可提示、发送直链或尝试上传群文件。
- 可过滤解析结果中的网页链接，不修改用户发送的原消息。
- 可选将解析结果写入当前 AstrBot 会话，并选择仅保留文字或同时保留图片；默认关闭。

| 平台 | 视频 | 图文 | 短链与其他内容 |
| --- | --- | --- | --- |
| Bilibili | BV、AV | Opus、动态、专栏、会员购详情 | `b23.tv`、`bili2233.cn`、直播间、番剧/电影/纪录片介绍、会员购票务/商品/工房/市集链接 |
| 抖音 | 视频、直播 | 普通图文、Slides、商城商品标题与主图 | `v.douyin.com`、`jx.douyin.com`、抖音商城长链、汽水音乐 |
| 番茄小说 | 不支持 | 小说标题、作者、简介与封面 | `changdunovel.com/t/...` 公开分享链接 |
| 小红书 | 视频笔记 | 图文笔记 | `xhslink.com`、`xhslink.cn`、部分 JSON 分享卡片 |
| 贴吧 | 首帖视频 | 楼主首帖正文 | `tieba.baidu.com/p/<帖子ID>` |
| 微博 | 普通视频、视频页、TV | 微博、转发、长文章 | 桌面端、移动端及 API 分享链接 |
| 微信 | 视频号 | 公众号文章 | 视频号短链及已带令牌的预览长链 |
| 小黑盒 | 帖子和游戏视频 | 社区帖子、游戏截图 | BBS/API 分享链接、游戏信息 |
| 知乎 | 正文内视频 | 问题、回答、文章、想法 | `link.zhihu.com`、页面数据回退 |
| GitHub | 不支持 | 公开仓库 OpenGraph 卡片 | 仅仓库主页，不解析 Issue、PR、文件等子路径 |
| 腾讯频道 | 帖子内视频 | 帖子正文与完整图片 | 仅解析 QQ 中的帖子 JSON 分享卡片 |
| QQ空间 | 公开说说视频 | 公开说说正文与图片 | `h5.qzone.qq.com/ugc/share/`，无需登录 |
| Pixiv（默认关闭） | 不支持 | 公开插画作品 | `pixiv.net/artworks/<作品ID>`、旧版 `illust_id` 链接 |

> [!IMPORTANT]
> 当前不支持 TikTok，也不解析 Bilibili 音频、独立音轨或 `au` 号。直播仅展示直播间信息，不提取或转发持续直播流；番剧、电影和纪录片仅展示作品介绍，不获取或发送视频。

抖音直播接口返回空内容或无法解析为 JSON 时，插件会尝试从公开直播页提取直播间信息。

## 快速开始

### 环境要求

| 项目 | 要求 |
| --- | --- |
| AstrBot | 建议使用最新稳定版 4.x |
| Python | 3.10 或更高版本，与 AstrBot 运行环境一致 |
| 网络 | 能够访问目标内容平台及其媒体 CDN |
| 依赖 | 安装插件时由 AstrBot 读取 `requirements.txt` |

### 插件市场安装

优先通过 AstrBot WebUI 的插件市场安装。安装或更新后，在插件管理页面重载插件，并按需调整配置。

### 手动安装

在 AstrBot 根目录执行：

```powershell
Set-Location data/plugins
git clone https://github.com/Qfxaile/astrbot_plugin_multi_parser.git astrbot_plugin_multi_parser
```

随后参考 [AstrBot 插件指南](https://docs.astrbot.app/dev/star/plugin-new.html) 完成依赖安装，并在 WebUI 中重载插件。

### 平台扩展约束

平台解析器的普通 HTTP 请求统一通过 `BaseParser.http_client()` 创建客户端，
以复用统一的超时、平台代理和重定向安全策略。GitHub、Pixiv、番茄小说、QQ
空间和腾讯频道属于简单平台，必须使用该入口，不要在解析器中直接创建
`httpx.AsyncClient`。微博、抖音、小红书和 B 站因 Cookie、签名或多客户端生命周期
可以保留专用客户端，但仍须复用 `core/http.py` 的 URL、Cookie、代理和响应边界。

修改平台 HTTP 装配后，请运行 `tests/test_architecture_dependencies.py` 中的架构
测试，确认简单平台没有回退到独立客户端，并保持平台适配器不依赖服务层。

## 配置

基础配置可在 AstrBot 插件配置页面修改。插件管理中的「平台配置」页面提供平台侧栏、平台启用开关、解析类型细分开关及 Cookies 编辑；支持扫码登录的平台也可直接在对应详情中登录。开关变更立即生效，凭据输入框按 Enter 保存。解析类型设置只存于插件数据，不会出现在原生配置表单中。平台详情和凭据设置作用于当前 AstrBot 实例。

插件设置页也可以管理现有的原生配置，保存后立即用于后续操作。

| 菜单 | 配置内容 |
| --- | --- |
| 发送方式 | 合并转发、消息上限、视频直发与回退、输出链接过滤、OneBot 表情回应 |
| AI 与会话 | 分享读取模式、会话记录、AI 总结及提示词。总结模型从当前 AstrBot 实例已加载的聊天模型中选择 |
| 黑白名单 | 使用统一模式，按群聊或所有私聊配置平台和解析类型；支持实时生效的规则模板 |
| 网络设置 | 请求与视频大小检查超时、图片下载并发、HTTP/HTTPS 代理地址和逐平台代理开关 |
| 工作台 | 解析、发送、失败与 AI 总结 Token 概览，可切换时间范围并查看逐日数值 |
| 插件日志 | 分页查看全部自动解析记录，显示发送人标识、名称和内容类型；可按时间、来源、平台、内容类型和结果筛选，搜索群 ID、UMO、发送人标识或名称、链接或错误，并分批写入文件导出当前筛选的全部记录 |
| 关于 | 当前安装版本、作者和可折叠的版本更新记录；可复制仓库地址到浏览器打开 |

开关和下拉框改动后自动保存，文本与数字输入框按 Enter 保存，提示词用 Shift + Enter 换行。使用平台代理时，先填写代理地址再开启对应平台。

一条消息包含多个链接时，按原有优先级选择第一个已启用的解析候选。短链在跳转后判定类型，命中已关闭的类型时会静默跳过，并继续检查其他链接。QQ 表情回应在确认有可发送的解析内容后、发送前触发。

工作台统计、插件解析日志及 AI 总结 Token 用量在后台写入 AstrBot 插件数据目录中的 SQLite，不阻塞解析和投递。插件正常卸载时等待已排队的数据写完；已写入的数据在重载或重启后保留，不设日志条数或统计时间上限。工作台默认展示近 14 天，也可查看今天、近 7 天、近 30 天或全部时间。发送数按产生投递的解析结果计数，不按消息条数计数；交由 AstrBot 发送的消息不代表客户端已签收。Token 统计仅覆盖插件的 AI 总结调用，不包括 AstrBot 主对话及按需阅读工具调用。Provider 返回用量信息时记录精确值，否则按提示词和总结文本字符数估算，图片 Token 不纳入估算。

插件日志仅在 AstrBot 管理界面展示，由 SQLite 筛选和分页，时间按记录时的服务器本地时间显示。新记录可区分适配器实例、群聊和私聊，并记录发送人标识、显示名与内容类型（视频、图文、文章、文本或未知）；列表优先显示发送人标识，并在有名称时同时显示，详情展示完整 AstrBot 会话标识（UMO）、解析平台、最多 3 条脱敏候选链接、结果、耗时与错误原因。日志不保存消息正文；UMO 和发送人标识可能包含群或用户身份信息，请勿直接公开日志。新记录剔除 URL 凭据与片段，并隐藏所有查询参数值。导出文件为 UTF-8 CSV，按批次写入文件并包含当前筛选条件匹配的全部记录；需使用支持浏览器文件写入 API 的浏览器。升级保留旧记录，原来没有保存的群 ID、UMO、发送人和内容类型不会补填。

### 按解析类型管理黑白名单

- 全局名单模式下拉框提供「关闭」「黑名单模式」「白名单模式」，更改后立即生效。关闭时名单不限制解析；黑名单模式下，名单项勾选的解析类型禁止解析，未加入名单的会话不受名单限制；白名单模式下，仅名单项勾选的类型允许解析，未勾选类型及名单外会话均禁止解析。切换模式只改变规则的生效方式，不改写模板或名单项的勾选状态。
- AstrBot 标记为「其他消息」且无法匹配群聊或私聊规则的事件，按名单外会话处理：白名单模式下不解析，黑名单和关闭模式下不受名单限制。
- 群聊规则按机器人实例和群 ID 隔离。QQ OneBot 可从群列表选择，QQ 官方显示当前适配器已观测的群；也可手动填写完整 UMO，并设置可选的自定义别名。群聊列表优先显示别名，未设置别名时显示目录群名或 UMO。所有适配器的私聊共用一个规则项。
- 群聊列表直接显示已配置群聊，不另设空的「群聊名单」菜单。「全部规则」「仅视频类规则」「仅图文类规则」是只读模板，可以查看、应用或设为默认，不能修改或删除。旧设置中改过的内置模板会恢复为预设，已有名单项仍引用原来的模板。自建模板可编辑，改动会实时影响所有引用它的名单项。
- 模板的解析类型开关独立于平台全局开关；平台行会显示全选、部分选中及未纳入模板状态。新增群聊默认使用全局默认模板，可直接切换模板。直接编辑某个名单项的解析开关时，该项会复制当前模板规则并转为自定义，后续模板变化不再影响它。
- 名单只控制平台注册的解析类型，不负责筛选解析结果中的视频附件或链接。「平台配置」中已关闭的平台或解析类型不能被名单重新开启。设置保存在插件数据中，修改后对下一条消息生效；AstrBot 自身的会话限制仍优先于插件处理。

### AI 按需读取分享

选择「AI 按需读取」并使用支持工具调用的聊天模型。群友单独发分享链接时，插件保持静默。需要机器人阅读时，可以引用那条分享并 @ 机器人，问「这篇文章讲了什么？说一个正文里的细节」。也可以把链接和问题发在同一条消息里。

使用支持图片的模型时，可以追问「原文第二张图里有什么？」。公众号按原文的展示位置计数，同一张图出现两次会占两个序号。模型每次只收到指定图片。若模型需要阅读提示，可在聊天引导中写「遇到分享内容提问时，先调用 read_shared_link 读取正文或指定图片，再回答」。

平台开关、登录和代理配置仍然生效。工具模式下，插件只在模型调用工具时抓取内容。成功读取后，同一会话可以继续追问最近打开的分享。新会话或插件重载后可重新引用原消息。

### 解析与发送

| 配置项 | 默认值 | 作用 |
| --- | --- | --- |
| `parse_mode` | `auto` | `auto` 自动展开，`tool` 允许 AI 按需读取分享 |
| `platform_switches` | 十二个平台启用，Pixiv 关闭 | 分别控制各平台的解析器；Pixiv 需显式开启 |
| `send_video_preview` | `true` | 可直发视频前是否先发送封面、标题、简介和作者等预览内容 |
| `filter_output_links` | `false` | 替换解析结果中的网页链接，不修改用户原消息 |
| `filtered_link_text` | `[详细内容请打开原链接查看]` | 链接过滤后的替换文案 |
| `enable_conversation_history` | `false` | 是否将解析结果写入当前 AstrBot LLM 会话 |
| `conversation_history_mode` | `text_only` | `text_only` 仅保留文字，`text_and_images` 同时保留图片 |
| `enable_ai_summary` | `false` | 解析成功后使用 AstrBot 已配置模型生成 AI 总结 |
| `ai_summary_mode` | `text_only` | `text_only` 仅总结文本，`text_and_images` 总结文本和图片 |
| `ai_summary_*_provider_id` | 空 | 从下拉列表按文本、图片分别选择 AstrBot 聊天模型；为空使用当前聊天模型 |
| `ai_summary_prompt` | 内置 Prompt | 自定义总结模板，支持 `{platform}`、`{title}`、`{author}`、`{content}` |
| `forward_mode` | `threshold` | `always`、`threshold` 或 `never` |
| `forward_image_threshold` | `2` | 图片数严格超过该值时合并发送 |
| `forward_text_threshold` | `260` | 可见文字严格超过该字符数时合并发送 |
| `non_forward_message_limit` | `3` | 不支持合并转发的平台消息上限；`-1` 不限制，`0` 禁止发送，正数为最多条数 |
| `limit_private_chat_messages` | `false` | 是否将私聊也纳入非合并转发消息上限 |
| `request_timeout_seconds` | `30` | 平台页面和接口请求超时，单位为秒 |
| `image_download_concurrency` | `4` | 并发图片下载数，范围为 `1`～`16` |
| `enable_parse_reaction` | `true` | OneBot v11 识别链接后添加表情回应 |

插件 WebUI 的「发送方式 → 消息内容与回应」提供「发送视频预览」开关。关闭后，可直发的视频不再先发送封面、标题、简介和作者等预览内容，而是直接投递视频。视频无法直发时继续使用原有回退方式，图文和文章等非视频内容不受影响。AI 总结、会话记录和 AI 按需读取仍使用完整解析结果。

开启图文会话记录后，新写入的用户消息包含原分享和按顺序排列的图片，助手消息保存解析文字。升级不会改写旧会话。若历史中的助手图片仍触发模型错误，可新建会话后重新分享。

### 网络与代理

| 配置项 | 默认值 | 作用 |
| --- | --- | --- |
| `proxy_url` | 空 | 全平台共用的 HTTP/HTTPS 代理地址，可包含用户名和密码 |
| `proxy_switches` | 全部关闭 | 分别控制各平台是否使用代理 |
| `github_token` | 空 | 选填的 GitHub Token，用于提高仓库页面请求的速率限制 |

平台代理开启后，该平台的链接解析、接口请求、登录、图片下载、视频大小探测和插件侧视频下载都会使用 `proxy_url`。代理地址为空或格式无效时会停止对应请求，不会静默改为直连；插件不会自动读取进程的代理环境变量，代理配置校验错误不会回显地址或认证信息。

代理只作用于插件自身的 HTTP 请求。AstrBot 或 OneBot 收到图片、音频、视频 URL 后自行发起的下载，以及 `upload_group_file` 的远程文件上传，不经过本插件的代理。

### 视频

| 配置项 | 默认值 | 作用 |
| --- | --- | --- |
| `send_video_by_url` | `true` | 通过远程 URL 发送视频 |
| `bilibili_video_quality` | `360P` | B站视频目标清晰度；较高清晰度受账号权限和视频可用档位限制，不可用时自动尝试较低档位 |
| `max_video_size_mb` | `50` | 视频直发上限；小于等于 `0` 表示不限制 |
| `video_over_limit_action` | `direct_link` | 超限或发送失败时仅提示、发送直链或尝试发送群文件 |
| `allow_unknown_video_size` | `false` | 大小未知时是否仍尝试直发 |
| `size_check_timeout_seconds` | `10` | 视频大小探测超时，单位为秒 |

### 平台凭据

平台凭据统一存放在 `cookies` 配置分组中。

| 配置项 | 是否必需 | 说明 |
| --- | :---: | --- |
| `cookies.bilibili_cookies` | 是 | 用于 B站内容解析 |
| `cookies.douyin_cookies` | 否 | 用于需要登录态的抖音内容解析 |
| `cookies.redbook_cookies` | 否 | 提高部分内容或无水印资源的可用性 |
| `cookies.tieba_cookies` | 是 | 用于贴吧内容解析 |
| `cookies.weibo_cookies` | 否 | 用于需要登录态的微博页面 |
| `cookies.wechat_yuanbao_cookies` | 视频号短链需要 | 保存 `yb_user_id` 和 `yb_token` |
| `cookies.xiaoheihe_cookies` | 否 | 配置后用于游戏详情请求，未配置时使用公开接口 |
| `cookies.zhihu_cookies` | 是 | 用于知乎内容解析 |

GitHub 默认启用，仅解析公开仓库主页；Issue、PR、文件、提交等仓库子路径不会触发解析。可在 `github_token` 中填写 GitHub Token 以提高请求速率限制。Token 仅用于请求 `github.com` 仓库页面，不会发送到 OpenGraph 图片地址。

也可以在插件 WebUI 的 GitHub 平台详情中更新或清除 Token。已保存的 Token 和 Cookies 会在输入框中直接以明文显示，修改后按 Enter 保存并立即用于后续请求。请仅在可信且已登录 AstrBot 的管理界面中操作凭据。

番茄小说仅解析 `changdunovel.com/t/...` 公开分享链接，展示小说标题、作者、简介和封面，不抓取章节正文，也不需要 Cookie。

QQ空间仅解析匿名可访问的公开说说分享页，不读取或保存 QQ Cookie；私密说说、日志和相册暂不支持。

腾讯频道仅解析 QQ/OneBot 上报的帖子 JSON 分享卡片，并使用卡片中的公开帖子标识读取正文、完整图片列表和帖子视频。直接发送 `pd.qq.com` 链接不会触发解析，评论暂不解析；插件不会保存卡片令牌、匿名访客标识或 QQ 登录 Cookie。详情接口不可用时会降级展示卡片标题和封面。

Bilibili 会员购解析覆盖可唯一定位 ID 的新旧票务、普通或商家商品、UP 主工房商品和魔力赏市集商品详情；首页、分类页、兑换列表、购物车和订单页不会触发解析。摘要展示价格、店铺或主办方及类型专属信息，并最多发送 6 张可信详情图。

Pixiv 仅解析匿名可访问的公开插画作品，不需要 Cookie；动图、小说及登录、年龄或地区限制作品暂不支持。

> [!WARNING]
> Cookie 属于敏感凭据。请仅通过 AstrBot 配置页面或管理员私聊登录命令提供，不要写入代码、README、Issue、测试或日志。提交问题前请清理 URL 查询参数和个人信息。

平台明确返回鉴权拒绝且公开页面回退失败时，插件会提示配置 Cookie；已经配置时则提示凭据可能失效。普通网络错误、内容删除或单张图片下载失败不会误报为登录问题。

## 登录管理

登录、退出和取消命令仅允许 AstrBot 管理员在私聊中使用，平台名必须使用中文。支持扫码登录的平台也可从插件 WebUI「平台配置」页面发起登录。
登录状态命令允许管理员在私聊或群聊中使用。

```text
/平台登录 <平台名>
/平台登录状态
/平台退出 <平台名>
/取消平台登录
```

例如：`/平台登录 B站`、`/平台退出 微博`。

| 平台 | 扫码客户端 | 当前状态 |
| --- | --- | --- |
| B站 | 哔哩哔哩 App | 可用 |
| 抖音 | 抖音 App | 可用 |
| 小红书 | 小红书 App | 可用 |
| 贴吧 | 百度 App | 可用，可能触发百度风控 |
| 微博 | 微博 App | 可用，仅保存微博域 `SUB` |
| 微信 | 微信 | 可用，授权腾讯元宝以解析视频号短链 |
| 小黑盒 | 小黑盒 App | 可用，使用官网原生二维码接口 |
| 知乎 | 知乎 App | 可用 |

登录成功后，凭据会写入对应配置项，并返回当前账号的昵称和 UID；仅能可靠取得 UID 的平台只显示 UID。登录状态会实时查询已配置凭据对应的账号，平台接口或网络异常时显示“用户信息获取失败”，不会输出 Cookie。二维码过期、取消登录或插件卸载时会清理临时会话；同一平台同一时间只允许一个登录流程。

微信登录仅保存 `yb_user_id` 和 `yb_token`，并只在请求 `yuanbao.tencent.com` 换取视频号预览令牌时映射为认证头。公众号文章和已携带 `token/eid` 的视频号长链不依赖腾讯元宝登录态。

贴吧、微博、腾讯元宝和小黑盒登录可能触发滑块、人机或设备验证。插件不会绕过验证、伪造设备信息或调用打码服务，遇到风控时会终止流程并提示手工配置。

## 消息发送

### 适配器兼容性

插件通过 AstrBot 标准消息链发送文本和媒体，不限制消息适配器名单。

| 能力 | 适用范围 |
| --- | --- |
| 文本、图片、音频、视频 | 取决于适配器对 AstrBot 标准组件的支持 |
| 合并转发 | `aiocqhttp`、`satori` |
| 表情回应 | OneBot v11 |
| OneBot 群文件 | OneBot 群聊，失败时自动降级为直链 |

### 图文

- `always` 始终合并；`threshold` 超过图片或文字阈值时合并；`never` 始终使用普通消息链。
- 图片经安全校验后下载到临时文件，以原始字节发送，发送完成后立即清理。
- 图文内容保持原始顺序；单张图片失败时在原位置显示提示，其余内容继续发送。
- 合并转发会合并相邻文本；超过 100 个节点时才均衡分批。

> [!NOTE]
> `aiocqhttp` 合并转发会让 OneBot 协议端直接拉取已验证的图片 URL。协议端必须能够访问对应 CDN，且部分防盗链图片仍可能加载失败。

### 视频与音频

插件通过 `HEAD` 或 `Range` 请求探测视频大小，并按以下规则处理：

| 检查结果 | 处理方式 |
| --- | --- |
| 未超过上限或不限制 | 通过远程 URL 发送视频 |
| 超过上限 | 按配置提示、发送直链或尝试群文件 |
| 大小未知 | 根据 `allow_unknown_video_size` 决定直发或执行超限策略 |
| 视频发送失败 | 按 `video_over_limit_action` 执行同一回退策略 |
| 群文件不可用或上传失败 | 自动降级为视频直链 |

插件先发送作品信息，再处理视频。关闭 `send_video_by_url` 时，视频地址只在作品摘要中出现一次。

汽水音乐单曲会先发送歌曲信息和封面，再通过 AstrBot `Record` 组件发送远程音频；音频地址校验失败时仍保留歌曲信息。

## 常见问题

<details>
<summary><strong>解析成功后为什么没有直接发送视频？</strong></summary>

视频可能超过 `max_video_size_mb`，也可能无法探测大小或由协议端发送失败。插件会按 `video_over_limit_action` 处理；群文件仅适用于 OneBot 群聊，其他场景自动发送直链。

</details>

<details>
<summary><strong>为什么远程视频或图片发送失败？</strong></summary>

协议端通常无法携带插件请求使用的 Cookie 或 Referer。带有防盗链、时效限制或地区限制的 CDN 地址可能由插件成功解析，却无法被协议端拉取。视频发送失败时会按 `video_over_limit_action` 回退。

</details>

<details>
<summary><strong>为什么图片看起来被压缩了？</strong></summary>

插件不会主动缩放或转码图片，但协议端或目标聊天平台仍可能在接收后压缩。

</details>

<details>
<summary><strong>为什么同一个链接突然无法解析？</strong></summary>

内容平台可能调整页面结构、公开接口、签名规则或 CDN 策略。请先检查网络和 Cookie；多个链接同时失效时，通常需要更新插件或对应平台解析器。

</details>

## 安全与限制

- Cookie 仅随对应平台请求发送，不会附加到分享跳转目标或媒体 CDN。
- 图片 URL 必须使用 HTTP(S)、默认端口和受信任域名；私有地址与不安全重定向会被拒绝。
- 图片重定向最多跟随 5 次，每次跳转前都会重新校验目标地址。
- 图片错误日志只记录主机名和错误摘要，不输出带令牌的完整 URL。
- 图片使用临时文件并在发送后清理；视频和群文件使用远程 URL，不创建本地视频缓存。
- 平台接口、CDN 地址和登录流程可能随第三方服务调整而失效。
- 音频、视频、消息长度和媒体数量仍受目标适配器及聊天平台限制。

## 开发与贡献

```text
astrbot_plugin_multi_parser/
├── main.py          # 插件装配与事件调度
├── core/            # 领域契约、HTTP、媒体与渲染
├── services/        # 配置、登录、解析编排、消息适配与投递策略
├── platforms/       # 平台适配器
├── tests/           # pytest 单元测试
└── _conf_schema.json
```

解析器统一继承 `core/parser.py` 中的 `BaseParser`，平台注册实现必须覆写 `match` 和 `parse` 两个方法，返回 `core/contracts/` 中的 `ParseResult`。后处理服务应使用 `ParseResult.visible_text_lines` 和 `ParseResult.ordered_image_references` 获取有序文本与图片引用，媒体投递和视频处理使用 `ParseResult.media` 获取媒体请求元数据，临时文件由 `core/media/operations.py` 的 `TemporaryFileRegistry` 管理，合并转发由 `services/delivery/forward.py` 统一编排，消息组件生成统一通过 `core/rendering/result_renderer.py` 的 `ParseResultRenderer` 完成。配置类型转换和平台开关读取统一使用 `core/settings/values.py` 的 `PluginSettings`。`BaseParser` 本身保留公共 HTTP、Cookie 和媒体能力，供基础能力复用。平台能力元数据使用 `core/ports/platform.py` 的 `PlatformSpec`，自动解析编排位于 `services/parsing/coordinator.py`。新增平台时应复用 `core/` 和 `services/` 的公共能力，并同步注册、配置和测试。京东、淘宝、拼多多源码仍保留用于后续维护，但当前不注册、不接入自动解析。

平台注册表提供注册项和配置 Schema 一致性校验；新增或调整平台时，注册表、配置项和对应测试必须一起更新。核心契约与公共服务优先从 `core`、`services` 包入口导入，具体实现模块通过惰性导出保持包加载轻量。

- 普通缺陷、功能建议和新平台适配请使用 [GitHub Issues](https://github.com/Qfxaile/astrbot_plugin_multi_parser/issues)。
- 安全漏洞或凭据泄漏风险请通过 [GitHub Security Advisories](https://github.com/Qfxaile/astrbot_plugin_multi_parser/security/advisories/new) 私下报告。
- 涉及插件加载、协议端媒体发送或表情回应的修改，需要通过 AstrBot 本地实例进行集成验证。

### 分支与发布

- `main` 是稳定主分支，常规发布只接受来自 `develop` 的 PR。紧急回滚是唯一例外：从最新 `main` 创建 `revert/<说明>` 分支，通过仅包含回滚变更的 PR 合入 `main`，仍须遵守分支保护和审查要求。禁止直接推送 `main`。
- `develop` 是日常集成分支。新功能、缺陷修复和重构均从最新 `develop` 创建开发分支，验证完成后通过 PR 合并回 `develop`。
- 发起开发 PR 前，从远端 `main`、`develop` 和来源分支的 `metadata.yaml` 核对版本。若 `develop` 与 `main` 同版本，先由开发者确认一个更高的合法版本，并在来源分支更新；若 `develop` 版本合法且已高于 `main`，默认沿用，不必再次升版。版本缺失、格式无效或 `develop` 低于 `main` 时，先纠正再发起 PR。
- 即使未升版，PR 正文和交付说明仍需列出 `main`、`develop`、来源分支的版本，有升版时注明合并后的预期版本。通过开发 PR 前重新核对，避免合入后版本与 `main` 相同或低于当前 `develop`。纯历史回同步和紧急回滚不适用开发 PR 的升版要求。
- 开发分支合入 `develop` 时使用 `Squash and merge`。发布、紧急回滚和回同步 PR 使用 `Create a merge commit`，保留提交历史。
- 发布前确认 `develop` 已包含当前 `main` 的历史。发布或紧急回滚后，通过 PR 将 `main` 同步回 `develop`，保留尚未发布的开发改动。
- 只有发布时才从 `develop` 向 `main` 发起 PR。发布沿用 `develop` 已确定且高于 `main` 的合法版本，不再升版；核对 README 版本徽章与 CHANGELOG 已同步。合并后使用同一个版本号为 `main` 的合并提交创建 Git 标签和 GitHub Release，Release 标题只写版本号，例如 `v1.4.0`。
- 发布 PR 应写明版本号、用户可见变更、兼容性影响和验证结果。仓库应为 `main` 配置分支保护、必需检查和审查，`develop` 至少要求通过 PR 和必需检查。
- 对话式协作中，发起 PR 和通过 PR 必须分开；发起当次不得批准、合并或启用自动合并，通过须由用户在另一次对话中明确授权。

## 参考与致谢

- [AstrBot](https://github.com/AstrBotDevs/AstrBot)：插件运行平台与开发 API。
- [AstrBot 消息发送指南](https://docs.astrbot.app/dev/star/guides/send-message.html)：统一消息链、富媒体组件与合并转发说明。
- [AstrBot 消息平台指南](https://docs.astrbot.app/platform/start.html)：消息平台接入文档。
- [Soulter/astrbot_plugin_github_cards](https://github.com/Soulter/astrbot_plugin_github_cards)：GitHub OpenGraph 仓库卡片方案参考，采用 AGPL-3.0 License。
- [Zhalslar/astrbot_plugin_parser](https://github.com/Zhalslar/astrbot_plugin_parser)：微博、视频号、小黑盒和知乎解析实现的参考来源；相关实现基于其 MIT 许可代码重新设计。
- [Cloxl/xhshow](https://github.com/Cloxl/xhshow)：小红书实验性 Web 登录签名的参考实现，采用 MIT License；本插件不使用其设备指纹生成能力。

小黑盒请求签名、视频号“元宝换取令牌后请求官方预览接口”等流程均在上述参考项目基础上重新实现。第三方项目版权归原作者所有，许可证信息见项目 [LICENSE](LICENSE)。

## 免责声明

本项目仅提供公开链接的技术解析与消息展示能力，不提供内容托管、批量抓取或访问控制绕过服务。使用者应遵守所在地法律法规、AstrBot 使用规范、目标平台服务条款及内容版权要求，并妥善保管 Cookie、账号和协议端配置。

解析结果来自第三方平台，本项目不保证其准确性、完整性或持续可用性。各平台名称和商标归其权利人所有；本项目与 AstrBot 官方及各内容平台均无隶属、授权或背书关系。

## 许可证

本项目采用 [MIT License](LICENSE) 发布，软件按许可证约定“按原样”提供且不附带担保。
