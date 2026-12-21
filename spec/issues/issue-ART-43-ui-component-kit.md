---
type: workdoc
status: draft
owner: art
last_verified: 2026-12-17
---

# ART-43：作者重画的一套通用界面件

## 目标

工作区根 `ui-component/` 里作者重画的通用界面件（框、按钮、页签、格子、滑条、滚动条、气泡、分隔线、资源条的槽），与 `ui-high-component/` 里拿它们当模板画的上层件（资源条、随身栏、背包页、右上角那一块），写一份「换上新界面件」的需求（`UI-83`），一次换掉游戏里生成器切出来的那一套。新旧两种画法不摆在同一页上，摆在一起更乱。

## 来源

- 第一批 25 张的审阅：颜色都在色板里，alpha 只有 0 与 255，同一组的几态尺寸与形状都一样。
- 格子框重画并进本条：格子改在这一套里画，不再改生成器模板里那一块。

## 依赖

`UI-83`：换上新界面件之后，作者实机确认整套。

## 验收标准

- [x] 第一批审过：每一件用在哪、放置区域、九宫格切线与几态在下面「每一件」。
- [x] 组合件拆成一件一个文件：气泡与尾巴、分隔线三段、横滑条与竖滑条各三张、滚动条四张，作者照修正版放回 `ui-component/`。
- [x] 左右明暗：滚动条两头的箭头格改成左右对称，横滑条的钮改成上亮下暗；竖滑条的钮与金色段左亮右暗是这样设计的；两个钮上铆钉的亮点在一边，不改。
- [x] slots 的里框挪正、带字按钮的面与下沿亮一档：作者照修正版改进了原图，逐像素一样。
- [x] 顶层页签四态：作者补了不可用那一张（tab4），选中那张的底边也照另外三张切了角。
- [x] 格子补成 22×22：作者照修正版改了 grid1、grid2，逐像素一样；grid1 按 2/3/2/2 切，拉开均匀；几张格子状态图跟它一样大。
- [x] 还缺的基础件：作者看过草稿，并进 `ui-component/`；详情框那一格不要了（物品说明那一列不放图）。
- [x] 资源条：生命、法力、经验、精力四条，作者拿 progress-bar 当模板画在 `ui-high-component/`；空的那条跟模板拉开逐像素一样，填充每一列（竖条每一行）一样；精力条从下往上涨，空着的那截是 `rust 2`。
- [x] 小号资源条：横的三条 10 高、竖的一条 12 宽（`ui-high-component/small-resource-bar1`–`4`），头顶的血条用 small-resource-bar1；填充每一列（竖条每一行）一样，一半那条跟满的那条同一位置逐像素一样。槽里放填充的那一片都是 `rust 2`，跟默认大小那几条一样。
- [x] slots4：不可用那一态，是 slots3 原样换到 soil 那条色带，形状与中间透明的那一块都一样。
- [x] 随身栏与技能栏：slots 挨着排成一条、不垫底（`ui-high-component/inventory-slot.png`，上表）；随身栏改成八格跟着换界面件那一份做（`UI-83`）。
- [x] slots 三态的中间 16×16 都透明，露出底下的画面：slots2、slots3 只挖掉了中间那 256 个 `ember 2.5`，别处跟上一版逐像素一样；slots3 跟随身栏那张里的每一格逐像素一样。
- [x] 背包页：`ui-high-component/Inventory.png` 是格式参考，跟背包页现在的排法一样（格子挨着、没开的用 grid2、大东西用 grid1 照 2/3/2/2 拉开，三块都逐像素一样）；背包页上随身栏那一排照旧用 22 的格子、单独一行。
- [x] 素材清单里上表以外的几件定了怎么处理（下面「素材清单里其余几件」）。
- [x] 右上角那一块：`ui-high-component/interface-basic-info-panel.png`，每一格放什么在下面「右上角那一块」。
- [x] 季节图标每季画上了自己的底色、整格不透明，跟天气图标一样（代码仓 `assets/self-drawn/icons/season/season.png`）；右上角那一块的季节格照它画。
- [ ] 换上新界面件（`UI-83`）：作者实机确认整套。

## 笔记

### 每一件

