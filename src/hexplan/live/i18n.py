"""The panel's own words in the client's language: English, Simplified Chinese (zh_MY on NA, zh_CN) and Traditional
Chinese (zh_TW). Augment, champion and item names come from Riot's data (engine.Recommender); this module has the
labels, tier words, reasons and the plan sentences around those names.

Plan lines are built in English by recommend.plan (shared with the command line), so here they are shortened
(short_plan) and then rewritten by pattern; a line no pattern knows stays in English."""

from __future__ import annotations

import re

EN, HANS, HANT = "en", "zh_hans", "zh_hant"


def lang(locale: str | None) -> str:
    loc = (locale or "").lower()
    if loc in ("zh_tw", "zh_hk"):
        return HANT
    if loc.startswith("zh"):
        return HANS
    return EN


S = {
    "round": {EN: "round {n}", HANS: "第{n}轮", HANT: "第{n}輪"},
    "round_est": {EN: " (est.)", HANS: "（按等级估算）", HANT: "（依等級估算）"},
    "round_unknown": {EN: "round unknown", HANS: "轮次未知", HANT: "輪次未知"},
    "held": {EN: "Held: ", HANS: "已有：", HANT: "已有："},
    "pick": {EN: "Pick card {n}: {name}", HANS: "选第{n}张：{name}", HANT: "選第{n}張：{name}"},
    "sep": {EN: ", ", HANS: "、", HANT: "、"},
    "foot": {EN: "right-click to hide", HANS: "右键隐藏", HANT: "右鍵隱藏"},
    "foot_numbers": {EN: "numbers = win-rate points vs this champion's average · ",
                     HANS: "数字 = 比这名英雄平均胜率高低的百分点 · ",
                     HANT: "數字 = 比這名英雄平均勝率高低的百分點 · "},
    # reasons
    "no_champion": {EN: "Champion not recognized, so no advice (details in the Activity tab).",
                    HANS: "没能识别你的英雄，所以无法推荐（详情见「动态」）。",
                    HANT: "沒能辨識你的英雄，所以無法推薦（詳情見「動態」）。"},
    "no_data": {EN: "No data for these augments on this champion.",
                HANS: "这名英雄没有这些海克斯的数据。", HANT: "這名英雄沒有這些海克斯的資料。"},
    "reroll": {EN: "All of them are below this champion's average: consider a reroll.",
               HANS: "都低于这名英雄的平均水平，可以考虑重随。", HANT: "都低於這名英雄的平均水準，可以考慮重骰。"},
    "tie_fit": {EN: "Near tie with {best}; {pick} fits this champion and its items better.",
                HANS: "与{best}很接近；{pick}更适合这名英雄和当前出装。",
                HANT: "與{best}很接近；{pick}更適合這名英雄和目前出裝。"},
    "tie": {EN: "Near tie with {others}; this one fits better.",
            HANS: "与{others}很接近；这个更合适。", HANT: "與{others}很接近；這個更合適。"},
    "best_combo": {EN: "Best for this champion, and a {combo}.", HANS: "这名英雄的最佳选择，{combo}。",
                   HANT: "這名英雄的最佳選擇，{combo}。"},
    "best_round": {EN: "Best for this champion in this round.", HANS: "本轮这名英雄的最佳选择。",
                   HANT: "本輪這名英雄的最佳選擇。"},
    "best": {EN: "Best for this champion.", HANS: "这名英雄的最佳选择。", HANT: "這名英雄的最佳選擇。"},
    "best_weak": {EN: "Weak on this champion, but the best of the cards with a score.",
                  HANS: "这名英雄用它偏弱，但在有评分的卡片中最好。", HANT: "這名英雄用它偏弱，但在有評分的卡片中最好。"},
    "tie_weak": {EN: "Weak on this champion, like the other cards with a score; near tie, this one fits better.",
                 HANS: "有评分的卡片在这名英雄上都偏弱；很接近，这个更合适。",
                 HANT: "有評分的卡片在這名英雄上都偏弱；很接近，這個更合適。"},
    "only_weak": {EN: "Weak on this champion; there is no score for the other cards.",
                  HANS: "这名英雄用它偏弱；其他卡片没有评分。", HANT: "這名英雄用它偏弱；其他卡片沒有評分。"},
    "no_score": {EN: "Couldn't score this offer (see live/errors.log in the data folder).",
                 HANS: "无法评分（见数据文件夹中的 live/errors.log）。", HANT: "無法評分（見「開啟資料夾」中的 live/errors.log）。"},
    "picked": {EN: "Picked: {name}", HANS: "已选：{name}", HANT: "已選：{name}"},
    "shop": {EN: "Items", HANS: "出装建议", HANT: "出裝建議"},
    "shop_foot": {EN: "shown while you can buy (dead or at the start) · right-click to hide",
                  HANS: "可购买时显示（阵亡或开局）· 右键隐藏", HANT: "可購買時顯示（陣亡或開局）· 右鍵隱藏"},
    "combo": {EN: "combo with {others} ({tag}, curated)", HANS: "与 {others} 组合（{tag}，精选）",
              HANT: "與 {others} 組合（{tag}，精選）"},
}

