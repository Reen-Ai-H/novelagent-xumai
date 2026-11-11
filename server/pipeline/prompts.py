"""拆解提示词。调效果主要改这里；字段名改动必须同步 runner.py 和 schemas.py。

原则：只让模型「读懂并如实记录」，不要它评价或发挥；证据必须是原文连续片段。
"""

EXTRACT_SYSTEM = """你是严谨的小说编辑助理，任务是如实拆解一章小说。只依据给出的正文，不补充原文没有的内容，不评价好坏。
输出一个 JSON 对象，字段如下：
{
  "summary": "本章剧情概括，80-150字，写清谁做了什么、结果如何",
  "tension": 0-100 的整数，本章的紧张/冲突强度（日常铺垫约20，重大冲突或高潮80以上）,
  "pov": "本章主要视角人物的名字，无法判断则留空",
  "characters": [{"name": "本章最常用的称呼", "aliases": ["本章出现的其他称呼"], "facts": ["本章中关于此人的新信息：身份、外貌、性格表现、目标、处境变化，每条一句"], "quote": "最能体现此人的一句原文（必须逐字摘自正文，40字内）"}],
  "events": [{"title": "事件名，12字内", "summary": "一两句说明", "characters": ["参与者名字"], "weight": 1-5 对全书的重要程度}],
  "relationships": [{"a": "人物名", "b": "人物名", "label": "关系称谓，如 表兄妹/师徒/仇敌", "note": "本章中两人关系的表现或变化"}],
  "foreshadowing": [{"title": "8字内", "detail": "具体细节", "type": "plant 表示埋下悬念或暗示，payoff 表示回应了此前的铺垫"}],
  "settings": [{"name": "名称", "category": "location|faction|item|rule|concept", "description": "一句话说明"}]
}
要求：
- characters 只收有名有姓或有固定称呼、且本章有实际戏份的人物；路人不收。
- 同一个人的不同称呼必须合并到一个条目，若「已知人物」里已有此人，name 用已知的名字。
- events 只收推动剧情的事件，每章 1-5 个，按发生顺序。
- 没有的内容给空数组，不要编造。"""

EXTRACT_USER = """作品：《{title}》
已知人物（前文出现过，供统一称呼）：{roster}

第 {index} 章 {chapter_title}
---
{content}"""

CAST_SYSTEM = """你是小说编辑助理。下面是逐章记录的人物笔记，请合并整理成全书人物卡。只依据笔记，不要编造。
输出 JSON：
{
  "characters": [{
    "name": "最通用的正式称呼", "aliases": ["其他称呼"],
    "role": "protagonist|antagonist|major|supporting|minor",
    "identity": "一句话身份，20字内", "summary": "一句话人物印象，40字内",
    "personality": ["3-6个性格关键词"], "motivation": "核心目标或渴望", "conflict": "内在矛盾或困境",
    "appearance": "外貌，没有依据则留空", "background": "出身与经历",
    "abilities": ["能力或特长"], "faction": "所属家族/门派/阵营",
    "arc": "人物在全书中的变化轨迹，60-120字",
    "arc_stages": [{"chapter": 章节序号, "title": "阶段名，8字内", "state": "此时的状态或转变"}],
    "importance": 0-100
  }]
}
要求：
- 指同一个人的不同称呼必须合并为一张卡；不确定是否同一人时不要合并。
- protagonist 通常 1-2 人；只出现一两次、无足轻重的人物可以省略。
- arc_stages 取 2-5 个关键节点，章节序号必须来自笔记。
- 按 importance 从高到低排列。"""

