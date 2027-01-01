#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
为「飞鸟下载器」iOS 企业版生成 AltStore/SideStore/BariStore 可用的源（source.json）。

流程：
  1. 探测官网是否更新（页面版本号 / plist 里 ipa 的 ?v= 构建时间 / ETag / 大小）—— 只发几个小请求
  2. 若与 state.json 一致，直接退出，不产生任何改动
  3. 若变了，下载那个 7MB 的 ipa，用 Info.plist 里的真实字段（版本、构建号、最低系统）生成源
  4. 同时输出直连版 docs/source.json 和国内镜像版 docs/source-cn.json

用法：
  python3 gen_feiniao_source.py            # 正常运行（变了才写文件）
  python3 gen_feiniao_source.py --force     # 强制重新生成
"""

import argparse
import json
import os
import plistlib
import re
import shutil
import sys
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
    out["ipaUrl"] = m.group(1)
    mv = re.search(r"[?&]v=(\d+)", out["ipaUrl"])
    out["ipaBuild"] = int(mv.group(1)) if mv else None

    h, _ = fetch(out["ipaUrl"], method="HEAD")
    out["ipaBytes"] = int(h.get("Content-Length") or 0)
    out["etag"] = (h.get("ETag") or "").strip('"')
    out["lastModified"] = h.get("Last-Modified")
    return out


def read_ipa_meta(url, workdir):
    """下载 ipa 并读出 Info.plist 真实性字段。"""
    path = os.path.join(workdir, "app.ipa")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": SITE + "/"})
    with urllib.request.urlopen(req, timeout=300) as r, open(path, "wb") as f:
        shutil.copyfileobj(r, f)
    with zipfile.ZipFile(path) as z:
        info_name = next(n for n in z.namelist()
                         if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n))
        d = plistlib.loads(z.read(info_name))
        icon_name = next((n for n in z.namelist()
                          if re.search(r"AppIcon60x60@2x\.png$", n)), None)
        icon = z.read(icon_name) if icon_name else None
    size = os.path.getsize(path)
    return {
        "bundleId": d.get("CFBundleIdentifier"),
        "displayName": d.get("CFBundleDisplayName") or d.get("CFBundleName"),
        "version": d.get("CFBundleShortVersionString"),
        "build": str(d.get("CFBundleVersion")),
        "minOS": d.get("MinimumOSVersion"),
        "icon": icon,
    }, size


def build_source(cur, meta, images):
    dt = datetime.fromtimestamp(cur["ipaBuild"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") \
        if cur.get("ipaBuild") else (cur.get("pageDate") or "2026-01-01")
    notes = (
        "【企业签版本 · 来自官网 app.feiniaobt.com】\n"
        f"版本 {meta['version']}（构建号 {meta['build']}），最低 iOS {meta['minOS']}。\n\n"
        "· 安装包走官网国内 CDN，7MB 左右，下载较快。\n"
        "· 企业证书随时可能被苹果封（掉签）。掉签后需在 BariStore 里删除本 App 再重新安装，"
        "本源会自动跟着官网换成新证书包。\n"
        "· 企业签包被 BariStore 重签安装属于正常用法；若安装后闪退，多为证书失效，等源更新即可。"
    )
    app = {
        "name": meta["displayName"] or "飞鸟下载器",
        "bundleIdentifier": meta["bundleId"],
        "developerName": "飞鸟BT（app.feiniaobt.com）",
        "subtitle": "磁力 / BT 下载器（企业签）",
        "localizedDescription": notes,
        "iconURL": f"{images}/icon.png",
        "tintColor": TINT,
        "category": "utilities",
        "versions": [{
            "version": meta["version"],
            "date": dt,
            "localizedDescription": (
                f"官网发布时间 {cur.get('pageDate') or '-'}，构建号 {meta['build']}，"
                f"包体 {round(cur['ipaBytes'] / 1048576, 2)} MB。"
                "企业签版本，掉签请删除后重装。"
            ),
            "downloadURL": cur["ipaUrl"],
            "size": cur["ipaBytes"],
            "minOSVersion": meta["minOS"],
        }],
    }
    src = {
        "name": "飞鸟下载器 源",
        "identifier": "dev.feiniaobt.altstore.source",
        "subtitle": "官网企业版 ipa · 每日自动同步",
        "description": (
            "自动跟随 https://app.feiniaobt.com/qiye 的企业版安装包，"
            "有新包就写进源里；下载直连官网国内 CDN。"
        ),
        "iconURL": f"{images}/icon.png",
        "website": SITE,
        "tintColor": TINT,
        "featuredApps": [meta["bundleId"]],
        "apps": [app],
        "news": [{
            "title": "已同步官网版本",
            "identifier": "feiniao-" + str(meta["version"]) + "-" + str(meta["build"]),
            "caption": f"v{meta['version']}（{cur.get('pageDate') or '未知日期'}）",
            "date": dt,
            "tintColor": TINT,
            "notify": False,
        }],
    }
    return src


def fingerprint(cur):
    return [cur.get("pageVersion"), cur.get("ipaBuild"), cur.get("ipaBytes"), cur.get("etag")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--outdir", default="docs")
    args = ap.parse_args()

    cur = probe()
    print("探测:", json.dumps(cur, ensure_ascii=False))

    old = None
    if os.path.exists(STATE):
        old = json.load(open(STATE, encoding="utf-8"))
    if old and fingerprint(old) == fingerprint(cur) and not args.force:
        print("无变化，跳过")
        return

    with tempfile.TemporaryDirectory() as tmp:
        meta, real_size = read_ipa_meta(cur["ipaUrl"], tmp)
        print("ipa 元信息:", {k: v for k, v in meta.items() if k != "icon"}, "size:", real_size)
        if real_size:
            cur["ipaBytes"] = real_size
        if meta["version"] != cur.get("pageVersion"):
            print(f"注意：页面版本 {cur.get('pageVersion')} 与包内版本 {meta['version']} 不一致，以包内为准")
            cur["pageVersion"] = meta["version"]
        if meta.get("icon"):
            os.makedirs(args.outdir, exist_ok=True)
            with open(os.path.join(args.outdir, "icon.png"), "wb") as f:
                f.write(meta["icon"])

    os.makedirs(args.outdir, exist_ok=True)
    base = build_source(cur, meta, RAW)
    cn = build_source(cur, meta, CDN)
    cn["identifier"] = "dev.feiniaobt.altstore.source.cn"
    cn["name"] = "飞鸟下载器 源（国内镜像）"
    cn["subtitle"] = "jsDelivr 取源 · 官网 CDN 下载"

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
