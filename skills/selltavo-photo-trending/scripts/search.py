"""SellTavo local-only Skill client. Standard library, Python 3.10+."""
import argparse
import uuid
import http.client
import json
import math
from pathlib import Path
import sys


class Failure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def parse(argv):
    parser = argparse.ArgumentParser(description="查询美区 TikTok 带货图文")
    modes = parser.add_mutually_exclusive_group()
    for flag in ("demo", "dry-run", "proof-stdin"):
        modes.add_argument("--" + flag, action="store_true")
    parser.add_argument("--sort", choices=["potential", "daily_growth", "growth_rate", "views"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--min-views", type=int)
    parser.add_argument("--min-daily-growth", type=int)
    for name in ("min-price", "max-price", "min-commission", "min-growth-rate"):
        parser.add_argument("--" + name, type=float)
    parser.add_argument("--request-id", type=uuid.UUID)
    parser.add_argument("--wallet-json", action="store_true", help="仅用于可信沙箱支付适配器")
    args = parser.parse_args(argv)
    if args.proof_stdin and not args.request_id:
        parser.error("提交验付必须复用首次请求的 --request-id")
    if args.request_id and args.request_id.version != 4:
        parser.error("--request-id 必须是 UUID v4")
    body = {k: v for k, v in vars(args).items() if v is not None and k not in ("demo", "dry_run", "proof_stdin", "request_id", "wallet_json")}
    if args.demo and body:
        parser.error("固定示例不支持筛选")
    if not 1 <= body.get("limit", 20) <= 20 or not 10000 <= body.get("min_views", 10000) < 2**63:
        parser.error("limit 应在 1～20 之间，min-views 至少 10000 且不超过有符号长整数上限")
    if not 0 <= body.get("min_daily_growth", 0) < 2**63:
        parser.error("日增筛选值无效")
    if any(isinstance(v, float) and (not math.isfinite(v) or v < 0) for v in body.values()):
        parser.error("筛选值必须是有限非负数")
    if body.get("min_commission", 0) > 100 or body.get("min_price", 0) > body.get("max_price", math.inf):
        parser.error("佣金率不得超过 100，最低价不得超过最高价")
    return args, {"market": "US", "limit": 20, "min_views": 10000, "sort": "potential", **body}


def check_code(code):
    if code == 200:
        return
    errors = {
        400: "请求条件或请求编号无效。",
        401: "当前地址要求登录，请检查是否部署了沙箱收费接口。",
        402: "支付宝未通过验付，已停止。请勿重复支付。",
        404: "未找到接口，请确认 9091 已加载最新 dev 后端。",
        409: "订单与查询不匹配，请核对原请求，不要重新付款。",
        410: "订单已过期。如已支付，请先核对订单。",
        503: "沙箱未配置或暂不可用。已付款应使用原请求编号和原凭证重试。",
    }
    raise Failure(5 if code == 402 else 4, errors.get(code, "服务调用失败，已停止。"))


def request(body, args):
    request_id = str(args.request_id or uuid.uuid4())
    headers = {"Content-Type": "application/json", "Idempotency-Key": request_id}
    if args.proof_stdin:
        if sys.stdin.isatty():
            raise Failure(3, "仅允许由可信支付适配器使用标准输入传递凭证。")
        proof = sys.stdin.buffer.read(8193).strip()
        if not proof or len(proof)>8192 or not all(33 <= c <= 126 for c in proof):
            raise Failure(3, "支付凭证格式无效。")
        headers["Payment-Proof"] = proof.decode("ascii")
    conn = http.client.HTTPConnection("127.0.0.1", 9091, timeout=30)
    try:
        conn.request("POST", "/openapi/v1/skills/photo-trending", json.dumps(body), headers)
        response = conn.getresponse()
        if response.status == 402 and not args.proof_stdin:
            challenge = response.getheader("Payment-Needed")
            bill = json.loads(response.read(8192))
            if not challenge or bill.get("sandbox") is not True or bill.get("amount") != "0.10" or bill.get("currency") != "CNY":
                raise Failure(5, "未识别的支付请求，已停止。")
            action = {"source": "sandbox", "status": 402, "request_id": request_id,
                      "amount": "0.10", "currency": "CNY", "paid": False}
            if args.wallet_json:
                action["Payment-Needed"] = challenge
            return action
        check_code(response.status)
        return {"source": "sandbox", "request_id": request_id,
                "data": decode(json.loads(response.read(4 * 1024 * 1024)), body)}
    finally:
        conn.close()


def decode(payload, body):
    check_code(payload.get("code"))
    data = payload["data"]
    rows = data["results"]
    if not (data["market"] == "US" and data["sort"] == body["sort"] and isinstance(rows, list)
            and len(rows) == int(data["returned"]) <= body["limit"] and int(data["total"]) >= len(rows)):
        raise Failure(4, "查询结果与请求条件不一致。")
    seen = set()
    for row in rows:
        post = str(row["post_id"])
        expected = "https://www.tiktok.com/@" + row["creator"] + "/photo/" + post
        if not post.isdigit() or post in seen or row["original_url"] != expected or not row["products"]:
            raise Failure(4, "作品编号、原帖或商品关联无效。")
        seen.add(post)
    return data


def main(argv):
    args, body = parse(argv)
    if args.dry_run:
        return {"source": "dry-run", "request": body}
    if args.demo:
        fixture = Path(__file__).resolve().parents[1] / "references" / "demo.json"
        payload = json.loads(fixture.read_text(encoding="utf-8-sig"))
    else:
        return request(body, args)
    return {"source": "demo", "data": decode(payload, body)}


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        result = main(sys.argv[1:])
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode())
        if result.get("status") == 402:
            sys.exit(5)
    except Failure as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(exc.status)
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, EOFError):
        print("本地连接失败或响应格式无效，请检查后端运行状态。", file=sys.stderr)
        sys.exit(4)

