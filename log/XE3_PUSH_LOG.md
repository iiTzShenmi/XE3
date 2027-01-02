# XE3 Push Log

這份檔案記錄 XE3 Discord 版從建立到目前為止的重要 push 紀錄，方便之後快速回看某個功能是在哪一批進來的。

## Commit History

| Date | Commit | Summary |
|---|---|---|
| 2026-03-18 | `ffa0999` | Add Discord bot scaffold |
| 2026-03-18 | `0488a8e` | 強化 Discord bot UX 與 service setup |
| 2026-03-18 | `3e9b817` | 改善 Discord selector 與登入流程 |
| 2026-03-18 | `1dcf793` | 細修 Discord 檔案 selector |
| 2026-03-18 | `0281972` | 小型 E3 檔案可直接傳到 Discord |
| 2026-03-18 | `bab8fde` | 改善 Discord 提醒控制 |
| 2026-03-18 | `88749da` | 調整 Discord 檔案分頁數量 |
| 2026-03-18 | `1e365d6` | 課程自動完成與 reminder ownership 強化 |
| 2026-03-21 | `7715668` | 提升 Discord UX 與 E3 scraper coverage |
| 2026-03-24 | `8abb126` | 改善 homework 檔案抓取與 tunnel 穩定性 |
| 2026-03-24 | `c074297` | 細修 Discord 檔案傳送與 homework 附件流程 |
| 2026-03-25 | `9c5d405` | 擴充 E3 scraper coverage |
| 2026-03-25 | `eb5f707` | 整理 E3 event / reminder / response formatting |
| 2026-03-25 | `f2a1470` | 細修 Discord interaction 與檔案短連結 |
| 2026-03-25 | `d691dd9` | 統一 Discord 回應方式、重整課程摘要與提醒 embed |
| 2026-03-25 | `dda738d` | 細修 Discord selector summary 與課程摘要可讀性 |
| 2026-03-25 | `ce0d2d3` | 清理本地快取並拆分 Discord / E3 顯示模組 |
| 2026-04-03 | `970c4f7` | 重構 E3 / Discord payload rendering 與工程規則 |
| 2026-04-03 | `bf103f7` | 拆分 reminder worker / payload 模組 |
| 2026-04-03 | `190f1e0` | 第二輪拆分 Discord views / command helpers |
| 2026-04-03 | `27f931e` | 拆分 Discord delivery / sender 與 E3 timeline/file 顯示模組 |
| 2026-04-03 | `3f503e1` | 修正 Discord `/e3 files` autocomplete key 對齊，補一輪 smoke test |
| 2026-04-03 | `0d119ba` | 改善 Discord selector 版型、成績選課流程與考試去重 |
| 2026-04-03 | `da8286d` | 新增 `/e3 today`、`/e3 week` 與 Phase 1 embed / 週視圖版型 |

## Milestones

### 1. Discord 基礎版建立
- 建立 Discord bot scaffold
- 加入 bot service 與基本命令路徑
- 把原本 LINE 導向的核心 E3 流程搬到 Discord 上

### 2. Discord 原生互動完成
- slash command / modal / selector / button 陸續補齊
- `/e3 login` 改成 modal
- 課程、檔案、作業等多筆資料改用 dropdown/select menu
- 小檔案支援直接傳到 Discord

### 3. Reminder 系統接上 Discord
- Discord 端 reminder worker 啟用
- reminder toggle / schedule / test reminder 完成
- reminder 訊息改成較 Discord-native 的顯示方式

### 4. E3 檔案與作業流程強化
- homework page 附件抓取補強
- 作業附件、已繳檔案、教材檔案統一路徑
- 長檔案連結改走短 token file proxy，避免 Discord URL 長度限制

### 5. Scraper 能力提升
- grades 新 schema：`grade_items`、`summary`、`columns`
- timetable / course outline endpoint 打通
- forums 抓取加入 runtime
- course outline / syllabus / exam candidate 的資料結構補齊

### 6. 顯示層與提醒邏輯整理
- timeline / upcoming / 課程詳情 / 成績總覽格式整理
- 部分課綱考試事件改成可進入 timeline / reminder
- grade 通知不再誤 dump 整份 `grades.json`

### 7. Discord 回應一致化與摘要重整
- `/e3 course` 維持 dropdown，但改成先顯示「課程摘要」，再用 `課程詳情` 展開補充資訊
- `課程摘要` 收斂成短版、易讀格式：考試提醒 / 作業 / 行事曆 / 檔案
- `/e3 timeline` 改成只顯示 30 天內事件，避免列表過長
- 提醒與成績更新通知改成 Discord embed 風格
- scheduled reminder 在「沒有事件」時也會送簡潔版提醒
- 一般 `/e3 ...` slash command 改成公開回應，互動元件優先原地更新訊息

