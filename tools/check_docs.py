#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""设计仓文档准出检查器。

为什么存在：WORKFLOW 的规则如果没有执行体，就只是散文，会随时间漂移。
本脚本把 WORKFLOW §3 / §4 / §6 与 ADR-0004 的可机检部分变成退出码。

用法（从设计仓根目录运行）：
    python tools/check_docs.py            # 全量检查，退出码 = FAIL 数量（上限 1）
    python tools/check_docs.py --report    # 只打规模趋势表，不判定
    python tools/check_docs.py --fix-eol   # 只把行尾改回 .gitattributes 声明的样子

提交推送走 `python tools/ship.py`，它先跑本脚本，不过就不提交。绕开它直接
`git commit` 的话，没有任何东西替你跑。

输出约定（CONVENTIONS §17 的通用规则）：
    固定 UTF-8；每条问题打成 [FAIL] 或 [WARN]；末尾打一行 EXIT= 摘要。
    [FAIL] 必须修复；[WARN] 不阻断。

判什么：文件头、断链、单一台账、编号引用得出来、入口可达、工作区行尾，
外加体裁归位、四条引用纪律（ADR-0010 与 WORKFLOW §3.5）、退役名与代码仓 C# 里编号的写法 ——
后面这些的共同点是**它们过期时链接仍然有效**，所以非得专门判一次才查得出来。
另拿 desc 当数据，判代码仓的每日结算步名与技能的描述、消耗、冷却、距离跟没跟上。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    # 输出被重定向到文件或管道时，默认编码可能不是 UTF-8，打第一个中文就崩。
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
# 工作区根 desc：游戏规则的家，不在任何仓里（ADR-0036）。检查器只把它当数据读。
DESC_DIR = (ROOT.parent / "desc").resolve()

# 配额表（四档行数／字符数上限、台账逐格上限、豁免额度）随 ADR-0009 取消，
# 判定与常量一并删除。体量改为人工把握：`--report` 仍打规模趋势表供参考，但不再判定。
# 留着一个没有规则支撑的判定比没有判定更糟 —— 它某天报错时，没人查得到依据。

# ── 文件头允许值 ──────────────────────────────────────────────────────
REQUIRED_KEYS = ("type", "owner")
# `status` 与 `last_verified` 只对长期规格之外的体裁必填，理由见下面 FORBIDDEN_KEYS。
CONDITIONAL_KEYS = ("status", "last_verified")
# 长期规格（system／model）**不许带**这两个字段，而不只是「可以不带」。
# 为什么删：`status` 答的是「做到哪一步了」，那是状态、家在待办台账一处（WORKFLOW §3）；
# `last_verified` 答的是「这一份还准不准」，一个手填的日期答不了：实测它们已经漂了，
# 多数系统文档的 last_verified 比 git 最后一次改动它的日期早，status 几乎全是 draft
# 而台账逐条写着「设计已交付」。最后一次改动的日子 git 记着。
# 为什么判「不许带」而不是「可以不带」：只把必填改成可选的话，下一份系统文档照着
# 别处抄一遍文件头就又有了，而那不报错。
FORBIDDEN_KEYS = ("status", "last_verified")
# 没有 status 类型：动态状态不再单独成页，进度由 spec/ 下的 issue 勾选框承载。
# 也没有 canon 与 archive：游戏规则只在 desc 写一份，删掉的文档不归档（ADR-0036），
# 新写一份带这两种文件头的文档就报错，而不是悄悄又开一个家。
VALID_TYPES = {
    "index", "governance", "backlog", "design", "system", "model",
    "adr", "template", "workdoc", "production", "reference",
}

# 长期规格有两个体裁，差别只在「它是什么」与因此该叫什么名字；位置、骨架、寿命都一样。
# 后缀写死，是为了把「数值模型不是一个系统」这件事变成可判定的，而不是一条白名单例外。
LONGLIVED_TYPES = {"system": "系统", "model": "模型"}

# ── 体裁归位（ADR-0010）────────────────────────────────────────────────
# 分家分的是寿命：系统文档是活文档、跟着代码改；提案是一次性论证，结论迁出后删掉。
# 两者混在一个目录里时，「结论迁出后删掉」这条规矩只对其中一种成立，看目录分不出哪份该删。
SYSTEM_HOME = "design/"            # type: system 必须直接落在这里
PROPOSAL_HOME = "design/proposals/"  # type: design 必须落在这里

# 提案的骨架。提案这一类不再新写、DESIGN 模板已撤（DOC-171），这一行留着判剩下的那一份；
# 那一份删掉时，连这一行、`type: design` 与 PROPOSAL_HOME 一起删。
# 末尾允许追加以「附录」开头的小节，别的都不许多、不许少、不许换顺序。
DESIGN_SECTIONS = ("摘要", "背景与动机", "上游约束", "当前事实与证据", "设计",
                   "理由与取舍", "兼容性", "实现与过渡", "边界与非目标", "验收", "下游同步")
APPENDIX_PREFIX = "附录"

# ── 系统文档与模型的骨架（ADR-0037）──────────────────────────────────────
# 照 desc 的写法：一级标题就是文件名，下面先一段白话，中间一个话题一节，末尾这几节顺序固定。
# templates/SYSTEM.md 是人读的权威源，这几行是它的可执行副本，理由同上面那段。
PLAIN_TAIL = ("和别的系统怎么接", "不做什么", "为什么这样定", "代码在哪")
# 旧骨架（ADR-0019）里被 ADR-0037 去掉的那几节：话题节用了这几个名字，就是旧写法又长回来了。
RETIRED_SECTIONS = ("术语", "上游约束", "验收")
# 单句上限，照 desc 实测最长那一句定（`python tools/audit_readability.py --desc` 看分布）。
# 要对齐的是 desc 的读感，所以照 desc 量、不照设计文档量；desc 改长了就回来再量。
PLAIN_SENTENCE_LIMIT = 80
# 每千字最多几处加粗，照 desc 实测的密度放宽一倍多（同一个入口量）：行首小标题够用，满篇加粗过不了。
PLAIN_BOLD_PER_K = 4
# 设计仓自造、desc 里一次都没用过的词（同一个入口量）。系统文档与模型不用，后面写换成什么。
# 引别的文档节名的链接不算：那是那一份的标题，那一份改写时跟着换。
PLAIN_WORDS = {
    "读口": "直接写读的是什么",
    "口径": "写「算法」或「说法」",
    "承重": "写「最要紧」",
    "挂载点": "写「接在哪」",
    "钩子": "写「接在哪」",
    "量纲": "写「单位」",
    "反证": "写「反过来的例子」",
    "载体": "直接写那样东西叫什么",
    "复述": "别写「不复述」，给一个链接就够",
    "兑现": "写「做到」",
    "判据": "写「怎么判」或「看什么」",
}
H1_RE = re.compile(r"^# (.+?)\s*$", re.MULTILINE)
BOLD_PAIR_RE = re.compile(r"\*\*[^*\n]+?\*\*")

ANY_HEADING_RE = re.compile(r"^#{1,6}\s", re.MULTILINE)

# ── 图（templates/SYSTEM.md 的「什么时候该画图」）──────────────────────
# 图比散文更容易悄悄过期，因为看图的人不会逐条核对。两条判定：每张图旁有重画
# 条件、图里的标签在正文找得到。第二条把「图不许引入正文没有的事实」变成可判的。
MERMAID_OPEN_RE = re.compile(r"^\s*```\s*mermaid\s*$", re.IGNORECASE)
# 重画条件那一行的形状**写死在模板里**，这是它的可执行副本 —— 两处不许各写一个
# 样子。要求冒号后面有内容，否则空着一行也能过。
REDRAW_RE = re.compile(r"^\*\*重画条件\*\*：\S")
# 图型声明行（每个块的第一行），不是标签。
MERMAID_TYPE_RE = re.compile(
    r"^\s*(flowchart|graph|stateDiagram(-v2)?|sequenceDiagram|classDiagram"
    r"|erDiagram|gantt|journey|pie|mindmap|timeline|gitGraph|quadrantChart)\b",
    re.IGNORECASE)
# Mermaid 自己的关键字行：它们是记号，不是作者写的事实。
MERMAID_KEYWORD_RE = re.compile(
    r"^\s*(note\s+(right|left|over)\b|end\s+note\b|end\s*$|direction\b|classDef\b"
    r"|class\b|style\b|linkStyle\b|click\b|accTitle\b|accDescr\b|%%)",
    re.IGNORECASE)
# 连线的各种写法。切开它就得到两头的节点。**必须先切连线再找括号** ——
# 否则箭头那个 `>` 会被当成节点形状的开括号，把半行文字吞进标签里（踩过）。
#
# **虚线那几种要单独列，而且排在实线之前**（`DOC-128`）。带文字的虚线写成
# `A -. 文字 .-> B`，两半分别是 `-.`（一个连字符加一个点）与 `.->`（一个点加箭头）——
# 两半都不满足「2 个以上连字符」或「2 个以上点」，于是整行一个连线都切不出来，
# 结果**整行被当成一个节点标签**去正文里找，必报「找不到」。实测撞过一次，而报错
# 文案会把人引向「改正文」这条错路。排在前面是因为交替取最左最先匹配的那一支。
MERMAID_ARROW_RE = re.compile(
    r"-\.-+[->ox]?|-\.|\.-+[->ox]?|<?-{2,}[->ox]?|<?={2,}[=>]?|\.{2,}->?|--[ox]")
# 节点里的显示文字：`A["文字"]`、`B(文字)`、`C{文字}`、`D[[文字]]` 都算。
# 开括号里刻意不含 `>`：Mermaid 那个 `id>文字]` 的形状本库不用，而放它进来会与箭头打架。
MERMAID_BRACKET_RE = re.compile(r"[\[\(\{]{1,2}\s*\"?(.*?)\"?\s*[\]\)\}]{1,2}")
# 带显示文字的节点声明，连标识一起取：组 1 是标识、组 2 是显示文字。
MERMAID_NODE_RE = re.compile(
    r"([A-Za-z0-9_\u4e00-\u9fff]+)\s*[\[\(\{]{1,2}\s*\"?(.*?)\"?\s*[\]\)\}]{1,2}")
# 连线上的文字：`-->|文字|`。
MERMAID_PIPE_RE = re.compile(r"\|([^|]+)\|")
# 连线上的文字还有第二种写法：**夹在箭头两半中间**（`-. 文字 .->`、`== 文字 ==>`、
# `-- 文字 -->`）。它与管道那种是同一件事，所以同样**不在守卫的判定面内**（原句在
# SYSTEM 模板里）—— 不剥掉的话，切完连线它会变成中间那一段，被当成一个节点标签。
# 中间那一组刻意不含连线用的那几个字符，所以 `-->`、`-.->`、`==>` 这些无文字的写法
# 匹配不上、不会被误剥。粗线那一种在 `DOC-128` 之前就已经这样坏着，同一条修法一起收。
MERMAID_MIDTEXT_RE = re.compile(
    r"(-\.|={2,}|-{2,})([^-=.|\[\]{}()<>]+?)(\.-+>?|={2,}>?|-{2,}>?)")

# ── 句长（FR-20）──────────────────────────────────────────────────────
# 上限是上面的 PLAIN_SENTENCE_LIMIT，照 desc 量；这里只放切句用的记号。
SENTENCE_END = "。！？"
FENCE_LINE_RE = re.compile(r"^\s*```")

