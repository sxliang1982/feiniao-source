# 飞鸟下载器 AltStore 源（定时检测更新）

把「飞鸟下载器」官网的企业版 ipa 做成一源，BariStore / SideStore / AltStore 加进去就能装、能跟着官网更新。

## 源地址

| 版本 | 地址 |
| --- | --- |
| **国内镜像（推荐）** | `https://fastly.jsdelivr.net/gh/sxliang1982/feiniao-source@main/docs/source-cn.json` |
| 直连版 | `https://sxliang1982.github.io/feiniao-source/source.json` |

两个源内容一致，图标/源文件的域名不同，**不要同时添加**。

## 里面是什么

| 字段 | 值 |
| --- | --- |
| 名称 | 飞鸟下载器 |
| Bundle ID | `com.feiniaobt2` |
| 开发者 | 飞鸟BT（app.feiniaobt.com） |
| 版本 | 3.42（构建号 32） |
| 最低系统 | iOS 11.0 |
| 包体 | 7,070,909 字节（≈6.7 MB） |
| 下载地址 | `https://app.feiniaobt.com/files/ipa/com.feiniaobt.ipa?v=<构建时间戳>` |

版本、构建号、最低系统都是从 ipa 内的 `Info.plist` 读出来的，不是抄页面文字。注意官网安装描述文件里写的 `bundle-version: 1.0` 是假值，真实版本在包内是 3.42。

## 怎么判断"更新了"

每次运行只发 3 个小请求（不下载 7MB 包）：

1. `/qiye` 页面的「版本：x.xx」「更新时间」；
2. `/files/ipa/iosapp.plist` 里 ipa 直链的 `?v=<时间戳>`（= 构建时间，实测与 ipa 的 `Last-Modified` 秒级一致）；
3. 对 ipa 发 `HEAD`，比 `ETag` / `Content-Length`。

四项与仓库里的 `state.json` 一致 → 直接退出，什么都不提交。
任一项变了 → 下载 ipa、读 `Info.plist`、重写 `docs/source.json` + `docs/source-cn.json`、提交、并 purge jsDelivr 缓存。
所以 BariStore 刷新源时看到的版本号/日期/大小会跟着官网走。

## 已知限制

- **掉签不等于源出错**：企业证书随时被苹果封，官网自己都在提示"掉签需删除重装"。源只能保证"给的是官网当前最新的包"。
- **同版本换证书不会提示**：官网若只用新证书重打包而不改版本号，源里版本仍是 3.42，客户端不会弹更新（`size`/`date` 会变）。这时手动删掉 App 重装即可。
- **只有当前版本**：官网把新包覆盖旧包，没有历史版本可回退，所以源里只保留一条版本记录。
- **cron 不是实时**：每天 4 次，GitHub 定时任务高峰期会延迟几分钟到几十分钟。

## 本地运行

```bash
python3 gen_feiniao_source.py           # 有变化才写文件
python3 gen_feiniao_source.py --force   # 强制重建
```