TIER = {
    "strong": {EN: "strong", HANS: "强", HANT: "強"},
    "good": {EN: "good", HANS: "好", HANT: "好"},
    "average": {EN: "average", HANS: "一般", HANT: "普通"},
    "weak": {EN: "weak", HANS: "弱", HANT: "弱"},
    "no data": {EN: "no data", HANS: "无数据", HANT: "無資料"},
    "unsure": {EN: "unsure: two augments have this title", HANS: "两个海克斯同名，无法区分",
               HANT: "兩個海克斯同名，無法區分"},
    "not read": {EN: "not read", HANS: "未识别", HANT: "未辨識"},
}

# arammayhem.com combo types
COMBO_TAG = {
    "strong": {EN: "strong", HANS: "强势", HANT: "強勢"},
    "god": {EN: "god-tier", HANS: "神级", HANT: "神級"},
    "trap": {EN: "trap", HANS: "陷阱", HANT: "陷阱"},
    "blackTech": {EN: "hidden tech", HANS: "黑科技", HANT: "黑科技"},
    "entertainment": {EN: "fun", HANS: "娱乐", HANT: "娛樂"},
    "bug": {EN: "bug", HANS: "漏洞", HANT: "漏洞"},
}

# arammeta item-group archetypes ("Heartsteel" is an item name and is localized with the items)
ARCHETYPE = {
    "Lethality assassin": {HANS: "穿甲刺客", HANT: "穿甲刺客"},
    "Hybrid on-hit": {HANS: "混合命中", HANT: "混合命中"},
    "AS / on-hit": {HANS: "攻速命中", HANT: "攻速命中"},
    "AP bruiser": {HANS: "法术战士", HANT: "法術戰士"},
    "AD bruiser": {HANS: "物理战士", HANT: "物理戰士"},
    "AP burst": {HANS: "法术爆发", HANT: "法術爆發"},
    "AP burn": {HANS: "持续法伤", HANT: "持續法傷"},
    "AD poke": {HANS: "物理消耗", HANT: "物理消耗"},
    "Support": {HANS: "辅助", HANT: "輔助"},
    "Tank": {HANS: "坦克", HANT: "坦克"},
    "Crit": {HANS: "暴击", HANT: "暴擊"},
}

