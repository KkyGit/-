#!/usr/bin/env python3
"""从《网络部设备信息登记.xlsx》提取初始化数据到 data/seed.json"""
import json
import datetime
from pathlib import Path
import openpyxl

BASE = Path(__file__).resolve().parent
SOURCE = BASE.parent.parent / "网络部设备信息登记.xlsx"
OUTPUT = BASE / "data" / "seed.json"


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, datetime.datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, datetime.date):
        return v.isoformat()
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def row_values(ws, row, cols):
    return [fmt(ws.cell(row, c).value) for c in cols]


def extract(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    devices = []
    ws = wb["账号清单 "]
    for r in range(4, ws.max_row + 1):
        v = row_values(ws, r, range(4, 16))
        if not any(v):
            continue
        devices.append({
            "device_no": v[0], "operator": v[1],
            "slot1_number": v[2], "slot1_carrier": v[3], "slot1_douyin_uid": v[4],
            "slot1_bind_number": v[5], "slot1_status": v[6],
            "slot2_number": v[7], "slot2_carrier": v[8], "slot2_douyin_uid": v[9],
            "slot2_bind_number": v[10], "slot2_status": v[11],
        })

    sims = []
    ws = wb["手机卡"]
    for r in range(4, ws.max_row + 1):
        v = row_values(ws, r, range(6, 15))
        if not any(v):
            continue
        sims.append({
            "card_no": v[0], "name": v[1], "phone": v[2], "card_type": v[3],
            "usage_status": v[4], "douyin_status": v[5], "bound_apps": v[6],
            "remark": " ".join(v[7].split()), "carrier": v[8],
        })

    wechats = []
    ws = wb["微信号"]
    for r in range(4, ws.max_row + 1):
        v = row_values(ws, r, range(6, 12))
        if not any(v):
            continue
        wechats.append({
            "operator": v[0], "nickname": v[1], "wechat_id": v[2],
            "password": v[3], "bind_phone": v[4], "real_name": v[5],
        })

    notes = []
    ws = wb["备注"]
    for r in range(2, ws.max_row + 1):
        v = row_values(ws, r, range(2, 15))
        if not any(v):
            continue
        notes.append({
            "note_date": v[0], "content": v[1], "name": v[5], "phone": v[6],
            "card_type": v[7], "usage_status": v[8], "douyin_status": v[9],
            "bound_apps": v[10], "remark": v[11], "carrier": v[12],
        })

    cancelled = []
    ws = wb["注销卡"]
    for r in range(1, ws.max_row + 1):
        for c in range(1, ws.max_column + 1):
            v = fmt(ws.cell(r, c).value)
            if v:
                cancelled.append(v)

    options = {}
    ws = wb["下拉菜单"]
    for c, key in [(2, "负责人"), (3, "运营人"), (4, "主副卡"), (5, "使用状态")]:
        vals = []
        for r in range(3, ws.max_row + 1):
            v = fmt(ws.cell(r, c).value)
            if v and v not in vals:
                vals.append(v)
        options[key] = vals

    def uniq(seq, defaults=()):
        out = list(defaults)
        for v in seq:
            if v and v not in out:
                out.append(v)
        return out

    options["账号状态"] = uniq(
        [d["slot1_status"] for d in devices] + [d["slot2_status"] for d in devices],
        ["正常", "禁言", "禁言三年", "封禁", "无号", "注销中", "无", "待核查"],
    )
    options["抖音状态"] = uniq(
        [s["douyin_status"] for s in sims], ["正常", "禁言", "封禁", "无", "扫人脸"]
    )
    options["运营商"] = uniq(
        [d["slot1_carrier"] for d in devices] + [d["slot2_carrier"] for d in devices] +
        [s["carrier"] for s in sims], ["联通", "移动", "电信", "无卡"]
    )
    options["绑定APP"] = uniq([s["bound_apps"] for s in sims], ["抖音", "小红书", "抖音 小红书"])
    options["运营人"] = uniq(
        [d["operator"] for d in devices] + [w["operator"] for w in wechats] +
        [s["name"] for s in sims[:40]], options["运营人"]
    )
    options["负责人"] = uniq(options["负责人"] + options["运营人"])
    return {"devices": devices, "sims": sims, "wechats": wechats,
            "notes": notes, "cancelled": cancelled, "options": options}


if __name__ == "__main__":
    data = extract(SOURCE)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print({k: len(v) for k, v in data.items()})