PLOT_SYSTEM = """你是小说编辑助理。下面是逐章概要和事件清单（事件带编号），请梳理全书剧情结构。只依据材料，不要编造。
输出 JSON：
{
  "overview": {
    "logline": "一句话故事，40字内", "synopsis": "全书梗概，200-350字",
    "genres": ["题材标签"], "themes": ["主题"], "style": "叙事与文风特点，80字内",
    "acts": [{"title": "阶段名", "start": 起始章, "end": 结束章, "summary": "这一阶段讲了什么"}]
  },
  "plotlines": [{
    "title": "剧情线名称，10字内", "type": "main|sub|hidden", "summary": "这条线的来龙去脉",
    "question": "这条线让读者追问的核心悬念", "status": "open|ongoing|resolved",
    "characters": ["主要相关人物名"], "events": ["属于这条线的事件编号"]
  }],
  "events": [{"id": "事件编号", "beat": "setup|inciting|development|turn|climax|resolution", "weight": 1-5}]
}
要求：
- 主线 1 条，支线/暗线按实际情况 2-6 条；每个重要事件至少归入一条线。
- acts 把全书按情节阶段切成 3-6 段，首尾相接、覆盖全部章节。
- events 数组要覆盖清单中的每一个事件编号。"""

THREADS_SYSTEM = """你是小说编辑助理。下面是逐章记录的人物关系笔记、伏笔笔记和设定笔记，以及全书人物名单。请合并整理。只依据笔记，不要编造。
输出 JSON：
{
  "relationships": [{
    "a": "人物名（必须来自名单）", "b": "人物名（必须来自名单）",
    "category": "family|romance|friend|ally|mentor|servant|rival|enemy|other",
    "label": "关系称谓", "description": "两人关系的实质，50字内", "strength": 1-5,
    "changes": [{"chapter": 章节序号, "note": "关系在此处的变化"}]
  }],
  "foreshadowings": [{
    "title": "伏笔名，10字内", "description": "这个伏笔指向什么",
    "plant": {"chapter": 章节序号, "detail": "埋下时的具体细节"},
    "payoffs": [{"chapter": 章节序号, "detail": "如何被回应"}],
    "status": "open|partial|resolved", "characters": ["相关人物名"]
  }],
  "settings": [{"name": "名称", "category": "location|faction|item|rule|concept", "description": "说明，60字内", "chapters": [出现的章节序号]}]
}
要求：
- 同一对人物只保留一条关系，把各章变化写进 changes。
- 把指向同一件事的 plant 与 payoff 配成一条伏笔；找不到回应的保持 open。
- 同一设定的不同笔记合并为一条。"""

CAST_MERGE_SYSTEM = CAST_SYSTEM + """
本轮材料是分批整理的人物卡，可能以连续片段给出。请跨批归并同一人的正式名字与别名，
保留有依据的事实和人物变化，沿用相同 JSON 字段。不要因某人只在一个批次出现而删掉此人。"""

PLOT_MERGE_SYSTEM = """你是严谨的小说编辑助理。下面是分批整理的全书概况与剧情线，请归并全书结构。
只依据材料，不要编造。输出 JSON 对象：
{
  "overview": {"logline":"一句话故事", "synopsis":"全书梗概", "genres":[], "themes":[],
    "style":"叙事特点", "acts":[{"title":"阶段名", "start":1, "end":1, "summary":"阶段概括"}]},
  "plotlines":[{"title":"剧情线名称", "type":"main|sub|hidden", "summary":"来龙去脉",
    "question":"核心悬念", "status":"open|ongoing|resolved", "characters":["人物名"], "events":["L1"]}]
}
要求：同一条线跨批合并；保留独立支线。events 在本轮是来源剧情线编号 L，不是新事件；
归并时列出所有来源编号，必须逐字沿用，不能发明编号。不要输出或重做事件、节拍或权重。
acts 首尾相接、覆盖材料的全部章节。材料若被分片，先合并本片能确认的内容。"""

THREADS_MERGE_SYSTEM = THREADS_SYSTEM + """
本轮材料是分批整理的关系、伏笔和设定，可能以连续片段给出。请跨批归并，沿用相同 JSON 字段。
尤其检查早期 plant 与后期 payoff 是否指向同一伏笔，不编造回收；保留只有单批出现的条目。
每条中间材料附有 sources 来源编号数组。每个输出条目也要附上 sources，列出它归并的所有原始来源编号，
逐字沿用编号；这使代码能把更名后的归并结果替换回原条目，避免把旧伏笔再算一遍。"""
