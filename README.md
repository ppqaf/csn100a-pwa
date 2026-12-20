# 六张网100指数（CSN100A）私人量化追踪 PWA

一套零硬件、零服务器、每日收盘自动更新并托管于 **GitHub Pages** 的「六张网100指数（CSN100A）」iPhone 私人看盘终端，严格按照机构级指数编制规范与 A 股交易规则构建。

## 核心能力一览

1. **双方案三轨并行计算**
   - **主力方案一**：纯度 + 七大赛道配额约束的自由流通市值封顶加权（`CSN100A` 价格指数 + `CSN100A-TR` 全收益指数双轨），严格校验 7 道风控红线。
   - **对照方案三**：`CSN100A-EW` 赛道定额等权指数，一键切换风格对比。
   - **基日与基点**：2026-12-11 收盘 = `1000.00` 点，自动倒推 380 个交易日历史 K 线（满足 MA200 与 EMA26 冷启动）。
2. **中证标准除数修正与自动化维护**
   - 每日自动检测现金分红（价格指数自然回落、全收益指数修正除数）、送转拆股、配股及累计 ≥5% 股本变动。
   - 季度再平衡（3/6/9/12 月第二个周五下一交易日）或赛道漂移超 ±1% 时自动按规则重算并写入 `divisor_ledger` 审计台账。
   - 纯文本人工覆写入口：[config/constituents.json](config/constituents.json)（100只成分股与纯度）与 [config/manual_events.json](config/manual_events.json)（特殊事件/半年期调样）。
3. **仿东方财富 / 同花顺移动端 K 线看盘体验（KLineChart v10）**
   - 专业暗黑风（`#0F172A`）默认 + 东财经典浅色一键切换，原生适配 iPhone 灵动岛与底部手势安全区。
   - 周期支持 **日K / 周K / 月K / 今日5分钟同步分时回放**（100只成分股1分钟同步截面合成真实日内高低点与5分钟分时）。
   - 主图防拥挤胶囊：`MA(5/10/20/120/200)`、`BBI(3/6/12/24)`、双档 `ENE`（指数适配 `(10,5,5)` 与东财默认 `(10,11,9)`）、**ATR 自适应 ZigZag 自动斐波那契** + **强磁铁手动锁点画线**。
   - 同步联动副图：`MACD(12,26,9 A股2倍柱)`、`RSI(6/12/24/14 Wilder递推平滑)`、`成交额(亿)`、`ENE偏离%`。
   - **页面内共振雷达与历史预警**：三大组合共振规则（61.8%+MA200、38.2%+MACD金叉、78.6%+RSI超卖与2日失守红色反转警戒）+ 8% 窄幅震荡静音闸门。

## 3 分钟上线到 GitHub Pages & iPhone 主屏幕

### 1. 推送到 GitHub 仓库
```bash
git init
git add .
git commit -m "feat: initial CSN100A index engine and iPhone PWA"
git branch -M main
git remote add origin https://github.com/<你的用户名>/csn100a-pwa.git
git push -u origin main
```

### 2. 开启 GitHub Pages（仅需点 1 次）
1. 打开你的 GitHub 仓库 → **Settings** → **Pages**。
2. 在 **Build and deployment → Source** 下拉选择 **GitHub Actions**。
3. 切到 **Actions** 标签页，点击 **Daily CSN100A Update & GitHub Pages Deploy** → **Run workflow** 触发首次部署（此后每个交易日 **北京时间 15:18** 自动更新并重新发布）。

### 3. 添加到 iPhone 主屏幕
1. 用 iPhone **Safari** 打开你的 Pages 地址：`https://<你的用户名>.github.io/csn100a-pwa/`。
2. 点击底部/三点菜单中的 **分享** → 选择 **「添加到主屏幕」** → 确保开启 **「作为网页 App 打开」**。
3. 联网状态下点击主屏幕新图标完成首次 IndexedDB 缓存初始化，之后每天点开即秒看最新收盘数据。

## 本地开发与校验命令

```bash
# 1. 运行 11 项量化核心单元测试（含文档 2.4 节除数手算零误差校验）
python -m pytest -v

# 2. 手动更新当日 A 股行情与导出静态 JSON
python -m engine.run update

# 3. 本地预览 PWA
cd web && npm install && npm run dev
```
