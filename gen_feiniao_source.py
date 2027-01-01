#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
为「飞鸟下载器」生成 AltStore/SideStore/BariStore 源，交付**非企业签**的 ipa。

抓包优先级
  1. 蓝奏云 zip（作者发布的 feiniao_zh_<版本>.zip）——无头 chromium 走三跳链路 + JS 挑战
  2. 兜底：官网 /qiye 的企业签包
两条路拿到 ipa 后都做同一件事：剥掉 _CodeSignature 与 embedded.mobileprovision，
重打包成干净的未签名 ipa，由 BariStore 安装时用你自己的证书重签。

为什么剥签名：
  蓝奏 zip 里的包是「个人开发签 + 4 台设备白名单 + get-task-allow」，官网 /qiye 是企业签
  （ProvisionsAllDevices、AppID 还写着 com.leko.xinyi）。两者离开重签都装不到你手机上，
  留着别人的证书/描述文件只会给重签添麻烦，所以统一剥干净。

用法：
  python3 gen_feiniao_source.py [--force] [--from official]
  --force          强制重建（忽略版本比对）
  --from official  跳过蓝奏，直接走官网兜底链路
"""

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone

import fetch_lanzou as lz

OWNER = "sxliang1982"
REPO = "feiniao-source"
SITE = "https://app.feiniaobt.com"
PAGE = f"{SITE}/qiye"
PLIST = f"{SITE}/files/ipa/iosapp.plist"
RAW = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/main/docs"
CDN = f"https://fastly.jsdelivr.net/gh/{OWNER}/{REPO}/docs"
IPA_PATH = "app/feiniao-unsigned.ipa"
TINT = "#22B8CF"
STATE = "state.json"
UA = lz.DESKTOP_UA


def fetch(url, method="GET", timeout=60):
    req = urllib.request.Request(url, method=method, headers={
        "User-Agent": UA, "Referer": SITE + "/", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.headers, (r.read() if method == "GET" else b"")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_official():
    out = {"source": "official"}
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


def strip_ipa(src_ipa, dst):
    """剥掉 _CodeSignature / embedded.mobileprovision 后重打包。"""
    meta = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "unpack")
        with zipfile.ZipFile(src_ipa) as z:
            z.extractall(work)
            names = z.namelist()
            info = next(n for n in names
                        if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n))
            icon = next((n for n in names if re.search(r"AppIcon60x60@2x\.png$", n)), None)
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
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        if os.path.exists(dst):
            os.remove(dst)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for arc, p in items:
                z.write(p, arc)

    d = plistlib.loads(meta_src)
    meta.update({
        "bundleId": d.get("CFBundleIdentifier"),
        "displayName": d.get("CFBundleDisplayName") or d.get("CFBundleName"),
        "version": d.get("CFBundleShortVersionString"),
        "build": str(d.get("CFBundleVersion")),
        "minOS": d.get("MinimumOSVersion"),
        "icon": icon_bytes,
        "stripped": removed,
        "size": os.path.getsize(dst),
    })
    return meta


def via_lanzou(ipa_out, workdir):
    """蓝奏：找分享页 → chromium 下 zip → 取里面的 ipa → 剥签名。"""
    html = lz.peek(f"{SITE}/ziqian")
    share = lz.find_share_url(html)
    name, ver = lz.find_zip_name(html)
    if not share:
        raise RuntimeError("/ziqian 页里没有蓝奏链接")
    if not name:
        name, ver = lz.find_zip_name(lz.peek(share))
    print(f"蓝奏分享页: {share} | 包名: {name}")

    zip_path = os.path.join(workdir, name or "feiniao.zip")
    got = lz.download_zip(share, zip_path, chromium_path=os.environ.get("CHROMIUM_PATH"))
    print(f"下载完成: {got} ({os.path.getsize(zip_path)} 字节)")

    with zipfile.ZipFile(zip_path) as z:
        ipas = [n for n in z.namelist() if n.lower().endswith(".ipa")]
        if not ipas:
            raise RuntimeError("zip 里没有 ipa")
        inner = os.path.join(workdir, "inner.ipa")
        with z.open(ipas[0]) as src, open(inner, "wb") as dst:
            shutil.copyfileobj(src, dst)
    print(f"zip 内: {ipas[0]} ({os.path.getsize(inner)} 字节)")

    meta = strip_ipa(inner, ipa_out)
    meta.update({
        "source": "lanzou",
        "zipName": got,
        "zipVersion": ver,
        "zipBytes": os.path.getsize(zip_path),
        "zipSha256": _sha256(zip_path),
        "srcBytes": os.path.getsize(inner),
        "pageDate": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "shareUrl": share,
    })
    return meta


def via_official(ipa_out):
    cur = probe_official()
    print("官网探测:", json.dumps({k: v for k, v in cur.items() if k != "srcUrl"},
                              ensure_ascii=False))
    with tempfile.TemporaryDirectory() as tmp:
        signed = os.path.join(tmp, "signed.ipa")
        req = urllib.request.Request(cur["srcUrl"],
                                     headers={"User-Agent": UA, "Referer": SITE + "/"})
        with urllib.request.urlopen(req, timeout=300) as r, open(signed, "wb") as f:
            shutil.copyfileobj(r, f)
        meta = strip_ipa(signed, ipa_out)
    meta.update(cur)
    return meta


def build_source(meta, images, ipa_url):
    dt = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    src_label = ("作者发布的蓝奏 zip（feiniao_zh 系列）" if meta.get("source") == "lanzou"
                 else "官网 /qiye 安装包")
    desc = (
        "【未签名 ipa · 源内直给】\n"
        f"版本 {meta['version']}（构建号 {meta['build']}），最低 iOS {meta['minOS']}。\n\n"
        f"· 包来自{src_label}，已移除 _CodeSignature 与 embedded.mobileprovision，"
        f"剥离签名 {meta['stripped']} 处，包内不含任何企业证书或他人描述文件。\n"
        "· 安装时由 BariStore 用你自己的证书重签，因此不存在「企业签掉签」的问题。\n"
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
                f"{round(meta['size'] / 1048576, 2)} MB，来源：{src_label}。"
            ),
            "downloadURL": ipa_url,
            "size": meta["size"],
            "minOSVersion": meta["minOS"],
        }],
    }
    return {
        "name": "飞鸟下载器 源",
        "identifier": "dev.feiniaobt.altstore.source",
        "subtitle": "未签名 ipa · 每日自动同步上游",
        "description": (
            "自动跟随上游发布（优先作者蓝奏 zip，失败回退官网），抓下来后剥离原签名，"
            "向客户端交付干净的未签名 ipa。"
        ),
        "iconURL": f"{images}/icon.png",
        "website": SITE,
        "tintColor": TINT,
        "featuredApps": [meta["bundleId"]],
        "apps": [app],
        "news": [{
            "title": "已同步新版本",
            "identifier": f"feiniao-{meta['version']}-{meta['build']}",
            "caption": f"v{meta['version']} · 未签名 · {src_label}",
            "date": dt,
            "tintColor": TINT,
            "notify": False,
        }],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--from", dest="src", choices=["auto", "official"], default="auto")
    ap.add_argument("--outdir", default="docs")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    ipa_out = os.path.join(args.outdir, IPA_PATH)

    meta = None
    if args.src == "auto":
        with tempfile.TemporaryDirectory() as wd:
            try:
                meta = via_lanzou(ipa_out, wd)
            except Exception as e:
                print(f"蓝奏线路失败（{type(e).__name__}: {e}），回退官网")
    if meta is None:
        meta = via_official(ipa_out)

    print("产物:", {k: v for k, v in meta.items() if k != "icon"})

    if meta.get("icon"):
        with open(os.path.join(args.outdir, "icon.png"), "wb") as f:
            f.write(meta["icon"])

    base = build_source(meta, RAW, f"{RAW}/{IPA_PATH}")
    cn = build_source(meta, CDN, f"{CDN}/{IPA_PATH}")
    cn["identifier"] = "dev.feiniaobt.altstore.source.cn"
    cn["name"] = "飞鸟下载器 源（国内镜像）"
    cn["subtitle"] = "jsDelivr 取源 · jsDelivr 下载未签名 ipa"

    for nm, data in (("source.json", base), ("source-cn.json", cn)):
        with open(os.path.join(args.outdir, nm), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("写入", os.path.join(args.outdir, nm))

    state = {k: meta.get(k) for k in (
        "source", "version", "build", "size", "stripped", "pageDate", "pageVersion",
        "zipName", "zipVersion", "zipBytes", "zipSha256", "shareUrl",
        "srcUrl", "srcBytes", "etag")}
    state["updatedAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