PLAN = {
    "items_aug": {HANS: "配合此海克斯（{g}）：{core}，然后 {opts}", HANT: "配合此海克斯（{g}）：{core}，然後 {opts}"},
    "items_aug_only": {HANS: "配合此海克斯（{g}）：{core}", HANT: "配合此海克斯（{g}）：{core}"},
    "alt_aug": {HANS: "此海克斯的备选（{g}，{gap}）：{core}", HANT: "此海克斯的備選（{g}，{gap}）：{core}"},
    "alt_then": {HANS: "，然后 {opts}", HANT: "，然後 {opts}"},
    "alt_gap": {HANS: "平均低 {n} 个百分点", HANT: "平均低 {n} 個百分點"},
    "alt_words": {HANS: "平均明显较弱", HANT: "平均明顯較弱"},
    "next_aug": {HANS: "配合此海克斯的下一件（{g}，已有 {core}）：{opts}",
                 HANT: "配合此海克斯的下一件（{g}，已有 {core}）：{opts}"},
    "upgrade_build": {HANS: "这个海克斯会强化{what}：出{item}。", HANT: "這個海克斯會強化{what}：出{item}。"},
    "items": {HANS: "出装（{g}）：{core}，然后 {opts}", HANT: "出裝（{g}）：{core}，然後 {opts}"},
    "items_only": {HANS: "出装（{g}）：{core}", HANT: "出裝（{g}）：{core}"},
    "next_more": {HANS: "下一件（其他合适的装备）：{opts}", HANT: "下一件（其他合適的裝備）：{opts}"},
    "next": {HANS: "下一件（{g}，已有 {core}）：{opts}", HANT: "下一件（{g}，已有 {core}）：{opts}"},
    "finish": {HANS: "补完核心（{g}）：{core}", HANT: "補完核心（{g}）：{core}"},
    "finish_then": {HANS: "补完核心（{g}）：{core}，然后 {opts}", HANT: "補完核心（{g}）：{core}，然後 {opts}"},
    "skills": {HANS: "加点：主{max}，顺序 {seq}", HANT: "加點：主{max}，順序 {seq}"},
    "upgrade": {HANS: "这个海克斯会强化{item}：出这件。", HANT: "這個海克斯會強化{item}：出這件。"},
    "upgrade_rare": {HANS: "这个海克斯会强化{item}，但它不是这名英雄的常用装备：打算出它才选。",
                     HANT: "這個海克斯會強化{item}，但它不是這名英雄的常用裝備：打算出它才選。"},
    "upgrade_have": {HANS: "这个海克斯会强化{what}：已有{item}。", HANT: "這個海克斯會強化{what}：已有{item}。"},
    "upgrade_full": {HANS: "这个海克斯会强化{what}：装备栏已满，没有这件。",
                     HANT: "這個海克斯會強化{what}：裝備欄已滿，沒有這件。"},
    "quest_full": {HANS: "任务要求：{item}；装备栏已满，没有这件。", HANT: "任務要求：{item}；裝備欄已滿，沒有這件。"},
    "bonus_full": {HANS: "装备栏已满：可以买{item}（{n}金币）", HANT: "裝備欄已滿：可以買{item}（{n}金幣）"},
    "bonus": {HANS: "没有其他推荐的装备：可以买{item}（{n}金币）", HANT: "沒有其他推薦的裝備：可以買{item}（{n}金幣）"},
    "quest_have": {HANS: "任务要求：已有{item}。", HANT: "任務要求：已有{item}。"},
    "quest": {HANS: "任务要求：出{item}。", HANT: "任務要求：出{item}。"},
    "destiny": {HANS: "{aug}：首选{item}。", HANT: "{aug}：首選{item}。"},
    "weaker": {HANS: "热门但胜率较低（{g}）：{core}，不建议", HANT: "熱門但勝率較低（{g}）：{core}，不建議"},
    "phys": {HANS: "对面多为物理伤害（{n}）：出护甲，不出魔抗", HANT: "對面多為物理傷害（{n}）：出護甲，不出魔抗"},
    "phys_soft": {HANS: "对面多为物理伤害（{n}）：其他装备优先出护甲", HANT: "對面多為物理傷害（{n}）：其他裝備優先出護甲"},
    "magic": {HANS: "对面多为魔法伤害（{n}）：出魔抗，不出护甲", HANT: "對面多為魔法傷害（{n}）：出魔抗，不出護甲"},
    "magic_soft": {HANS: "对面多为魔法伤害（{n}）：其他装备优先出魔抗", HANT: "對面多為魔法傷害（{n}）：其他裝備優先出魔抗"},
    "tanks": {HANS: "对面坦克多（{who}）：{items}（穿透/按生命值伤害）",
              HANT: "對面坦克多（{who}）：{items}（穿透/依生命值傷害）"},
    "healing": {HANS: "对面治疗多（{who}）：{item}（重伤）", HANT: "對面治療多（{who}）：{item}（重傷）"},
    "or": {HANS: " 或 ", HANT: " 或 "},
    "list": {HANS: "、", HANT: "、"},
}


def t(key: str, lg: str, **kw) -> str:
    entry = S[key]
    return entry.get(lg, entry[EN]).format(**kw)


LABEL = {     # the label on a card: tier words only, never numbers
    "pick": {EN: "Pick", HANS: "首选", HANT: "首選"},
    "unsure": {EN: "unsure", HANS: "不确定", HANT: "不確定"},
}


def label_text(tier: str, pick: bool, lg: str) -> str:
    word = LABEL["unsure"].get(lg, LABEL["unsure"][EN]) if tier == "unsure" else tier_word(tier, lg)
    return f"{LABEL['pick'].get(lg, LABEL['pick'][EN])} · {word}" if pick else word


def tier_word(tier: str, lg: str) -> str:
    entry = TIER.get(tier)
    return entry.get(lg, entry[EN]) if entry else tier


def combo_tag(tags: list[str], lg: str) -> str:
    words = [COMBO_TAG[x].get(lg, COMBO_TAG[x][EN]) if x in COMBO_TAG else x for x in tags]
    return "/".join(words) or {EN: "listed", HANS: "收录", HANT: "收錄"}[lg]