放置区域是字、图标、头像摆进去的那一块。切线是九宫格四个角各多大：被拉的那几段每一列（每一行）都一样，拉多长都是原样。两组数在 Godot 的 `StyleBoxTexture` 里分开填，`texture_margin` 是切线，`content_margin` 是放置区域。下表的数是在修正版上量的。

| 件 | 用在哪 | 换掉现在哪件 | 放置区域 | 切线 左/上/右/下 |
| --- | --- | --- | --- | --- |
| `avatar-frame` | 原尺寸是讨伐时出手顺序那一排的头像框，放 16×16 小头像；拉到 80×80 是角色面板的立绘框，放 64×64 立绘 | `hud/portrait_frame`、`panel/profile_frame` | 四周各 8 | 9/9/9/9 |
| `main-window-frame` | 游戏菜单与几个大页的外框 | `kit/frame_thick_dark` | 四周各 8 | 8/9/8/8 |
| `outer-panel` | HUD 那几块深色底 | `kit/frame_thin_dark` | 四周各 8 | 8/8/8/8 |
| `inner-panel` | 页面里放格子、图标的那一块，不放字 | 新加 | 四周各 8 | 8/8/8/8 |
| `suspension-information-display-panel` | 说明框，浅底 | `kit/frame_thin_light` | 四周各 8 | 8/8/8/8 |
| `concave-suspension-information-display-panel` | 深色的小弹层 | 新加 | 四周各 8 | 8/8/8/8 |
| `parchment-display-board` | 子页签下面的内容区、对话框，读整段字的地方 | `kit/inset`、`kit/frame_thick_light` | 四周各 8 | 随机撒，见下 |
| `chat-box` 与 `chat-box-tail` | 头顶的气泡，浅底深字；尾巴最上面一行压在气泡最下面那一行上，左右能挪 | `world/bubble`、`world/bubble_tail` | 描边里面 | 1/1/1/1 |
| `button1`–`button4` | 带字按钮：button3 常态，button2 悬停与焦点，button1 按下，button4 不可用 | `kit/button_*` | 按钮面 20×16 | 2/2/2/6 |
| `icon-button1`–`icon-button3` 与 `button4` | 图标按钮的底，比带字按钮深一档（第一批的 button1–3）：icon-button3 常态，icon-button2 悬停与焦点，icon-button1 按下（图标往下挪一格），不可用跟带字按钮共用 button4；按钮图标放正中 | `kit/iconbutton_*` | 按钮面 20×16 | 不拉 |
| `tab1`–`tab4` | 顶层页签：tab1 选中，tab2 悬停与焦点，tab3 没选中，tab4 不可用；20×21，四张同一个外形，靠底色分；图标放 (2,2) | `kit/tab_*` | 16×16 | 2/2/2/2 |
| `grid1`、`grid2` | 背包、仓库、宝物栏的一格；还没开的一格，不拉 | `kit/slot_normal`、`kit/slot_locked` | 16×16，在 (3,3) | 2/3/2/2 |
| `slots1`–`slots4` | 随身栏、技能栏那一排：slots3 常态，slots2 悬停，slots1 选中（手里拿着的那一格），slots4 不可用（技能栏上这一回合放不了的技能）；被指着的选中格照旧显示选中。里框是紧贴中间的三道线，中间 16×16 透明 | `kit/slot_normal` 加 `kit/slot_select` | 四周各 8 | 不拉 |
| `grid-hover`、`grid-held`、`grid-disabled` | 背包格子的悬停与焦点、拿起来的那一堆、暂时用不了；跟 22×22 的 grid1 同一个外形 | `kit/slot_focus`（原来是叠在格子上的一圈，这里是一整张）、`kit/slot_held`、`kit/slot_disabled` | 16×16，在 (3,3) | 2/3/2/2 |
| `grid-rarity-ring` | 稀有度那一圈：纯白，代码按那一档的显示色染，叠在格子上 | `kit/rarity_edge` | — | 3/3/3/3 |
| `checkbox-off`、`checkbox-on` | 勾选框 | `kit/check_off`、`kit/check_on` | — | 不拉 |
| `thin-scroll-bar-track`、`thin-scroll-bar-thumb` | 文字区 6 宽的细滚动条 | `kit/scroll_slim_track`、`kit/scroll_slim_knob` | — | 0/3/0/3，竖着拉 |
| `list-row-selected`、`list-row-hover` | 列表行：选中、悬停；悬停只有一圈边，能叠在选中行上 | `kit/row_selected`、`kit/row_focus` | — | 4/1/4/1，横竖都能拉 |
| `name-tag` | 名字带：金底，字取 `outline 1` | `kit/box_title` | 四周各 3 | 3/3/3/3 |
| `divider-thin-dark-h`、`-v`，`divider-thin-light-h`、`-v` | 深底、浅底上的细分隔线 | `kit/divider_*` | — | 横的 2/0/2/0，竖的 0/2/0/2 |
| `socket`、`socket-locked` | 宝石孔、还没开的孔：圆的，外圈上半亮、下半暗；没开的孔里是 grid2 那把锁，摆在同一个位置 | `kit/socket_open`、`kit/socket_locked` | 正中的圆孔，最宽 14 | 不拉 |
| `text-field`、`text-field-focus` | 起名那一页的输入框：平常、正在输入；光标那一竖由代码画 | 新加 | 四周各 3 | 3/3/3/3 |
| `hint-frame` | 引导提示框：浅底、圆角、没尾巴，跟气泡分得开 | `world/hint_frame` | 四周各 4 | 4/4/4/4 |
| `progress-bar` | 默认大小那几条资源条的槽，精力条也用它 | 新加 | 4/3/4/3 | 4/3/4/3 |
| `ui-high-component/resource-bar1`–`resource-bar3` | 生命、法力、经验三条横的资源条，16 高，留给角色面板那几页；每张上中下是满、一半、空三态的样子 | 新加 | 槽里，条 64×16 时 56×10 | 槽是 progress-bar 拉开；填充从满的那条槽里切出，每一列一样，只横着拉，条高定在 16 |
| `ui-high-component/small-resource-bar1`–`small-resource-bar3` | 小号的生命、法力、经验三条，10 高；头顶的血条用 small-resource-bar1；每张上中下是满、一半、空 | `hud/bar_track`、`hud/bar_fill_hp`、`bar_fill_mp`、`bar_fill_xp` | 槽里，条 64×10 时 56×4 | 左右各 4，只横着拉，条高定在 10；填充从满的那条里切出，每一列一样 |
| `ui-high-component/small-resource-bar4` | 小号的竖条，12 宽；左中右是满、一半、空 | 新加 | 槽里，条 12×64 时 4×58 | 上下各 3，只竖着拉，条宽定在 12；填充从满的那条里切出，每一行一样 |
| `ui-high-component/inventory-slot` | 随身栏：八格 slots 挨着排成一条，不垫底，256×32；技能栏照同样排 | `hud/actionbar_frame`（不再要） | 每格往右 32 | 不拉，照格数拼 |
| `ui-high-component/interface-basic-info-panel` | 右上角那一块：季节、天气、第几天与时刻、钱 | 代码临时摆的四行字坐的 `kit/frame_thin_dark` | 见下面「右上角那一块」 | 不拉，151×52 原样用 |
| `ui-high-component/bar-resource-show1`–`bar-resource-show3` | 讨伐那一屏左下角藏起头顶的条那个开关：3 常态，2 悬停与焦点，1 按下（条藏着时一直是这一张）；不会点不了，没有不可用那一态 | 新加 | — | 不拉，24×24 |
| `ui-high-component/one-speed1`–`3`、`double-speed1`–`3`、`triple-speed1`–`3` | 那个开关右边的倍速按钮：一倍、二倍、三倍三档，三角越多越快，画着现在那一档；每档 3 常态，2 悬停与焦点，1 按下；没有不可用那一态 | 新加 | — | 不拉，24×24 |
| `ui-high-component/resource-bar4` | 经营侧竖着的精力条，从下往上涨；左中右是满、一半、空 | `hud/vigor_tube_track`、`hud/vigor_tube_fill` | 槽里，条 16×64 时 8×58 | 槽是 progress-bar 拉高；液面从满的那条槽里切出，每一行一样，只竖着拉，条宽定在 16 |
| `divider-line-left`、`-center`、`-right` | 标题下面、两组之间的装饰线：左右两段各拉自己那截杆子，中间那块原样放正中；两段紧挨菱形的那一列跟中间那块头尾一列是同一列，拼的时候中间那块左右各压住一列 | 新加 | — | 左段 6/0/12/0，右段 12/0/6/0 |
| 横滑条三张 | 空槽、钮左边的金色段、钮，对应 Godot 的 `slider`、`grabber_area`、`grabber`；空槽中间透明 | `kit/slider_track`、`kit/slider_knob` | — | 空槽 3/0/3/0，金色段 3/0/0/0 |
| 竖滑条三张 | 空槽、钮下面的金色段、钮；空槽中间透明 | 新加 | — | 空槽 0/3/0/3，金色段 0/0/0/3 |
| 滚动条四张 | 上箭头、下箭头、槽、滑块，对应 Godot 的 `decrement`、`increment`、`scroll`、`grabber`；滑块 9 宽，摆在 13 宽的槽正中 | `kit/scroll_track`、`kit/scroll_knob` | — | 槽每一行一样，竖着拉；滑块 0/2/0/3，中段每 3 行一道纹，竖着平铺 |

