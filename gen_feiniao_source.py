#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
为「飞鸟下载器」生成 AltStore/SideStore/BariStore 源，**交付未签名 ipa**。

为什么不用官网企业签包：
  官网 /qiye 的包是企业证书签的，掉签频繁；而 BariStore 安装本身会用用户自己的证书重签。
  所以正文里直接给「剥掉签名」的 ipa 更干净：包内不含 _CodeSignature 与
  embedded.mobileprovision，任何企业证书失效都与它无关。

流程：
  1. 探测官网是否更新（页面版本 / plist 里 ipa 的 ?v= 构建时间 / ETag / 大小）—— 只发小请求
  2. 无变化直接退出，不产生任何改动
  3. 有变化：下载官网 ipa → 剥离签名 → 重打包成 docs/app/feiniao-unsigned.ipa
  4. 写 docs/source.json（直连版）与 docs/source-cn.json（jsDelivr 版，国内快）

用法：
  python3 gen_feiniao_source.py [--force]
"""

import argparse
import json
import os
import plistlib
import re
import shutil
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone

OWNER = "sxliang1982"
REPO = "feiniao-source"
SITE = "https://app.feiniaobt.com"
PAGE = f"{SITE}/qiye"
PLIST = f"{SITE}/files/ipa/iosapp.plist"
RAW = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/main/docs"
CDN = f"https://fastly.jsdelivr.net/gh/{OWNER}/{REPO}@main/docs"
IPA_PATH = "app/feiniao-unsigned.ipa"
TINT = "#22B8CF"
STATE = "state.json"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def fetch(url, method="GET", timeout=60):
    req = urllib.request.Request(url, method=method, headers={
        "User-Agent": UA, "Referer": SITE + "/", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.headers, (r.read() if method == "GET" else b"")


def probe():
    out = {}
    html = fetch(PAGE)[1].decode("utf-8", "replace")
    txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt))
    m = re.search(r"版本\s*[：:]\s*([0-9]+(?:\.[0-9]+)+)", txt)
    out["pageVersion"] = m.group(1) if m else None
    m = re.search(r"更新时间\s*[：:]\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", txt)
    out["pageDate"] = m.group(1) if m else None

    plist = fetch(PLIST)[1].decode("utf-8", "replace")
    m = re.search(r"(https?://[^\s<>\]]+?\.ipa[^\s<>\]]*)", plist)
    if not m:
        raise SystemExit("plist 里没找到 ipa 地址，站点结构可能变了")
    out["srcUrl"] = m.group(1)
    mv = re.search(r"[?&]v=(\d+)", out["srcUrl"])
    out["srcBuild"] = int(mv.group(1)) if mv else None

    h, _ = fetch(out["srcUrl"], method="HEAD")
    out["srcBytes"] = int(h.get("Content-Length") or 0)
    out["etag"] = (h.get("ETag") or "").strip('"')
    out["lastModified"] = h.get("Last-Modified")
    return out


def make_unsigned(url, dst):
    """下载官网 ipa，剥掉 _CodeSignature / embedded.mobileprovision，重打包。"""
    with tempfile.TemporaryDirectory() as tmp:
        signed = os.path.join(tmp, "signed.ipa")
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": SITE + "/"})
        with urllib.request.urlopen(req, timeout=300) as r, open(signed, "wb") as f:
            shutil.copyfileobj(r, f)
        work = os.path.join(tmp, "unpack")
        with zipfile.ZipFile(signed) as z:
            z.extractall(work)
            names = z.namelist()
            info = next(n for n in names
                        if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n))
            icon = next((n for n in names
                         if re.search(r"AppIcon60x60@2x\.png$", n)), None)
            meta_src = z.read(info)
            icon_bytes = z.read(icon) if icon else None

        removed = 0
        for root, dirs, files in os.walk(work):
            for d in list(dirs):
                if d == "_CodeSignature":
                    shutil.rmtree(os.path.join(root, d))
                    dirs.remove(d)
                    removed += 1
            for f in files:
                if f == "embedded.mobileprovision":
                    os.remove(os.path.join(root, f))
                    removed += 1

        items = []
        for root, _dirs, files in os.walk(work):
            for f in files:
                p = os.path.join(root, f)
                items.append((os.path.relpath(p, work), p))
        items.sort()
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            os.remove(dst)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for arc, p in items:
                z.write(p, arc)

    d = plistlib.loads(meta_src)
    return {
        "bundleId": d.get("CFBundleIdentifier"),
        "displayName": d.get("CFBundleDisplayName") or d.get("CFBundleName"),
        "version": d.get("CFBundleShortVersionString"),
        "build": str(d.get("CFBundleVersion")),
        "minOS": d.get("MinimumOSVersion"),
        "icon": icon_bytes,
        "stripped": removed,
        "size": os.path.getsize(dst),
    }


def build_source(cur, meta, images, ipa_url):
    dt = (datetime.fromtimestamp(cur["srcBuild"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
          if cur.get("srcBuild") else "2026-01-01T00:00:00Z")
    desc = (
        "【未签名 ipa · 源内直给】\n"
        f"版本 {meta['version']}（构建号 {meta['build']}），最低 iOS {meta['minOS']}。\n\n"
        "· 本条目给的是从官网企业签包剥离签名后的 ipa（已移除 _CodeSignature 与 "
        "embedded.mobileprovision），包内不含任何企业证书，安装时由 BariStore 用你自己的证书重签。\n"
        "· 官网企业证书掉签与本源无关，不需要走 app.feiniaobt.com 的 itms-services 直装。\n"
        "· 若安装后提示签名无效，重新签名安装一次即可。"
    )
    app = {
        "name": meta["displayName"] or "飞鸟下载器",
        "bundleIdentifier": meta["bundleId"],
        "developerName": "飞鸟BT（app.feiniaobt.com）",
        "subtitle": "磁力 / BT 下载器（未签名 ipa）",
        "localizedDescription": desc,
        "iconURL": f"{images}/icon.png",
        "tintColor": TINT,
        "category": "utilities",
        "versions": [{
            "version": meta["version"],
            "date": dt,
            "localizedDescription": (
                f"未签名包（剥离签名 {meta['stripped']} 处），构建号 {meta['build']}，"
                f"{round(meta['size'] / 1048576, 2)} MB，官网发布 {cur.get('pageDate') or '-'}。"
                "安装时由 BariStore 重签。"
            ),
            "downloadURL": ipa_url,
            "size": meta["size"],
            "minOSVersion": meta["minOS"],
        }],
    }
    return {
        "name": "飞鸟下载器 源",
        "identifier": "dev.feiniaobt.altstore.source",
        "subtitle": "未签名 ipa · 每日自动同步官网",
        "description": (
            "自动跟随 app.feiniaobt.com 的 iOS 安装包；抓下来后剥离企业签名，"
            "向客户端交付干净的未签名 ipa。"
        ),
        "iconURL": f"{images}/icon.png",
        "website": SITE,
        "tintColor": TINT,
        "featuredApps": [meta["bundleId"]],
        "apps": [app],
        "news": [{
            "title": "已同步官网版本",
            "identifier": f"feiniao-{meta['version']}-{meta['build']}",
            "caption": f"v{meta['version']}（{cur.get('pageDate') or '未知日期'}）· 未签名",
            "date": dt,
            "tintColor": TINT,
            "notify": False,
        }],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--outdir", default="docs")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    cur = probe()
    print("探测:", json.dumps(cur, ensure_ascii=False))

    old = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else None

    def fp(d):
        return [d.get("pageVersion"), d.get("srcBuild"), d.get("srcBytes"), d.get("etag")]

    if (old and fp(old) == fp(cur)
            and os.path.exists(os.path.join(args.outdir, IPA_PATH))
            and not args.force):
        print("无变化，跳过")
        return

    meta = make_unsigned(cur["srcUrl"], os.path.join(args.outdir, IPA_PATH))
    print("未签名包:", {k: v for k, v in meta.items() if k != "icon"})
    if meta["version"] != cur.get("pageVersion"):
        print(f"注意：页面 {cur.get('pageVersion')} 与包内 {meta['version']} 不一致，以包内为准")
        cur["pageVersion"] = meta["version"]
    if not cur.get("srcBuild"):
        cur["srcBuild"] = int(os.path.getmtime(os.path.join(args.outdir, IPA_PATH)))

    if meta.get("icon"):
        with open(os.path.join(args.outdir, "icon.png"), "wb") as f:
            f.write(meta["icon"])

    base = build_source(cur, meta, RAW, f"{RAW}/{IPA_PATH}")
    cn = build_source(cur, meta, CDN, f"{CDN}/{IPA_PATH}")
    cn["identifier"] = "dev.feiniaobt.altstore.source.cn"
    cn["name"] = "飞鸟下载器 源（国内镜像）"
    cn["subtitle"] = "jsDelivr 取源 · jsDelivr 下载未签名 ipa"

    for name, data in (("source.json", base), ("source-cn.json", cn)):
        with open(os.path.join(args.outdir, name), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("写入", os.path.join(args.outdir, name))

    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