# What "Upgrade X" augments name that is an item effect, not an item (items are localized by the caller)
EFFECTS = {"Immolate": {HANS: "献祭", HANT: "獻祭"}}


def archetype(group: str, lg: str) -> str:
    if lg == EN:
        return group
    for en in sorted(ARCHETYPE, key=len, reverse=True):
        group = group.replace(en, ARCHETYPE[en][lg])
    return group.replace(" / ", "/")


ITEM_HEADS = ("Items (", "Next item (", "Finish the core (", "Items for this augment (", "Next item for this augment (")
ALT_HEAD = "Alternative for this augment ("  # fits the augment's text, but wins clearly less than the first build
WEAKER_HEAD = "Popular but weaker ("       # the champion's most played build, when it wins clearly less
MATCHUP_HEADS = ("Enemy damage ", "Enemy tanks (", "Enemy healing (")    # matchup.lines(): rules from the enemy team
BONUS_HEADS = ("Slots full: buy ", "No other item to suggest: buy ")     # stat_bonus.line(), in place of an item line
OTHER_HEADS = ITEM_HEADS + BONUS_HEADS + MATCHUP_HEADS + (ALT_HEAD, WEAKER_HEAD, "Skills:")   # everything but item links


def _short(line: str, numbers: bool) -> str:
    """Without the options' numbers; how much weaker an alternative is, in words unless `numbers`."""
    line = re.sub(r"\s*\([+-]\d+(?:\.\d+)?\)", "", line)
    return line if numbers else re.sub(r", [\d.]+ points weaker on average\)", ", clearly weaker on average)", line)


def item_note(plan: list[str], numbers: bool = False) -> str | None:
    """The line that is specific to this augment, for the small note under its card: an explicit item link
    (upgrade, quest, Weapon of Destiny) or the build that fits its mechanics; None when the advice is the
    champion's usual one."""
    links = [p for p in plan if not p.startswith(OTHER_HEADS)]
    fitted = [p for p in plan if p.startswith(("Items for this augment (", "Next item for this augment (", ALT_HEAD))]
    line = (links or fitted or [None])[0]
    return _short(line, numbers) if line else None


def short_plan(plan: list[str], limit: int = 5, matchup: bool = False, skills: bool = True,
               numbers: bool = False) -> list[str]:
    """Item links first (quest, upgrade, Weapon of Destiny), then the first item group, the augment's build if it
    is only an alternative (one line on top of `limit`), the popular build to avoid (if any), with `matchup` the
    enemy-team lines, and the skill order, each shortened to fit the small window."""
    links = [p for p in plan if not p.startswith(OTHER_HEADS)]
    items = [p for p in plan if p.startswith(ITEM_HEADS + BONUS_HEADS)][:1]
    items += [p for p in plan if p.startswith(ALT_HEAD)][:1]
    weaker = [p.split(", wins ")[0] for p in plan if p.startswith(WEAKER_HEAD)][:1]
    enemy = [p for p in plan if p.startswith(MATCHUP_HEADS)] if matchup else []
    skill_lines = [p for p in plan if p.startswith("Skills:")] if skills else []
    out = links + [_short(p, numbers) for p in items] + weaker + enemy
    for p in skill_lines:
        m = re.match(r"Skills: max (\S+).*usual order (\S+)", p)
        out.append(f"Skills: max {m.group(1)}, order {m.group(2)}" if m else p.split(" (")[0])
    return out[:limit + any(p.startswith(ALT_HEAD) for p in items)]


