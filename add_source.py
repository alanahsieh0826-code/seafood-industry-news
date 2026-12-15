#!/usr/bin/env python3
"""新增來源：python add_source.py <網址> <名稱> <topic> [--tags 水產,食安] [--priority] [--lang ja] [--type auto]
topic: production 生產端 / processing 加工端 / sales 銷售端 / edu 食育培訓
"""
import argparse, json, os, re

f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.json")
ap = argparse.ArgumentParser()
ap.add_argument("url"); ap.add_argument("name")
ap.add_argument("topic", choices=["production", "processing", "sales", "edu"])
ap.add_argument("--tags", default=""); ap.add_argument("--lang", default="zh")
ap.add_argument("--type", default="auto"); ap.add_argument("--priority", action="store_true")
a = ap.parse_args()
cfg = json.load(open(f, encoding="utf-8"))
sid = re.sub(r"\W+", "-", re.sub(r"^https?://(www\.)?", "", a.url)).strip("-")[:30]
if any(s["id"] == sid or s["url"] == a.url for s in cfg["sources"]):
    raise SystemExit("來源已存在")
s = {"id": sid, "name": a.name, "url": a.url, "topic": a.topic, "tags": [t for t in a.tags.split(",") if t],
     "lang": a.lang}
if a.priority: s["priority"] = True
if a.type != "auto": s["type"] = a.type
cfg["sources"].append(s)
json.dump(cfg, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("已新增", s, "\n請執行 python fetch.py 更新")