# ── 引用纪律（WORKFLOW §3.5）──────────────────────────────────────────
# 为什么这三条要有守卫：它们过期时**链接仍然有效**，检查器原来查不出来。实测
# 99 处「文档 · 节名」引用里有 8 处指向已经不存在的节名；两处「第 N 步」在插入
# 新步骤后静默指错；反引号里 45 处代码路径有 4 处指向随 ADR-0009 删掉的文件。
SECTION_SEP = "·"
# 行首的加粗片段：`- **X**：…` 或 `**X**` 段首。本仓大量用它当小标题，所以它和
# 真标题一样算「节」—— 但仅限行首，不含正文里随手加粗的词。
BOLD_LEAD_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*(.+?)\*\*", re.MULTILINE)
ORDINAL_REF_RE = re.compile(r"第\s*\d+\s*步")
NUMBERED_LIST_RE = re.compile(r"^\s*1\.\s", re.MULTILINE)
# 自计数：行尾是冒号、行内最后一个计数词 ≥2、紧跟一段清单。取最后一个计数词是
# 因为「一个失败模式：」这类说法里的「一个」不是清单长度；只判 ≥2 同理。
SELF_COUNT_RE = re.compile(r"(两|三|四|五|六|七|八|九|十|\d+)\s*(条|项|步|类|处|份|个|节|种|块|层)")
CN_NUM = {"两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
LIST_ITEM_RE = re.compile(r"^(?:[-*]|\d+\.)\s")
# 反引号里看起来像仓库内文件的路径。两个仓与工作区根 desc 都找，因为文档会同时引两边的工具与 desc。
# 路径里允许中文（设计仓的文档大多是中文名）；带 `<slug>`、`*` 这类占位的不算路径，字符集把它们挡在外面。
CODE_PATH_RE = re.compile(
    r"`((?:rules|src|tests|tools|scenes|assets|config|data|content"
    r"|design|production|reference|spec|decisions|templates|desc)/[^`\s<>*{}|]+\.[A-Za-z0-9]+)`")
CODE_REPO = ROOT.parent / "Tinderhearth-The-Last-Class"
# 反引号里点的系统文档名（`界面系统`、`数值模型`）。名字的家是 design/ 下那份文件的文件名。
DOC_NAME_RE = re.compile(r"`([^`/\s]{1,20}(?:系统|模型))`")
# 冻结的体裁不判引用纪律：已接受的 ADR 描述的是当时的事实，按规则不许用今天的
# 路径改写它们（WORKFLOW §4）；模板里的路径与名字是占位。
FROZEN_PREFIXES = ("decisions/", "templates/")
VALID_STATUS = {
    "active", "draft", "awaiting-answer", "approved", "in-progress",
    "testing", "awaiting-verify", "superseded",
    "accepted", "proposed", "rejected",
}

# ── 退役名（角色改名之后的旧名）────────────────────────────────────────
# 为什么这条守卫非有不可：人名是**标签**，按定义要在几十处散文里出现，收不成
# 「一个家」。所以它不适用 WORKFLOW §3 那条「事实只许有一个家」的防法 —— 旧名漏
# 在某一份活文档里，链接照样有效、检查器照样过，只有读到那一页的人会被误导。
# 改成「旧名出现就报错」之后，漏一处从查不出来的错变成当场报的错。
#
# **它对以后每一次改名都有效**，不是这一次的一锤子活：改名的人只要往表里加一行。
#
# 同一份文件里还有第二张表「退役术语」：撤掉的概念的名字。一个概念被撤掉之后，它的
# 名字留在某份活文档里，读的人会以为那种东西还在，写的人会照着它再开一次 —— 与人名
# 同一类「过期时查不出来」。它比人名多豁免一层冻结的体裁（FROZEN_PREFIXES）：已接受
# 的 ADR 写的是当时的事实，按规则不许用今天的说法改写；人名不豁免，新写的 ADR 也要
# 用现行名字。
RETIRED_NAMES_REL = "tools/retired-names.json"
# 必须在活文档散文里提到旧名时（例如某次改名的需求文档），同行写上这个标记。
RETIRED_NAME_MARK = "已退役"

# 唯一待办台账（WORKFLOW §1）。也按相对路径索引。
LEDGER_REL = "spec/issues/README.md"

# 待办编号：正文里引用的编号必须在台账里定义得出来。
# 为什么需要这条：2026-08-26 实测发现 ADR-0005 引用 `ENG-1`、人物.md 引用 `NR-3`，
# 两个编号在台账里都不存在 —— 也就是「记账」这件事本身漏了账，而没有任何机制能发现。
ISSUE_ID_RE = re.compile(r"\b(?:GP|NR|UI|ART|ENG|DOC)-\d+\b")
LEDGER_ROW_ID_RE = re.compile(r"^\|\s*`((?:GP|NR|UI|ART|ENG|DOC)-\d+)`\s*\|", re.MULTILINE)

# ── 指向已关闭编号的引用（DOC-100）────────────────────────────────
# 台账那张「已关闭编号」表的标题，以及域表整行（要取备注那一格判状态词）。
# 找不到这个标题时 `check_ledger_unique_ids` 判失败：否则那张表里的编号全被当成还开着，
# 指向它们的卡点与引用一条都报不出来，而那是静默的。
CLOSED_HEADING = "## 已关闭编号"
LEDGER_ROW_RE = re.compile(
    r"^\|\s*`((?:GP|NR|UI|ART|ENG|DOC)-\d+)`\s*\|[^|]*\|[^|]*\|(.*)$", re.MULTILINE)
# 状态词表的家在台账那一页「状态词」那一节（`DOC-98`）。**这里只需要「哪个算关闭」**，
# 所以只钉这一个词；别的值都表示还开着，多钉一个就是又给那张表开一个家。
STATUS_CLOSED = "已完成"
# 判「每一行都以状态词开头」时，词从那一节那张表的第一列现读（那一格整格加粗），不在这里抄。
STATUS_SECTION = "状态词"
STATUS_WORD_RE = re.compile(r"^\|\s*\*\*([^*|]+)\*\*\s*\|", re.MULTILINE)
# 台账单行备注的字数上限。**这个数只写在这里**，台账与技能文件都不复述它。
# 定它的依据与它为什么是棘轮写在 `check_ledger_note_length` 的文档字符串里。
LEDGER_NOTE_LIMIT = 500
# 只判长期权威文档。台账自己是状态的家；已接受的 ADR 不许用今天的说法改写；
# `spec/` 下是过程文件，需求做完就删。
CLOSED_REF_SCOPE = ("design/",)
# 域表备注里那个「卡在」标签，取它到行尾（也就是那一格的余下部分）。判定面为什么
# 只收这一格，理由在 `check_ledger_blockers` 的文档字符串里。
LEDGER_BLOCKER_RE = re.compile(r"\*\*卡在\*\*：(.*)$")
# 唯一的放过形式：`[`X`](…/spec/issues/README.md)`。捕获组 1 是编号本身的起始位置。
LEDGER_LINK_RE = re.compile(
    r"\[`((?:GP|NR|UI|ART|ENG|DOC)-\d+)`\]\([^)]*spec/issues/README\.md\)")
# **只认反引号里的编号。** 全库引编号一律加反引号，而不加反引号的那些恰恰不是引用：
# 条目文件名里就带编号（`issue-GP-173-grid-bag-e2e.md`），按裸编号判会把链接里的
# 路径判成过期指针。捕获组 1 是编号本身。
ISSUE_ID_TICKED_RE = re.compile(r"`((?:GP|NR|UI|ART|ENG|DOC)-\d+)`")

# ── 内容规模基准表的「谁在等它」那一列 ───────────────────────────────
# 为什么需要这条：全库有两处按类型点名内容 —— 基准表给每一类定起步量，而 `ENG-5`
# 那份「要外置的内容类型」名单点名另一批。两份的行对不上时，差集里那几类**既没有
# 清单也没有任何编号在等**，而那件事原先没有任何东西查得出来：断链检查为真（它没
# 链接可查）、`check_issue_ids` 也为真（它只管引到的编号存不存在，管不了该引却没引）。
# 实测第一次核对撞到七类：技能书、知识书、宝物副词条候选池、家畜、鱼、料理配方、设备。
BASELINE_REL = "design/数值模型.md"
BASELINE_HEADING = "## 附录：内容规模基准"

# ── 行尾（ENG-9）──────────────────────────────────────────────────────
# 策略本身不在这里复述：`.gitattributes` 是行尾策略的唯一权威源，在 Python 里再写
# 一份 glob 表就是第二处会漂移的说法。改了 `.gitattributes`，本检查自动跟着变。
#
# 二进制判定门槛，与 git 自己的做法一致：前若干字节内出现 NUL 就当二进制、不做行尾
# 规范化。这条不是可选的 —— 实测 `git check-attr eol -- x.png` 因为 `*` 通配也返回
# `lf`，没有二进制判定的话，仓库里加一张 PNG（文件头就含 `\r\n`）就会误报。
BINARY_SNIFF_BYTES = 8000

FRONT_MATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
# 组 1 是链接文字（节名引用要读它），组 2 是目标，组 3 是可选的锚点。
MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s#]+)(#[^)\s]*)?\)")


@dataclass
class Doc:
    path: Path
    text: str
    meta: dict = field(default_factory=dict)

    @property
    def rel(self) -> str:
        return self.path.relative_to(ROOT).as_posix()

    @property
    def lines(self) -> int:
        return len(self.text.splitlines())

    @property
    def chars(self) -> int:
        return len(self.text)

    @property
    def is_template(self) -> bool:
        return self.rel.startswith("templates/")


class Report:
    def __init__(self) -> None:
        self.fails: list[str] = []
        self.warns: list[str] = []
        # 覆盖量自报行。不是问题，但必须打出来，否则看不出某条检查是不是在空转。
        self.notes: list[str] = []

    def fail(self, where: str, msg: str) -> None:
        self.fails.append(f"[FAIL] {where}：{msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warns.append(f"[WARN] {where}：{msg}")

    def note(self, msg: str) -> None:
        self.notes.append(msg)


def parse_front_matter(text: str) -> dict | None:
    """极小的 YAML 文件头解析器：只支持 `key: value` 平铺，够用且零依赖。"""
    m = FRONT_MATTER_RE.match(text)
    if not m:
        return None
    meta: dict = {}
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta


def all_markdown() -> list[Path]:
    return sorted(
        p for p in ROOT.rglob("*.md")
        if ".git" not in p.parts and "node_modules" not in p.parts
    )


def collect() -> list[Doc]:
    """全库的 Markdown。**刻意没有「只看改动的」那一档** —— 它原来只给推送前钩子
    省时间用，而那个钩子随 `ADR-0009` 删了，留着就是一条没有调用者的分支。全量扫
    这个体量本来也只要几秒，而按改动清单裁剪会放走「你以为自己没碰过」的那类文件。
    """
    docs = []
    for p in all_markdown():
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8-sig")
        docs.append(Doc(path=p, text=text, meta=parse_front_matter(text) or {}))
    return docs


def git_managed_files() -> list[str] | None:
    """git 会管的文件：已跟踪 + 未被忽略的未跟踪。返回 None 表示问不出来。

    用 git 枚举而不是自己遍历目录，是为了让 `.gitignore` 自动生效 —— 否则
    `__pycache__/`、`.vs/` 之类的产物都会被拖进行尾检查。

    **`-z` 不是可选的。** `core.quotepath` 默认为 true，git 会把中文文件名转义成
    `\\344\\272\\272` 这种八进制；按原样拼路径会得到不存在的文件，于是**中文名文档被
    静默跳过**。本项目文档大半是中文名，那等于检查器假装工作。这个坑踩过一次。
    """
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, check=True,
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None
    seen: set[str] = set()
    result: list[str] = []
    for raw in out.split(b"\0"):
        if not raw:
            continue
        name = raw.decode("utf-8", errors="replace")
        if name not in seen:          # 已跟踪与未跟踪两份清单可能有重复
            seen.add(name)
            result.append(name)
    return result


def git_eol_policy(paths: list[str]) -> dict[str, str] | None:
    """问 git 每个路径解析后的 `eol` 属性（`lf`／`crlf`／`unspecified`）。

    这是把 `.gitattributes` 当权威源的关键一步：规则解析交给 git，本脚本只负责
    比对实际字节。输出格式是 `<路径> NUL eol NUL <值> NUL` 三元组（已实测）。
    """
    if not paths:
        return {}
    payload = b"\0".join(p.encode("utf-8") for p in paths) + b"\0"
    try:
        out = subprocess.run(
            ["git", "check-attr", "-z", "--stdin", "eol"],
            cwd=ROOT, input=payload, capture_output=True, check=True,
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None
    fields = out.split(b"\0")
    policy: dict[str, str] = {}
    for i in range(0, len(fields) - 2, 3):
        name = fields[i].decode("utf-8", errors="replace")
        policy[name] = fields[i + 2].decode("utf-8", errors="replace")
    return policy


def eol_targets() -> tuple[list[tuple[str, str, bytes]], int, int] | None:
    """收集有行尾要求的文本文件：[(相对路径, 期望行尾, 内容)]，外加两个跳过计数。

    返回 None 表示策略问不出来 —— 调用方必须判失败，不能当通过。
    """
    paths = git_managed_files()
    if paths is None:
        return None
    policy = git_eol_policy(paths)
    if policy is None:
        return None

    targets: list[tuple[str, str, bytes]] = []
    binary = unset = 0
    for rel in paths:
        want = policy.get(rel, "unspecified")
        if want not in ("lf", "crlf"):
            unset += 1
            continue
        try:
            with (ROOT / rel).open("rb") as fh:
                head = fh.read(BINARY_SNIFF_BYTES)
                if b"\0" in head:
                    binary += 1        # 二进制不做行尾规范化，也别整份读进来
                    continue
                data = head + fh.read()
        except OSError:
            continue                   # 已删除但还在索引里的路径，交给 git 自己报
        targets.append((rel, want, data))
    return targets, binary, unset


def count_eol_violations(want: str, data: bytes) -> tuple[int, int]:
    """按期望行尾数出违反处数：(不该有的 CRLF 或 LF, 不该有的单独 CR)。"""
    crlf = data.count(b"\r\n")
    lone_cr = data.count(b"\r") - crlf
    if want == "lf":
        return crlf, lone_cr
    return data.count(b"\n") - crlf, lone_cr


def check_front_matter(doc: Doc, rep: Report) -> None:
    """文件头按体裁分：长期规格（system／model）不带 status 与 last_verified，其余都要带。

    模板是人读的权威源；这里判的两件事在 templates/SYSTEM.md 的文件头示例里也写着。
    """
    if not doc.meta:
        rep.fail(doc.rel, "缺少 YAML 文件头（必须以 --- 包住的 type/owner 开头；"
                          "长期规格之外的体裁还要 status/last_verified）")
        return
    t, s = doc.meta.get("type"), doc.meta.get("status")
    longlived = t in LONGLIVED_TYPES and not doc.is_template
    for key in REQUIRED_KEYS:
        if key not in doc.meta:
            rep.fail(doc.rel, f"文件头缺少必填字段 `{key}`")
    if longlived:
        for key in FORBIDDEN_KEYS:
            if key in doc.meta:
                rep.fail(doc.rel, f"`{LONGLIVED_TYPES[t]}`文档的文件头不许带 `{key}` —— "
                                  f"状态的家是待办台账，最后改动的日子 git 记着；删掉这一行")
    else:
        for key in CONDITIONAL_KEYS:
            if key not in doc.meta:
                rep.fail(doc.rel, f"文件头缺少必填字段 `{key}`")
    if t and t not in VALID_TYPES:
        rep.fail(doc.rel, f"`type: {t}` 不在允许值内：{sorted(VALID_TYPES)}")
    if s and s not in VALID_STATUS:
        rep.fail(doc.rel, f"`status: {s}` 不在允许值内：{sorted(VALID_STATUS)}")
    d = doc.meta.get("last_verified", "")
    if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        rep.fail(doc.rel, f"`last_verified: {d}` 必须是 YYYY-MM-DD")
    if s == "superseded" and "superseded_by" not in doc.meta:
        rep.fail(doc.rel, "`status: superseded` 必须同时写 `superseded_by`")


def check_links(doc: Doc, rep: Report) -> None:
    # 已接受的 ADR 冻结在当时，它们指向的文档删了就断了，不再修（ADR-0036）。
    if doc.rel.startswith("decisions/"):
        return
    for m in MD_LINK_RE.finditer(doc.text):
        target = m.group(2)
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        resolved = (doc.path.parent / target).resolve()
        if not resolved.exists():
            line_no = doc.text[: m.start()].count("\n") + 1
            rep.fail(doc.rel, f"L{line_no} 断链：`{target}`")


def retired_names(rep: Report) -> tuple[dict[str, str], dict[str, str]] | None:
    """读退役名表，返回（「旧名 → 现名」，「退役术语 → 现行说法」）。读不出来返回 None 并已记 FAIL。

    刻意不在读不出来时静默返回空表 —— 那会让这条守卫悄悄空转，而空转的守卫比没有
    守卫更糟：它某天该报错时不报，没人查得出来。两张表因此都必须在（可以为空）。
    """
    path = ROOT / RETIRED_NAMES_REL
    if not path.is_file():
        rep.fail(RETIRED_NAMES_REL, "退役名表缺失，这条守卫无从判定")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        rep.fail(RETIRED_NAMES_REL, f"退役名表读不出来：{exc}")
        return None
    tables: list[dict[str, str]] = []
    for key, shape in (("退役名", "旧名 → 现名"), ("退役术语", "旧说法 → 现行说法")):
        table = data.get(key)
        if not isinstance(table, dict):
            rep.fail(RETIRED_NAMES_REL, f"退役名表必须有一个「{key}」对象（{shape}）")
            return None
        tables.append({str(old): str(new) for old, new in table.items()})
    return tables[0], tables[1]


def check_retired_names(docs: list[Doc], rep: Report) -> tuple[int, int, int]:
    """活文档里不许出现退役的角色名与退役术语，返回（扫过的文档数，旧名数，退役术语数）。

    为什么要专门判一次：改名之后旧名留在某一份活文档里，**链接仍然有效、别的检查
    全过**，只有读到那一页的人会被误导 —— 这正是「过期时查不出来」的那一类。
    退役术语另外豁免冻结的体裁，理由在 RETIRED_NAMES_REL 上面那段注释。
    """
    tables = retired_names(rep)
    if tables is None:
        return 0, 0, 0
    names, terms = tables
    scanned = 0
    for doc in docs:
        scanned += 1
        frozen = doc.rel.startswith(FROZEN_PREFIXES)
        for i, line in enumerate(doc.text.splitlines(), 1):
            if RETIRED_NAME_MARK in line:
                continue
            for old, new in names.items():
                if old in line:
                    rep.fail(doc.rel, f"L{i} 出现退役名「{old}」，现行名是「{new}」"
                                      f"（旧名清单与名字的家见 `{RETIRED_NAMES_REL}`；"
                                      f"确实要提旧名就同行标注「{RETIRED_NAME_MARK}」）")
            if frozen:          # 冻结的体裁写的是当时的事实，术语不追改
                continue
            for old, new in terms.items():
                if old in line:
                    rep.fail(doc.rel, f"L{i} 出现退役术语「{old}」，现行说法是「{new}」"
                                      f"（清单见 `{RETIRED_NAMES_REL}`；"
                                      f"确实要提旧说法就同行标注「{RETIRED_NAME_MARK}」）")
    return scanned, len(names), len(terms)


def check_genre_home(doc: Doc, rep: Report) -> None:
    """体裁必须归位（ADR-0010）：系统文档在 `design/` 根，提案在 `design/proposals/`。

    不做这条判定的后果不是断链，而是**一个目录里混着两种寿命的文档** —— 系统文档是活文档、
    跟着代码改，提案是一次性论证、结论迁出后删掉，于是「结论迁出后删掉」这条规矩对其中一种
    永远不成立，而没有任何机制能发现。
    """
    if doc.is_template:
        return
    t = doc.meta.get("type")
    if t in LONGLIVED_TYPES:
        head, _, tail = doc.rel.rpartition("/")
        if head + "/" != SYSTEM_HOME or "/" in tail:
            rep.fail(doc.rel, f"`type: {t}` 的长期规格必须直接放在 `{SYSTEM_HOME}` 下（见 ADR-0010）")
        suffix = LONGLIVED_TYPES[t]
        if not Path(doc.rel).stem.endswith(suffix):
            rep.fail(doc.rel, f"`type: {t}` 的文件名必须以「{suffix}」结尾 —— "
                              f"名字要说出它是什么；它若不是这一类，就换 `type`")
    elif t == "design":
        if not doc.rel.startswith(PROPOSAL_HOME):
            rep.fail(doc.rel, f"`type: design` 的提案必须放在 `{PROPOSAL_HOME}` 下；"
                              f"若它其实是某个系统的长期契约，改成 `type: system` 并移到 `{SYSTEM_HOME}`")


def _after_front_matter(text: str) -> str:
    m = FRONT_MATTER_RE.match(text)
    return text[m.end():] if m else text


def h1_title(text: str) -> str | None:
    """一级标题的字；没有一级标题返回 None。文件头里的注释行不算。"""
    m = H1_RE.search(_after_front_matter(text))
    return m.group(1).strip() if m else None


def is_spec(doc: Doc) -> bool:
    """这一份是系统文档或模型（不算模板）：照 desc 的写法判的就是这一群（ADR-0037）。"""
    return doc.meta.get("type") in LONGLIVED_TYPES and not doc.is_template


def plain_lead(text: str) -> str:
    """一级标题与第一个二级标题之间那一段；没有一级标题返回空。"""
    body = _after_front_matter(text)
    m = H1_RE.search(body)
    if not m:
        return ""
    rest = body[m.end():]
    nxt = re.search(r"^## ", rest, re.MULTILINE)
    return (rest if nxt is None else rest[: nxt.start()]).strip()


def check_skeleton(doc: Doc, rep: Report) -> None:
    """系统文档与提案各有固定骨架，不许多、不许少、不许换顺序（ADR-0010）。

    为什么要判顺序：骨架的价值在于「同一个问题总在同一个位置」—— 顺序一变，读者就得
    每份重新找一遍，而那正是「骨架随意」的样子。末尾可以追加「附录」小节。
    系统文档与模型照 desc 的写法分节，判法见 `check_plain_skeleton`（ADR-0037）。
    """
    if doc.is_template:
        return
    if is_spec(doc):
        check_plain_skeleton(doc, rep)
        return
    if doc.meta.get("type") != "design":
        return
    want = DESIGN_SECTIONS
    got = [l[3:].strip() for l in doc.text.splitlines() if l.startswith("## ")]
    head, tail = got[: len(want)], got[len(want):]
    if tuple(head) != want:
        rep.fail(doc.rel, f"二级标题不符合提案的骨架（本文件的 DESIGN_SECTIONS）：\n"
                          f"        应为：{' / '.join(want)}\n"
                          f"        实为：{' / '.join(got) or '（没有二级标题）'}")
        return
    for extra in tail:
        if not extra.startswith(APPENDIX_PREFIX):
            rep.fail(doc.rel, f"骨架之后多了一节「{extra}」；"
                              f"末尾只允许以「{APPENDIX_PREFIX}」开头的小节")


def check_plain_skeleton(doc: Doc, rep: Report) -> None:
    """系统文档与模型的骨架（ADR-0037）：一级标题是文件名，先一段白话，中间至少一节话题，末尾那几节顺序固定，之后只许附录。

    为什么末尾写死、中间不写死：话题照这个系统自己的东西分，像 desc 那样一个话题一节；
    「和谁接、不做什么、为什么这样定、代码在哪」是每次回来都要找的，位置固定才找得快。
    一级标题写文件名：标题不再写一句结论，结论放在下面那段白话里。
    """
    stem = Path(doc.rel).stem
    if h1_title(doc.text) != stem:
        rep.fail(doc.rel, f"一级标题要写文件名「{stem}」（templates/SYSTEM.md）")
    lead = plain_lead(doc.text)
    if not any(l.strip() and not l.lstrip().startswith(">") for l in lead.splitlines()):
        rep.fail(doc.rel, "一级标题下面要先有一段白话：这一页讲什么、规则在 desc 哪几节"
                          "（引用块不算）—— 见 templates/SYSTEM.md")
    got = [l[3:].strip() for l in doc.text.splitlines() if l.startswith("## ")]
    body = list(got)
    while body and body[-1].startswith(APPENDIX_PREFIX):
        body.pop()
    width = len(PLAIN_TAIL)
    if tuple(body[-width:]) != PLAIN_TAIL:
        rep.fail(doc.rel, f"末尾那几节不对（templates/SYSTEM.md）：\n"
                          f"        应为：{' / '.join(PLAIN_TAIL)}\n"
                          f"        实为：{' / '.join(body[-width:]) or '（没有二级标题）'}")
        return
    topics = body[:-width]
    if not topics:
        rep.fail(doc.rel, "末尾那几节前面至少要有一节话题（像 desc 那样一个话题一节）")
    for name in topics:
        if name in RETIRED_SECTIONS:
            rep.fail(doc.rel, f"「{name}」是旧骨架去掉的那一节 —— 照话题分节，见 templates/SYSTEM.md")
        elif name in PLAIN_TAIL:
            rep.fail(doc.rel, f"「{name}」只许出现在末尾那几节里一次")
        elif name.startswith(APPENDIX_PREFIX):
            rep.fail(doc.rel, f"附录「{name}」只许放在末尾那几节之后")


def bold_count(text: str) -> int:
    """加粗了几处；围栏块里的不算。tools/audit_readability.py 也拿这一份量。"""
    n = 0
    in_fence = False
    for raw in text.splitlines():
        if FENCE_LINE_RE.match(raw):
            in_fence = not in_fence
            continue
        if not in_fence:
            n += len(BOLD_PAIR_RE.findall(raw))
    return n


def plain_word_hits(text: str) -> list[tuple[int, str]]:
    """自造词出现在哪几行，返回 (行号, 词)。围栏块里的、引别的文档节名的链接里的不算。"""
    hits: list[tuple[int, str]] = []
    in_fence = False
    for i, raw in enumerate(text.splitlines(), 1):
        if FENCE_LINE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        line = MD_LINK_RE.sub(lambda m: "" if SECTION_SEP in m.group(1) else m.group(1), raw)
        hits.extend((i, w) for w in PLAIN_WORDS if w in line)
    return hits


def check_plain_style(doc: Doc, rep: Report) -> bool:
    """系统文档与模型的两条写法：加粗不超过上限、不用设计仓自造的那批词（ADR-0037）。返回判没判这一份。

    句长那一条在 `check_sentence_length` 里。
    """
    if not is_spec(doc):
        return False
    n = bold_count(doc.text)
    limit = len(doc.text) * PLAIN_BOLD_PER_K / 1000
    if n > limit:
        rep.fail(doc.rel, f"加粗 {n} 处，这一份 {len(doc.text)} 字最多 {int(limit)} 处"
                          f"（每千字 {PLAIN_BOLD_PER_K} 处）—— 只留真要先看见的那几处")
    for line_no, word in plain_word_hits(doc.text):
        rep.fail(doc.rel, f"L{line_no} 用了设计仓自造的词「{word}」—— {PLAIN_WORDS[word]}")
    return True


def mermaid_blocks(text: str) -> list[tuple[int, list[str], str]]:
    """文档里的每张 Mermaid 图：(块首行号, 块内各行, 块后第一处非空行)。

    块后那一行拿来判重画条件。取「第一处非空行」而不是「紧邻下一行」，是因为
    Markdown 里图与说明之间照惯例空一行。
    """
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        if not MERMAID_OPEN_RE.match(lines[i]):
            i += 1
            continue
        start = i
        i += 1
        body = []
        while i < len(lines) and not lines[i].strip().startswith("```"):
            body.append(lines[i])
            i += 1
        i += 1                              # 跳过收尾围栏
        after = next((lines[j].strip() for j in range(i, len(lines)) if lines[j].strip()), "")
        out.append((start + 1, body, after))
    return out


def mermaid_labels(body: list[str]) -> list[str]:
    """一张图里作者写下的标签文字，顺序去重。

    **只取节点上读者看得见的字**，外加 note 块里的正文。两样刻意不取：

    - **Mermaid 自己的记号**（图型声明、`[*]`、连线符号、`note`／`end` 这些关键字）
      不是作者写的事实。
    - **连线上的文字**（`-->|是|`、状态图 `: 超时` 那一段）。理由不是嫌麻烦：一条
      连线文字是**为这张图写的条件**，而它编码的那个事实 —— 这条流转存在 —— 已经
      由它连起来的两个节点承载了；而节点说的是「这个东西在本系统里存在」，那才是
      「图不许引入正文没有的事实」要挡的。实测还有一层：连线文字大半是 `是`／
      `没有`／`到了` 这类分支词，它们在正文里找得到也证明不了任何事。**连线文字的
      措辞因此归人读**（[ADR-0009](../decisions/ADR-0009-编辑器主导的开发模式.md) 的分工）。
    """
    # 先收一遍「标识 → 显示文字」：同一个节点后文常被裸引用（`本子 --> 解锁`），
    # 那处写的是标识、读者看到的仍是显示文字。不先收这一遍就会把标识当标签报。
    shown: dict[str, str] = {}
    for raw in body:
        for m in MERMAID_NODE_RE.finditer(raw):
            shown[m.group(1)] = m.group(2).strip()

    out: list[str] = []

    def add(s: str) -> None:
        s = shown.get(s.strip(), s).strip().strip('"').strip()
        # 纯记号与纯数字不算标签：它们在正文里找不到也说明不了任何事
        if s and s != "[*]" and not re.fullmatch(r"[\W\d_]+", s):
            if s not in out:
                out.append(s)

    for raw in body:
        line = raw.strip()
        if not line or MERMAID_TYPE_RE.match(line) or line.startswith("%%"):
            continue
        m = re.match(r"^note\s+(?:right|left|over)\s+of\s+(.+?)\s*$", line, re.IGNORECASE)
        if m:
            add(m.group(1))                 # note 挂在哪个节点上，那也是个标签
            continue
        if MERMAID_KEYWORD_RE.match(line):
            continue
        line = MERMAID_PIPE_RE.sub(" ", line)   # 连线文字不判，见上面的理由
        line = MERMAID_MIDTEXT_RE.sub(r"\1 \3", line)   # 夹在箭头两半中间那种，同上
        for seg in MERMAID_ARROW_RE.split(line):
            seg = seg.strip()
            if not seg:
                continue
            decls = list(MERMAID_NODE_RE.finditer(seg))
            if decls:
                # 有显示文字的节点：**只算显示文字**。标识（`本子` 之于
                # `本子["当事人那本"]`）是程序内名字，永远不渲染给读者，
                # 拿它去正文里找是凭构造就会失败的误报。
                for m in decls:
                    add(m.group(2))
                continue
            # 状态图把连线文字写在冒号后面：`A --> B: 条件`，冒号后那段不判
            head, _, _cond = seg.partition(":")
            add(head)                       # 裸节点（没有显示文字，标识就是渲染出来的字）
    return out


def prose_sentences(text: str) -> list[tuple[int, str]]:
    """正文段落里的句子，返回 (行号, 句子)。

    **不判的行**（FR-20 的误报面）：围栏块（含 Mermaid）、表格行、标题、引用块。
    表格行天生是长的（一格里一句话），代码与图不是给人读的散文，引用块是文首那段
    元信息。把它们算进来，这条判定的命中里绝大多数都不是「长句」。

    量之前先剥掉 Markdown 记号：链接只留显示文字（链接目标不是读者读的字，一条
    相对路径能凭空加四十个字符）、反引号与加粗只留里面的字、行首列表记号不算。
    **剥不干净的也写明**：行内 HTML 与脚注不剥，本库没有用它们。
    """
    out: list[tuple[int, str]] = []
    in_fence = False
    for i, raw in enumerate(text.splitlines(), 1):
        if FENCE_LINE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        s = raw.strip()
        if not s or s.startswith(("|", ">", "#", "---", "***")):
            continue
        s = MD_LINK_RE.sub(r"\1", s)          # [文字](目标) → 文字
        s = re.sub(r"`([^`]*)`", r"\1", s)    # `代码` → 代码
        s = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", s)
        s = LIST_ITEM_RE.sub("", s).strip()
        buf = ""
        for ch in s:
            buf += ch
            if ch in SENTENCE_END:
                if buf.strip():
                    out.append((i, buf.strip()))
                buf = ""
        if buf.strip():
            out.append((i, buf.strip()))
    return out


def check_sentence_length(doc: Doc, rep: Report) -> int:
    """正文段落里的单句不超过字数上限（FR-20）。

    上限那个数只写在 `PLAIN_SENTENCE_LIMIT` 一处，模板与 PRD 都不写它。它照 desc 实测
    最长那一句定（`python tools/audit_readability.py --desc` 看分布）：要对齐的是 desc 的读感。

    只判系统文档与模型（`type: system`／`model`）：已接受的 ADR 按规则不许用今天的说法改写，
    而 desc 归作者 —— 对改不动的东西设门禁，只会逼人绕过它。别处的句长由人读时把握。

    返回量的句子数，供自报覆盖量用。
    """
    if not is_spec(doc):
        return 0
    limit = PLAIN_SENTENCE_LIMIT
    sentences = prose_sentences(doc.text)
    for line_no, s in sentences:
        if len(s) > limit:
            rep.fail(doc.rel, f"L{line_no} 单句 {len(s)} 字，超过上限 {limit} —— "
                              f"拆成两句（拆句不得改变这句话的结论）：\n"
                              f"        {s[:60]}…")
    return len(sentences)


def check_diagrams(doc: Doc, rep: Report) -> tuple[int, int]:
    """图两条：每张图旁有重画条件、图里的标签在本页找得到。

    为什么这两条值得各占一条判定：**图最主要的失效方式是静默腐烂** —— 流转改了
    而图没改，读者照着图走，而没有任何东西报错。重画条件那一行让「什么时候该重画」
    有个固定位置；标签核对让「图不许引入正文没有的事实」变成可判的。

    标签按**子串**比，所以「超时」对得上「超时自然站起」。返回（图数, 标签数）
    供自报覆盖量用。
    """
    if doc.is_template:
        return 0, 0
    blocks = mermaid_blocks(doc.text)
    if not blocks:
        return 0, 0
    # 干草堆 = 全文减掉所有 Mermaid 块。不减的话图里的标签总能在自己那一行找到，
    # 这条判定就永远为真。
    haystack = doc.text
    for _, body, _ in blocks:
        for line in body:
            haystack = haystack.replace(line, "")

    labels_seen = 0
    for line_no, body, after in blocks:
        if not REDRAW_RE.match(after):
            rep.fail(doc.rel, f"L{line_no} 这张 Mermaid 图旁没有重画条件那一行 —— "
                              f"形状固定为 `**重画条件**：<什么改动之后要重画>`"
                              f"（模板里那一行长什么样，守卫判的就是它）")
        for label in mermaid_labels(body):
            labels_seen += 1
            if label not in haystack:
                rep.fail(doc.rel, f"L{line_no} 那张图里的标签「{label}」"
                                  f"在本页正文与表里都找不到 —— "
                                  f"图是导航，不是第二份权威；要么正文补上这件事，"
                                  f"要么把标签改成正文里的说法")
    return len(blocks), labels_seen


def section_anchors(text: str) -> list[str]:
    """一份文档里可以被「文档 · 节名」引用的名字：真标题 ＋ 行首加粗小标题。"""
    out = []
    for line in text.splitlines():
        if line.startswith("#"):
            out.append(line.lstrip("#").replace("**", "").replace("`", "").strip())
    for m in BOLD_LEAD_RE.finditer(text):
        out.append(m.group(1).replace("`", "").strip())
    return out


def _section_target(resolved: Path, by_rel: dict[str, Doc],
                    desc_texts: dict[Path, str]) -> tuple[str, str] | None:
    """「文档 · 节名」指着的那一份：返回（报错时写的路径, 全文）；指不到读得出来的文件返回 None。

    工作区根 desc 不在仓里（ADR-0036），可设计仓写到规则时都指它的某一节 —— 那几处节名作者一改就
    静默指空，所以照样核。只读它的标题与加粗小标题，不查它怎么写。
    """
    try:
        rel = resolved.relative_to(ROOT).as_posix()
    except ValueError:
        try:
            inner = resolved.relative_to(DESC_DIR).as_posix()
        except ValueError:
            return None
        if not resolved.is_file():
            return None
        if resolved not in desc_texts:
            desc_texts[resolved] = resolved.read_text(encoding="utf-8-sig")
        return f"desc/{inner}", desc_texts[resolved]
    tgt = by_rel.get(rel)
    return (rel, tgt.text) if tgt is not None else None


def check_section_refs(docs: list[Doc], rep: Report) -> None:
    """「文档 · 节名」里的节名必须在目标文件里找得到（WORKFLOW §3.5 第 ① 条）。

    这类引用过期时**链接仍然有效**，所以原来的断链检查查不出来：节被改名或删掉，
    读者点进去只会找不到那一节，而没有任何东西报错。
    """
    by_rel = {d.rel: d for d in docs}
    desc_texts: dict[Path, str] = {}
    checked = 0
    for doc in docs:
        if doc.rel.startswith(FROZEN_PREFIXES):
            continue
        for m in MD_LINK_RE.finditer(doc.text):
            label = m.group(1).replace("**", "").replace("`", "").strip()
            target = m.group(2)
            if target.startswith(("http://", "https://", "mailto:")) or SECTION_SEP not in label:
                continue
            section = label.split(SECTION_SEP)[-1].strip()
            if not section:
                continue
            resolved = (doc.path.parent / target).resolve()
            found = _section_target(resolved, by_rel, desc_texts)
            if found is None:
                continue                      # 断链由 check_links 报
            rel, text = found
            checked += 1
            if section == Path(rel).stem:      # 「分类 · 文档名」这种写法，不是节名
                continue
            if any(section in a for a in section_anchors(text)):
                continue
            line_no = doc.text[: m.start()].count("\n") + 1
            rep.fail(doc.rel, f"L{line_no} 节名引用失效：`{rel}` 里找不到「{section}」"
                              f"（改成目标文件真有的标题或加粗小标题）")
    rep.note(f"节名引用覆盖量：检查 {checked} 处「文档 {SECTION_SEP} 节名」")


def check_ordinal_refs(doc: Doc, rep: Report) -> None:
    """不许按序号引用别处的编号清单（WORKFLOW §3.5 第 ② 条）。

    实测起因：每日结算的步序插进两步之后，另一份文档里「第 4、6、8 步」三处全部
    静默指错 —— 序号会随插步整体平移，而按步名写永远不会。
    """
    if doc.rel.startswith(FROZEN_PREFIXES):
        return
    hits = ORDINAL_REF_RE.findall(doc.text)
    if not hits or NUMBERED_LIST_RE.search(doc.text):
        return                                 # 自己就有编号清单，视为引用自己的
    rep.fail(doc.rel, f"{len(hits)} 处按序号引用编号清单（{'、'.join(sorted(set(hits))[:3])}）；"
                      f"本文件自己没有编号清单，说明引的是别处的 —— 改成按步名引用")


def check_self_count(doc: Doc, rep: Report) -> None:
    """自计数要与紧随其后的清单一样长（WORKFLOW §3.5 第 ④ 条）。

    「三条」后面跟四条是加东西时最常见的过期形式。只判「行尾冒号 ＋ 行内最后一个
    计数词 ≥2 ＋ 紧跟清单」这一种形状，因为「一个失败模式：」这类说法里的数字不是
    清单长度 —— 收窄到这一形状之后，实测 81 份文档里两处命中都是真的。
    """
    if doc.rel.startswith(FROZEN_PREFIXES):
        return
    lines = doc.text.splitlines()
    for i, line in enumerate(lines):
        if not line.rstrip().endswith(("：", ":")):
            continue
        ms = list(SELF_COUNT_RE.finditer(line))
        if not ms:
            continue
        raw = ms[-1].group(1)
        want = CN_NUM.get(raw) or (int(raw) if raw.isdigit() else 0)
        if want < 2 or want > 12:
            continue
        got = 0
        for s in lines[i + 1:]:
            if LIST_ITEM_RE.match(s):
                got += 1
            elif not s.strip() or s.startswith((" ", "\t")):
                continue          # 松散列表的空行、续行与嵌套项都不算新项，也不结束列表
            else:
                break             # 出现正文段落才算这份清单结束
        if got and got != want:
            rep.fail(doc.rel, f"L{i+1} 自计数与清单不符：写了「{raw}{ms[-1].group(2)}」，"
                              f"紧随的清单是 {got} 条（改数字，或干脆别写自计数）")


def check_code_paths(doc: Doc, rep: Report) -> None:
    """反引号里的仓内文件路径必须真的存在（WORKFLOW §3.5 第 ③ 条）。

    两个仓都找，因为文档会同时引设计仓的 `tools/` 与代码仓的 `rules/`。实测起因：
    随 `ADR-0009` 删掉的 `tools/check_scaling.py`、`tools/import_role_sheets.py` 与
    `tools/selfcheck_docs_guard.py` 在踩坑记录、README 等文档里仍被写成现行执行体。
    设计仓自己的目录与 desc 也算（`DOC-166`）：原先只认英文路径，随 ADR-0036 删掉的中文名
    文档还被台账写成路径引着，一处都不报。
    """
    if doc.rel.startswith(FROZEN_PREFIXES):
        return
    for m in CODE_PATH_RE.finditer(doc.text):
        p = m.group(1)
        if (ROOT / p).exists() or (CODE_REPO / p).exists() or (ROOT.parent / p).exists():
            continue
        line_no = doc.text[: m.start()].count("\n") + 1
        rep.fail(doc.rel, f"L{line_no} 路径 `{p}` 在两个仓与 desc 里都不存在"
                          f"（删掉这处引用，或改成真的落点）")


def existing_doc_names() -> set[str]:
    """design/ 下现存的系统文档与模型的名字，也就是文件名去掉 .md。"""
    return {p.stem for p in (ROOT / "design").glob("*.md")}


def check_doc_names(doc: Doc, rep: Report, names: set[str]) -> None:
    """反引号里点名的系统文档必须真的在 design/ 下（`DOC-166`）。

    **为什么路径守卫接不住它**：文档里点一份系统文档多半只写名字（`成长系统`「某一节」），不写路径。
    那批文档随 ADR-0036 删掉之后，留下的文档里还有上百处这样的名字，读者顺着找不到任何文件，
    而检查器一处都不报。只判反引号里的：不带反引号的「成长系统」是在说那个系统，不是在指一份文档。

    **台账只判还开着的那几张域表**：「已关闭编号」那张表一个编号一句话，记的是当时做了什么，
    与冻结的体裁同一个理由，不追改。
    """
    if doc.rel.startswith(FROZEN_PREFIXES):
        return
    text = doc.text.split(CLOSED_HEADING)[0] if doc.rel == LEDGER_REL else doc.text
    for m in DOC_NAME_RE.finditer(text):
        if m.group(1) in names:
            continue
        line_no = text[: m.start()].count("\n") + 1
        rep.fail(doc.rel, f"L{line_no} `{m.group(1)}` 不是 design/ 下现存的文档 —— 那份已经删了的话，"
                          f"规则改指 desc 那一节，只点名那个系统就去掉反引号、写它在台账里的编号")


def check_code_repo_present(rep: Report) -> None:
    """代码仓不在预期位置时判失败，不静默跳过 —— 否则上面那条守卫会假装工作。"""
    if not CODE_REPO.is_dir():
        rep.fail("代码路径守卫", f"找不到代码仓 `{CODE_REPO.name}`（应与设计仓同级），"
                                f"这一轮路径检查**没有执行**（不是通过）")


def check_single_ledger(docs: list[Doc], rep: Report) -> None:
    """唯一待办台账（WORKFLOW §1）。

    这里替代了原先的 STATUS.md 结构检查。取消 STATUS.md 的理由见 ADR-0006：
    进度由需求文档里的验收勾选框承载（ADR-0040），再单独维护一页动态状态就是第二个
    状态源。但「待办只有一处」这条必须留着守卫 —— 台账编号被系统文档、制作规格与
    代码注释跨文档引用，出现第二份台账会让那些引用指向不确定的地方。

    目标消失时静默放过等于守卫没执行，所以台账缺失判失败，不是跳过。
    """
    found = [d.rel for d in docs if d.meta.get("type") == "backlog" and not d.is_template]
    if LEDGER_REL not in found:
        rep.fail(LEDGER_REL, f"唯一待办台账缺失：必须存在 {LEDGER_REL} 且文件头为 `type: backlog`")
    for rel in found:
        if rel != LEDGER_REL:
            rep.fail(rel, f"出现第二个待办台账：`type: backlog` 只允许 {LEDGER_REL}")


def strip_fenced(text: str) -> str:
    """把围栏代码块的内容换成空行，保留行号。

    技能与模板里的示例编号（`ENG-5：……` 这种）写在围栏块里，不是真引用，
    不该被当成断号。用空行替换而不是删行，否则报出来的行号会偏。
    """
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append("")
            continue
        out.append("" if fenced else line)
    return "\n".join(out)


def check_issue_ids(docs: list[Doc], rep: Report) -> None:
    """正文引用的待办编号必须在台账里定义（WORKFLOW §1）。

    编号是跨文档引用的稳定标识，系统文档、制作规格与代码注释都会引它。引用一个台账里
    没有的编号，等于把一件事记在了不存在的账上 —— 读者点不进去，而且那件事实际上
    没有人在跟。
    """
    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    if ledger is None:
        return                      # check_single_ledger 已经报过缺失
    defined = set(LEDGER_ROW_ID_RE.findall(ledger.text))
    for doc in docs:
        if doc.rel == LEDGER_REL:
            continue
        body = strip_fenced(doc.text)
        seen = set()
        for m in ISSUE_ID_RE.finditer(body):
            got = m.group(0)
            if got in defined or got in seen:
                continue
            seen.add(got)
            line_no = body[: m.start()].count("\n") + 1
            rep.fail(doc.rel, f"L{line_no} 引用了台账里没有的编号 `{got}`"
                              f"（补进 {LEDGER_REL}，或改掉这处引用）")


def check_ledger_unique_ids(docs: list[Doc], rep: Report) -> int:
    """一个编号在台账里只许登一行，域表与「已关闭编号」那张表合起来算（`DOC-143`）。

    **为什么要它**：`check_issue_ids` 只问「引到的编号有没有定义」，同一个号登了两行它照样放过 ——
    而那正是 `GP-131` 撞过的样子：一行在域表、一行在已关闭那张表，两件不相干的事共用一个号，引它的人
    分不出指的是哪一件，关闭判定也会把两件一起算成关了或开着。「不重编号、不复用」靠的就是这一条。

    返回核过的编号个数；**一个都没解析出来判失败**，否则行的形状一变它就静默空转。
    """
    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    if ledger is None:
        return 0                    # check_single_ledger 已经报过缺失
    lines_of: dict[str, list[int]] = {}
    for m in LEDGER_ROW_ID_RE.finditer(ledger.text):
        lines_of.setdefault(m.group(1), []).append(ledger.text[: m.start()].count("\n") + 1)
    for item_id, lines in lines_of.items():
        if len(lines) > 1:
            where = "、".join(f"L{n}" for n in lines)
            rep.fail(LEDGER_REL, f"`{item_id}` 在台账里登了 {len(lines)} 行（{where}）—— 一个编号只许对应"
                                 f"一件事，后来的那一件换一个没用过的号")
    if not lines_of:
        rep.fail(LEDGER_REL, "台账里一行编号都没解析出来，重号这一条**没有执行**（不是通过）"
                             "—— 行的形状变了")
    if CLOSED_HEADING not in ledger.text:
        rep.fail(LEDGER_REL, f"找不到「{CLOSED_HEADING.lstrip('# ')}」那一节 —— 那张表里的编号会被当成"
                             f"还开着，指向它们的卡点与引用都判不出来；改了标题就要连着改 CLOSED_HEADING")
    return len(lines_of)


def closed_issue_ids(ledger_text: str) -> set[str]:
    """哪些编号已经关闭。两处都要读，少读一处守卫就只覆盖一半。

    ① 域表里状态词为「已完成」的；② 「已关闭编号」那张表里的全部。
    状态词那张词表的家在台账自己那一页（`DOC-98`），**这里按它解析，不另立一套**。
    """
    split = ledger_text.find(CLOSED_HEADING)
    open_part = ledger_text if split < 0 else ledger_text[:split]
    arch_part = "" if split < 0 else ledger_text[split:]

    closed = set(LEDGER_ROW_ID_RE.findall(arch_part))
    for m in LEDGER_ROW_RE.finditer(open_part):
        note = m.group(2).strip().lstrip("*").strip()
        if note.startswith(STATUS_CLOSED):
            closed.add(m.group(1))
    return closed


def check_closed_issue_refs(docs: list[Doc], rep: Report) -> None:
    """活文档不许拿已关闭的编号当待定项的归处（`DOC-100`）。

    **为什么原来的门禁接不住它**：链接仍然有效、编号在台账里也仍然解析得到，
    所以断链检查与 `check_issue_ids` 都为真。指针指错的唯一症状是「读者顺着它
    走会得出反结论」—— 而在这条之前，那件事没有任何执行体在判。实测起因：规则文档
    与 `design/` 合起来有上百处指向已关闭的编号，其中「归 `GP-2`」那一批会让人以为
    那个值还没定，而它的现行事实早就在别处了。

    **放过形式只有一种：写成指台账的链接。** 那样读者一跳就落到台账那一行，看得
    到它已经关闭、现行事实在哪 —— 过期于是从「查不出来的错」变成「一跳就看见的
    重定向」。历史引用（某条判断当初记在哪）本来就该用这个形式，所以它不是例外，
    是同一条纪律。

    **判定面只有 `design/`**，理由是它是仓里的长期权威文档：台账自己就是状态的家；
    已接受的 ADR 按规则不许用今天的说法改写；`spec/` 下的过程文件需求做完就删；
    desc 不在仓里，检查器看不到它。

    **不判「所有裸编号都要写成链接」**：那条形式上更整齐，但要动的面大得多（全库
    裸编号是这一批的好几倍），而收益只落在已关闭那一小撮上 —— 判法却要动全部。
    按关闭状态判是把守卫对准真正的失败模式。
    """
    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    if ledger is None:
        return                      # check_single_ledger 已经报过缺失
    closed = closed_issue_ids(ledger.text)
    if not closed:
        rep.fail(LEDGER_REL, "台账里解析不出任何已关闭的编号，这一轮「指向已关闭编号」"
                             "**没有执行**（不是通过）—— 状态词或已关闭那张表的形状变了")
        return

    checked = 0
    for doc in docs:
        if not doc.rel.startswith(CLOSED_REF_SCOPE):
            continue
        body = strip_fenced(doc.text)
        # 先把「写成指台账链接」的那些编号的位置圈出来，再逐个引用看它落不落在里面。
        # 先算范围比边扫边往两侧摸字符可靠 —— 后者要同时猜对方括号、反引号与括号。
        allowed = {m.start(1) for m in LEDGER_LINK_RE.finditer(body)}
        for m in ISSUE_ID_TICKED_RE.finditer(body):
            checked += 1
            got = m.group(1)
            if got not in closed or m.start(1) in allowed:
                continue
            line_no = body[: m.start()].count("\n") + 1
            rep.fail(doc.rel, f"L{line_no} `{got}` 已经关闭，不该再当归处使用"
                              f"（改成指现行落点；确实要引这段历史就把它写成"
                              f"指台账的链接）")
    rep.note(f"已关闭编号覆盖量：台账里 {len(closed)} 个编号已关闭，"
             f"在 {'／'.join(CLOSED_REF_SCOPE)} 下检查 {checked} 处编号引用")


def check_ledger_blockers(docs: list[Doc], rep: Report) -> int:
    """还开着的条目，它的「卡在」那一格里不许出现已关闭的编号（`DOC-108`）。

    **为什么判定面只收这一格。** 台账整页都在引已关闭的编号，而绝大多数是合法的
    历史叙述（「那一轮记账」「关闭时未交的那几项归 X」「同批带走 X」）—— 实测备注
    其余部分有 83 处这样的引用，而「卡在」那一格只有 1 处，且那 1 处落在一行**已经
    关闭**的条目上。所以判据是两条一起：**只看还开着的行，只看「卡在」那一格**。
    按措辞分（「卡在」「依赖」「跟着…走」都算）会把那 83 处一并卷进来，而误报多的
    门禁会被绕过；按整页判更是如此。

    这一格的语义只有一个：**什么挡着它**。挡着一件还没做的事的，只能是另一件还没
    做完的事 —— 所以「开着的行 ＋ 卡在 ＋ 已关闭编号」是一个真不变式，而不是措辞偏好。
    返回核过的格数；**零格一律判失败**，否则表格形状一变它就静默空转。
    """
    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    if ledger is None:
        return 0                    # check_single_ledger 已经报过缺失
    closed = closed_issue_ids(ledger.text)
    split = ledger.text.find(CLOSED_HEADING)
    open_part = ledger.text if split < 0 else ledger.text[:split]

    checked = 0
    for m in LEDGER_ROW_RE.finditer(open_part):
        note = m.group(2)
        if note.strip().lstrip("*").strip().startswith(STATUS_CLOSED):
            continue                # 已关闭的行，它那一格是历史
        blocker = LEDGER_BLOCKER_RE.search(note)
        if blocker is None:
            continue
        checked += 1
        cell = blocker.group(1)
        allowed = {mm.start(1) for mm in LEDGER_LINK_RE.finditer(cell)}
        for mm in ISSUE_ID_TICKED_RE.finditer(cell):
            if mm.group(1) not in closed or mm.start(1) in allowed:
                continue
            line_no = ledger.text[: m.start()].count("\n") + 1
            rep.fail(ledger.rel, f"L{line_no} `{m.group(1)}` 还开着，而它的「卡在」"
                                 f"那一格写着 `{mm.group(1)}` —— 那个编号已经关闭，"
                                 f"所以它挡不住任何东西（改成现在真正挡着它的那个，"
                                 f"或者写「不卡任何人」）")
    if not checked:
        rep.fail(LEDGER_REL, "一格「卡在」都没检到，这一条**没有执行**（不是通过）"
                             "—— 域表的行形状或那个标签的写法变了")
    return checked


def check_ledger_status_words(docs: list[Doc], rep: Report) -> int:
    """域表里每一行备注都以状态词表里的一个词开头（台账「状态词」那一节写明的规矩）。

    **为什么要它**：「这个编号还开着吗」只从这一格读得出来（`closed_issue_ids`），而那一节
    写明「取值互斥且穷尽，不许自造第六个」却没有东西判。实测漏过一行：`GP-89` 的备注以
    一句进度描述开头、没有状态词，检查器照样 0 FAIL。没有状态词或自造一个词的行，关闭
    判定一律当成还开着，而谁也看不出它其实是什么状态。

    **词从台账那一节现读**，不在这里抄一份：抄了就是那张表的第二个家。`STATUS_CLOSED`
    是唯一钉在代码里的词，所以顺带核它还在那张表里 —— 表改了「已完成」的说法而这里没跟，
    关闭判定会静默失效。返回核过的行数；一个词或一行都没解析出来判失败。
    """
    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    if ledger is None:
        return 0                    # check_single_ledger 已经报过缺失
    words = [w.strip() for w in STATUS_WORD_RE.findall(heading_body(ledger.text, STATUS_SECTION) or "")]
    if not words:
        rep.fail(LEDGER_REL, f"「{STATUS_SECTION}」那一节的表里一个词都没解析出来，状态词这一条"
                             f"**没有执行**（不是通过）—— 那一节的标题或那张表的形状变了")
        return 0
    if STATUS_CLOSED not in words:
        rep.fail(LEDGER_REL, f"「{STATUS_SECTION}」那张表里没有「{STATUS_CLOSED}」—— 关闭判定按这个词"
                             f"认做完的行，表改了说法就要连着改 STATUS_CLOSED")
    open_part = ledger.text.split(CLOSED_HEADING)[0]
    checked = 0
    for m in LEDGER_ROW_RE.finditer(open_part):
        checked += 1
        note = m.group(2).strip().lstrip("*").strip()
        if any(note.startswith(w) for w in words):
            continue
        line_no = open_part[: m.start()].count("\n") + 1
        rep.fail(LEDGER_REL, f"L{line_no} `{m.group(1)}` 的备注开头不是状态词"
                             f"（{'、'.join(words)} 之一）：「{note[:16]}…」—— 状态词写在最前面")
    if not checked:
        rep.fail(LEDGER_REL, "一行域表都没解析出来，状态词这一条**没有执行**（不是通过）"
                             "—— 域表的行形状变了")
    return checked


# ── 决策索引的状态格（DOC-162）────────────────────────────────────
DECISIONS_INDEX_REL = "decisions/README.md"
# ADR 文件头的 status 对索引状态格的开头。**这张对照只写在这里**。只比开头，因为那一格是写给人读的，
# 后面可以接「一部分已被取代」这类补充。
ADR_STATUS_CELL = {"accepted": "已接受", "superseded": "已被", "proposed": "待确认"}
ADR_INDEX_ROW_RE = re.compile(r"^\|\s*\[(ADR-\d{4})\]\([^)]*\)\s*\|\s*([^|]*?)\s*\|", re.MULTILINE)


def check_decision_index_status(docs: list[Doc], rep: Report) -> int:
    """决策索引每一行状态格的开头与那份 ADR 文件头的 `status` 对得上，两边一一对应（`DOC-162`）。

    **为什么要它**：索引按前缀算冻结件，别的守卫都跳过它，所以两边对不上查不出来。实测出过一处：
    ADR-0026 文件头是 `accepted`、索引写着「待确认」，照索引读的人会以为那条还没定。一份新 ADR
    没进索引、或者索引里一行指的 ADR 已经不在，也一样查不出来，所以两个方向一起判。
    返回核过的行数；一行都没解析出来判失败。
    """
    index = next((d for d in docs if d.rel == DECISIONS_INDEX_REL), None)
    if index is None:
        rep.fail(DECISIONS_INDEX_REL, "决策索引不在，状态格这一条**没有执行**")
        return 0
    adrs = {d.path.name[:8]: d for d in docs if d.rel.startswith("decisions/ADR-")}
    seen: set[str] = set()
    for m in ADR_INDEX_ROW_RE.finditer(index.text):
        adr_id, cell = m.group(1), m.group(2)
        seen.add(adr_id)
        line_no = index.text[: m.start()].count("\n") + 1
        doc = adrs.get(adr_id)
        if doc is None:
            rep.fail(DECISIONS_INDEX_REL, f"L{line_no} `{adr_id}` 在索引里有一行，decisions/ 下却没有这份 ADR")
            continue
        status = doc.meta.get("status", "")
        want = ADR_STATUS_CELL.get(status)
        if want is None:
            rep.fail(doc.rel, f"文件头 status 是「{status}」，决策索引那一格不知道该写什么"
                              f"（认得的是 {'、'.join(ADR_STATUS_CELL)}）")
        elif not cell.startswith(want):
            rep.fail(DECISIONS_INDEX_REL, f"L{line_no} `{adr_id}` 状态格写的是「{cell[:12]}」，而那份文件头是"
                                          f" {status} —— 这一格要以「{want}」开头")
    for adr_id, doc in sorted(adrs.items()):
        if adr_id not in seen:
            rep.fail(DECISIONS_INDEX_REL, f"`{adr_id}`（{doc.rel}）没有进索引 —— 新的 ADR 要在索引里加一行")
    if not seen:
        rep.fail(DECISIONS_INDEX_REL, "索引里一行 ADR 都没解析出来，状态格这一条**没有执行**（不是通过）"
                                      "—— 那张表的形状变了")
    return len(seen)


# ── 代码仓 C# 里的编号（ENG-33）──────────────────────────────────
# 规矩的家在代码仓 `CONVENTIONS.md` 的「注释与文档」：编号只许写成「设计仓台账」加编号、
# 说「这一样还没做、归哪一条」；ADR 只许写成 `decisions/` 下那份的文件名。
# 编号前后不用 \b：注释是中文，「由UI-42改」里汉字与字母之间没有词边界，用 \b 就漏掉了。
CODE_COMMENT_DIRS = ("rules", "src", "tests")
CODE_POINTER = "设计仓台账"
CODE_ISSUE_ID_RE = re.compile(r"(?<![A-Za-z0-9])(?:GP|NR|UI|ART|ENG|DOC)-\d+(?!\d)")
CODE_ADR_RE = re.compile(r"(?<![A-Za-z0-9])ADR-\d{4}(?!\d)")
CODE_ADR_PATH_RE = re.compile(r"decisions/ADR-\d{4}-\S+?\.md")
CODE_SENTENCE_RE = re.compile(r"[^。；;]+[。；;]?")


def _check_comment_block(rel: str, block: list[tuple[int, str]], closed: set[str],
                         rep: Report) -> int:
    """一段连着的注释：去掉注释记号拼成一段、按句切开，逐个编号核写法与关闭状态，返回核过几个。

    拼的时候行与行之间不加字：中文折行不带空格，「设计仓」在行尾、「台账」在下一行开头时，
    拼回来才是那四个字。
    """
    text = ""
    starts: list[tuple[int, int]] = []      # （这一行从拼好的那段里第几个字起，它的行号）
    for no, piece in block:
        starts.append((len(text), no))
        text += piece

    def line_of(pos: int) -> int:
        return next(no for start, no in reversed(starts) if start <= pos)

    checked = 0
    paths = [m.span() for m in CODE_ADR_PATH_RE.finditer(text)]
    for m in CODE_ADR_RE.finditer(text):
        checked += 1
        if not any(a <= m.start() < b for a, b in paths):
            rep.fail(f"代码仓 {rel}", f"L{line_of(m.start())} `{m.group(0)}` 是裸编号 —— "
                                      f"写成设计仓 decisions/ 下那份的文件名")
    for sentence in CODE_SENTENCE_RE.finditer(text):
        said = sentence.group(0)
        for m in CODE_ISSUE_ID_RE.finditer(said):
            checked += 1
            got = m.group(0)
            where = f"L{line_of(sentence.start() + m.start())}"
            if CODE_POINTER not in said[: m.start()]:
                rep.fail(f"代码仓 {rel}", f"{where} `{got}` 不是「{CODE_POINTER}」加编号的写法 —— "
                                          f"编号只许用来说「这一样还没做、归哪一条」；说理由就指设计仓的"
                                          f"文件名和节名")
            elif got in closed:
                rep.fail(f"代码仓 {rel}", f"{where} `{got}` 已经关闭，这一处说的「还没做、归它」"
                                          f"已经过期 —— 按那一条的现行落点改写，或者删掉")
    return checked


def check_code_comment_ids(docs: list[Doc], rep: Report) -> tuple[int, int]:
    """代码仓 C# 里的编号只许写成「设计仓台账」加编号，而且指的那一条还开着（`ENG-33`）。

    **为什么要它**：规矩只留这一种写法，是因为关一个编号时要按编号搜两个仓，把说它还没做的那几处
    一起改掉。写成别的样子（「由某条改的」「理由见某条」）的编号，读的人读到那儿就断了；指着已关闭
    编号的那一处，说的「还没做」已经过期。两样都不报错。

    **判法**：连着的几行注释拼成一段、按句切开，每个编号前面同一句里要有「设计仓台账」；ADR 只许
    出现在 `decisions/ADR-…md` 那样的文件名里；注释以外的行（代码、字符串）一个编号都不许有。
    **判不了的那一半**：那一句是不是真在说「还没做」，只能写的人守。

    返回（扫过的文件数，核过的编号数）；**一个文件都没扫到判失败**，否则目录一挪它就静默空转。
    """
    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    if ledger is None or not CODE_REPO.is_dir():
        return 0, 0                 # 台账缺失与代码仓不在，各有那一条报过
    closed = closed_issue_ids(ledger.text)

    files = sorted(
        p for top in CODE_COMMENT_DIRS
        for p in (CODE_REPO / top).rglob("*.cs")
        if not {"bin", "obj"} & set(p.relative_to(CODE_REPO).parts)
    )
    checked = 0
    for path in files:
        rel = path.relative_to(CODE_REPO).as_posix()
        block: list[tuple[int, str]] = []
        # 末尾补一个空行，好让最后一段注释也被收尾。
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines() + [""], start=1):
            stripped = line.strip()
            if stripped.startswith("//"):
                block.append((no, stripped.lstrip("/").strip()))
                continue
            if block:
                checked += _check_comment_block(rel, block, closed, rep)
                block = []
            for pattern in (CODE_ISSUE_ID_RE, CODE_ADR_RE):
                for m in pattern.finditer(line):
                    checked += 1
                    rep.fail(f"代码仓 {rel}", f"L{no} `{m.group(0)}` 写在了注释以外的行里 —— "
                                              f"编号只许写在单独成行的注释里，写成「{CODE_POINTER}」加编号")
    if not files:
        rep.fail("代码注释编号守卫", f"代码仓 {'／'.join(CODE_COMMENT_DIRS)} 下一个 C# 文件都没扫到，"
                                     f"这一条**没有执行**（不是通过）")
    return len(files), checked


# ── 每日结算的步名（DOC-145）─────────────────────────────────────────
# 步序的家是工作区根 desc/经营规则.md 那张结算顺序表（ADR-0036）；代码仓那张步名表是驱动
# 按名调用要的副本。两份不一致时没有任何东西判得出来哪一份是真的，所以这里逐项比，任何
# 一边改了而另一边没跟上就判失败。desc 不在仓里、检查器不查它怎么写；这里只把那张表当
# 数据读，判的是代码有没有跟上。
SETTLEMENT_DESC_PATH = ROOT.parent / "desc" / "经营规则.md"
SETTLEMENT_HEADING = "结算顺序"
SETTLEMENT_CODE_REL = "rules/Economy/SettlementSteps.cs"
SETTLEMENT_ROW_RE = re.compile(r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|", re.MULTILINE)
# 步名那一格止于第一个中文标点（「学生康复、全部按天状态推进…」那一步叫「学生康复」）。
# 刻意不收半角冒号与空格：「次日 6:30 醒来」那一步的名字里就有。
SETTLEMENT_NAME_END_RE = re.compile(r"[，、：；（。—]")
SETTLEMENT_CONST_RE = re.compile(r'\bconst\s+string\s+(\w+)\s*=\s*"([^"]*)"\s*;')
SETTLEMENT_ORDER_RE = re.compile(r"\bOrder\s*=\s*\[(.*?)\]\s*;", re.DOTALL)


def check_settlement_steps(docs: list[Doc], rep: Report) -> int:
    """代码仓那张每日结算步名表与 desc 那张结算顺序表逐项相等（`DOC-145`），返回核过的步数。

    **比的是步名，不是开头的几个字。** 只判「代码那一项是表里那一格的开头」的话，截短的
    名字（「日期推」）能过，表里那一格改长了（「日期推进与天气」）也能过，两种都让代码里
    那个名字悄悄不再是那一步的名字。表的第二列取到第一个中文标点为止就是步名，再比相等。

    **放在设计仓、不放进代码仓的测试**：本文件本来就读代码仓（上面那条注释编号守卫），
    放进代码仓的测试，测试就离不开工作区根的 desc。

    读不到那张表、读不到代码那一份、或者那张表里有认不出的名字，一律判失败：这条守卫
    靠节名、表格与代码的形状定位，三者都会被改动悄悄改坏，坏了之后它会静默空转。
    """
    if not CODE_REPO.is_dir():
        return 0                        # 代码仓不在，check_code_repo_present 报过
    where_desc = f"desc/经营规则.md · {SETTLEMENT_HEADING}"
    if not SETTLEMENT_DESC_PATH.is_file():
        rep.fail(where_desc, "找不到工作区根这份 desc，结算步名这一条**没有执行**（不是通过）")
        return 0

    body = strip_fenced(SETTLEMENT_DESC_PATH.read_text(encoding="utf-8"))
    head = re.search(rf"^#{{1,6}}\s*{re.escape(SETTLEMENT_HEADING)}\s*$", body, re.MULTILINE)
    if head is None:
        rep.fail(where_desc, "找不到这一节，结算步名这一条**没有执行** —— 改了那个节名就要连着改这条守卫")
        return 0
    rest = body[head.end():]
    nxt = ANY_HEADING_RE.search(rest)
    want = [SETTLEMENT_NAME_END_RE.split(name.replace("**", ""), maxsplit=1)[0].strip()
            for _, name in SETTLEMENT_ROW_RE.findall(rest if nxt is None else rest[:nxt.start()])]
    if not want:
        rep.fail(where_desc, "这一节里没有「| 步 | 步名 | 说明 |」那张表，结算步名这一条**没有执行**（不是通过）")
        return 0

    where_code = f"代码仓 {SETTLEMENT_CODE_REL}"
    path = CODE_REPO / SETTLEMENT_CODE_REL
    if not path.is_file():
        rep.fail(where_code, "找不到这个文件，结算步名这一条**没有执行** —— 挪了它就要连着改这条守卫")
        return 0
    text = path.read_text(encoding="utf-8")
    order = SETTLEMENT_ORDER_RE.search(text)
    if order is None:
        rep.fail(where_code, "找不到 `Order = [ … ];` 那张表，结算步名这一条**没有执行**")
        return 0
    consts = dict(SETTLEMENT_CONST_RE.findall(text))
    idents = re.findall(r"[A-Za-z_]\w*", re.sub(r"//[^\n]*", "", order.group(1)))
    for ident in idents:
        if ident not in consts:
            rep.fail(where_code, f"`Order` 里的 `{ident}` 不是本文件里的一个字符串常量，认不出它是哪一步")
    have = [consts[i] for i in idents if i in consts]

    if len(have) != len(want):
        missing = "、".join(f"「{w}」" for w in want if w not in have) or "无"
        extra = "、".join(f"「{h}」" for h in have if h not in want) or "无"
        rep.fail(where_code, f"desc 那张表 {len(want)} 步、这张表 {len(have)} 步 —— "
                             f"desc 有而这里没有：{missing}；这里有而 desc 没有：{extra}")
    else:
        for n, (w, h) in enumerate(zip(want, have), start=1):
            if w != h:
                rep.fail(where_code, f"第 {n} 项对不上：desc 是「{w}」，这里是「{h}」")
    return len(want)


# ── 技能描述与消耗、冷却、距离 ─────────────────────────────────────────
# 技能的描述是主角讲这个技能的那段话，消耗、冷却与距离是同一行里的三列，家都是工作区根 desc/技能.md 那几张表（ADR-0036）；
# 代码仓文本表里那一句与技能数据里那三个数是游戏要的副本。desc 改了一个字或一个数，副本不会自己跟上，所以这里按名字逐个比。
# desc 有、代码仓还没有的技能不管：大多数技能还没做。
SKILL_DESC_PATH = DESC_DIR / "技能.md"
SKILL_TABLE_FIRST = "技能"
SKILL_TABLE_DESC = "描述"
SKILL_DATA_REL = "data/skills"
SKILL_TEXT_REL = "data/text/zh-CN.json"
TABLE_RULE_RE = re.compile(r"^[\s:\-]*$")
# desc 那一列 → 技能数据里那一格，与那一列的写法：「无」与「—」是 0，距离写「不限」的数据里是 null（指挥），别的照「数 单位」写。
# 认不出的写法判失败：代码仓那一格只装得下一个数，desc 写成别的样子（例如花 HP）就是数据还没跟上。
SKILL_NUMBER_COLUMNS = (
    ("消耗", "mpCost", re.compile(r"^(\d+)\s*MP$"), "无", None),
    ("冷却", "cooldown", re.compile(r"^(\d+)\s*回合$"), None, None),
    ("距离", "range", re.compile(r"^(\d+)\s*格$"), "—", "不限"),
)


# ── desc 里的英文标识 ─────────────────────────────────────────────────
# 技能、物品、天赋、状态、建筑与人物在 desc 里各有一个「标识」，是它们的英文名：代码、数据文件与 Godot 里的资源文件名
# 都用它，起好不改。作者写完一样、标识留空，由写代码的一方起名补上，所以留空只是提示，写了就要写对：小写字母加下划线，
# 同一份里一个标识只给一个名字。不同的份里可以同名同标识：技能「寒冰盾」施加的状态也叫「寒冰盾」，代码里一个是技能、
# 一个是状态，各在各的名册里。同一份里同一个名字写两行的（状态里「营养不良」战斗、经营各一行）标识要一样。
ID_COLUMN = "标识"
ID_CELL_RE = re.compile(r"^`([a-z][a-z0-9_]*)`$")
# 每一份怎么认：表头里有「标识」这一列的表都算；值为 True 的另认「项 / 内容」表里写「标识」的那一行（物品）。
ID_DESC_FILES = {
    "技能.md": False,
    "物品.md": True,
    "天赋.md": False,
    "状态.md": False,
    "特殊建筑.md": False,
    "经营规则.md": False,
    "人物.md": False,
}
# 名字在哪一列：表头里第一个不是这几样的那一列（天赋那几张表首列是「#」，人物那几张首列是「编号」）。
ID_NAME_SKIP = ("#", "编号")
STATUS_DESC_FILE = "状态.md"
STATUS_NAME_KEY_RE = re.compile(r"^status\.([a-z0-9_]+)\.name$")


def desc_id_cells(text: str, items: bool = False) -> list[tuple[str, str, str]]:
    """desc 里每个「标识」格：(它属于哪一行的名字，格里写的，所在的小节)。

    表头里有「标识」这一列的表，名字是第一个不是编号的那一列。`items` 为真时另认两列的「项 / 内容」表里首列写「标识」
    的那一行（物品，名字是它上面最近的三级标题）；没写标识的物品也要数出来，所以每个三级标题下有「项 / 内容」表的都算一个。
    """
    cells: list[tuple[str, str, str]] = []
    header: list[str] | None = None
    section = ""
    item_title = ""
    item_has_id = False

    def close_item() -> None:
        nonlocal item_title, item_has_id
        if item_title and not item_has_id:
            cells.append((item_title, "", section))
        item_title, item_has_id = "", False

    pending_item = ""
    for raw in strip_fenced(text).splitlines():
        line = raw.strip()
        if line.startswith("#"):
            close_item()
            header = None
            title = line.lstrip("#").strip()
            if line.startswith("### "):
                pending_item = title
                section = title
            elif line.startswith("## "):
                section = title
                pending_item = ""
            continue
        if not line.startswith("|"):
            header = None
            continue
        row = [c.strip() for c in line.strip("|").split("|")]
        if header is None:
            header = row
            if items and header[:2] == ["项", "内容"] and pending_item:
                item_title, item_has_id = pending_item, False
            continue
        if all(TABLE_RULE_RE.match(c) for c in row):
            continue
        if ID_COLUMN in header and len(row) >= len(header):
            name_at = next((i for i, h in enumerate(header) if h not in ID_NAME_SKIP), 0)
            cells.append((row[name_at], row[header.index(ID_COLUMN)], section))
        elif items and header[:2] == ["项", "内容"] and row[0] == ID_COLUMN and len(row) >= 2:
            cells.append((item_title or pending_item, row[1], section))
            item_has_id = True
    close_item()
    return cells


def check_desc_ids(rep: Report) -> tuple[int, int, dict[str, set[str]]]:
    """desc 里写了的标识都合规矩、同一份里不重名；返回 (核过的标识数, 留空的格数, 每一份写了哪些标识)。留空的各报一条提示。

    读不到 desc、一份里一个标识格都没数到，判失败：这条守卫靠表头与「项 / 内容」表定位，改了表头它会静默空转。
    """
    written = blank = 0
    found: dict[str, set[str]] = {}
    for filename, items in ID_DESC_FILES.items():
        path = DESC_DIR / filename
        where = f"desc/{filename}"
        found[filename] = set()
        if not path.is_file():
            rep.fail(where, "找不到工作区根这份 desc，标识这一条**没有执行**（不是通过）")
            continue
        cells = desc_id_cells(path.read_text(encoding="utf-8"), items)
        if not cells:
            rep.fail(where, "一个「标识」格都没数到，标识这一条**没有执行** —— 改了表头或小节写法就要连着改这条守卫")
            continue
        by_id: dict[str, str] = {}
        by_name: dict[str, str] = {}
        for name, cell, _section in cells:
            if not cell or cell in ("—", "待定"):
                blank += 1
                rep.warn(where, f"「{name}」还没有标识（英文名）：留给写代码的一方起名补上")
                continue
            match = ID_CELL_RE.match(cell)
            if not match:
                rep.fail(where, f"「{name}」的标识写「{cell}」：要写成反引号括起来的小写字母加下划线，例如 `fire_ball`")
                continue
            ident = match.group(1)
            if by_id.get(ident, name) != name:
                rep.fail(where, f"「{name}」的标识 {ident} 与「{by_id[ident]}」重了：同一份里一个标识只给一个名字")
                continue
            if by_name.get(name, ident) != ident:
                rep.fail(where, f"「{name}」写了两行，标识一行是 {by_name[name]}、一行是 {ident}：同一个名字要用同一个标识")
                continue
            by_id[ident], by_name[name] = name, ident
            found[filename].add(ident)
            written += 1
    return written, blank, found


def check_code_status_ids(rep: Report, status_ids: set[str]) -> int:
    """代码仓文本表里每个状态的名字（`status.<标识>.name`）都要在 desc/状态.md 里有同一个标识；返回核过几个。

    状态的家是 desc，代码里的标识要照它起（技能那一半在 `check_skill_descriptions`）。desc 有、代码还没有的不管：
    大多数状态还没做。代码仓或文本表读不到时，`check_skill_descriptions` 已经报过，这里不重复报。
    """
    text_path = CODE_REPO / SKILL_TEXT_REL
    if not CODE_REPO.is_dir() or not text_path.is_file() or not status_ids:
        return 0
    try:
        keys = json.loads(text_path.read_text(encoding="utf-8")).keys()
    except json.JSONDecodeError:
        return 0
    checked = 0
    for key in keys:
        match = STATUS_NAME_KEY_RE.match(key)
        if not match:
            continue
        checked += 1
        if match.group(1) not in status_ids:
            rep.fail(f"代码仓 {SKILL_TEXT_REL}", f"状态 {match.group(1)}（文本键 {key}）在 desc/{STATUS_DESC_FILE} 里没有这个标识："
                                                 "照 desc 那一列起名，或者先在 desc 里补上这个状态")
    return checked


def skill_table_rows(text: str) -> tuple[dict[str, list[dict[str, str]]], int]:
    """desc 里首列是「技能」、带「描述」一列的那几张表：每个名字对着它那几行（表头 → 那一格），外加这样的表有几张。"""
    rows: dict[str, list[dict[str, str]]] = {}
    tables = 0
    header: list[str] | None = None
    for raw in strip_fenced(text).splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if header is None:
            header = cells
            if header[0] == SKILL_TABLE_FIRST and SKILL_TABLE_DESC in header:
                tables += 1
            continue
        if header[0] != SKILL_TABLE_FIRST or SKILL_TABLE_DESC not in header or all(TABLE_RULE_RE.match(c) for c in cells):
            continue
        if len(cells) >= len(header):
            row = {h: c.replace("**", "") for h, c in zip(header, cells)}
            rows.setdefault(row[SKILL_TABLE_FIRST], []).append(row)
    return rows, tables


def skill_number_problems(name: str, row: dict[str, str], skill: dict) -> list[str]:
    """同名那一行的消耗、冷却与距离，与技能数据里那三格对不对得上；desc 那一行没有这几列的（被动技）不比。"""
    problems = []
    for column, key, pattern, zero, unlimited in SKILL_NUMBER_COLUMNS:
        if column not in row:
            continue
        cell = row[column]
        if unlimited is not None and cell == unlimited:
            if key not in skill or skill[key] is not None:
                problems.append(f"「{name}」的{column}：desc 写「{cell}」，数据里 {key} 要写 null，实际 {skill.get(key, '没写')}")
            continue
        match = pattern.match(cell)
        want = 0 if cell == zero else int(match.group(1)) if match else None
        have = skill.get(key)
        if want is None:
            problems.append(f"「{name}」的{column}写「{cell}」，数据那一格（{key}）只装得下一个数，认不出这个写法")
        elif have != want:
            problems.append(f"「{name}」的{column}：desc 写「{cell}」，数据里 {key} 是 {have}")
    return problems


def check_skill_descriptions(rep: Report) -> int:
    """代码仓每个技能的描述、消耗、冷却与距离与 desc 技能那几张表里同名那一行一样，返回核过的技能数。

    **消耗、冷却与距离**照同一行里那三列比：「无」与「—」是 0，距离「不限」是 null，别的照「数 单位」读。只比代码仓有的那一格（MP、回合、格），
    desc 写成数据装不下的样子也判失败。用例里不再抄这几个数（代码仓 CONVENTIONS 的「测试」）。

    **按名字对，不按标识对**：desc 里没有标识那一列，名字是两边都有的那一格。代码仓每个技能的名字与描述，
    读它自己数据里写的 `nameKey` 与 `descriptionKey` 两个键，不照键的拼法猜。代码仓里有、desc 里找不到
    那个名字的判失败：desc 改了名字，文本表里的名字也要跟着改，不然这一条会悄悄不再核它。

    **逐字比，不比开头**：描述是原话，改一个字也是改了。报的时候写从第几个字起不一样，免得两段长话对着找。

    **放在设计仓、不放进代码仓的测试**，理由同 `check_settlement_steps`：放进代码仓的测试就离不开工作区根的 desc。

    读不到 desc 那一份、一张这样的表都没有、代码仓一份技能数据都没读到，一律判失败：这条守卫靠表头、目录与
    文件名定位，三者都会被改动悄悄改坏，坏了之后它会静默空转。
    """
    if not CODE_REPO.is_dir():
        return 0                        # 代码仓不在，check_code_repo_present 报过
    where_desc = "desc/技能.md"
    if not SKILL_DESC_PATH.is_file():
        rep.fail(where_desc, "找不到工作区根这份 desc，技能描述这一条**没有执行**（不是通过）")
        return 0
    rows, tables = skill_table_rows(SKILL_DESC_PATH.read_text(encoding="utf-8"))
    if tables == 0:
        rep.fail(where_desc, f"一张首列是「{SKILL_TABLE_FIRST}」、带「{SKILL_TABLE_DESC}」一列的表都没有，"
                             "技能描述这一条**没有执行** —— 改了表头就要连着改这条守卫")
        return 0

    where_text = f"代码仓 {SKILL_TEXT_REL}"
    text_path = CODE_REPO / SKILL_TEXT_REL
    files = sorted((CODE_REPO / SKILL_DATA_REL).glob("*.json"))
    if not text_path.is_file() or not files:
        rep.fail(f"代码仓 {SKILL_DATA_REL}/", f"读不到技能数据或 {SKILL_TEXT_REL}，技能描述这一条**没有执行** —— "
                                              "挪了它们就要连着改这条守卫")
        return 0
    try:
        text = json.loads(text_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        rep.fail(where_text, f"读不成 JSON（{e}），技能描述这一条**没有执行**")
        return 0

    checked = 0
    for path in files:
        where = f"代码仓 {SKILL_DATA_REL}/{path.name}"
        try:
            skill = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            rep.fail(where, f"读不成 JSON（{e}）")
            continue
        name_key, desc_key = skill.get("nameKey"), skill.get("descriptionKey")
        name, said = text.get(name_key), text.get(desc_key)
        if not isinstance(name, str) or not isinstance(said, str):
            rep.fail(where, f"文本表里没有它的名字或描述（{name_key}、{desc_key}）")
            continue
        found = rows.get(name, [])
        if not found:
            rep.fail(where, f"叫「{name}」，desc 技能那几张表里没有叫这个名字的一行：desc 改了名字，文本表里的也要跟着改")
            continue
        if len({r[SKILL_TABLE_DESC] for r in found}) > 1:
            rep.fail(where_desc, f"有几行都叫「{name}」、描述不一样，认不出代码仓那一个对的是哪一行")
            continue
        checked += 1
        row = found[0]
        wanted_id = ID_CELL_RE.match(row.get(ID_COLUMN, ""))
        if wanted_id and wanted_id.group(1) != skill.get("id"):
            rep.fail(where, f"「{name}」的标识：desc 写「{wanted_id.group(1)}」，数据里 id 是「{skill.get('id')}」；"
                            "标识起好就不改，两边对不上时改数据文件、文本键与 Godot 里的图标资源名")
        want = row[SKILL_TABLE_DESC]
        if said != want:
            at = next((i for i, (a, b) in enumerate(zip(said, want)) if a != b), min(len(said), len(want)))
            rep.fail(where_text, f"「{name}」（{desc_key}）的描述与 desc 那一列不一样，从第 {at + 1} 个字起："
                                 f"desc 是「{want[at:at + 20]}」，这里是「{said[at:at + 20]}」")
        for problem in skill_number_problems(name, row, skill):
            rep.fail(where, problem)
    return checked


def check_content_baseline_owners(docs: list[Doc], rep: Report) -> int:
    """内容规模基准表的每一行都要有一个台账编号在等它，返回核过的行数。

    **覆盖量为零一律判失败。** 这条检查靠节标题与表格形状定位，两者都会被改动
    悄悄改坏；坏了之后它会静默变成空转，而一个空转的守卫比没有守卫更坏 —— 它让
    人以为漏账被拦住了。所以「一行都没核到」与「某一行没人接」判成同一类失败。
    """
    doc = next((d for d in docs if d.rel == BASELINE_REL), None)
    if doc is None:
        rep.fail(BASELINE_REL, "找不到内容规模基准所在的那份文档，"
                               "这一条**没有执行**（不是通过）")
        return 0

    body = strip_fenced(doc.text)
    start = body.find(BASELINE_HEADING)
    if start < 0:
        rep.fail(doc.rel, f"找不到「{BASELINE_HEADING.lstrip('# ')}」那一节，"
                          "这一条**没有执行** —— 改了那个节名就要连着改这条守卫")
        return 0

    nxt = body.find("\n## ", start + len(BASELINE_HEADING))
    section = body[start:] if nxt < 0 else body[start:nxt]

    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    defined = set(LEDGER_ROW_ID_RE.findall(ledger.text)) if ledger else set()

    checked = 0
    for raw in section.splitlines():
        line = raw.strip()
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue                        # 不是表格行，或者是那条分隔线
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells or cells[0] == "内容":
            continue                        # 表头
        checked += 1
        if len(cells) < 4:
            rep.fail(doc.rel, f"内容规模基准「{cells[0]}」那一行只有 {len(cells)} 列，"
                              "「谁在等它」那一列缺了")
            continue
        owners = ISSUE_ID_TICKED_RE.findall(cells[-1])
        if not owners:
            rep.fail(doc.rel, f"内容规模基准「{cells[0]}」那一行的「谁在等它」里没有"
                              "反引号包住的台账编号 —— 定了量却没人接的内容会静默掉地")
            continue
        for got in owners:
            if got not in defined:
                rep.fail(doc.rel, f"内容规模基准「{cells[0]}」那一行指的 `{got}` "
                                  f"在 {LEDGER_REL} 里不存在")

    if checked == 0:
        rep.fail(doc.rel, "内容规模基准表一行都没核到，说明节标题或表格形状变了 —— "
                          "这一条**没有执行**，不是通过")
    return checked


def check_ledger_note_length(docs: list[Doc], rep: Report) -> int:
    """台账备注不许超过上限，返回量过的行数（`DOC-17` 的修根办法）。

    **这条判的是文档卫生，在 Godot 里看不出来** —— 符合「该不该留一个入口」那条
    判据。它挡的是一种只会单向恶化的东西：备注里塞进落地顺序与整段理由之后没有
    任何东西会报，于是台账从索引长成一份查不动的说明书。原先上限只写在
    `/to-issues` 的纪律里，而纪律不会报错。

    **上限那个数按实测分布定，不是拍的。** 定它那一次把全部域表行的长度排了一遍：
    中位在两百出头、往上是一条平滑的坡，而 500 字往上有一个明显的断口（第三长的
    行比第二长的短一百多字）。线放在断口上，命中的就是真正长过头的那几行。

    **它是棘轮，不是一次清理**：目标是「最长的那一档不再变长」，而不是把全库拉到
    中位。放在中位会一次报出上百行，而一条误报多的门禁会被绕过 —— 被绕过的门禁比
    没有门禁更坏（与句长那一条同一个理由）。

    **改法不是删字，是搬家**：解释移进该行链接的文档（需求文档、条目文件或设计文档），
    台账只留状态词、链接与落地顺序。
    """
    ledger = next((d for d in docs if d.rel == LEDGER_REL), None)
    if ledger is None:
        return 0                    # check_single_ledger 已经报过缺失
    open_part = ledger.text.split(CLOSED_HEADING)[0]
    counted = 0
    for m in LEDGER_ROW_RE.finditer(open_part):
        note = m.group(2).strip().rstrip("|").strip()
        counted += 1
        if len(note) > LEDGER_NOTE_LIMIT:
            line_no = open_part[: m.start()].count("\n") + 1
            rep.fail(LEDGER_REL, f"L{line_no} `{m.group(1)}` 的备注 {len(note)} 字，"
                                 f"超过上限 {LEDGER_NOTE_LIMIT} —— "
                                 f"把解释搬进它链接的文档，"
                                 f"本行只留状态词、链接与落地顺序")
    if not counted:
        rep.fail(LEDGER_REL, "一行域表都没解析出来，备注长度这一条**没有执行**"
                             "（不是通过）—— 域表的行形状变了")
    return counted


def heading_body(text: str, section: str) -> str | None:
    """取「某一节」的正文：从那个标题下一行到下一个同级或更高级标题为止。

    现在只有一处用它：从台账取「状态词」那一节的表（`check_ledger_status_words`）。

    节名可能指的是**行首加粗小标题**而不是真标题，**但真标题优先**（理由见下面那段注释）。
    加粗小标题那一种解析到**它所在的那个标题节**：它没有自己的结束位置，硬猜一个会出错，
    按外层标题取只是粗一点。

    真标题里再分两趟：**先整名相等，再按子串而且跳过一级标题**（`DOC-132`）。只按子串时
    短节名会被 H1 抢走 —— 实测「时间与经营 · 时间」里那个「时间」命中了 H1「火种 · 时间与
    经营」，取回来的是整份文件。「文档 · 节名」按定义指的是一节，不是整份文件，所以 H1
    永远不该是它的答案。解析不到时返回 `None`。
    """
    lines = text.splitlines()
    # 真标题优先，理由是实测：原先两种混在一趟里按行序取最先命中，
    # 而加粗小标题是拿**整行**去比的 —— 一行「- **别的小标题**：……见[某文档 · 这一节](…)」
    # 里出现过这个节名就会命中，于是真标题被前面某一行的正文抢走。实测 1636 处引用里有
    # 341 处锚在错的节上，改成真标题优先修掉其中 318 处，且**没有一处因此解析不到**。
    reals = [(i, line.lstrip("#").replace("**", "").replace("`", "").strip(),
              len(line) - len(line.lstrip("#")))
             for i, line in enumerate(lines) if line.startswith("#")]
    for i, name, level in reals:
        if name == section:
            return _section_body(lines, i, level)
    for i, name, level in reals:
        if level > 1 and section in name:
            return _section_body(lines, i, level)
    # 最后才回落到加粗小标题，比法一个字不改（仍按整行、仍取最先命中）。
    # 没改成「整行相等」是因为那会让 15 处现在解析得到的引用变成解析不到，
    # 而它们指的都是真实存在的小标题 —— 收紧比法要连着改那 15 处的措辞，是另一件事。
    cur_h = cur_lv = None
    for i, line in enumerate(lines):
        if line.startswith("#"):
            cur_h, cur_lv = i, len(line) - len(line.lstrip("#"))
            continue
        if BOLD_LEAD_RE.match(line) and section in line.replace("**", "").replace("`", "").strip():
            if cur_h is None:
                return None
            return _section_body(lines, cur_h, cur_lv)   # 落到它所在的那个标题节
    return None


def _section_body(lines: list[str], start: int, level: int) -> str:
    """从某个标题那一行起，取到下一个同级或更高级标题为止的正文。"""
    body = []
    for line in lines[start + 1:]:
        if line.startswith("#"):
            if len(line) - len(line.lstrip("#")) <= level:
                break
        body.append(line.rstrip())
    return "\n".join(body).strip()


def check_reachable(docs: list[Doc], rep: Report) -> None:
    """从 README.md 出发能否走到每份文档（WORKFLOW §6 入口可达）。"""
    by_rel = {d.rel: d for d in docs}
    if "README.md" not in by_rel:
        rep.fail("README.md", "设计仓缺少唯一入口 README.md")
        return
    seen, queue = {"README.md"}, ["README.md"]
    while queue:
        cur = by_rel.get(queue.pop())
        if cur is None:
            continue
        for m in MD_LINK_RE.finditer(cur.text):
            target = m.group(2)
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            resolved = (cur.path.parent / target).resolve()
            try:
                rel = resolved.relative_to(ROOT).as_posix()
            except ValueError:
                continue
            if rel.endswith(".md") and rel not in seen:
                seen.add(rel)
                queue.append(rel)
    for d in docs:
        if d.rel in seen or d.rel == "README.md":
            continue
        rep.warn(d.rel, "从 README.md 无法经链接到达（接入文档地图，或确认它确实只是被引用的附件）")


def check_line_endings(rep: Report) -> None:
    r"""工作区行尾必须符合 `.gitattributes`（WORKFLOW §6，`ENG-9`）。

    为什么需要：`.gitattributes` 钉了 `* text=auto eol=lf`，却没有任何检查能发现
    工作区违反它 —— 有声明、无执行体。实测编辑工具把
    `reference/踩坑记录.md` 从 191 行纯 LF 整份转成 201 行全 CRLF，全程无提示
    （踩坑记录 28）。单份 md 是低危，提交时索引会被规范化；**同一机制作用在可执行
    脚本上就是高危** —— 当时仓库里那个 `#!/bin/sh` 的推送前钩子被整份转成 CRLF
    之后，Git Bash 报 `bad interpreter: /bin/sh^M` 直接不执行，而**没有任何提示**。
    那个钩子随 `ADR-0009` 删了，但 `tools/` 下的 py 入口仍在这条策略的覆盖面里。

    为什么不用 `git diff --check`：它对行尾只给 warning，退出码仍是 0，
    当不了门禁。而且它只看有 diff 的部分，未跟踪的新文件根本不进它的视野。

    两个方向都判：`eol=lf` 的文件里不许有 `\r`，`eol=crlf` 的（`*.bat`／`*.cmd`）
    里不许有裸 `\n`。只守一半等于只执行了半份 `.gitattributes`。
    """
    collected = eol_targets()
    if collected is None:
        rep.fail("行尾守卫", "问不出 git 的文件清单或 `eol` 属性，这一轮行尾守卫"
                            "**没有执行**（不是通过）—— 确认装了 git 且在仓库内运行")
        return
    targets, binary, unset = collected

    for rel, want, data in targets:
        bad_eol, lone_cr = count_eol_violations(want, data)
        if not bad_eol and not lone_cr:
            continue
        parts = []
        if bad_eol:
            parts.append(f"{bad_eol} 处 {'CRLF' if want == 'lf' else '单独的 LF'}")
        if lone_cr:
            parts.append(f"{lone_cr} 处单独的 CR")
        rep.fail(rel, f"行尾应为 {want.upper()}（`.gitattributes` 声明 eol={want}），"
                      f"实测有 {'、'.join(parts)}；"
                      f"跑 `python tools/check_docs.py --fix-eol` 改回来")

    # 自报覆盖量：一个文本文件都没检到就是空转。这种情况必须判失败 ——
    # 「跑过了、没报错」比守卫不存在更坏，因为它让人以为有护栏。
    if not targets:
        rep.fail("行尾守卫", "一个有行尾要求的文本文件都没检到，"
                            "说明文件清单或 `eol` 属性解析坏了")
    rep.note(f"行尾覆盖量：检查 {len(targets)} 个文本文件"
             f"（跳过 {binary} 个二进制、{unset} 个未声明 eol）")


def fix_line_endings() -> int:
    """把行尾改回 `.gitattributes` 声明的样子。

    为什么做成入口而不是每次现场写脚本：这件事已经发生过一次（`GP-1` 验收时用
    临时 Python 脚本修完就删），必然还会再发生。WORKFLOW §5 说会做第二次的操作
    要落成 `tools/` 下的入口。和检查共用同一套策略解析，两者不可能各说一套。
    """
    collected = eol_targets()
    if collected is None:
        print("[FAIL] 问不出 git 的文件清单或 `eol` 属性，没有改动任何文件")
        print("EXIT=1")
        return 1
    targets, binary, unset = collected

    fixed = 0
    for rel, want, data in targets:
        bad_eol, lone_cr = count_eol_violations(want, data)
        if not bad_eol and not lone_cr:
            continue
        normalized = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        if want == "crlf":
            normalized = normalized.replace(b"\n", b"\r\n")
        (ROOT / rel).write_bytes(normalized)
        print(f"[FIX] {rel}：{bad_eol + lone_cr} 处 → {want.upper()}")
        fixed += 1

    print(f"覆盖量：检查 {len(targets)} 个文本文件"
          f"（跳过 {binary} 个二进制、{unset} 个未声明 eol），改写 {fixed} 个")
    if fixed == 0:
        print("[OK] 行尾本来就是对的，没有改动任何文件")
    print("EXIT=0")
    return 0


def print_report(docs: list[Doc]) -> None:
    """规模趋势表，供人工判断体量，不判定 —— 配额随 ADR-0009 取消。"""
    print(f"{'文档':<52}{'行':>6}{'字符':>9}")
    print("-" * 70)
    for d in sorted(docs, key=lambda x: -x.lines):
        print(f"{d.rel:<52}{d.lines:>6}{d.chars:>9}")
    print("-" * 70)
    print(f"共 {len(docs)} 份，合计 {sum(d.lines for d in docs)} 行 / {sum(d.chars for d in docs)} 字符")


def main() -> int:
    ap = argparse.ArgumentParser(description="设计仓文档准出检查")
    ap.add_argument("--report", action="store_true", help="只打规模趋势表，不判定")
    ap.add_argument("--fix-eol", action="store_true",
                    help="把行尾改回 .gitattributes 声明的样子，不做其他检查")
    args = ap.parse_args()

    if args.fix_eol:
        return fix_line_endings()

    scope = all_docs = collect()
    if args.report:
        print_report(all_docs)
        return 0

    rep = Report()
    diagrams = labels = sentences = plain = 0
    doc_names = existing_doc_names()
    for doc in scope:
        check_front_matter(doc, rep)
        check_links(doc, rep)
        check_genre_home(doc, rep)
        check_skeleton(doc, rep)
        check_ordinal_refs(doc, rep)
        check_self_count(doc, rep)
        check_code_paths(doc, rep)
        check_doc_names(doc, rep, doc_names)
        d, l = check_diagrams(doc, rep)
        diagrams += d
        labels += l
        sentences += check_sentence_length(doc, rep)
        plain += check_plain_style(doc, rep)
    rep.note(f"图覆盖量：检查 {diagrams} 张 Mermaid 图、{labels} 个标签")
    rep.note(f"句长覆盖量：量 {sentences} 句正文（上限 {PLAIN_SENTENCE_LIMIT} 字）")
    # 一份系统文档或模型都没检到时判失败，不是跳过 —— 否则写法那几条会假装工作。
    if not any(is_spec(d) for d in all_docs):
        rep.fail("写法守卫", f"一份 {sorted(LONGLIVED_TYPES)} 的文档都没检到，这一轮**没有执行**")
    rep.note(f"写法覆盖量：{plain} 份系统文档与模型照 desc 的写法判（ADR-0037）；"
             f"加粗每千字至多 {PLAIN_BOLD_PER_K} 处，自造词 {len(PLAIN_WORDS)} 个")
    # 下面这几条按定义要看全量：「第二台账」「断号」「入口可达」「共用表里没人用
    # 的词条」都是全库级的事实，只看一部分文件根本查不出来。行尾也一样 —— 被静默
    # 转成 CRLF 的往往正是你以为自己没碰过的文件，而且它覆盖 md 之外的 py。
    check_single_ledger(all_docs, rep)
    check_issue_ids(all_docs, rep)
    unique_ids = check_ledger_unique_ids(all_docs, rep)
    rep.note(f"台账重号覆盖量：核了 {unique_ids} 个编号（域表与已关闭那张表合起来）")
    check_closed_issue_refs(all_docs, rep)
    retired_scanned, retired_count, retired_terms = check_retired_names(all_docs, rep)
    rep.note(f"退役名覆盖量：拿 {retired_count} 个旧名、{retired_terms} 个退役术语扫了 "
             f"{retired_scanned} 份活文档（术语另豁免冻结的体裁）")
    baseline_rows = check_content_baseline_owners(all_docs, rep)
    rep.note(f"内容规模基准覆盖量：核了 {baseline_rows} 行的「谁在等它」")
    blocker_cells = check_ledger_blockers(all_docs, rep)
    rep.note(f"卡点覆盖量：核了 {blocker_cells} 格「卡在」（只判还开着的行）")
    status_rows = check_ledger_status_words(all_docs, rep)
    rep.note(f"状态词覆盖量：核了 {status_rows} 行域表备注的开头")
    adr_rows = check_decision_index_status(all_docs, rep)
    rep.note(f"决策索引覆盖量：核了 {adr_rows} 行状态格与各份 ADR 的文件头")
    code_files, code_ids = check_code_comment_ids(all_docs, rep)
    rep.note(f"代码注释编号覆盖量：扫了代码仓 {code_files} 个 C# 文件，核了 {code_ids} 处编号")
    settlement_steps = check_settlement_steps(all_docs, rep)
    rep.note(f"结算步名覆盖量：拿 desc 那张表核了代码仓 {SETTLEMENT_CODE_REL} 里 {settlement_steps} 步")
    skill_descriptions = check_skill_descriptions(rep)
    rep.note(f"技能描述覆盖量：拿 desc 技能那几张表核了代码仓 {skill_descriptions} 个技能的描述、消耗、冷却与距离")
    desc_ids, desc_ids_blank, desc_id_sets = check_desc_ids(rep)
    code_statuses = check_code_status_ids(rep, desc_id_sets.get(STATUS_DESC_FILE, set()))
    rep.note(f"标识覆盖量：desc {len(ID_DESC_FILES)} 份里写了 {desc_ids} 个标识、留空 {desc_ids_blank} 个；"
             f"代码仓的技能与 {code_statuses} 个状态另与 desc 的标识对过")
    note_rows = check_ledger_note_length(all_docs, rep)
    rep.note(f"台账备注覆盖量：量 {note_rows} 行域表备注（上限 {LEDGER_NOTE_LIMIT} 字）")
    check_reachable(all_docs, rep)
    check_section_refs(all_docs, rep)
    check_code_repo_present(rep)
    check_line_endings(rep)

    for line in rep.warns:
        print(line)
    for line in rep.fails:
        print(line)

    scanned = len(scope)
    for line in rep.notes:
        print(line)

    print(f"\n结果：扫描 {scanned} 份文档（全库 {len(all_docs)} 份）"
          f"／{len(rep.fails)} 项必须修复／{len(rep.warns)} 条提示")
    if rep.fails:
        print("EXIT=1")
        return 1
    print("[OK] 无必须修复项")
    print("EXIT=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
