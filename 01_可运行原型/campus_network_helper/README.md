# 校园网络故障自助排查与报修辅助系统（课程设计）

面向学生终端、**本地 / 局域网运行**的故障排查辅助工具：结构化采集故障信息 → 本机网络检测  
（真实 / 模拟）→ 三段链路图直观展示 → 规则式初步诊断 → 引导按序自查（每步自动复检对比）→  
自助解决或生成**七段式标准化报修单**，并附带一个模拟管理端演示工单状态流转与统计。

> **定位声明**：这不是真实校园网运维系统，也不是依赖互联网的在线报修平台。管理端为课程  
> 设计模拟管理端；系统不接入真实学校维修系统，报修单由学生自行通过其他渠道提交。

## 一、快速开始

**Windows 最简单：双击 `启动系统.cmd`**（建议先给它建一个桌面快捷方式）。脚本会：

1. 自动找到「装齐依赖的 Python」（依次尝试：项目 venv → PATH `python` → `py -3`）；
2. 启动服务（首次运行自动建表并灌入演示数据）；
3. 约 3 秒后自动打开浏览器到 `http://127.0.0.1:5000`。

停止服务：在脚本窗口按 `Ctrl+C`。重复双击不会重复启动，只会再开一个浏览器标签页。

**命令行方式**（任意平台，或需要自定义参数时）：

```bash
# 1. 安装依赖（仅需 4 个包，见 requirements.txt）
pip install -r requirements.txt

# 2. 启动（首次运行自动建表并灌入演示数据）
python app.py
#    或者：flask --app app run

# 3. 手动打开浏览器访问 http://127.0.0.1:5000
```

> 若双击脚本提示 `No Python with required packages found`，说明当前环境缺依赖，先在命令行执行 `pip install -r requirements.txt` 再双击。注意 `python` 可能因 PATH 不同指向没装依赖的解释器（例如 Anaconda），装依赖时请用打算运行的那个解释器，例如 `C:\path\to\python.exe -m pip install -r requirements.txt`。

首次启动会自动创建 SQLite 数据库 `data/campus_network.db` 并灌入演示数据（幂等，可重复执行）。

**演示账号**（也可自行注册学生账号）：

| 角色         | 用户名                                     | 密码           |
| ---------- | --------------------------------------- | ------------ |
| 管理员（模拟管理端） | `admin`                                 | `admin123`   |
| 学生         | `student01` / `student02` / `student03` | `student123` |
| 演示账号（可用模拟检测 S1~S7） | `demo` | `demo123` |

> 普通学生账号（含 student01~03 与自行注册的账号）登录后只能使用「本机真实检测」，
> 看不到也不会接触到任何模拟故障场景，且名下默认是空白记录；所有示例记录、示例
> 工单与模拟场景数据都归 `demo` 账号。课堂演示请用 `demo` 登录。

## 二、运行环境与技术栈

- Windows + Python 3.10+（开发验证环境为 Python 3.13）
- Flask 3.x（Web 框架）+ Flask-Login（登录会话）
- Flask-SQLAlchemy 3.x + SQLite（数据库，10 张表）
- Werkzeug `generate_password_hash`（密码加盐哈希）
- 前端：Jinja2 模板 + Bootstrap 5（本地 `static/vendor/`）+ ECharts（本地，仅统计页）
- **不需要 npm / Vue / React / 前后端分离 / 任何构建工具**

可选增强（不安装也有标准库降级实现，不影响运行）：

| 可选包           | 用途         | 未安装时的降级              |
| ------------- | ---------- | -------------------- |
| `python-docx` | 报修单导出 Word | 自动降级为仅 TXT 导出        |
| `requests`    | HTTP 检测    | 标准库 `urllib.request` |

Bootstrap 与 ECharts 已随项目放在 `static/vendor/`（本地文件，不依赖公网 CDN）；  
**断网时页面外观与全部功能均正常**——断网正是本系统的使用场景之一。

### 局域网访问（可选）

默认只监听 `127.0.0.1`（最安全），一键脚本也是这个默认口径。需要同宿舍 / 实验室多终端访问时，用命令行方式启动：

```bash
# Windows CMD
set HOST=0.0.0.0
python app.py
# 其他终端访问 http://<本机局域网IP>:5000（启动横幅会打印本机 IP）
```