### 8. Selector Summary 與摘要版 UI 再整理
- timeline selector 改成分區顯示：作業 / 考試 / 行事曆
- homework 檔案 selector 改成分區顯示：老師附件 / 你的提交
- 其他常用 selector 也改成同一種 grouped summary 風格
- 課程摘要加上更乾淨的段落、空行與完成狀態標記

### 9. 維護性整理
- 清掉本地 `__pycache__`，讓工作目錄更乾淨
- 把 Discord selector / embed summary helper 抽成 `agent/platforms/discord/rendering.py`
- 把課程摘要 / 課程詳情的 Flex card builder 抽成 `agent/features/e3/course_cards.py`
- 讓 `bot.py` / `handler.py` 更專注在流程，而不是同時塞滿顯示細節

### 10. 架構重構與維護規則
- 新增 `docs/ENGINEERING_RULES.md`，把後續重構與 review 規則寫下來
- 把 E3 共用邏輯拆成：
  - `common.py`
  - `file_catalog.py`
  - `course_runtime.py`
  - `payloads.py`
- 把 Discord 訊息解析 / 文字分塊 helper 抽成 `agent/platforms/discord/message_utils.py`
- selector / dropdown 摘要開始優先使用 `xe3_meta` 結構化 metadata，而不是猜字串
- `reminders.py` 改成 façade，實際拆成：
  - `reminder_payloads.py`
  - `reminder_worker.py`

### 11. 第二輪 Discord 維護性整理
- 把 Discord button / select / modal 類別抽成 `agent/platforms/discord/views.py`
- 把 autocomplete / help text 輔助抽成 `agent/platforms/discord/command_helpers.py`
- `bot.py` 現在更集中在 startup、command wiring 與核心流程
- 在 `ENGINEERING_RULES.md` 補上「拆 helper 時要同輪完成 wiring / 清掉 dead duplicate」這條關鍵提醒


### 12. 第三輪模組拆分
- 把 Discord 檔案下載與 payload 傳送邏輯拆成：
  - `agent/platforms/discord/file_delivery.py`
  - `agent/platforms/discord/payload_sender.py`
- `bot.py` 進一步縮小，只保留 startup / command wiring / 薄 wrapper
- 把 E3 timeline / file 顯示 helper 拆成：
  - `agent/features/e3/timeline_views.py`
  - `agent/features/e3/file_views.py`
- `handler.py` 清掉一批 duplicate common helper，改成直接依賴共享模組
- 在 `ENGINEERING_RULES.md` 補上「不要複製既有 common helper」這條提醒

- 補做一輪主要指令 smoke test，確認 `/e3 course`、`/e3 timeline`、`/e3 files`、`/e3 remind` 仍能產生有效 payload
- 修正 Discord `/e3 files` autocomplete 直接拿 raw user key 導致選項為空的問題
- 額外驗證 Discord payload sender 仍能組出：
  - `CommandSelectView`
  - `CommandButtonView`
  - `ReminderToggleView`

### 13. Discord UI 細修與成績流程整理
- `/e3 timeline` 的 selector summary 改成 description-style 排版：
  - `━━━━━━━━━━━━`
  - `🟠 作業 / 🔴 考試 / 🟢 行事曆`
  - 每筆項目用固定三行版型顯示
- `/e3 grades` 不再直接 dump 全部成績，改成先顯示「課程成績」dropdown，再進入單課成績詳情
- homework / file / grouped selector summary 逐步對齊同一種乾淨、短、好掃描的排版
- 課綱考試與 E3 calendar 考試加入跨來源 dedupe，避免同一天同類型考試重複出現

### 14. Phase 1 便利功能：Today / Week
- 新增 `/e3 today`
  - 顯示今天的作業、考試與課程事件
  - 空狀態也統一改成 embed / card 風格
- 新增 `/e3 week`
  - 顯示未來 7 天內事件
  - 改成按日期分段，而不是單純事件流水
- Discord slash command 與 help 文案同步補上：
  - `/e3 today`
  - `/e3 week`
- Phase 1 新增功能統一走 embed/flex 顯示，和現有 Discord 回應保持一致

## Notes
- HAR 與本地拆出的 JS 參考檔已加入 `.gitignore`，避免誤推敏感樣本。
- 如果之後功能變更多，可以繼續把新 commit 追加到這份檔案尾端。

