"""下载 1kao 语料库全部正式音频，按章节/测试分组保存，并生成 Excel 可打开的清单。"""
from __future__ import annotations

import concurrent.futures
import csv
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from lxml import html

BASE = "http://www.1kao.com.cn/qr/3064/menu.asp"
ROOT = Path(__file__).resolve().parent
AUDIO_DIR = ROOT / "雅思王听力音频"
PDF_DIR = ROOT / "参考文本PDF"

CHAPTER_NAMES = {
    "chapter2.html": "Chapter 02 语料库拼写规范",
    "chapter3.html": "Chapter 03 特别名词语料库",
    "chapter4.html": "Chapter 04 形容词副词语料库",
    "chapter5.html": "Chapter 05 吞音连读混合训练",
    "chapter6.html": "Chapter 06 复数听写语料库",
    "chapter7.html": "Chapter 07 拼写语料库",
    "chapter8.html": "Chapter 08 生存语料库",
    "chapter9.html": "Chapter 09 动词语料库",
    "chapter10.html": "Chapter 10 流动性语料库",
    "j19_chapter11.html": "Chapter 11 综合测试（剑21版）",
    "chapter12.html": "Chapter 12 8分词汇",
}

INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def clean_part(s: str) -> str:
    s = INVALID.sub("_", s).strip().rstrip(".")
    return re.sub(r"\s+", " ", s) or "未命名"


def fetch(url: str, referer: str = BASE, binary: bool = False, retries: int = 4):
    for i in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                    "Referer": referer,
                },
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                length = r.headers.get("Content-Length")
            return (data, int(length) if length else len(data))
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(1.5 * (i + 1))


def strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def collect():
    raw, _ = fetch(BASE)
    menu_doc = html.fromstring(strip_comments(raw.decode("utf-8-sig")))
    links = menu_doc.xpath('//ul[@data-role="listview"]//a/@href')
    pdfs = []
    chapters = []
    for href in links:
        if href.startswith("viewer.html"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            f = q.get("file", [""])[0]
            if f.lower().endswith(".pdf"):
                pdfs.append(f)
        elif href in CHAPTER_NAMES:
            chapters.append(href)

    items = []
    for ch in chapters:
        page_url = urllib.parse.urljoin(BASE, ch)
        raw, _ = fetch(page_url, page_url)
        doc = html.fromstring(strip_comments(raw.decode("utf-8-sig")))
        folder = CHAPTER_NAMES[ch]
        seen_titles = {}
        for box in doc.xpath('//div[@data-role="collapsible"]'):
            audios = box.xpath(".//audio")
            if not audios:
                continue
            a = audios[0]
            src = a.get("data-src") or a.get("src") or ""
            if not src or ".mp3" not in src.lower():
                continue
            src_path = urllib.parse.unquote(urllib.parse.urlparse(src).path)
            m = re.search(r"srcs/[^/]+/[^/]+/(.+)$", src_path)
            rel_parts = m.group(1).split("/") if m else [src_path.split("/")[-1]]

            h3 = box.xpath(".//h3")
            title = clean_part(h3[0].text_content().strip()) if h3 else clean_part(Path(rel_parts[-1]).stem)
            rel_parts = [clean_part(p) for p in rel_parts]
            dest_rel = Path(folder).joinpath(*rel_parts)
            key = str(dest_rel).lower()
            seen_titles[key] = seen_titles.get(key, 0) + 1
            if seen_titles[key] > 1:
                dest_rel = dest_rel.with_name(f"{dest_rel.stem}_{seen_titles[key]}{dest_rel.suffix}")
            group = "/".join(rel_parts[:-1])
            items.append(
                {
                    "chapter": folder,
                    "group": group,
                    "title": title,
                    "src": src,
                    "url": urllib.parse.urljoin(page_url, urllib.parse.quote(src)),
                    "referer": page_url,
                    "path": dest_rel,
                }
            )
    return items, pdfs


def download_one(idx: int, item: dict):
    dest = AUDIO_DIR / item["path"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    last_err = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(
                item["url"],
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                    "Referer": item["referer"],
                },
            )
            with urllib.request.urlopen(req, timeout=90) as r:
                expected = int(r.headers.get("Content-Length") or 0)
                if dest.exists() and expected and dest.stat().st_size == expected:
                    return idx, True, dest.stat().st_size, "已存在跳过"
                if dest.exists() and not expected and dest.stat().st_size > 10240:
                    return idx, True, dest.stat().st_size, "已存在跳过"
                with open(part, "wb") as f:
                    while True:
                        chunk = r.read(1024 * 256)
                        if not chunk:
                            break
                        f.write(chunk)
            size = part.stat().st_size
            if expected and size != expected:
                raise IOError(f"大小不符 {size} != {expected}")
            if size < 1000:
                raise IOError("文件过小，可能不是有效音频")
            os.replace(part, dest)
            return idx, True, size, "下载成功"
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    return idx, False, 0, str(last_err)


def main():
    print("解析目录...", flush=True)
    items, pdfs = collect()
    print(f"共 {len(items)} 个正式音频，{len(pdfs)} 个参考 PDF", flush=True)
    total_size = 0
    failures = []
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(download_one, i, it) for i, it in enumerate(items)]
        for fut in concurrent.futures.as_completed(futs):
            idx, ok, size, msg = fut.result()
            done += 1
            total_size += size
            if not ok:
                failures.append((items[idx]["url"], msg))
                print(f"[{done}/{len(items)}] 失败 {items[idx]['path']} -> {msg}", flush=True)
            elif done % 10 == 0 or done == len(items):
                print(f"[{done}/{len(items)}] 已下载 {total_size/1024/1024:.1f} MB", flush=True)

    PDF_DIR.mkdir(parents=True, exist_ok=True)
    for p in pdfs:
        dest = PDF_DIR / clean_part(Path(urllib.parse.unquote(p)).name)
        try:
            data, _ = fetch(urllib.parse.urljoin(BASE, urllib.parse.quote(p)))
            dest.write_bytes(data)
        except Exception as e:
            print(f"PDF 下载失败 {p}: {e}", flush=True)

    with open(ROOT / "音频清单.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["序号", "章节", "分组", "音频标题", "相对路径", "大小(MB)", "来源网址"])
        for i, it in enumerate(items, 1):
            dest = AUDIO_DIR / it["path"]
            size_mb = round(dest.stat().st_size / 1024 / 1024, 2) if dest.exists() else 0
            w.writerow([i, it["chapter"], it["group"], it["title"], str(Path("雅思王听力音频") / it["path"]), size_mb, it["url"]])

    print(f"完成：{len(items) - len(failures)}/{len(items)}，总大小 {total_size/1024/1024:.1f} MB，失败 {len(failures)}", flush=True)
    if failures:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