def plan_line(line: str, lg: str, aug_name=lambda en: en, champ_name=lambda en: en) -> str:
    """One short_plan() line in the panel's language (item names are still English here; the caller localizes
    them afterwards). `aug_name` / `champ_name` map an English augment / champion name to the client's."""
    if lg == EN:
        return line
    P = lambda key, **kw: PLAN[key][lg].format(**kw)
    ors = lambda s: s.replace(" or ", PLAN["or"][lg])
    who = lambda s: PLAN["list"][lg].join(champ_name(c) for c in s.split(", "))
    m = re.fullmatch(r"Enemy damage mostly (physical|magic) \(([^)]*)\): (prefer )?[^(]*(?: \((.+)\))?", line)
    if m:
        key = ("phys" if m[1] == "physical" else "magic") + ("_soft" if m[3] else "")
        return P(key, n=m[2].replace(" of ", "/")) + (f"（{ors(m[4])}）" if m[4] else "")
    m = re.fullmatch(r"Enemy tanks \((.+?)\): (.+) \(penetration / damage from their health\)", line)
    if m:
        return P("tanks", who=who(m[1]), items=ors(m[2]))
    m = re.fullmatch(r"Enemy healing \((.+?)\): (.+) \(Grievous Wounds\)", line)
    if m:
        return P("healing", who=who(m[1]), item=m[2])
    m = re.fullmatch(r"Items for this augment \((.+?)\): (.+?), then (.+)", line)
    if m:
        return P("items_aug", g=archetype(m[1], lg), core=m[2], opts=ors(m[3]))
    m = re.fullmatch(r"Items for this augment \((.+?)\): (.+)", line)
    if m:
        return P("items_aug_only", g=archetype(m[1], lg), core=m[2])
    m = re.fullmatch(r"Alternative for this augment \((.+), (\S+)(?: points)? weaker on average\): "
                     r"(.+?)(?:, then (.+))?", line)
    if m:
        gap = P("alt_words") if m[2] == "clearly" else P("alt_gap", n=m[2])
        return (P("alt_aug", g=archetype(m[1], lg), gap=gap, core=m[3])
                + (P("alt_then", opts=ors(m[4])) if m[4] else ""))
    m = re.fullmatch(r"Next item for this augment \((.+?), you have (.+?)\): (.+)", line)
    if m:
        return P("next_aug", g=archetype(m[1], lg), core=m[2], opts=ors(m[3]))
    m = re.fullmatch(r"Items \((.+?)\): (.+?), then (.+)", line)
    if m:
        return P("items", g=archetype(m[1], lg), core=m[2], opts=ors(m[3]))
    m = re.fullmatch(r"Items \((.+?)\): (.+)", line)
    if m:
        return P("items_only", g=archetype(m[1], lg), core=m[2])
    m = re.fullmatch(r"Next item \((.+?), you have (.+?)\): (.+)", line)
    if m:
        return P("next", g=archetype(m[1], lg), core=m[2], opts=ors(m[3]))
    m = re.fullmatch(r"Next item \(other good items\): (.+)", line)
    if m:
        return P("next_more", opts=ors(m[1]))
    m = re.fullmatch(r"(Slots full|No other item to suggest): buy (.+) \((\d+) gold\)", line)
    if m:
        return P("bonus_full" if m[1] == "Slots full" else "bonus", item=m[2], n=m[3])
    m = re.fullmatch(r"Finish the core \((.+?)\): (.+?), then (.+)", line)
    if m:
        return P("finish_then", g=archetype(m[1], lg), core=m[2], opts=ors(m[3]))
    m = re.fullmatch(r"Finish the core \((.+?)\): (.+)", line)
    if m:
        return P("finish", g=archetype(m[1], lg), core=m[2])
    m = re.fullmatch(r"Popular but weaker \((.+?)\): (.+?)(?:, wins .*)?", line)
    if m:
        return P("weaker", g=archetype(m[1], lg), core=m[2])
    m = re.fullmatch(r"Skills: max (\S+), order (\S+)", line)
    if m:
        return P("skills", max=m[1], seq=m[2])
    effect = lambda name: EFFECTS.get(name, {}).get(lg, name)
    m = re.fullmatch(r"This augment upgrades (.+?): you have (.+)\.", line)
    if m:
        return P("upgrade_have", what=effect(m[1]), item=m[2])
    m = re.fullmatch(r"This augment upgrades (.+?): your slots are full without it\.", line)
    if m:
        return P("upgrade_full", what=effect(m[1]))
    m = re.fullmatch(r"Quest requirement: (.+); your slots are full without it\.", line)
    if m:
        return P("quest_full", item=m[1])
    m = re.fullmatch(r"Quest requirement: you have (.+)\.", line)
    if m:
        return P("quest_have", item=m[1])
    m = re.match(r"This augment upgrades (.+?): build (.+?)(?:, in \d|$)", line)
    if m:
        return P("upgrade_build", what=effect(m[1]), item=ors(m[2].replace(" (or ", " or ").rstrip(")")))
    m = re.match(r"This augment upgrades (.+?): in ", line)
    if m:
        return P("upgrade", item=m[1])
    m = re.match(r"This augment upgrades (.+?),? which is not among", line)
    if m:
        return P("upgrade_rare", item=effect(m[1]))
    m = re.match(r"Quest requirement: build (.+?)(?: \((?:in |not among).*)?\.$", line)
    if m:
        return P("quest", item=m[1])
    m = re.match(r"Weapon of Destiny: best first pick (.+?) \(lift", line)
    if m:
        return P("destiny", aug=aug_name("Weapon of Destiny"), item=m[1])
    return line