### 15. Phase 2 公告 / Forum 與維運靜默刷新
- 新增 `/e3 news`
  - 支援近期公告 / forum discussion 的統一總覽
  - summary 改成依課程分段，避免流水帳難以閱讀
- 新增 `公告詳情` 流程
  - 顯示課程、作者、時間、摘要與 `開啟 E3` 按鈕
- 新增公告附件入口
  - 公告附件沿用既有 Discord 直接下載 / proxy fallback 流程
- 新增 `/e3 news` 篩選
  - `course`
  - `recent_days`（3 / 7 / 14）
  - 文字指令也支援 `course` / `recent` 任意順序
- 所有 dropdown 加入 `↩️ 上一頁`
  - 可回到前一個結果頁，不用重新輸入指令
- 強化檔名清理
  - 對下載到 Discord 的檔名做 URL decode、非法字元替換與保留字防護，減少奇怪檔名造成的失敗
- 新增 owner-only `/e3 refresh`
  - 只允許 bot owner 使用
  - 靜默刷新所有已儲存的 E3 帳號
  - 只回覆 owner 一則摘要，不會對其他使用者推播垃圾訊息
- 在 `ENGINEERING_RULES.md` 補上維護型指令規則：owner-only，且預設不得廣播操作輸出

### 16. XE3 Workspace Rename 與第二輪結構一致化
- XE3 專案根目錄由 `~/server` 改名為 `~/xe3`
- HomeVault 相關專案搬出 XE3：
  - `~/homevault/IoT`
  - `~/homevault/XiaoMiBot`
- 暫時性 / prototype 工作區由 `~/temp` 改名為 `~/lab`
- `lab/exmas` 更正為 `lab/exams`
- XE3 新增 `apps/` 作為清楚的服務入口：
  - `apps/web/main.py`
  - `apps/discord/main.py`
  - `apps/line/main.py`
- XE3 新增 `agent/core/`：
  - `config.py`
  - `system_status.py`
- Weather feature 收成一致結構：
  - `service.py`
  - `data/`
  - `services/`
- E3 feature 第二輪一致化：
  - `data/`
  - `views/`
  - `services/`
  - `reminder/`
  - `scraper/`
  - `references/`
- 保留舊模組路徑的 thin wrapper，避免一次性搬移破壞既有 import
- 更新 README 與 systemd template 路徑，讓 `~/xe3` 成為新的 canonical root

### 17. Workspace 收尾與 Canonical Import 一致化
- XE3 第二輪結構整理繼續往前推進：
  - 新增 `agent/features/e3/utils/`，把共用 E3 helper 收到 `utils/common.py`
  - `handler.py`、Discord 平台、LINE 平台、scripts、reminder、services 全面改用新的 canonical import 路徑
- `README.md` 更新成目前真實結構：
  - `data/`
  - `services/`
  - `reminder/`
  - `views/`
  - `utils/`
  - 並明確標示哪些舊檔案只是 compatibility wrapper
- 補上 workspace 說明文件（local only，不在 XE3 git repo 內）：
  - `~/homevault/README.md`
  - `~/homevault/XiaoMiBot/README.md`
  - `~/lab/README.md`
  - `~/lab/exams/README.md`
- 驗證：
  - `py_compile` 通過
  - import smoke test 通過
  - `discord-bot.service` / `xe3-web.service` 重啟後正常運作
- 額外修正：清掉仍佔用 5000 port 的舊 `/home/eason/server/app.py` 進程，恢復 `xe3-web.service`

### 18. Tunnel Watchdog 改走 Discord DM
- `scripts/tunnel_watchdog.py` 的自動狀態通知由 LINE push 改為 Discord DM
- 新增 `DISCORD_NOTIFY_USER_ID` 設定，讓 watchdog 只私訊指定 Discord 使用者
- 保留既有 watchdog 健康檢查與狀態檔機制，只替換通知出口
- `README.md` 同步更新為 Discord DM 通知說明
- 驗證：
  - `py_compile` 通過
  - `cloudflared-watchdog.service` 重啟後正常運作

### 19. Reminder 排除已繳作業
- 修正 12 小時倒數提醒與定時 digest 會把「已經提交的作業」也一起推送的問題
- `services/events.py` 現在在抽取 `calendar_upcoming` 類型的 homework 事件時，會先對照目前作業完成狀態，避免把已繳作業寫進 `events_cache`
- `reminder/worker.py` 再補一層發送前過濾：即使資料庫裡還留著舊事件，也會依 runtime 內最新作業狀態排除已繳 homework
- `build_test_reminder_payloads()` 也套用同樣規則，避免測試提醒時看到已繳作業
- `utils/common.py` 新增共用標題正規化 helper，讓 homework 標題比對更穩定
- 驗證：
  - `py_compile` 通過
  - 以現有 runtime/DB 實測，已繳 homework 會在 reminder 過濾掉
  - `discord-bot.service` 重啟後正常運作

