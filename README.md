<div align="center">

<img src="thumbnail.png" alt="国是任免局展示图" width="420">

# 国是任免局 · Civic Manager

**《群星》4.6.2 运行时国民理念添加／移除作弊 mod**

纯 PDX 脚本实现 · 不修改 exe、GUI 或存档

</div>

## 简介

**国是任免局（Civic Manager）** 为《群星》添加两个国家决议：

- **添加国是**：按当前存档的实时规则筛选可添加的国民理念；
- **移除国是**：列出当前实际拥有的国民理念，可强制移除，包括通常不可移除的理念。

它不是把某个存档的国是列表写死，而是在打开菜单和确认操作时由游戏运行时条件逐项判断。当前政体、思潮、起源、物种、已有国是、来源 mod 和 DLC 不同，菜单内容就会不同。

> [!IMPORTANT]
> 本仓库同时包含**可重跑生成器**和一份**当前生成物**。生成物对应一次具体的启用 playset（本体 + 168 个来源 mod），不是脱离来源 mod 也能独立运行的通用包。换 playset 后请在本地重新生成。

> [!NOTE]
> 静态校验已通过；**游戏内实机点击测试尚未完成**。详见[验证状态与限制](#验证状态与限制)。

## 功能

| 决议 | 行为 |
|---|---|
| **国是任免局 · 添加国是** | 按来源 mod 分页展示当前至少有一项可添加项的来源；进入来源后列出具体国是；点击国是查看名称、内部 ID、来源和说明，再二次确认添加。 |
| **国是任免局 · 移除国是** | 按来源 mod 分页展示当前至少拥有一项国是的来源；只列出 `has_civic` 为真的条目；确认页显示移除警告，再强制移除。 |

核心特性：

- **运行时判定**：不依赖某个旧存档的候选名单。
- **作弊口径**：不检查、不扣除国是点数；不检查 `cost`；不检查槽位余量。
- **防重复添加**：菜单筛选项、来源汇总和确认效果都会检查尚未拥有。
- **防重复移除**：确认时再次检查 `has_civic`。
- **来源分页**：来源页、来源内列表页、确认页和失败页全部由事件实现。
- **DLC 逐项判断**：DLC 条件保留在每个国是自身的 `playable` 中，不是整页门槛。
- **缺失依赖保护**：声明硬依赖缺失的来源会从添加菜单排除。
- **双保险落地**：添加使用 `force_add_civic`，在完整条件验证后执行；移除使用 `force_remove_civic`。
- **中文优先**：生成完整简体中文本地化，并提供英文界面文本。

## 游戏内使用

在「决议」页打开对应决议，按以下流程操作：

### 添加国是

1. 选择「国是任免局 · 添加国是」。
2. 在来源列表中选择一个来源。**只显示当前至少有一项可添加国是的来源。**
3. 在来源内翻页查看国是。**只显示当前实际满足全部添加条件且尚未拥有的国是。**
4. 点击条目进入确认页，检查名称、内部 ID、来源与作用说明。
5. 点击「确认添加」。确认时会重新检查全部规则；成功后返回原来源页，新添加的国是立即从列表中消失。
6. 如果条件已变化或已经拥有，会弹出「添加未执行」提示，不会重复添加。

### 移除国是

1. 选择「国是任免局 · 移除国是」。
2. 在来源列表中选择一个来源。**只显示当前至少拥有一项国是的来源。**
3. 在来源内翻页查看当前实际拥有的国是。
4. 点击条目进入确认页。通常不可移除或移除受限的理念会标出警告。
5. 点击「确认移除」。确认时会再次检查 `has_civic`；成功返回原来源页，该理念立即从列表消失。
6. 如果已经不再拥有，会弹出「移除未执行」提示。

每一页最多显示 5 个条目／来源和必要的翻页、返回、关闭按钮，共不超过 8 个选项。

## 当前生成快照

仓库附带的生成物由生成器按一次实际启用列表产出：

| 项目 | 数量 |
|---|---:|
| 启用来源 | 本体 + 168 个 mod |
| 有效 `civic_*` 定义 | 875 |
| 真实国是 | 778 |
| 占位空壳（`potential = { always = no }`） | 97 |
| 添加菜单候选 | 572 |
| 添加菜单跳过 | 206 |
| 移除目录候选 | 875（真实国是 + 占位空壳） |
| 通常不可移除警告 | 195 |
| 通常移除受条件限制警告 | 56 |
| 生成事件 | 1759 |
| 生成运行时脚本触发器 | 603 |

被跳过的真实国是分为两类：

- `modification = no` 或 `modification` 块未开放 `add`：177 个；
- `playable` / `potential` / `possible` / `modification.add` 恒为 `always = no`：29 个。

当前没有因政府要求写法无法安全转换而跳过的国是。

## 规则判定

### “可添加”的完整条件

每个添加候选项对应一个生成的脚本触发器 `cm_bureau_add_civic_<ID>`，在运行时检查：

- `playable`：保留来源定义中的普通触发器（含 DLC、可用性等）；
- `potential`：政府要求 DSL 转换后的条件；
- `possible`：政府要求 DSL 转换后的条件（含政体、思潮、起源、已拥有国是的互斥关系）；
- `modification`：标量不得为 `no`；块形式必须包含 `add`，并保留 `add` 的普通触发器；
- `NOT = { has_civic = <ID> }`：最后一道防重复检查。

确认添加时会再次调用同一个触发器，因此旧页面、重复点击或条件变化都不会导致重复添加。

**明确不检查的内容：**

- `has_unused_civic_points`
- `has_total_civic_points`
- `cost`
- 理念槽位是否已满

当前 572 个添加候选中没有写入任何理念点数检查。

<details>
<summary><strong>政府要求 DSL → 运行时触发器映射</strong></summary>

<br>

| 政府要求字段 | 生成的普通触发器 |
|---|---|
| `ethics` | `has_ethic` |
| `authority` | `has_authority` |
| `civics` | `has_civic` |
| `origin` | `has_origin` |
| `country_type` | `is_country_type` |
| `graphical_culture` | `graphical_culture` |
| `preferred_planet_class` | `ideal_planet_class` |
| `species_class` | `is_species_class` |
| `traits` | `founder_species = { has_trait = ... }` |
| `species_archetype` | `founder_species = { is_archetype = ... }` |
| `OR` / `AND` / `NOT` / `NOR` | 同名普通触发器逻辑块 |
| `inline_script` | 按当前 playset 展开内联脚本及参数后再转换 |
| `country_trigger` | 展开其中的普通触发器内容 |
| `text` 等纯提示字段 | 丢弃 |

</details>

## 来源、依赖与 DLC

### 来源 mod

- 生成器只扫描 `dlc_load.json` 中**当前启用**的来源与本体。
- 同一 civic ID 被多个来源覆盖时，只取最后生效的定义，并且只出现一次。
- 添加来源页的显示条件是“该来源至少有一个国是当前可添加”的 OR。
- 移除来源页的显示条件是“该来源至少有一个国是当前实际拥有”的 OR。
- 每个条目还会独立检查自身条件；同一来源内可以只显示部分条目。
- 来源页或来源内列表页暂时为空时，可以继续翻页或返回；来源列表本身不会展示当前完全没有可操作项的来源。

### 依赖

- 生成器读取来源描述文件中的 `dependencies = { "..." }`，用启用来源的名称、发布目录名做规范化匹配。
- **添加菜单**：某个来源声明的硬依赖未出现在当前 playset 中时，该来源整页从添加菜单排除。
- **移除菜单**：只按 `has_civic` 和实际拥有判断，不因依赖声明而屏蔽。仍启用但依赖不齐的来源里已有的国是仍可移除。
- 依赖判定发生在**生成时**：纯 PDX 脚本无法在运行时通用查询“任意来源 mod 是否已加载”。更换启用列表后需要重新生成。

### DLC

DLC 条件保留在每个国是自身的 `playable` 中。例如同一来源同时有基础国是和特定 DLC 国是时，缺少某个 DLC 只会隐藏对应条目，不会影响同页其它条目，也不会把整个来源页隐藏掉。

## 移除行为与警告

确认页和条目名称会按 `modification` 标记：

| 标记 | 判定 | 当前数量 |
|---|---|---:|
| **通常不可移除** | `modification = no`、块中没有 `remove`、`remove = { always = no }` 等 | 195 |
| **通常移除受限** | `modification.remove` 还包含其它条件 | 56 |
| 无特殊标记 | 其余定义（含 97 个占位空壳） | 624 |

警告只用于说明，不会阻止强制移除。确认时仍要求该存档当前确实拥有对应 ID。

移除目录包含当前启用来源中的全部 **875** 个有效定义：**778 个真实国是 + 97 个占位空壳**。占位空壳永远不进添加菜单，但旧存档可能仍拥有被来源改成占位壳的 ID，所以它们保留在移除目录中（不拥有时不可见）。

## 安装

### 使用仓库附带的生成物

> [!WARNING]
> 仓库中的成品只对应生成时的 playset。不要在没有安装对应来源 mod 的环境中直接启用后期待所有页面正常。

1. 将仓库放入 Stellaris 的 `mod/Civic Manager` 目录。
2. 在启动器中启用 **Civic Manager**，并启用该成品所依赖的来源 mod。若启动器未识别，可在 `mod` 目录创建同名 `.mod` 文件：

   ```pdx
   version="1.0.0"
   tags={
       "Events"
       "Balance"
       "Gameplay"
   }
   name="Civic Manager"
   picture="thumbnail.png"
   supported_version="v4.6.2"
   path="<Stellaris 用户目录的绝对路径>/mod/Civic Manager"
   ```

3. 启动游戏，在「决议」页使用两个「国是任免局」决议。

### 在自己的 playset 上重新生成

不同启用列表、版本或覆盖顺序都会改变来源集合和最终 civic 定义，**建议按[重新生成](#重新生成)在自己的 playset 上生成后再启用**。

## 重新生成

### 环境要求

- Windows 10/11
- Python 3.10 或更高版本
- 《群星》4.6.2 安装目录
- 仅生成展示图时需要 Pillow 和 NumPy（使用 Windows 的微软雅黑与 Bahnschrift 字体）

### 一键重生成

1. **先退出游戏**，或至少回到主菜单。
2. 双击 [`tools/rebuild.bat`](tools/rebuild.bat)。
3. 脚本依次尝试：

   - 环境变量 `CM_PY` 指定的 Python；
   - `py -3`；
   - PATH 中的 `python`。

4. 完成后会执行静态校验，有错误时以非零退出码结束。

### 命令行

在仓库根目录运行：

```powershell
python tools/generate_civic_manager.py
# 或：py -3 tools/generate_civic_manager.py
```

如果 Python 没有注册在 PATH 中，可以先设置：

```powershell
$env:CM_PY = "C:\path\to\python.exe"
# 再运行 tools\rebuild.bat，或直接调用该 python
```

### 参数

```text
--docs-dir <Stellaris 用户目录>   默认 %USERPROFILE%\Documents\Paradox Interactive\Stellaris
--game-dir <Stellaris 游戏目录>   默认自动探测（STELLARIS_GAME_DIR、Steam 注册表/libraryfolders.vdf）
--cache-dir <本地化缓存目录>      默认系统临时目录下的 civic_manager_tools_cache
--rebuild-loc-cache              忽略缓存，强制重新扫描全部本地化
```

自动探测游戏目录的顺序：

1. `STELLARIS_GAME_DIR` 环境变量；
2. Steam 的已注册安装路径；
3. `steamapps/libraryfolders.vdf` 中的所有 Steam 库。

找不到时请显式传入 `--game-dir`。

### 生成流程

1. 读取 `dlc_load.json` 与每个启用来源的 `.mod` 描述文件（`name`、`path`、`dependencies`）。
2. 扫描本体和启用来源 `common` 下的有效 `civic_*` 定义，按加载顺序后覆盖前。
3. 扫描中英文本地化并按相同顺序合并（结果缓存在系统临时目录，随源文件大小/时间失效）。
4. 将 `potential` / `possible` 的政府要求 DSL 和 `inline_script` 转换成普通触发器。
5. 生成脚本触发器、两个决议、所有来源/列表/确认/失败事件与中英文本地化。
6. 在 `tools/report/` 写出本地生成报告。该目录已加入 `.gitignore`，不会上传到公开仓库。
7. 运行静态校验。

### 展示图

```powershell
python tools/generate_thumbnail.py
```

脚本用程序化背景、金色天平印章和加减徽章生成 1024×1024 的 `thumbnail.png`，不使用外部素材。

## 仓库结构

```text
.
├─ descriptor.mod                    Stellaris mod 描述
├─ thumbnail.png                     1024×1024 展示图
├─ README.md
├─ common/
│  ├─ decisions/
│  │  └─ civic_manager_decisions.txt  两个决议入口
│  └─ scripted_triggers/
│     └─ civic_manager_triggers.txt   生成的运行时条件
├─ events/
│  ├─ civic_manager_add_events.txt    添加：来源页、列表页、确认页、失败页
│  └─ civic_manager_remove_events.txt 移除：来源页、列表页、确认页、失败页
├─ localisation/
│  ├─ simp_chinese/civic_manager_l_simp_chinese.yml
│  └─ english/civic_manager_l_english.yml
├─ tools/
│  ├─ generate_civic_manager.py       生成器
│  ├─ generate_thumbnail.py           展示图生成脚本
│  ├─ pdx_script.py                   PDX 解析与 inline_script 展开
│  ├─ rule_compiler.py                政府要求 DSL → 普通触发器
│  ├─ validate_civic_manager.py       静态校验器
│  └─ rebuild.bat                     双击重生成入口
├─ .gitattributes
└─ .gitignore
```

`tools/report/` 只在本地生成，不纳入版本库。

生成文件头部带有 `Do not edit by hand` 注释。手改生成物会在下次重跑时被覆盖；要调整行为或文案，请修改生成器后再生成。

> [!TIP]
> 游戏运行中不要重生成。先退出游戏或回到主菜单，再执行脚本并重新加载存档。

## 验证状态与限制

### 已验证

`tools/validate_civic_manager.py` 的静态校验通过：

- 脚本大括号、引号和字符串平衡；
- 事件 ID、脚本触发器 ID 唯一；
- 事件跳转目标和脚本触发器调用目标存在；
- 每个事件包含 1–8 个选项；
- 两个决议及所有事件所需本地化键在中英文中均存在且非空；
- 每个添加触发器都包含 `NOT = { has_civic = 自身ID }` 的防重复条款；
- 生成本地报告中的目录、数量与实际生成物一致；
- 生成的触发器不含任何理念点数检查；
- 生成的界面文本不含残留的 PDX 颜色码、图标码、数据函数或未解析的 `$变量$`。

### 尚未验证

**游戏内实机点击测试尚未完成。** 尝试启动游戏进行冒烟测试时，桌面控制授权未完成，游戏没有启动，也没有写入存档；随后原始启用列表已恢复。因此以下项目仍需要在游戏中确认：

- 决议是否按预期显示；
- 来源、列表和确认事件在真实 UI 中的分页与换页体验；
- `force_add_civic` / `force_remove_civic` 在 4.6.2 中的实际效果；
- 生成的条件是否覆盖所有来源 mod 的运行时行为。

建议首次测试使用**存档副本或新开一局**：先添加一项并确认它从添加列表消失，再从移除页移除它，同时检查 `logs/error.log` 中是否有 `civic_manager`、`cm_bureau` 或 `Unknown trigger` 相关报错。

### 已知限制

- **随仓库附带的是生成时快照**，不随上游 mod 更新自动适配；上游新增、删除、覆盖 civic 后需重新生成。
- **禁用来源的残留国是**：生成器只扫描当前启用的来源。旧存档中拥有、但来源已被禁用且 ID 不在当前启用来源中的国是，不会进入移除菜单。可重新启用来源并重新生成后处理。
- **无法运行时枚举所有已加载 mod**：来源与依赖检查发生在生成时，不能把生成物直接复制到不同 playset 后期待自动适配。
- **添加不会追溯开局效果**：添加国是后，额外起始科技、开局建筑、初始局势等通常不会补发；持续修正和后续触发逻辑一般生效。
- **强制移除有风险**：移除通常不可移除的理念可能破坏依赖它的机制。确认页会警告，但不会阻止。
- **只处理 `civic_*`**：起源不在本 mod 菜单范围内。
- **超预算为预期行为**：不检查理念点数与 `cost` 是明确设计目标，不是遗漏。

## 第三方内容与声明

- 本项目不是 Paradox Interactive 的官方产品，与 Paradox Interactive 无关。
- 《Stellaris》（《群星》）及相关名称、商标和游戏内容归 Paradox Interactive 及其关联方所有。
- 生成物包含来自已启用来源 mod 的 civic 名称、说明文本和规则元数据；这些内容的权利归各自作者所有。生成器不会把来源 mod 的脚本、图像或音频资源打包进本仓库。
- `thumbnail.png` 为本项目程序化生成的原创展示图，不包含第三方图像素材。
- 本仓库目前未附带开源许可证。如需单独再分发生成器代码或生成物，请先确认维护者的许可，并遵守来源 mod 的使用条款。

## 贡献

欢迎通过 Issue 或 Pull Request 反馈游戏内测试结果、规则转换遗漏和兼容性问题。提交前请：

1. 保留或更新 [README](README.md) 中受影响的说明；
2. 重新运行生成器和静态校验；
3. 不要提交 `tools/report/`、本地化缓存或个人路径信息。
