# 飞鸟下载器 AltStore 源（未签名 ipa · 定时跟随上游）

BariStore / SideStore / AltStore 加进去就能装，装的是**不含企业签名的 ipa**，安装时用你自己的证书重签。

## 源地址

| 版本 | 地址 |
| --- | --- |
| **国内镜像（推荐）** | `https://fastly.jsdelivr.net/gh/sxliang1982/feiniao-source/docs/source-cn.json` |
| 直连版 | `https://sxliang1982.github.io/feiniao-source/source.json` |

两个源内容一致，只有「拉源的域名」不同，**不要同时添加**。注意地址里**不要带 `@main`**：jsDelivr 对分支别名有最长 12 小时缓存。

## 抓包链路：优先作者自己的蓝奏 zip

`/ziqian`（自签安装页）指向蓝奏云的 `feiniao_zh_<版本>.zip`，里面就是作者发布的 ipa。这条链路纯 HTTP 拿不到，必须用浏览器：

1. 分享页 `https://feiniaobt.lanzouw.com/<id>`，点 `#ddown`
2. 跳到 `/tp/<id>?webtp=...` 中转页，`#submit` 的 `href` 由页面 JS 变量拼成 `developer4.lanrar.com/file/?<548 字符>`（触发 `mousedown` 才写入）
3. 该地址返回混淆 JS 挑战页，浏览器算完 cookie 才 302 到真实文件 `zip*.webgetstore.com/<hash>.zip`

所以 `fetch_lanzou.py` 用无头 chromium（playwright）走完三跳并接管下载事件。curl / requests 只会拿到那张挑战页。

链路异常时 `gen_feiniao_source.py` 自动回退官网 `/qiye` 包，产物同样是剥签名的 ipa。

## 为什么最后交付的是「未签名」包

两条路拿到的包都带别人的签名：

| 来源 | 描述文件 | 实际情况 |
| --- | --- | --- |
| 官网 `/qiye` | `iOS Team Inhouse Provisioning Profile` | 企业签（`ProvisionsAllDevices=True`），AppID 写的是 `com.leko.xinyi` |
| 蓝奏 zip | `iOS Team Provisioning Profile` | 个人开发签，**只有 4 台设备白名单**、`get-task-allow=true`，2027-04-04 到期 |

两者离开重签都装不到别人手机上，留着别人的证书/描述文件只会给重签添麻烦。所以统一剥掉 `_CodeSignature` 与 `embedded.mobileprovision`（实测 4 处）再重打包。

## 里面是什么

| 字段 | 值 |
| --- | --- |
| 名称 | 飞鸟下载器 |
| Bundle ID | `com.feiniaobt2` |
| 版本 | 3.42（构建号 32） |
| 最低系统 | iOS 11.0 |
| 下载地址（镜像版） | `https://fastly.jsdelivr.net/gh/sxliang1982/feiniao-source/docs/app/feiniao-unsigned.ipa` |
| 下载地址（直连版） | `https://raw.githubusercontent.com/sxliang1982/feiniao-source/main/docs/app/feiniao-unsigned.ipa` |

版本、构建号、最低系统全部读自 ipa 内的 `Info.plist`；官网安装描述文件里那个 `bundle-version: 1.0` 是假值。

**为什么下载走 jsDelivr**：包只有 6.7 MB，在 jsDelivr 单文件 20 MB 限制以内，国内直连速度好。

## 怎么判断「更新了」

`check_update.py` 先做**零成本预检**（只发普通 GET，不启浏览器）：

- `/ziqian` 页里的蓝奏链接 + 页面上的 `feiniao_zh_<版本>.zip`
- `/qiye` 页的「版本：x.xx」

版本号变了（或本地没包）才继续；否则整个 workflow 秒级结束，不装 chromium。

版本变化 → 装 playwright/chromium（有缓存）→ 抓 zip → 解出 ipa → 剥签名 → 重打包到 `docs/app/feiniao-unsigned.ipa` → 重写两个 source.json → 提交 → purge jsDelivr。

## 已知限制

- **只有当前版本**：上游用新文件覆盖旧文件，拿不到历史版本，源里只保留一条版本记录。
- **蓝奏链接随版本换**：脚本每次从 `/ziqian` 页重新找分享链接，不做硬编码。
- **蓝奏风控**：`developer4.lanrar.com` 的挑战页对高频访问有风控，同一出口反复抓会卡住不跳。脚本每次运行最多试 2 轮，失败即回退官网包（产物同样是剥签名 ipa，版本一致）。**能抓到就用作者的包，抓不到不影响源可用。**
- **cron 不实时**：每天 4 次，GitHub 定时任务高峰期会延迟几分钟到几十分钟。
- **仓库体积**：每次更新提交一个 6.7 MB 的包（同名覆盖），git 历史会持续增长。
- **掉签与本源无关**：上游证书失效只影响它自己的直装通道，不影响这里的重签安装。

## 本地运行

```bash
python3 check_update.py                 # 只预检，打印 changed
python3 gen_feiniao_source.py           # 蓝奏主线（需要 chromium）
python3 gen_feiniao_source.py --from official   # 强制走官网兜底
CHROMIUM_PATH=/usr/local/bin/chromium python3 fetch_lanzou.py   # 只测抓包
```