### 20. Reminder 發送前輕量同步
- homework reminder 現在在真正送出前，會先檢查該使用者最近是否已同步
- 若最近 10 分鐘內沒有成功同步，而且這次提醒候選中包含 homework，worker 會先做一次輕量 sync，再重新判斷事件是否仍需提醒
- 這層 pre-sync 只在需要時觸發，不會每次 poll 都對所有使用者刷新，避免不必要負載
- pre-sync 若失敗，不會把使用者的 `login_status` 汙染成 `error`，避免因短暫網路問題把整條提醒鏈停掉
- `Test Reminder` 也會先做同樣的 pre-sync，再產生測試 payload
- 驗證：
  - `py_compile` 通過
  - `discord-bot.service` 重啟後正常運作

### 21. Selenium Cleanup 與成績試算
- 調整 `scraper/get_course/get_user_data.py` 的 Selenium driver lifecycle：
  - 不再使用固定 `--remote-debugging-port=9222`
  - 改成在 `try` 內建立 driver
  - `finally` 中先判斷 `driver is not None` 再 `quit()`
  - 避免 driver 初始化或登入流程異常時殘留背景 Chrome process
- 新增 `services/grade_calculator.py`
  - 解析 E3 成績中的 `weight` / `range` / `score`
  - 計算目標總成績所需的剩餘平均與各項目估算分數
  - 若老師未提供足夠配分資料，會明確回覆「暫時無法可靠試算」
- `handler.py` 新增：
  - `e3 成績試算 <課號或課名> <目標分數>`
  - `e3 passcalc <課號或課名> <目標分數>`
- Discord slash command 新增：
  - `/e3 passcalc`
  - 支援課程 autocomplete 與目標分數輸入
- help 文案同步更新
- 驗證：
  - `py_compile` 通過
  - 本地 smoke test 驗證 `成績試算` / `passcalc` 指令可正常回應
  - `discord-bot.service` 重啟後正常運作

### 22. 清理非 Discord 舊帳號資料
- `data/db.py` 的 `delete_user_data()` 補上完整刪除：
  - 會一併刪除 `discord_delivery_targets`
  - 最後也會刪除 `users` 主表列，避免留下孤兒帳號
- 本機資料清理：
  - 移除舊的 LINE-style 使用者資料與 runtime 工作目錄
  - `/e3 refresh` 的掃描名單現在只剩 Discord 使用者
- 備註：
  - 這次屬於本機資料清理，實際刪掉的 user/runtime 不會反映在 Git 內

### 23. 修正 `.gitignore` 誤傷 source module
- 將 `.gitignore` 中過於寬鬆的 `data/` 規則改成只忽略 repo 根目錄的 `/data/`
- 讓 `agent/features/e3/data/` 與 `agent/features/weather/data/` 這些 canonical source module 可以正常被 Git 追蹤
- 避免出現「本機有新結構，但遠端 repo 少了實際模組檔」的風險

### 24. 成績試算補上「未標配分平均分攤」
- `/e3 passcalc` / `e3 成績試算` 現在支援老師未填配分時的估算模式
- 規則：
  - 若全部項目都沒標配分，預設平均分攤 100%
  - 若部分項目已有配分，先保留已知配分，剩餘百分比再平均分給未標配分項目
- 輸出會清楚標示這個假設，避免讓使用者誤以為是 E3 官方配分
- 若已知配分總和已經超過 100%，則保守停止試算並回報資料異常
- 驗證：
  - `py_compile` 通過
  - 本地 smoke test 驗證「全未標配分」課程可以正常試算

### 25. 成績試算卡片式段落
- `passcalc` / `成績試算` 的結果卡改成更清楚的段落式呈現
- 上半部保留整體摘要：
  - 目標總成績
  - 已辨識配分
  - 已完成配分
  - 剩餘配分
  - 目前已拿到加權
- 下半部的「剩餘項目估算」改成獨立小卡段落：
  - 每個項目會單獨顯示名稱、目標分數、配分
  - 在 Discord 上比較像卡片列表，手機閱讀更舒服

### 26. 新主機 `/chksys` 相容性與硬體資訊
- 確認 XE3 搬移到新主機後，Discord Bot、Web、Cloudflare Tunnel 與 Watchdog 服務均正常運行
- `/chksys` 新增硬體狀態：
  - CPU 型號與邏輯執行緒數
  - NVIDIA GPU 型號、VRAM、溫度與使用率