### 上层件怎么从基础件来

上层件拿基础件当模板改宽高画出来。只改中间能拉的那一段时，跟九宫格拉出来的一模一样，代码直接拿模板拉，不另存每一个尺寸；改了边或角的，算一件新的基础件，单独交。资源条四张就是这样：空的那条跟 progress-bar 按 4/3/4/3 拉开逐像素一样，代码只从满的那条里切出填充，一半那条只拿来核对。小号那四张不是 progress-bar 拉出来的，算新的基础件：槽就是空的那条，照它自己的切线拉。随身栏那条每一格是 slots3 挖空中间，背包页那张的大格是 grid1 照 2/3/2/2 拉开，都逐像素一样。

### 右上角那一块

整张原样用，不拉：外框是 `inner-panel` 照 8/8/8/8 拉到 151×52。字用 12 号像素字，色取浅底那一档 `rust 1`（代码仓 `rules/UI/HudPalette.cs` 的 `PaperInk`），在 `soil 8` 上 9.4:1。

| 那一格 | 在哪、多大 | 放什么 |
| --- | --- | --- |
| 季节 | (7,9)，16×16 | 这一季的季节图标，每季自己的底色画在图标里 |
| 天气 | (26,9)，16×16 | 今天的天气图标；天气还没有时画晴（代码仓 `assets/self-drawn/icons/weather/weather.png` 第 (1,0) 格） |
| 上面那条字 | (46,9) 起，97×16 | 第几天与时刻，例如「第 30 天 23:50」，墨宽 81；季节只看图标，带上季名要 111 宽，放不下 |
| 下面那条 | (24,29) 起，107×16 | 钱袋与金、银、铜三枚币画在图上；三种都写数，是 0 写 0，数右对齐、贴在那枚币左边 |

