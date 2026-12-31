"""SellTavo HTTPS Skill client. Standard library, Python 3.10+."""
import argparse
import base64
import re
import uuid
import http.client
import json
import math
import os
from pathlib import Path
import sys


class Failure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def parse(argv):
    parser = argparse.ArgumentParser(description="查询美区 TikTok 带货图文")
    modes = parser.add_mutually_exclusive_group()
    for flag in ("demo", "dry-run", "proof-stdin", "check-key", "credits", "payment"):
        modes.add_argument("--" + flag, action="store_true")
    parser.add_argument("--track-key", action="store_true", help="原版官网沙箱使用会员密钥记录调用")
    parser.add_argument("--sort", choices=["potential", "daily_growth", "growth_rate", "views"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--min-views", type=int)
    parser.add_argument("--min-daily-growth", type=int)
    for name in ("min-price", "max-price", "min-commission", "min-growth-rate"):
        parser.add_argument("--" + name, type=float)
    parser.add_argument("--request-id", type=uuid.UUID)
    parser.add_argument("--wallet-json", action="store_true", help="仅用于可信沙箱支付适配器")
    args = parser.parse_args(argv)
    if args.track_key and not (args.payment or args.proof_stdin):
        parser.error("--track-key 仅支持原版官网 --payment 或 --proof-stdin")
    if args.proof_stdin and not args.request_id:
        parser.error("提交验付必须复用首次请求的 --request-id")
    if args.request_id and args.request_id.version != 4:
        parser.error("--request-id 必须是 UUID v4")
    if args.wallet_json and (args.credits or args.proof_stdin or args.check_key):
        parser.error("仅独立支付报价可以输出钱包数据")
    body = {k: v for k, v in vars(args).items() if v is not None and k not in ("demo", "dry_run", "proof_stdin", "check_key", "credits", "payment", "track_key", "request_id", "wallet_json")}
    if args.check_key and (body or args.request_id or args.wallet_json):
        parser.error("密钥检查不接收订单或筛选参数")
    if args.demo and body:
        parser.error("固定示例不支持筛选")
    if not 1 <= body.get("limit", 1) <= 100 or not 10000 <= body.get("min_views", 10000) < 2**63:
        parser.error("limit 应在 1～100 之间，min-views 至少 10000 且不超过有符号长整数上限")
    if not 0 <= body.get("min_daily_growth", 0) < 2**63:
        parser.error("日增筛选值无效")
    if any(isinstance(v, float) and (not math.isfinite(v) or v < 0) for v in body.values()):
        parser.error("筛选值必须是有限非负数")
    if body.get("min_commission", 0) > 100 or body.get("min_price", 0) > body.get("max_price", math.inf):
        parser.error("佣金率不得超过 100，最低价不得超过最高价")
    return args, {"market": "US", "min_views": 10000, "sort": "potential", **body}


def check_code(code):
    if code == 200:
        return
    errors = {
        400: "请求条件或请求编号无效。",
        401: "密钥不可用，请在会员控制台检查有效期、账号状态或更换密钥。",
        402: "支付宝未通过验付，已停止。请勿重复支付。",
        403: "密钥已暂停或技能未开放，请检查后台状态。",
        429: "密钥达到调用限额，请稍后使用原请求编号重试。",
        404: "未找到接口，请检查 SellTavo 公网接口地址。",
        409: "订单与查询不匹配，请核对原请求，不要重新付款。",
        410: "订单已过期。如已支付，请先核对订单。",
        503: "沙箱未配置或暂不可用。已付款应使用原请求编号和原凭证重试。",
    }
    raise Failure(5 if code == 402 else 4, errors.get(code, "服务调用失败，已停止。"))


def auth_headers(required=False):
    key = os.getenv("SELLTAVO_API_KEY")
    if key is None and not required:
        return {}
    if not key or not re.fullmatch(r"(?:st|pk)_[A-Za-z0-9_-]{43}", key):
        raise Failure(3, "请在本机配置有效的 SELLTAVO_API_KEY。勿在聊天中发送密钥。")
    return {"Authorization": "Bearer " + key}


def check_key():
    headers = auth_headers(required=True)
    conn = http.client.HTTPSConnection("369s5t7992.zicp.fun", timeout=10)
    try:
        conn.request("GET", "/openapi/v1/skills", headers=headers)
        response = conn.getresponse()
        check_code(response.status)
        skills = json.loads(response.read(65536))["skills"]
        enabled = any(s["code"] == "selltavo-photo-trending" for s in skills)
        return {"source": "local", "authenticated": True, "photo_trending_enabled": enabled}
    finally:
        conn.close()


def request(body, args, *, proof_value=None, delivery=None):
    request_id = str(args.request_id or uuid.uuid4())
    headers = {"Content-Type": "application/json", "Idempotency-Key": request_id}
    if args.track_key:
        headers.update(auth_headers(required=True))
        if not headers["Authorization"].startswith("Bearer st_"):
            raise Failure(3, "此选项仅接受原版官网签发的密钥。")
    elif args.credits:
        headers.update(auth_headers(required=True))
        if not headers["Authorization"].startswith("Bearer pk_"):
            raise Failure(3, "积分查询需要新会员中心签发的用户密钥。旧密钥只支持兼容检查。")
    if proof_value is not None:
        headers["Payment-Proof"] = proof_value
    if args.proof_stdin:
        if sys.stdin.isatty():
            raise Failure(3, "仅允许由可信支付适配器使用标准输入传递凭证。")
        proof = sys.stdin.buffer.read(8193).strip()
        if not proof or len(proof)>8192 or not all(33 <= c <= 126 for c in proof):
            raise Failure(3, "支付凭证格式无效。")
        headers["Payment-Proof"] = proof.decode("ascii")
    conn = http.client.HTTPSConnection("369s5t7992.zicp.fun", timeout=30)
    try:
        conn.request("POST", "/openapi/v1/skills/photo-trending", json.dumps(body), headers)
        response = conn.getresponse()
        if args.credits and response.status == 402:
            raise Failure(4, "积分不足或积分路径未启用，已停止。不会自动转为支付。")
        if response.status == 402 and not args.proof_stdin and proof_value is None:
            challenge = response.getheader("Payment-Needed")
            bill = json.loads(response.read(8192))
            try:
                raw = base64.b64decode(challenge + "=" * (-len(challenge) % 4), altchars=b"-_", validate=True)
                protocol = json.loads(raw)["protocol"]
                amount = bill["amount"]
                cap = bill["max_results"]
                valid = (bill.get("sandbox") is True and bill["currency"] == protocol["currency"] == "CNY"
                         and type(cap) is int and 1 <= cap <= 100
                         and re.fullmatch(r"(?:0|[1-9][0-9]{0,7})\.[0-9]{2}", amount) and amount != "0.00"
                         and protocol["amount"] == amount and bill["out_trade_no"] == protocol["out_trade_no"])
            except (KeyError, TypeError, ValueError):
                valid = False
            if not valid:
                raise Failure(5, "未识别的支付请求，已停止。")
            action = {"source": "sandbox", "status": 402, "request_id": request_id,
                      "amount": amount, "max_results": min(body.get("limit", cap), cap), "currency": "CNY", "paid": False}
            if args.wallet_json and not json.loads(raw).get("test"):
                action["Payment-Needed"] = challenge
            if json.loads(raw).get("test"):
                action["source"] = "test"
            return action
        check_code(response.status)
        raw_body = response.read(4 * 1024 * 1024)
        if delivery is not None:
            delivery(response.status, response.getheader("Payment-Validation"), raw_body)
        return {"source": "credits" if args.credits else "sandbox", "request_id": request_id,
                "data": decode(json.loads(raw_body), body)}
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, EOFError):
        raise Failure(4, "状态未确认。仅用相同参数、原资金来源和原请求号重查 " + request_id) from None
    except Failure as exc:
        raise Failure(exc.status, str(exc) + " 请求号 " + request_id) from None
    finally:
        conn.close()


def decode(payload, body):
    check_code(payload.get("code"))
    data = payload["data"]
    rows = data["results"]
    if not (data["market"] == "US" and data["sort"] == body["sort"] and isinstance(rows, list)
            and len(rows) == int(data["returned"]) <= body.get("limit", 100) and int(data["total"]) >= len(rows)):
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
    if args.check_key:
        return check_key()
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
        print("公网连接失败或响应格式无效，请检查后端运行状态。", file=sys.stderr)
        sys.exit(4)