- GPU 查詢設有 timeout 與無 GPU/驅動異常 fallback，避免硬體偵測拖垮整份系統報告
- 系統狀態、負載、記憶體、磁碟與 uptime 文案統一為繁體中文
- 舊的 prefix `chksys` 也補上 owner-only 權限，與 slash `/chksys` 一致
- 驗證：
  - `py_compile` 通過
  - 本地 report smoke test 成功辨識 AMD Ryzen 7 9700X 與 NVIDIA GeForce RTX 5060 Ti
  - prefix 與 slash command 均確認掛載 owner check
  - `discord-bot.service` 重啟後完成 Gateway 連線與 slash command 同步

### 27. `/chksys` 實體磁碟容量
- 磁碟狀態不再只顯示 Linux 根分割區，新增實體 block device 容量盤點
- 報告現在會分開顯示：
  - 系統根分割區的使用量與容量
  - NVMe、SSD、SATA HDD 的實體總容量
  - 已偵測但尚未掛載的磁碟
- 排除 loop、tmpfs、snap 等非實體儲存裝置，避免容量重複或誤計
- 新主機驗證結果：
  - 實體磁碟總容量約 4.51 TB
  - NVMe 約 512 GB
  - SATA HDD 共約 4.00 TB
  - `sda`、`sdb` 目前尚未掛載，因此不列入 Linux 可用檔案系統空間

### 28. E3 學期自動切換
- 修正爬蟲固定使用 `114下` 與 `courses_114.json` 的問題
- 爬蟲現在依 Asia/Taipei 時間動態推導當前學期，並寫入 `courses_current.json`
- 課程名稱解析同時支援 E3 原始的 `【115上】` 與清理後的 `115上` 格式
- `/e3 course` 只會讀取當學期課程；同步完成但當學期為空時，不再錯誤要求使用者重新登入
- 同步結果的「找到 N 門課」改為當學期過濾後的真實數量
- 全帳號靜默刷新驗證：5/5 成功，`115上` 課程數分別為 3、10、9、7、7，無舊學期資料混入
- 驗證：
  - `py_compile` 通過
  - semester helper unit tests 通過
  - 5 個帳號的課程索引數量與 E3 dashboard 解析數量完全一致
  - `discord-bot.service` 透過 `systemctl --user` 重啟後，Gateway、slash commands 與 reminder worker 均正常

### 29. E3 同步可靠度與可觀測性
- 全帳號同步改為最多 2 個 spawn process 的受控並行：
  - 隔離舊爬蟲的 module-level runtime config
  - 使用跨 process 的 per-user file lock，防止同一帳號重複同步
  - 並行數可用 `E3_SYNC_MAX_WORKERS` 調整，上限 4、預設 2
- 背景同步改為依「距最後同步時間」判斷，不再依賴剛好命中整點的單一分鐘
- 增量更新分層：
  - 公告、討論區、作業與成績預設每 60 分鐘更新
  - 課綱、課表與教材索引預設每 1440 分鐘更新
  - 使用者 relogin 仍會執行完整刷新
- HTTP GET 新增 timeout、429/5xx retry 與 exponential backoff
- scraper JSON 改為原子寫入，每次同步後執行 schema validation：
  - 異常 section 會移至 runtime `quarantine/`
  - 當期課程索引異常會使整次同步失敗
  - 部分 endpoint 失敗會保留上次有效資料，並標記為 partial
- 修正已退選課程因殘留 runtime 資料夾而重新出現的問題；`courses_current.json` 現為當期唯一課程索引
- 修正 dashboard 失敗時讀取舊 cache 卻回報成功的假陽性
- 新增 ephemeral `/e3 status`：
  - 顯示課程數、同步模式與耗時
  - 顯示 endpoint 更新/略過/失敗數
  - 顯示 validation 與 reminder worker heartbeat
  - `/chksys` 維持只顯示主機與作業系統狀態
- 新增 `scripts/check_e3_sync.py` 作為不發送使用者通知的全帳號維運檢查
- 驗證：
  - 5/5 真實帳號並行同步成功，無 SQLite lock 或 workspace 交叉
  - 連續第二輪增量同步降至每帳號約 0.4–1.1 秒，新鮮 endpoint 全數略過
  - 管理者帳號完整刷新：11 門課、25 個事件、88 個 endpoint、0 失敗、0 validation 警告
  - unit tests、`py_compile`、Discord command tree 與 status payload smoke tests 通過
  - `discord-bot.service` 重啟後 Gateway、slash command sync 與 reminder heartbeat 正常