数与币之间空 2 列。金币前面空 26 宽，四位数墨宽 23，放得下；银币、铜币前面各 25 宽，最多两位，墨宽 11。

### 羊皮纸边上的装饰：随机撒

四个角 8×8 原样不动。每条边上，代码认出作者画的每一处缺口与深浅条，整处搬到随机位置，中间用平的那一段连起来，不拉长也不切半；每一处里每一段的长度也在一个范围里随机，范围由作者在资源里填。随机的种子跟着那一块板走，同一块板每次打开都一样，换一块板就不一样。Godot 自带的九宫格做不到，要一个专门画它的控件，放进换界面件的那份需求。想要花样多，作者把这张画大一点、边上多画几种。

### 跟界面绘制约定不一样的

这几条都并进了[界面绘制约定](../../production/界面绘制约定.md)，代码也照它们改完了；每一件的尺寸、切线与用途现在照代码仓 `python tools/ui_art.py --list`，与上面「每一件」那张表逐件对得上。

### 素材清单里其余几件

拿游戏里现在那一套的素材清单（代码仓 `rules/UI/UIArtManifest.cs`）逐件比，上表以外的这样处理，不另画：

- 角色面板左栏的浅底小盒子（个人介绍、数值区）用浅色说明框 `suspension-information-display-panel`。
- 主菜单那一列用面板与按钮拼。
- 资源条前面的小标签（生命、法力、精力）与标题绸带先用旧的，换上去看着不搭再画。

按钮与页签上的图标、鼠标指针、迷你字与大数字、按键图、品质点与爱心这类小记号、读条那一圈、当前操作格的框与建造预览不在这一套里，换的时候照旧用生成器那几张。
