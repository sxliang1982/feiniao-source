# 飞鸟下载器 AltStore 源（未签名 ipa · 定时跟随官网）

BariStore / SideStore / AltStore 加进去就能装，装的是**剥离了企业签名的 ipa**，安装时用你自己的证书重签。

## 源地址

| 版本 | 地址 |
| --- | --- |
| **国内镜像（推荐）** | `https://fastly.jsdelivr.net/gh/sxliang1982/feiniao-source@main/docs/source-cn.json` |
| 直连版 | `https://sxliang1982.github.io/feiniao-source/source.json` |

两个源内容一致，只有「拉源的域名」不同，**不要同时添加**。

## 为什么给未签名包，而不是官网企业签包

官网 `/qiye` 那个包是企业证书签的，掉签非常频繁；而 BariStore 安装本来就会用自己的证书重签。
所以源里的做法是：抓官网包 → **删掉 `_CodeSignature` 与 `embedded.mobileprovision`**（实测 4 处）→ 重新打包 → 交付未签名 ipa。

好处：包内没有任何企业证书，掉签与你无关；不再需要走 `itms-services` 那个直装通道。
包体反而更小：7,070,909 → **7,049,732 字节**。

## 里面是什么

| 字段 | 值 |
| --- | --- |
| 名称 | 飞鸟下载器 |
| Bundle ID | `com.feiniaobt2` |
| 版本 | 3.42（构建号 32） |
| 最低系统 | iOS 11.0 |
| 下载地址（镜像版） | `https://fastly.jsdelivr.net/gh/sxliang1982/feiniao-source@main/docs/app/feiniao-unsigned.ipa` |
| 下载地址（直连版） | `https://raw.githubusercontent.com/sxliang1982/feiniao-source/main/docs/app/feiniao-unsigned.ipa` |

版本、构建号、最低系统全部读自 ipa 内的 `Info.plist`；官网安装描述文件里那个 `bundle-version: 1.0` 是假值。

**为什么下载走 jsDelivr**：包只有 6.7 MB，在 jsDelivr 单文件 20 MB 限制以内，国内直连速度好，不用再套 gh-proxy 之类的公共加速。

## 怎么判断"更新了"

每次运行只发 3 个小请求（不下载包）：

1. `/qiye` 页面的「版本：x.xx」「更新时间」；
2. `/files/ipa/iosapp.plist` 里 ipa 直链的 `?v=<时间戳>`（实测与 ipa 的 `Last-Modified` 秒级一致）；
3. 对 ipa 发 `HEAD`，比 `ETag` / `Content-Length`。

与 `state.json` 一致 → 退出，零提交。
变了 → 下载官网包、剥离签名、重打包到 `docs/app/feiniao-unsigned.ipa`、重写两个 source.json、提交、purge jsDelivr。

## 已知限制

- **只有当前版本**：官网用新包覆盖旧包，拿不到历史版本，源里只保留一条版本记录。
- **同版本换证书不会提示**：官网只换证书不改版本号时，客户端不会弹更新（`size`/`date` 会变）；不过我们给的是剥签名包，换不换证书对安装没影响。
- **cron 不实时**：每天 4 次，GitHub 定时任务高峰期会延迟几分钟到几十分钟。
- **仓库体积**：每次更新提交一个 6.7 MB 的包（同名覆盖），git 历史会持续增长。
- **掉签与本源无关**：官网企业证书失效只影响官网直装，不影响这里的重签安装。

## 本地运行

```bash
python3 gen_feiniao_source.py           # 有变化才写文件
python3 gen_feiniao_source.py --force   # 强制重建
```