### 30. Discord Components v2 卡片介面
- Discord 的結構化回覆改用獨立 `LayoutView` 路徑，不再把所有 LINE Flex 內容壓成單一 Embed description
- 新版介面使用原生 `Container`、`TextDisplay`、`Separator` 與 `ActionRow`：
  - 課程、時間軸、成績、公告與檔案選單都有實際卡片與區塊分隔
  - 下拉選單依事件、課程、成績與檔案類型顯示 Emoji
  - 下拉 placeholder 會直接說明目前正在選擇的內容
  - 提醒設定保留開關、測試按鈕與時段選單
- 純文字、空狀態與錯誤頁也可轉成 v2 卡片，避免互動訊息在換頁後嘗試退回舊 Embed
- 嚴格處理 Components v2 不可逆限制：
  - 同一請求不混用 `content` / `embeds` 與 `LayoutView`
  - 舊訊息轉 v2 時明確清除 legacy 欄位
  - 傳送前驗證 4,000 字與 40 元件限制
- 每日提醒與倒數提醒文案統一為繁體中文，成績通知保留 Markdown 重點
- 驗證：
  - 新增 Components v2 單元測試，完整測試結果為 16 passed
  - 真實 `/e3 timeline`、`course`、`grades`、`remind show` payload 均通過序列化與上限檢查
  - `py_compile` 與 `git diff --check` 通過
  - `discord-bot.service` 重啟後 Gateway、4 個 Slash command 與 reminder worker 均正常

### 31. E3 作業上傳預檢與安全加固
- 新增管理者限定 `/e3 uploadcheck`：
  - 唯讀驗證作業頁、提交表單、既有提交與附件名稱／大小
  - 不讀取 Discord 附件內容，不向 E3 發送任何 POST
- 每次正式上傳新增 operation ID 與分階段 journal 紀錄，失敗後可用追蹤碼定位階段
- 所有 E3 上傳請求加入 connect/read timeout 與階段化 HTTP／網路錯誤狀態
- repository upload 回應改為解析 JSON，不再因檔名含 `error` 等文字而誤判失敗
- 檔名加入 Unicode 正規化、控制字元／路徑清理與 UTF-8 長度限制
- 延後上傳暫存目錄與檔案權限收緊為 `0700` / `0600`
- 暫停危險的自動覆蓋：不再先刪除舊提交，待取得完整覆蓋流程 HAR 後再開放
- 若 Moodle 只儲存草稿、仍要求「正式提交」或聲明確認，不再誤報成成功
- 舊 upload HAR 權限由 `0770` 收緊為 `0600`，避免 session 資料被其他帳號讀取
- 新增 `requirements-dev.txt`，把 pytest 工具與正式 runtime 依賴分離
- 驗證：
  - 新增 7 個 upload regression tests，全專案 `23 passed`
  - 新學期 `Lab01` 真實唯讀預檢成功：作業頁與提交表單可讀、0 個既有檔案、未偵測到額外 final-submit 步驟
  - `py_compile` 與 `git diff --check` 通過
  - `discord-bot.service` 重啟後 Gateway、Slash command sync 與 reminder worker 均正常

### 32. 課程列表完整性與檔案代理修復
- 移除 `/e3 course` 寫死的前 10 門課限制，所有當期課程都會進入 Discord payload
- 修正 25-option selector 加入「上一頁」時會犧牲一筆真實資料的問題；選項已滿時優先保留全部 25 筆
- 找出搬機後檔案代理 500 根因：
  - `xe3-web.service` 仍使用重建前的 Python 3.11 process
  - 舊 process 指向已刪除的 `certifi` CA bundle
  - 新 Python 3.12 venv 又缺少未列入 requirements 的 `waitress`
- 將 `waitress` 補入正式 requirements，重啟 web service 後恢復正常
- file proxy 現在會把 CA bundle 等 `OSError` 轉成可讀的 HTTP 502，不再裸回 500
- 中文下載檔名改用 ASCII fallback + RFC 5987 `filename*`，避免 WSGI／代理 header 編碼錯誤
- 驗證：
  - 你的 `/e3 course` 真實 payload 完整包含 11 / 11 門課
  - 全專案 `27 passed`，`py_compile` 與 `git diff --check` 通過
  - 本機 file proxy 與公開 Cloudflare HTTPS 均實際下載成功：HTTP 200、`application/pdf`
  - `discord-bot.service` 與 `xe3-web.service` 均重啟成功