注意：一键脚本按默认 `127.0.0.1` 启动，不开局域网；要开局域网请用上面的命令行方式。另提醒——本系统的真实检测在服务所在主机执行，因此通过局域网浏览器访问时测到的是**服务端电脑**的网络，不是访问者自己的电脑；若要每台电脑测自己，需在各自电脑本地运行一份（见文末常见问题）。

## 三、核心流程（学生端主线）

三步向导：**检测 → 按序排查 → 收尾**。

```
① 检测
   填写结构化采集 → 检测页声明当前接入方式（WLAN / 以太网 / 手机热点）
   → 执行真实检测（演示账号可选模拟场景 S1~S7）
   → 三段链路图 + 结论横幅 + 可折叠的初步诊断

② 按序排查
   系统按 L0→L3 风险排序给出折叠步骤；每点一步「执行并检测是否恢复」，
   后端立即重新执行一次网络检测并与初测自动对比
   （已恢复 / 有所改善 / 无变化 / 恶化），不需要也不提供独立的「复测」按钮；
   演示账号可在排查卡把「复测场景」切到 S1 演示恢复

③ 收尾
   已恢复 → 标记自助解决；
   仍需帮助 → 生成七段式报修单 → 预览 / 复制 / 导出 TXT / 导出 Word / 保存
   → 模拟管理端状态流转与统计
```

> 全站每页顶部有面包屑，可逐级返回。

### 真实检测在哪里执行？

**所有网络检测都在 Flask 后端、于服务所在主机上执行**（`subprocess` 调用系统  
`ping`、`ipconfig /all`，`socket` 做 DNS 解析），浏览器前端只负责把结果画成  
链路图，不执行任何系统命令。检测项与硬性边界：

- 公网 ping 仅限白名单 `223.5.5.5`、`114.114.114.114`；
- DNS 解析仅限白名单 `www.baidu.com`、`www.qq.com`；
- HTTP 检测（默认关闭）仅限白名单 URL；
- **陌生 IP / 域名 / URL 一律拒绝，绝不发起探测**（有单元测试守护）；
- 网关 ping 只使用本机 `ipconfig /all` 解析出的默认网关，内部专用入口，不开放用户输入；
- 不扫描、不探测第三方设备、不自动修改任何 IP / DNS / 路由 / 网卡配置；
- 所有诊断措辞仅为「可能原因 / 初步判断 / 建议排查方向」，不承诺定论；
- L2/L3 高风险排查步骤只**展示**命令文本，系统不代为执行。

### 接入方式声明与手机热点边界

- 检测页可声明当前接入方式：`unknown` / `wlan` / `ethernet` / `hotspot`（手机  
  热点），声明值随检测结果一并保存，**不新增数据库列**；
- 这修复了一个旧版问题：旧版按 `ipconfig` 全局第一个 IP / 网关取值，断开以太网改连  
  手机热点时，即使电脑能正常上网仍会误报「网关不可达」；现改为**按适配器分段解析、  
  同一适配器内绑定 IP 与网关**，并让「公网可达」优先于「网关探测失败」；
- 现在「能上公网但默认网关 ping 不通」时：网关段显示「未确定」（不是「异常」），结论  
  明确「本次结果不代表校园网故障已排除，请确认当前接入方式并切回原校园网后重新检测」，  
  诊断命中 `ACCESS_CHANGED_OR_ALTERNATIVE_NET` 而非 `GATEWAY_UNREACHABLE`；
- 「用手机热点做人工对比」步骤（STEP-ALL-02）被标记为**人工判断**：不触发自动复检、  
  不参与自动恢复结论；完成该步后请切回原校园网再继续；
- 初测与复检之间若检测到接入方式变化（本机 IP / 默认网关变化，或声明了手机热点），  
  系统给出醒目提示并**拒绝据此标记「自助解决」**，报修单第六段也会追加该说明；
- 其余硬性边界保持不变：不接真实设备、不扫描、不探测第三方设备、不自动修改任何  
  IP / DNS / 路由 / 网卡配置。

### 模拟场景库（S1~S7）

模拟检测用于课堂演示与自动化测试（同一份 `data/scenarios.json` 既灌库又作为测试  
fixture），结果全程显示「演示 / 模拟数据」角标，报修单中也标注模拟来源：

