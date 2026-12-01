---
type: workdoc
status: draft
owner: project
last_verified: 2026-12-01
---

# GP-192：一趟出征的结算

## 目标

一趟结束时当场扣掉时间与去了的人的精力，委托完成或作废，冒险评级涨或掉，这一趟记一份账给结算那一屏读。

## 来源

- PRD：[`spec/prd-first-expedition.md`](../prd-first-expedition.md) 的 `US-010` 与 `US-009` 里「失败的委托作废」那一格，`FR-35` 到 `FR-37` 与 `FR-45`。
- 规则：[战斗规则 · 冒险评级与押金](../../../desc/战斗规则.md)、[战斗规则 · 委托失败](../../../desc/战斗规则.md)与[经营规则 · 时间](../../../desc/经营规则.md)。

## 依赖

- 委托、押金表与冒险评级已落地（代码仓 `rules/Combat/CommissionBoard.cs` 与 `rules/Combat/CommissionContent.cs`），这一条接着做涨点与扣点。
- 时刻与精力已落地：往后推几小时调代码仓 `rules/Economy/WorldState.cs` 的 `AdvanceHours`，扣某人几点精力调同一个类的 `SpendEnergy`，这一条只调它们。
- 一趟怎么收场已落地：代码仓 `rules/Combat/Battle.cs` 的 `BattleOutcome` 判成委托完成（`Completed`）、撤出关卡（`Retreated`）或失败（`Defeat`）。
  收场那个窗关了，战斗区域把它报给换图那一方（代码仓 `src/World/Maps/MapTravel.cs` 的 `OnBattleFinished`），手上那一趟也在那里（`Expedition`）；这一条从那里接着结算。
- 今天出过征没有那一格与委托板上那一句已落地（代码仓 `rules/Economy/WorldState.cs` 的 `DepartedToday`，`rules/Combat/CommissionAcceptance.cs`），准备页上点出发那一刻记下（代码仓 `rules/Combat/ExpeditionPrep.cs` 的 `Depart`）；这一条的「扣过之后今天不能再出征」用例照它判，结算不另记一格。

## 验收标准

- [ ] 可测试：一趟结束时按「类型 × 难度」那张表一次扣掉时间与去了的每个人的精力；成功、撤出关卡与失败都扣。
- [ ] 可测试：扣过之后今天不能再出征，委托板写明原因。
- [ ] 可测试：成功的那一条完成、从手上拿掉；撤出关卡与失败的作废。
- [ ] 可测试：成功涨冒险评级，涨多少照这一条的难度查表；撤出关卡与失败掉；点数跨过一档的线就升降一档，最低 E。
- [ ] 可测试：押金这一份只记在账上，真扣、真退等钱包（`GP-178`）。
- [ ] 可测试：这一趟的账记下成了哪一种、扣了多少时间、每人扣了多少精力、冒险评级涨掉多少，只活到结算那一屏关掉。
- [ ] 可核对：代码仓 `python tools/verify.py` 全绿。

## 实现笔记

> 实现与评审之后填：设计决策、偏离、权衡、待确认。

## 验证结果

> 只写实际运行过的内容。

| 命令 | 结果 | 判定 |
| --- | --- | --- |
|  |  |  |