### 33. 提醒排程可靠性修復
- 確認 reminder worker 持續運作，09:00／21:00 摘要與既有 12／2 小時倒數紀錄皆有成功送達
- 修正 E3 無時區日期的核心問題：
  - 無時區截止時間一律先視為 Asia/Taipei，再轉成 UTC 儲存
  - 避免課綱考試的倒數查詢因 8 小時偏移而錯過
- 排程摘要與倒數加入 30 分鐘 catch-up window：
  - bot 重啟、Discord 暫時斷線或同步較慢時，不再因錯過單一分鐘而永久漏發
  - 原有成功通知 dedupe 仍會避免重複私訊
- 摘要與倒數送出前會檢查資料新鮮度；即使 cache 原本為空，也會先同步再決定是否發送空摘要
- 修正真實事件 DM 首次失敗後，重試錯誤改送「沒有事件」的問題；現在只以成功送達作為 dedupe 依據
- 新增 reminder regression tests，涵蓋延遲補送、空 cache 更新、失敗重試及 Taipei→UTC 時區正規化
- 驗證：
  - 全專案 `31 passed`，`py_compile` 與 `git diff --check` 通過
  - 5 / 5 個已儲存帳號以不發通知模式刷新成功，0 endpoint failure、0 validation warning
  - 資料庫 112 / 112 個 active event 均已改為 timezone-aware timestamp
  - `discord-bot.service` 重啟後 Gateway、Slash command sync 與 reminder worker heartbeat 正常

### 34. 未繳作業提醒附加老師檔案
- 未完成作業的每日摘要與 12／2 小時倒數提醒會顯示老師附件名稱
- 提醒卡最多提供 5 個附件按鈕；點擊後沿用既有 authenticated Discord delivery，直接把檔案傳到 Discord
- 僅加入老師提供的 `attachments`，明確排除使用者的 `submitted_files`
- 原始 E3 檔案 URL 保留在 server-side callback，不會序列化到 Discord Components v2 訊息
- 修正 scraper event extraction 未處理 list-shaped `assignments` 的問題：
  - list-shaped 作業現在會保留完整附件 metadata
  - 同課程、同標題、同截止時間的 calendar homework 會由資訊較完整的 assignment event 取代，避免重複提醒
- 附件按鈕 interaction timeout 延長為 24 小時；非附件互動維持原本 10 分鐘
- 驗證：
  - 全專案 `34 passed`，`py_compile` 與 `git diff --check` 通過
  - 真實 Biostatistics Homework 1 payload 正確辨識 2 個老師附件
  - 使用該帳號現有 E3 session 實際下載 `literacy_rates.csv` 成功，檔名正確
  - 5 / 5 帳號以不發通知模式刷新成功；目前 16 個 active homework 中 4 個帶老師附件，0 個 exact duplicate
  - `discord-bot.service` 重啟後 Gateway、Slash command sync 與 reminder worker heartbeat 正常

### 35. E3 作業多檔案上傳
- `/e3 upload` 新增 `file2` 至 `file5`，單次可選擇最多 5 個附件
- 所有附件共用同一個 Moodle draft item，全部上傳完成後才儲存一次 submission，避免逐檔提交造成覆蓋或既有提交衝突
- 上傳前會拒絕空檔、超過 Discord/E3 限制的檔案，以及清理後重複的檔名
- 驗證完成後會逐一確認所有檔名都出現在 E3 作業頁；任一草稿上傳失敗時不會儲存 submission
- 延後上傳排程加入多檔 manifest，同一排程會整批重試、送出並清除所有暫存檔；舊版單檔排程仍可相容處理
- SQLite 啟動 migration 新增 nullable `files_json` 欄位，不重建或刪除既有 queue 資料
- 將「多檔必須共用 draft 並只儲存一次」加入工程規範
- 驗證：
  - upload regression tests `12 passed`
  - 全專案 `39 passed`
  - `py_compile` 與 `git diff --check` 通過
  - `discord-bot.service` 重啟後 Gateway、4 個 Slash command 與 reminder worker 均正常

### 36. 修正 Moodle 作業提交取消問題
- 找到真實失敗根因：舊表單 parser 同時送出 `submitbutton=儲存更改` 與 `cancel=取消`，Moodle 因此取消提交
- submission form 改由 `files_filemanager` 定位 parent form，不再找不到時退回解析整張頁面
- 表單序列化改為瀏覽器 successful-controls 規則：排除 cancel、未點擊 submit、file、disabled 與未勾選欄位
- 移除自製 `client_id` fallback；所有 itemid、client_id、context、sesskey 與表單欄位都必須由當次 edit page 動態取得
- 上傳前後呼叫 `draftfiles_ajax.php?action=list`，提交前逐一確認所有檔名已存在同一 draft item
- `savesubmission` 改為明確驗證 302/303、Location、同站 assignment destination，再以同一 session 讀取結果
- login、enrol、外站與錯誤 assignment redirect 現在會回傳明確錯誤，不再被 HTTP 200 掩蓋
- 驗證：
  - upload regression tests `17 passed`
  - 全專案 `44 passed`
  - 真實 `25028:238715` (`Week3_HW`) 以 2 個文字檔測試成功
  - E3 最終頁顯示已提交、2 個檔案，兩個預期檔名均可見
  - `py_compile` 與 `git diff --check` 通過
  - `discord-bot.service` 重啟後 Gateway、Slash command sync 與 reminder worker 均正常