| 场景 | 名称                     | 预期主因                   |
| -- | ---------------------- | ---------------------- |
| S1 | 全部正常（网好时的基线）           | ALL_NORMAL             |
| S2 | 本机无有效 IP（169.254 自动地址） | NO_VALID_IP            |
| S3 | 网关不可达（本机到接入层异常）        | GATEWAY_UNREACHABLE    |
| S4 | 网关可达但公网不可达             | GATEWAY_OK_PUBLIC_FAIL |
| S5 | 公网可达但 DNS 解析失败         | PUBLIC_OK_DNS_FAIL     |
| S6 | 公网高丢包高延迟               | HIGH_LOSS_LATENCY      |
| S7 | DNS 成功但 HTTP 超时        | DNS_OK_HTTP_TIMEOUT    |

## 四、七段式标准化报修单

由 `services/ticket_generator.py` 的 `build_ticket_text()` **一个函数**生成，预览、  
复制、TXT 导出、Word 导出、保存到数据库全部共用它，保证五处内容完全一致：

```
一、报修人信息            五、已执行自查与结果
二、故障基本信息          六、复测结果
三、网络检测结果（三段链路判定）   七、建议排查方向 + 附件信息
四、系统初步诊断（含置信度，注明「初步判断，仅供参考」）
```

报修单必须包含自查过程与复测结果，不退化为「姓名 + 学号 + 网坏了」。  
TXT 导出为 UTF-8 BOM，Windows 记事本打开中文不乱码。

## 五、项目结构

```
campus_network_helper/
├── app.py                  # 应用工厂、CSRF、错误页、CLI（init-db / seed）、启动入口
├── config.py               # 全部配置：白名单、超时、SLA 阈值、状态常量（唯一口径）
├── extensions.py           # db / login_manager 实例（避免循环导入）
├── seed_data.py            # 演示数据（幂等）：账号、场景、知识库、示例记录与工单
├── requirements.txt
├── 启动系统.cmd             # Windows 一键启动：自动选解释器 + 起服务 + 自动开浏览器
├── data/                   # SQLite 数据库 + 3 个 JSON 规则库
│   ├── scenarios.json          # 模拟场景 S1~S7（同时是测试 fixture）
│   ├── diagnosis_rules.json     # 规则式诊断知识库（支持 all/any/not 比较）
│   └── remediation_steps.json   # 23 条排查步骤（L0~L3 风险分级）
├── models/                 # 10 张表
│   ├── user.py            #   users（密码加盐哈希）
│   ├── fault_record.py    #   fault_records（排查记录主线，含 last_result_json）
│   ├── network_check.py   #   network_checks（检测明细，mode=real/simulated, phase=initial/retest）
│   ├── scenario.py        #   scenarios
│   ├── diagnosis.py       #   diagnosis_results
│   ├── remediation.py     #   remediation_steps
│   ├── self_check.py      #   self_check_logs
│   ├── ticket.py          #   tickets + 工单状态机 VALID_TRANSITIONS（唯一口径）
│   ├── ticket_process.py  #   ticket_processes（状态流转流水 + 处理意见）
│   └── attachment.py      #   attachments（截图，限 png/jpg/jpeg、5MB、3 张）
├── routes/
│   ├── main.py            # / 分流、/health
│   ├── auth.py            # 注册 / 登录 / 注销 / 个人信息 / 改密码
│   ├── student.py         # 学生端全部路由（主线流程）
│   └── admin.py           # 模拟管理端：工单列表 / 详情 / 状态流转 / 统计 / API
├── services/
│   ├── detector.py        # 本机检测（真实/模拟共用 build_result 下游）+ 白名单硬边界
│   ├── scenario_loader.py # 场景库加载与幂等灌库
│   ├── diagnosis_engine.py# 规则式诊断（evaluate + build_context）
│   ├── remediation_service.py  # 排查步骤推荐（L0→L3 排序）
│   ├── retest_service.py  # 复测对比（recover/improve/unchanged/worse）
│   ├── ticket_generator.py# 七段式报修单唯一生成函数 + 导出
│   └── statistics_service.py   # 统计 / 处理时长 / SLA 超时标记
├── templates/              # Jinja2 模板（学生 / 管理 / 错误页，统一面包屑）
├── static/css/style.css    # 链路图、结论横幅等本地样式
├── static/vendor/          # 本地前端依赖：bootstrap.min.css / bootstrap.bundle.min.js / echarts.min.js（断网可用）
├── static/js/main.js       # 二次确认、防重复提交、字数提示 / loading 态
└── tests/                  # 自动化测试（标准库 unittest + 内存数据库）
    ├── conftest.py         #   每用例独立内存库夹具
    ├── test_detector.py   #   统一结构 / 白名单 / 中英文 ping 解析 / 坏数据兜底
    ├── test_diagnosis.py   #   S1~S7 主因回归 / 措辞克制 / 七段报修单
    └── test_flow.py        #   端到端：权限、采集校验、检测→自查→复测→报修单→管理端流转、CSRF
```

