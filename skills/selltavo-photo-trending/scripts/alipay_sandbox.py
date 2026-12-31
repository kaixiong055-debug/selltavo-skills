"""Explicit one-cent sandbox checkout. Never sends a member key or uses production."""
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import search

HOST = "aicashier.dl.alipaydev.com"
PATH = "/openclawpay/agent/v1/pay"


def adapter():
    for base in (".agents", ".codex"):
        path = Path.home()/base/"skills/alipay-aipay/references/integration/machine-pay/sandbox/local_402_sandbox_pay.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("alipay_local_402", path)
            sdk = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(sdk)
            if sdk.PAY_ENDPOINT != "http://" + HOST + PATH or sdk.A2M_SANDBOX_SERVICE_ID != "api_mock_service_id":
                raise ValueError("Unexpected sandbox configuration")
            return sdk
    raise search.Failure(3, "未找到支付宝 alipay-aipay 沙箱联调脚本，请检查安装。")


def buyer():
    value = os.getenv("SELLTAVO_SANDBOX_BUYER_ID") or os.getenv("BUYER_2088", "")
    if not re.fullmatch(r"2088[0-9]{12}", value):
        raise search.Failure(3, "需要本机环境变量 SELLTAVO_SANDBOX_BUYER_ID（支付宝沙箱买家 userId），无需会员密钥。")
    return value


def cashier(payload):
    # Match the official test endpoint. No redirects, subprocess arguments or saved artifacts.
    conn = http.client.HTTPConnection(HOST, timeout=60)
    try:
        conn.request("POST", PATH, json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        data = json.loads(response.read(262144))
        if response.status != 200 or not data.get("payScheme"):
            raise ValueError("Cashier did not accept the request")
        return data
    finally:
        conn.close()


def run(argv):
    if argv == ["--check"]:
        adapter()
        buyer()
        return {"sandbox_adapter": True, "buyer_configured": True, "network": False}
    if not argv or argv[0] != "--confirm-sandbox-001":
        raise search.Failure(3, "仅在用户同意本次 0.01 元模拟支付后执行。")
    args, body = search.parse(["--payment", "--wallet-json", *argv[1:]])
    if not args.request_id or args.track_key:
        raise search.Failure(3, "必须使用本次 UUID v4 请求号，不支持会员密钥。")
    if "--wallet-json" in argv or "--payment" in argv:
        raise search.Failure(3, "请仅填写筛选条件和请求号。")
    sdk, uid = adapter(), buyer()
    stage = "获取报价"
    try:
        quote = search.request(body, args)
        if (quote.get("source"), quote.get("status"), quote.get("amount"), quote.get("currency")) != (
                "sandbox", 402, "0.01", "CNY") or not quote.get("Payment-Needed"):
            raise ValueError("Unexpected quote")
        bill = sdk.b64decode_json(quote["Payment-Needed"])
        sdk.validate_payment_needed_fields(bill)
        protocol = bill["protocol"]
        if protocol["amount"] != "0.01" or protocol["currency"] != "CNY" or bill.get("test"):
            raise ValueError("Unexpected bill")
        stage = "沙箱收银"
        result = cashier(sdk.build_cashier_payload(bill, uid, "-"))
        trade = sdk.trade_no_from_response(result)
        _, proof = sdk.build_payment_proof_header(uid, trade, None, "-")

        def validate(status, header, raw):
            ok, _ = sdk.validate_delivery_response(status, "Payment-Validation: " + (header or ""),
                                                   raw.decode("utf-8"), True)
            if not ok:
                raise ValueError("Invalid delivery")
            receipt = sdk.b64url_decode_json(header)
            if receipt.get("trade_no") != trade or receipt.get("resource_id") != protocol["resource_id"]:
                raise ValueError("Mismatched transaction")

        stage = "原单验付或交付校验"
        delivered = search.request(body, args, proof_value=proof, delivery=validate)
        return dict(delivered, amount="0.01", currency="CNY", sandbox_verified=True)
    except Exception:
        raise search.Failure(5, f"{stage}未通过。请核对原单 {args.request_id}，不要重复支付或另开订单。") from None


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1:])))
    except search.Failure as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(exc.status)
    except Exception:
        print("支付宝沙箱组件不可用，请核对本地版本。", file=sys.stderr)
        sys.exit(4)
