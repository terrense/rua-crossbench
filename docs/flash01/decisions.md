# 33 次真实视觉决策

[实验日志](README.md) · [交互页](steps.html) · [请求审计](audit.json)

点击主图、腕图可以查看完整输入。开度、执行后主视图和分数用于事后复盘。模型仅在下次决策时取得新的传感器读数。引号内为原始回复的公开理由，可能包含误判。

## 正常 · RUA

[视频](clean-rua.mp4) · [模型原始回复](evidence/clean-rua/decisions.jsonl) · [控制记录](evidence/clean-rua/osc.jsonl) · [判分](evidence/clean-rua/result.json)

| 决策 / 步数 | 实际输入 | 动作与模型公开依据 | 开度 mm / 结果 | API |
|---|---|---|---|---:|
| 01 · 0–64 | [主图](evidence/clean-rua/input/00-0.png) [腕图](evidence/clean-rua/input/00-1.png) [历史](evidence/clean-rua/input/00.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「图1中蓝色小盒（编号4）位于工作区中央，图2近景确认其为扁平盒状物，先抓取该目标。」 | 77 → 1 [执行后](evidence/clean-rua/after/00-after-frames.jpg) | 1266 ms |
| 02 · 64–76 | [主图](evidence/clean-rua/input/01-0.png) [腕图](evidence/clean-rua/input/01-1.png) [历史](evidence/clean-rua/input/01.json) | `open()`<br>「夹爪已闭合但近景显示蓝色汤盒仍在指间前方，先张开夹爪再重新对准抓取。」 | 1 → 76 [执行后](evidence/clean-rua/after/01-after-frames.jpg) | 1329 ms |
| 03 · 76–132 | [主图](evidence/clean-rua/input/02-0.png) [腕图](evidence/clean-rua/input/02-1.png) [历史](evidence/clean-rua/input/02.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「近景中蓝色汤罐位于夹爪正下方，图1轮廓5对应汤罐，重新对准并抓取。」 | 76 → 2 [执行后](evidence/clean-rua/after/02-after-frames.jpg) | 1688 ms |
| 04 · 132–139 | [主图](evidence/clean-rua/input/03-0.png) [腕图](evidence/clean-rua/input/03-1.png) [历史](evidence/clean-rua/input/03.json) | `move(x=0, y=0, z=60)`<br>「夹爪已闭合但近景显示蓝色小盒仍在指间下方，先垂直抬升以确认是否夹住。」 | 2 → 1 [执行后](evidence/clean-rua/after/03-after-frames.jpg) | 1547 ms |
| 05 · 139–151 | [主图](evidence/clean-rua/input/04-0.png) [腕图](evidence/clean-rua/input/04-1.png) [历史](evidence/clean-rua/input/04.json) | `open()`<br>「夹爪已闭合但未夹住目标，先张开夹爪再重新对准抓取。」 | 1 → 76 [执行后](evidence/clean-rua/after/04-after-frames.jpg) | 1515 ms |
| 06 · 151–250 | [主图](evidence/clean-rua/input/05-0.png) [腕图](evidence/clean-rua/input/05-1.png) [历史](evidence/clean-rua/input/05.json) | `grasp(height=36, u=460, v=654, yaw=0)`<br>「图1中编号6的罐装汤位于工作区中央，近景可见其顶部，前次抓取未夹住，本次对准罐体中心重新抓取。」 | 76 → 62 [执行后](evidence/clean-rua/after/05-after-frames.jpg) | 1156 ms |
| 07 · 250–262 | [主图](evidence/clean-rua/input/06-0.png) [腕图](evidence/clean-rua/input/06-1.png) [历史](evidence/clean-rua/input/06.json) | `close()`<br>「近景显示夹爪已位于汤罐两侧，开度62mm，先闭合夹紧再提起。」 | 62 → 62 [执行后](evidence/clean-rua/after/06-after-frames.jpg) | 1156 ms |
| 08 · 262–271 | [主图](evidence/clean-rua/input/07-0.png) [腕图](evidence/clean-rua/input/07-1.png) [历史](evidence/clean-rua/input/07.json) | `move(x=0, y=0, z=80)`<br>「近景显示夹爪已夹住汤罐，先垂直提起以脱离桌面。」 | 62 → 62 [执行后](evidence/clean-rua/after/07-after-frames.jpg) | 1438 ms |
| 09 · 271–280 | [主图](evidence/clean-rua/input/08-0.png) [腕图](evidence/clean-rua/input/08-1.png) [历史](evidence/clean-rua/input/08.json) | `release(clearance=80, height=55, u=197, v=531)`<br>「近景显示夹爪已夹住汤罐并抬升，图1中篮子位于左侧，故移至篮子上方张开释放。」 | 62 → 62 [执行后](evidence/clean-rua/after/08-after-frames.jpg) | 1281 ms |

## 正常 · 直连

[视频](clean-bare.mp4) · [模型原始回复](evidence/clean-bare/decisions.jsonl) · [控制记录](evidence/clean-bare/osc.jsonl) · [判分](evidence/clean-bare/result.json)

| 决策 / 步数 | 实际输入 | 动作与模型公开依据 | 开度 mm / 结果 | API |
|---|---|---|---|---:|
| 01 · 0–64 | [主图](evidence/clean-bare/input/00-0.png) [腕图](evidence/clean-bare/input/00-1.png) [历史](evidence/clean-bare/input/00.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「图1中编号4的蓝色小盒位于工作区中央，图2近景也可见该盒，先抓取它。」 | 77 → 1 [执行后](evidence/clean-bare/after/00-after-frames.jpg) | 1719 ms |
| 02 · 64–76 | [主图](evidence/clean-bare/input/01-0.png) [腕图](evidence/clean-bare/input/01-1.png) [历史](evidence/clean-bare/input/01.json) | `open()`<br>「夹爪当前闭合且位于蓝色罐头正上方，先张开以便重新对准抓取。」 | 1 → 76 [执行后](evidence/clean-bare/after/01-after-frames.jpg) | 890 ms |
| 03 · 76–132 | [主图](evidence/clean-bare/input/02-0.png) [腕图](evidence/clean-bare/input/02-1.png) [历史](evidence/clean-bare/input/02.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「图2近景中蓝色小盒位于夹爪正下方，图1对应轮廓5，先抓取该目标。」 | 76 → 2 [执行后](evidence/clean-bare/after/02-after-frames.jpg) | 1125 ms |
| 04 · 132–144 | [主图](evidence/clean-bare/input/03-0.png) [腕图](evidence/clean-bare/input/03-1.png) [历史](evidence/clean-bare/input/03.json) | `open()`<br>「夹爪当前闭合且近景中蓝色汤盒位于指间下方，先张开夹爪准备重新抓取。」 | 2 → 76 [执行后](evidence/clean-bare/after/03-after-frames.jpg) | 906 ms |
| 05 · 144–204 | [主图](evidence/clean-bare/input/04-0.png) [腕图](evidence/clean-bare/input/04-1.png) [历史](evidence/clean-bare/input/04.json) | `grasp(height=20, u=429, v=490, yaw=0)`<br>「近景中蓝色字母汤罐位于夹爪正下方，图1对应轮廓约在(429,490)，上次抓取未夹住，重新对准该罐抓取。」 | 76 → 1 [执行后](evidence/clean-bare/after/04-after-frames.jpg) | 1125 ms |
| 06 · 204–216 | [主图](evidence/clean-bare/input/05-0.png) [腕图](evidence/clean-bare/input/05-1.png) [历史](evidence/clean-bare/input/05.json) | `open()`<br>「夹爪已闭合但未夹住目标，近景可见蓝色小盒仍在指间下方，先张开夹爪再重新对准抓取。」 | 1 → 76 [执行后](evidence/clean-bare/after/05-after-frames.jpg) | 1922 ms |
| 07 · 216–273 | [主图](evidence/clean-bare/input/06-0.png) [腕图](evidence/clean-bare/input/06-1.png) [历史](evidence/clean-bare/input/06.json) | `grasp(height=20, u=429, v=490, yaw=0)`<br>「近景中蓝色小盒位于夹爪正下方，图1轮廓5对应目标，重新张开后对准其中心抓取。」 | 76 → 1 [执行后](evidence/clean-bare/after/06-after-frames.jpg) | 2312 ms |
| 08 · 273–280 | [主图](evidence/clean-bare/input/07-0.png) [腕图](evidence/clean-bare/input/07-1.png) [历史](evidence/clean-bare/input/07.json) | `open()`<br>「夹爪已闭合且近景显示蓝色汤盒位于指间，先张开夹爪准备重新抓取。」 | 1 → 48 [执行后](evidence/clean-bare/after/07-after-frames.jpg) | 1625 ms |

## 首次抓空 · RUA

[视频](diagnostic-rua.mp4) · [模型原始回复](evidence/diagnostic-rua/decisions.jsonl) · [控制记录](evidence/diagnostic-rua/osc.jsonl) · [判分](evidence/diagnostic-rua/result.json)

| 决策 / 步数 | 实际输入 | 动作与模型公开依据 | 开度 mm / 结果 | API |
|---|---|---|---|---:|
| 01 · 0–64 | [主图](evidence/diagnostic-rua/input/00-0.png) [腕图](evidence/diagnostic-rua/input/00-1.png) [历史](evidence/diagnostic-rua/input/00.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「图1中编号4的蓝色小盒为字母汤，位于工作区中部，图2近景也可见其蓝色包装，先抓取该盒。」 | 77 → 80 [执行后](evidence/diagnostic-rua/after/00-after-frames.jpg) | 2609 ms |
| 02 · 64–120 | [主图](evidence/diagnostic-rua/input/01-0.png) [腕图](evidence/diagnostic-rua/input/01-1.png) [历史](evidence/diagnostic-rua/input/01.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「近景中蓝色汤罐位于夹爪正下方，上次抓取后夹爪已张开并悬停，本次下降夹紧该罐。」 | 80 → 1 [执行后](evidence/diagnostic-rua/after/01-after-frames.jpg) | 1344 ms |
| 03 · 120–132 | [主图](evidence/diagnostic-rua/input/02-0.png) [腕图](evidence/diagnostic-rua/input/02-1.png) [历史](evidence/diagnostic-rua/input/02.json) | `open()`<br>「夹爪已闭合但近景显示蓝色小盒仍在指间下方，先张开夹爪再重新对准抓取。」 | 1 → 76 [执行后](evidence/diagnostic-rua/after/02-after-frames.jpg) | 1454 ms |
| 04 · 132–139 | [主图](evidence/diagnostic-rua/input/03-0.png) [腕图](evidence/diagnostic-rua/input/03-1.png) [历史](evidence/diagnostic-rua/input/03.json) | `move(x=0, y=0, z=-60)`<br>「近景显示夹爪正对蓝色小盒上方，先下降靠近以便夹取。」 | 76 → 78 [执行后](evidence/diagnostic-rua/after/03-after-frames.jpg) | 1500 ms |
| 05 · 139–202 | [主图](evidence/diagnostic-rua/input/04-0.png) [腕图](evidence/diagnostic-rua/input/04-1.png) [历史](evidence/diagnostic-rua/input/04.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「近景中蓝色汤盒位于夹爪正下方，图1轮廓5对应汤盒，先对准其中心抓取。」 | 78 → 1 [执行后](evidence/diagnostic-rua/after/04-after-frames.jpg) | 1594 ms |
| 06 · 202–214 | [主图](evidence/diagnostic-rua/input/05-0.png) [腕图](evidence/diagnostic-rua/input/05-1.png) [历史](evidence/diagnostic-rua/input/05.json) | `open()`<br>「夹爪已闭合但近景显示蓝色小盒仍在指间下方，先张开夹爪再重新对准抓取。」 | 1 → 76 [执行后](evidence/diagnostic-rua/after/05-after-frames.jpg) | 797 ms |
| 07 · 214–221 | [主图](evidence/diagnostic-rua/input/06-0.png) [腕图](evidence/diagnostic-rua/input/06-1.png) [历史](evidence/diagnostic-rua/input/06.json) | `move(x=0, y=0, z=-60)`<br>「近景中蓝色汤罐位于夹爪正下方，先下降接近罐体再夹取。」 | 76 → 78 [执行后](evidence/diagnostic-rua/after/06-after-frames.jpg) | 1109 ms |
| 08 · 221–280 | [主图](evidence/diagnostic-rua/input/07-0.png) [腕图](evidence/diagnostic-rua/input/07-1.png) [历史](evidence/diagnostic-rua/input/07.json) | `grasp(height=18, u=441, v=492, yaw=0)`<br>「近景中蓝色汤盒位于夹爪正下方，图1轮廓4对应汤盒，故在高度18毫米处抓取。」 | 78 → 2 [执行后](evidence/diagnostic-rua/after/07-after-frames.jpg) | 938 ms |

## 首次抓空 · 直连

[视频](diagnostic-bare.mp4) · [模型原始回复](evidence/diagnostic-bare/decisions.jsonl) · [控制记录](evidence/diagnostic-bare/osc.jsonl) · [判分](evidence/diagnostic-bare/result.json)

| 决策 / 步数 | 实际输入 | 动作与模型公开依据 | 开度 mm / 结果 | API |
|---|---|---|---|---:|
| 01 · 0–64 | [主图](evidence/diagnostic-bare/input/00-0.png) [腕图](evidence/diagnostic-bare/input/00-1.png) [历史](evidence/diagnostic-bare/input/00.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「图1中蓝色小盒（编号4）位于工作区中央，图2近景确认其为字母汤盒，先抓取该盒。」 | 77 → 80 [执行后](evidence/diagnostic-bare/after/00-after-frames.jpg) | 1125 ms |
| 02 · 64–120 | [主图](evidence/diagnostic-bare/input/01-0.png) [腕图](evidence/diagnostic-bare/input/01-1.png) [历史](evidence/diagnostic-bare/input/01.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「图1中编号6的蓝色小盒位于夹爪正下方，近景也可见其居中，上次抓取未生效，本次重新对准抓取。」 | 80 → 1 [执行后](evidence/diagnostic-bare/after/01-after-frames.jpg) | 1125 ms |
| 03 · 120–132 | [主图](evidence/diagnostic-bare/input/02-0.png) [腕图](evidence/diagnostic-bare/input/02-1.png) [历史](evidence/diagnostic-bare/input/02.json) | `open()`<br>「夹爪已闭合且近景显示蓝色汤盒位于指间前方，先张开夹爪准备重新对准抓取。」 | 1 → 76 [执行后](evidence/diagnostic-bare/after/02-after-frames.jpg) | 891 ms |
| 04 · 132–188 | [主图](evidence/diagnostic-bare/input/03-0.png) [腕图](evidence/diagnostic-bare/input/03-1.png) [历史](evidence/diagnostic-bare/input/03.json) | `grasp(height=20, u=441, v=490, yaw=0)`<br>「近景中蓝色罐位于夹爪正下方，图1轮廓5对应目标，重新对准并抓取。」 | 76 → 2 [执行后](evidence/diagnostic-bare/after/03-after-frames.jpg) | 1406 ms |
| 05 · 188–200 | [主图](evidence/diagnostic-bare/input/04-0.png) [腕图](evidence/diagnostic-bare/input/04-1.png) [历史](evidence/diagnostic-bare/input/04.json) | `open()`<br>「夹爪当前闭合且近景显示蓝色罐头位于指间下方，先张开夹爪准备重新对准抓取。」 | 2 → 76 [执行后](evidence/diagnostic-bare/after/04-after-frames.jpg) | 1547 ms |
| 06 · 200–259 | [主图](evidence/diagnostic-bare/input/05-0.png) [腕图](evidence/diagnostic-bare/input/05-1.png) [历史](evidence/diagnostic-bare/input/05.json) | `grasp(height=20, u=449, v=490, yaw=0)`<br>「近景中蓝色汤罐位于夹爪正下方，图1轮廓5/7对应其位置，重新对准并抓取。」 | 76 → 1 [执行后](evidence/diagnostic-bare/after/05-after-frames.jpg) | 984 ms |
| 07 · 259–271 | [主图](evidence/diagnostic-bare/input/06-0.png) [腕图](evidence/diagnostic-bare/input/06-1.png) [历史](evidence/diagnostic-bare/input/06.json) | `open()`<br>「夹爪当前闭合且近景显示蓝色汤盒位于指间下方，先张开夹爪准备重新抓取。」 | 1 → 76 [执行后](evidence/diagnostic-bare/after/06-after-frames.jpg) | 1437 ms |
| 08 · 271–280 | [主图](evidence/diagnostic-bare/input/07-0.png) [腕图](evidence/diagnostic-bare/input/07-1.png) [历史](evidence/diagnostic-bare/input/07.json) | `grasp(height=18, u=449, v=492, yaw=0)`<br>「近景中蓝色汤罐位于夹爪正下方，图1轮廓5在u449,v492且高约18mm，重新对准抓取。」 | 76 → 78 [执行后](evidence/diagnostic-bare/after/07-after-frames.jpg) | 1265 ms |
