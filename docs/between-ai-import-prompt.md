# Between 内容库生成提示词

将下文和 `between-ai-import-example.json` 一起交给 AI。先修改第一段中的主题、批次代号和数量。每批新内容使用新的批次代号。

---

请为 Between 的成年用户编写一批原创中文内容。主题为「如何在忙碌的一周里安排相处时间」，批次代号为 `weektime01`。生成 2 节课程、3 张偏好主题卡、3 张创意卡和 1 套复盘模板。请遵循附件结构，所有内容围绕同一主题，读者可以从课程进入偏好讨论，再尝试创意并复盘。

只输出一个有效的 UTF-8 JSON 对象。不要输出 Markdown、注释、解释、占位符、尾逗号或接口请求外壳。使用双引号和标准 JSON 布尔值。字符串内的换行使用 \n。保留附件字段及数据类型。不要写入个人资料、答卷、账号信息或审核人。

## 文件与标识

- 根对象的 format 固定为 "between-content-library"，version 为整数 1。包含 lessons、topics、creatives、review_templates 四个数组。counts 的四个同名整数必须等于各数组长度。exported_at 可填实际生成时的 UTC 时间，时间未知时省略。
- 新 ID 使用类型前缀、批次代号、三位序号，例如 L_weektime01_001、T_weektime01_001、C_weektime01_001、R_weektime01_001。限 64 字符，使用英文字母、数字、下划线。不要复用附件 ID。同一类型从 9010 开始设置 sort_order，逐条加 10。
- 所有条目 is_builtin 和 is_published 均为 false。课程、偏好、创意的 ai_assisted 为 true。复盘模板沿用附件字段，不加 ai_assisted。
- 每个 topic 的 lesson_ids 只引用本文件真实存在的课程 ID，每个 creative 的 topic_ids 只引用本文件真实存在的偏好 ID。引用应与内容直接相关。复盘模板独立存在，不添加关联 ID 字段。

## 内容要求

1. 课程 lessons。title 必填且不超过 120 字，summary 不超过 500 字。content 必填且不超过 30000 字，采用具体场景、讲解、可选练习的顺序。discussion_prompt 不超过 500 字，safety_note 不超过 1500 字。level 为 1 至 3 的整数，duration_min 为 1 至 180 的整数。category 从入门认知、信任与沟通、角色探索、心理与情绪、氛围与仪式感、用品知识、安全教育、结束关怀中选择。
2. 来源与审核。安全类课程设置 is_safety 为 true。所有课程 safety_reviewed 均为 false，留待人工核验。sources 最多 12 项，每项包含 title 和真实的 HTTP 或 HTTPS 来源 url。没有可靠来源时填空数组，不编造引用，不照抄与新主题无关的示例来源。
3. 偏好 topics。title 不超过 100 字，intro 必填且不超过 1000 字，用第一人称表达一个可独立选择的偏好。caution 和 discussion 各不超过 500 字。lesson_ids 最多 12 项。category 从入门与好奇、沟通与信任、角色与情境、感官与氛围、仪式与游戏、身体与安全、心理与情感、结束与关怀中选择。
4. 创意 creatives。title 不超过 100 字，description 必填且不超过 2000 字，写清准备、步骤、结束方式。intensity 为 1 至 3 的整数。caution 不超过 1000 字，tags 最多 12 个，每个不超过 30 字，topic_ids 最多 8 项。category 从沟通与仪式、氛围与感官、角色与游戏、身体与关怀中选择。
5. 复盘模板 review_templates。使用 name 命名，最多 100 字。description 最多 1000 字。items 包含 1 至 30 个问题，兼有 scale 与 text。每项 key 在本模板内唯一，使用英文、数字和下划线，最多 48 字符。label 必填且不超过 100 字。可选 hint 不超过 200 字。仅 scale 填写整数 min 和 max，满足 0 ≤ min < max ≤ 10，提示中说明两端含义。

输出前逐条自检 ID 唯一性、引用、数量、必填字段、布尔值和评分范围。不要把自检结果写进 JSON。
