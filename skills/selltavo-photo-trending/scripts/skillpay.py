"""SellTavo SkillPay buyer client, Python 3.10+."""
import argparse
import http.client
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

HOST = "369s5t7992.zicp.fun"
PATH = "/openapi/v1/skills/photo-trending"
URL = "https://" + HOST + PATH


def parse(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--pay", action="store_true")
    mode.add_argument("--order")
    mode.add_argument("--trade")
    parser.add_argument("--request-id", type=uuid.UUID)
    parser.add_argument("--session-id")
    parser.add_argument("--intent")
    parser.add_argument("--sort", choices=["potential", "daily_growth", "growth_rate", "views"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--min-views", type=int)
    parser.add_argument("--min-daily-growth", type=int)
    for name in ("min-price", "max-price", "min-commission", "min-growth-rate"):
        parser.add_argument("--" + name, type=float)
    args = parser.parse_args(argv)
    body = {k:v for k,v in vars(args).items() if v is not None and k.startswith(("min_", "max_", "sort", "limit"))}
    if args.demo and body:
        parser.error("固定示例不支持筛选")
    if not args.demo and not args.dry_run and (not args.request_id or args.request_id.version != 4):
        parser.error("请提供本次原始 UUID v4 请求号")
    if not 1 <= body.get("limit", 1) <= 100 or not 10000 <= body.get("min_views", 10000) < 2**63:
        parser.error("limit 应在 1～100 之间，min-views 至少 10000 且不超过有符号长整数上限")
    if not 0 <= body.get("min_daily_growth", 0) < 2**63:
        parser.error("日增筛选值无效")
    if any(isinstance(v, float) and (not math.isfinite(v) or v < 0) for v in body.values()):
        parser.error("筛选值必须是有限非负数")
    if body.get("min_commission", 0) > 100 or body.get("min_price", 0) > body.get("max_price", math.inf):
        parser.error("佣金率不得超过 100，最低价不得超过最高价")
    return args, {"market": "US", "min_views": 10000, "sort": "potential", **body}



def quote(raw, key, path=PATH):
    conn = http.client.HTTPSConnection(HOST, timeout=30)
    try:
        conn.request("POST", path, raw, {"Content-Type":"application/json","Idempotency-Key":key})
        response = conn.getresponse()
        if response.status != 402:
            raise ValueError("没有取得新账单，请先核查订单")
        bill = json.loads(response.read(8192))
        if bill.get("sandbox") is not False or bill.get("test"):
            raise ValueError("服务尚未提供明确的正式账单，已停止收银。")
        if bill.get("amount") != "0.01" or bill.get("currency") != "CNY":
            raise ValueError("报价不是 0.01 CNY，已停止。")
        links = response.headers.get_all("amtPaymentLink", [])
        if links:
            if len(links)!=1 or not links[0].strip():
                raise ValueError("支付链接异常")
            return "--amt-payment-link", links[0]
        headers = response.headers.get_all("Payment-Needed", [])
        if len(headers)!=1 or not re.fullmatch(r"[A-Za-z0-9+/_=-]{1,16384}", headers[0]):
            raise ValueError("缺少唯一的支付宝账单")
        return "--file", headers[0]
    finally:
        conn.close()


def main(argv):
    args, body = parse(argv)
    raw = json.dumps(body, separators=(",",":"), sort_keys=True)
    if args.demo:
        data = json.loads((Path(__file__).resolve().parents[1]/"references/demo.json").read_text(encoding="utf-8-sig"))
        print(json.dumps({"source":"demo","data":data["data"]}))
        return 0
    if args.dry_run:
        print(json.dumps({"request":body,"price":"0.01 CNY","resource":URL}))
        return 0
    cli = shutil.which("alipay-bot")
    if not cli:
        raise ValueError("缺少支付宝官方买家组件 @alipay/agent-payment，未请求账单。")
    if os.name=="nt" and cli.lower().endswith((".cmd",".bat")):
        raise ValueError("请使用官方原生 alipay-bot 可执行文件，避免通过批处理传递支付材料")
    key = str(args.request_id)
    common = ["--resource-url",URL,"--method","POST","--data",raw,
              "--header","Content-Type:application/json","--header","Idempotency-Key:"+key]
    if not args.pay:
        if args.order and re.fullmatch(r"[0-9]{10}8282[0-9]{18}",args.order):
            label = ["--out-shake-no",args.order]
        elif args.trade and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}",args.trade):
            label = ["--trade-no",args.trade]
        else:
            raise ValueError("需要原订单号或交易号，禁止重新支付")
        return subprocess.run([cli,"402-query-payment-status",*label,*common],timeout=120).returncode

    session = args.session_id or os.getenv("CODEX_THREAD_ID") or os.getenv("AIPAY_SESSION_ID")
    if not session or not args.intent or not args.intent.strip():
        raise ValueError("需要当前会话标识及查询目的")
    flag, value = quote(raw, key)
    with tempfile.TemporaryDirectory() as tmp:
        if flag=="--file":
            filename = Path(tmp)/"bill"
            with open(os.open(filename,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"wb") as f:
                f.write(value.encode("ascii"))
            value=str(filename)
        command = [cli,"402-buyer-pay","--session-id",session,flag,value,
                   "--intent-summary","原始请求："+args.intent,*common]
        return subprocess.run(command,timeout=120).returncode


if __name__=="__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ValueError as exc:
        print(str(exc) if type(exc) is ValueError else "账单格式异常",file=sys.stderr)
        sys.exit(3)
    except Exception:
        print("状态未确认，保留原单并先查单，不要重付。",file=sys.stderr)
        sys.exit(4)