## 六、运行测试

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

> 执行上述命令查看全部用例与通过情况（用例仍在持续扩充）。

覆盖清单：真实/模拟共用下游逻辑、白名单拦截、异常兜底、诊断措辞克制、七段报修单  
齐全、TXT 与预览一致、未登录拦截、越权 403、  
**演示账号隔离**（普通学生 POST 模拟检测返回 403）、密码哈希、学生仅见本人记录、  
完整主流程到管理端状态流转、CSRF 防护、**每步自查自动触发复检并写入 `phase="retest"`**、  
**人工判断步骤不自动复检**、**面包屑存在**、**接入方式变化检测**、**7 场景主因零漂移**、  
**热点场景不误报网关故障**。  
测试用内存数据库，不污染演示库，也不依赖现场网络。

## 七、模拟管理端（演示项）

- 工单列表：状态 / 楼栋 / 优先级筛选，SLA 超时行标红；
- 详情：报修单全文、检测明细、状态流水；改状态**必填处理意见**；
- 状态机：`pending → accepted → processing → need_info / wait_accept → finished → closed`，  
  非法跳跃一律拒绝并提示（`models/ticket.py` 的 `VALID_TRANSITIONS` 为唯一口径）；
- 统计看板：ECharts 饼图 / 趋势图、处理时长、自助解决率、楼栋分布、SLA 说明。

SLA 演示阈值：待受理超 2 小时、高优先级超 4 小时、处理中超 24 小时标记超时。

## 八、安全设计要点

- 密码使用 `werkzeug.security` 加盐哈希，库中不存明文；
- 登录失败统一提示「用户名或密码错误」，不区分账号是否存在；
- 学生 / 管理员角色隔离（`role_required` 装饰器），越权返回 403；
- 学生只能查看 / 操作本人记录，访问他人记录一律 404（不泄露存在性）；
- 轻量 CSRF 防护：纯 Flask 会话令牌（`secrets.compare_digest` 常量时间比较），  
  不额外引入依赖；
- 后端逐字段校验表单（时间、字数、枚举值、白名单）；
- 上传仅 png/jpg/jpeg、单请求上限 5MB、每记录最多 3 张、文件名安全化 + 随机化；
- 错误页（400/403/404/500）不暴露服务器路径、连接串或异常堆栈；
- 基础安全响应头（`X-Content-Type-Options` / `X-Frame-Options` / `Referrer-Policy`）。

## 九、常见问题

**Q：检测页点「真实检测」卡住或全红？**  
A：真实检测执行的是服务所在主机的系统命令。若本机确实断网，全红正是正确结果——  
按结论横幅的提示逐段排查即可；也可用 `demo` 演示账号切「模拟检测」演示完整  
故障流程（普通学生账号仅有本机真实检测）。

**Q：数据库想重置？**  
A：停止服务后删除 `data/campus_network.db`，重新启动会自动建表并灌入演示数据。

**Q：Word 导出按钮没反应 / 提示降级？**  
A：`pip install python-docx` 后重启即可；不安装则只有 TXT 导出。

**Q：换电脑能直接跑吗？**  
A：能。所有路径基于 `config.py` 所在目录计算，未写死任何绝对路径；拷贝整个  
`campus_network_helper` 文件夹，装好 4 个依赖包即可运行。

**Q：普通学生登录为什么看不到模拟场景？**  
A：演示功能已按账号隔离。模拟检测（S1~S7）仅对 `demo` 演示账号开放，普通学生账号  
（student01~03 与自行注册）只能使用「本机真实检测」，调用模拟检测接口一律返回 403，  
且名下默认是空白记录；所有示例记录、示例工单与模拟场景数据都归 `demo` 账号。  
课堂演示请用 `demo` 登录。

**Q：连了手机热点，检测结果说「不代表校园网已恢复」？**  
A：这正是接入方式声明与手机热点边界的体现——热点下检测到的网关不是校园网网关，  
公网可达也不能说明校园网链路恢复，因此网关段显示「未确定」、结论明确「本次结果  
不代表校园网故障已排除」。请切回原校园网后重新检测，系统才会据此更新恢复结论；  
初测与复检之间检测到接入方式变化时，系统也会给出醒目提示并拒绝据此标记  
「自助解决」。