### 37. 新作業開放與未繳追蹤提醒
- 每小時同步發現新 Moodle 作業後，會在實際開放時送出一次 `🆕 新作業開放` 通知
- 同一次同步若出現多份新作業，合併成一則通知，避免連續私訊洗版
- 每份作業以 event UID 記錄成功通知；失敗會保留待通知狀態供下輪重試，成功後跨重啟去重
- 已繳交、關閉或逾期的候選會自動移出待通知佇列，避免舊資料卡住後續新作業
- `events_cache` 新增 `new_homework_eligible`：既有資料 migration 預設不通知，新帳號第一次同步只建立靜默 baseline
- calendar 預告不會被誤認為已開放；只有 assignment category/start time 顯示已開放才通知
- 09:00／21:00 每日整理不再只看 36 小時，會持續列出所有已開放、未繳交、尚未截止的作業
- 其他考試與行事曆仍維持 36 小時重點區，原有 12／2 小時倒數提醒保留
- 新作業與每日整理沿用老師附件按鈕，使用者已提交檔案不會出現在通知
- `/e3 remind test` 同步套用新的未繳作業整理內容
- 驗證：
  - reminder regression tests `13 passed`
  - 全專案 `51 passed`
  - 既有 event migration 後 eligible rows 為 0，不會在部署時補發舊作業
  - 真實帳號 5 份未繳作業 digest 通過 Components v2 驗證：676 字、13 components
  - 兩份新作業合併卡通過 Components v2 驗證：297 字、10 components
  - `discord-bot.service` 重啟後 Gateway、4 個 slash commands 與 reminder worker 均正常

## 2027-01-01 — E3 scraper walkthrough

- Added a README reading path and [HTML-to-JSON guide](../docs/E3_SCRAPING.md) with synthetic course and assignment examples.
- Documentation only. No runtime or service changes.

## 2027-01-01 — Portal sign-in and reminder recovery

- Reject sign-in pages returned with HTTP 200 and preserve cached course data on failed Portal refreshes.
- Support manual NYCU Portal verification on desktop and through SSH X11 for a linked Vault owner.
- Refresh the owner's event and grade records before clearing the account error that blocked periodic reminders.
- Replace legacy setup and chat instructions with a slash command reference and private configuration guidance.

## 2027-01-02 — Restore missing reminder preferences

Successful login and Portal recovery now create missing reminder settings in the same transaction as the account update. Existing schedules, time zones and disabled settings remain unchanged.

## 2027-01-02 — Headless NYCU Portal login on Discord

- Discord `/e3 login` submits once in a fresh headless browser and replies privately. Interactive verification stops the attempt.
- Verify the E3 dashboard in the browser and over HTTP and check current courses before replacing a session. A rejected sign-in preserves the linked account.
- Keep scheduled checks and `/e3 relogin` on the existing session path. Report partial course updates separately.

## 2027-01-02 — Configurable reminders and syllabus exam detection (PR #1)

- Default deadline alerts now arrive 24 and 2 hours before the deadline. Use `/e3 remind before` to customize them and `/e3 remind type` to select notification types.
- Turning reminders off also silences grade alerts. Background sync continues and individual preferences are preserved.
- Distinguish exam dates from review sessions and keep exams that share a date with a report.
- Keep headless Discord login on the canonical handler. Remove 22 compatibility modules, the unused periodic sync helper and the unused `exam_candidates` field from newly scraped outlines and timetables.
- On startup, `init_db()` adds `countdown_json` and `muted_notifications_json` to existing reminder preferences.

## 2027-01-02 — Discord account selection and safer logging after PR #4

- Limit reminder and sync queries to Discord links, including manual refresh. Initialize the database before the reminder worker starts so existing schedules survive the upgrade.
- Keep command text, login exception details and attachment names out of application logs. Retain operation names, error types and upload tracking IDs.
- Cover legacy accounts, startup migration, retry behavior and Discord callback failures with synthetic fixtures.
