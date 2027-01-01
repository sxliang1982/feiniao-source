#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
廉价预检：只发两次普通 GET，判断要不要动用 chromium。

信号：
  1. /ziqian 页里的蓝奏链接 + 分享页标题里的 feiniao_zh_<版本>.zip
  2. /qiye 页的「版本：x.y」
只要 zip 版本号变了（或本地没包），就让流程继续；否则直接结束，不启动浏览器。
输出 GITHUB_OUTPUT: changed=true/false，另附 share_url / zip_name / zip_version。
"""

import json
import os
import re
import sys

import fetch_lanzou as lz

SITE = "https://app.feiniaobt.com"
STATE = "state.json"
IPA = os.path.join("docs", "app", "feiniao-unsigned.ipa")


def page_version():
    try:
        html = lz.peek(f"{SITE}/qiye")
    except Exception:
        return None
    txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    m = re.search(r"版本\s*[：:]\s*([0-9]+(?:\.[0-9]+)+)", txt)
    return m.group(1) if m else None


def main():
    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    info = {"share_url": "", "zip_name": "", "zip_version": "", "page_version": ""}

    try:
        html = lz.peek(f"{SITE}/ziqian")
        info["share_url"] = lz.find_share_url(html) or ""
        name, ver = lz.find_zip_name(html)
        if not name and info["share_url"]:
            # 分享链接页标题里才是准确的 zip 名
            name, ver = lz.find_zip_name(lz.peek(info["share_url"]))
        info["zip_name"], info["zip_version"] = name or "", ver or ""
    except Exception as e:
        print(f"探 /ziqian 失败: {type(e).__name__}: {e}")

    info["page_version"] = page_version() or ""

    # 用「当前能看到的最新版本号」和已交付的版本号比，而不是比 zip 文件名：
    # 蓝奏线路在 CI 里失败时会退到官网，state.json 里 zipVersion 一直是空，
    # 用文件名比会导致每次都判「有更新」并反复提交。
    new_ver = info["zip_version"] or info["page_version"]
    delivered = (state.get("version") or "").strip()
    reasons = []
    if not os.path.exists(IPA):
        reasons.append("本地没有包")
    elif new_ver and new_ver != delivered:
        reasons.append(f"上游版本 {delivered or '-'} → {new_ver}")

    changed = bool(reasons)
    print(json.dumps({**info, "changed": changed, "reasons": reasons},
                     ensure_ascii=False, indent=2))

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"changed={'true' if changed else 'false'}\n")
            for k, v in info.items():
                f.write(f"{k.replace('_', '_')}={v or ''}\n")

    return 0          # 永远成功，用 GITHUB_OUTPUT 的 changed 传信号


if __name__ == "__main__":
    sys.exit(main())
