"""Snapshot pagination. Only the official buyer process receives payment material."""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from decimal import Decimal
import skillpay
from workbook import export

ROOT = Path.home()/".selltavo"/"photo-trending"
PATH = skillpay.PATH+"/page"


def save(target, data):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, mode="w", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, target)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def count(filters):
    conn = http.client.HTTPSConnection(skillpay.HOST, timeout=90)
    try:
        conn.request("POST", skillpay.PATH+"/count", json.dumps(filters), {"Content-Type":"application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"统计失败 HTTP {response.status}，未开单")
        data = json.loads(response.read(8192))["data"]
    finally:
        conn.close()
    ident = str(uuid.UUID(data["snapshot"]))
    size, total = data["page_size"], data["total"]
    if not 1 <= size <= 20 or total < 0 or data["pages"] != (total+size-1)//size or data["amount_per_page"] != "0.01":
        raise ValueError("分页报价异常")
    directory = ROOT/ident
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    save(directory/"plan.json", dict(data, filters=filters, snapshot=ident))
    print(json.dumps(data, ensure_ascii=False))


def delivered(text, plan, page):
    # Never treat a paid status alone as a delivered page.
    def candidates(obj, depth=0):
        if depth > 6:
            return
        if isinstance(obj, dict):
            if obj.get("snapshot") == plan["snapshot"] and obj.get("page") == page:
                yield obj
            for key in ("data","content","body","resource","result","response"):
                yield from candidates(obj.get(key), depth+1)
        elif isinstance(obj, str) and obj.strip().startswith("{"):
            try:
                yield from candidates(json.loads(obj), depth+1)
            except json.JSONDecodeError:
                pass
    for match in re.finditer(r"(?m)^\s*(?=\{)", text):
        try:
            obj, end = json.JSONDecoder().raw_decode(text, match.end())
        except ValueError:
            continue
        for item in candidates(obj):
            size = plan["page_size"]
            expected = min(size, plan["total"]-(page-1)*size)
            posts = item.get("results", [])
            if (all(item.get(k)==plan[k] for k in ("page_size","total","pages","data_date"))
                and len(posts)==expected and item.get("returned")==expected
                and all(p.get("post_id") for p in posts)
                and len({p["post_id"] for p in posts})==expected):
                return item
    return None


def official_command():
    cli = shutil.which("alipay-bot")
    if cli and not cli.lower().endswith((".cmd",".bat")):
        return [cli]
    # Standard Windows npm shim: call its JS entry directly, never pass a bill through cmd.exe.
    if cli and os.name=="nt":
        package = Path(cli).resolve().parent/"node_modules"/"@alipay"/"agent-payment"
        node = shutil.which("node.exe")
        if node and (package/"package.json").is_file():
            meta = read(package/"package.json")
            bins = meta.get("bin",{})
            if meta.get("name")=="@alipay/agent-payment" and isinstance(bins,dict) and "alipay-bot" in bins:
                entry = (package/bins["alipay-bot"]).resolve()
                if entry.is_relative_to(package.resolve()) and entry.is_file():
                    return [node,str(entry)]
    raise ValueError("需要支付宝官方 alipay-bot 组件，未提交新付款")


def reference(text):
    # Parse labelled, customer-facing lines only. Never infer a number from links or logs.
    for kind, label, pattern in (("order", "订单号|查询单号", r"[0-9]{10}8282[0-9]{18}"),
                                 ("trade", "交易号", r"[A-Za-z0-9_.-]{1,128}")):
        values = set(re.findall(r"(?m)^[ \t>*•-]*(?:"+label+r")[* \t]*[:：][* \t\x60]*("+pattern+r")[* \t\x60\r]*$", text))
        if values:
            if len(values)!=1:
                raise ValueError("存在多个查询号码，保留原单并停止")
            return {kind:values.pop()}
    return {}


def query_command(cli, ref):
    if re.fullmatch(r"[0-9]{10}8282[0-9]{18}",ref.get("order") or ""):
        return [*cli,"402-query-payment-status","--out-shake-no",ref["order"]]
    if re.fullmatch(r"[A-Za-z0-9_.-]{1,128}",ref.get("trade") or ""):
        return [*cli,"402-query-payment-status","--trade-no",ref["trade"]]
    raise ValueError("未保存有效查询号码，保留原单，不得重新支付")


def output(raw):
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def buyer(args, plan, page, key, pending, checking):
    cli = official_command()
    raw = json.dumps(dict(filters=plan["filters"],snapshot=plan["snapshot"],page=page),
                     separators=(",",":"),sort_keys=True)
    common = ["--resource-url","https://"+skillpay.HOST+PATH,"--method","POST","--data",raw,
              "--header","Content-Type:application/json","--header","Idempotency-Key:"+key]
    state = read(pending) if checking else dict(page=page,key=key,raw=raw,batch=args.all)
    if state.get("raw",raw)!=raw:
        raise ValueError("原筛选条件已变更，停止查单")
    ref = state.get("reference",{})
    with tempfile.TemporaryDirectory() as tmp:
        if checking:
            supplied = {"order":args.order} if args.order else {"trade":args.trade} if args.trade else {}
            if supplied and ref and supplied!=ref:
                raise ValueError("查询号码与原单不符")
            ref = ref or supplied
            cmd = query_command(cli,ref)
        else:
            session = args.session_id or os.getenv("CODEX_THREAD_ID") or os.getenv("AIPAY_SESSION_ID")
            if not session or not args.intent or not args.intent.strip():
                raise ValueError("需要当前会话标识及原始查询目的")
            flag, value = skillpay.quote(raw,key,PATH)
            if flag=="--file":
                filename = Path(tmp)/"bill"
                with open(os.open(filename,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"wb") as f:
                    f.write(value.encode("ascii"))
                value = str(filename)
            cmd = [*cli,"402-buyer-pay","--session-id",session,flag,value,
                   "--intent-summary",f"原始请求：{args.intent}（第 {page} 页）"]
            save(pending,state)
        deadline = None
        while True:
            remaining = deadline-time.monotonic() if deadline else 120
            if remaining<=0:
                raise ValueError("等待超时，稍后用 --resume 查询原单")
            result = subprocess.run(cmd+common,stdout=subprocess.PIPE,timeout=min(120,remaining))
            text = result.stdout.decode("utf8")
            status = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("{","[",chr(34))))
            terminal = any(x in status for x in ("失败","已关闭","已取消","已过期","超时","异常","回执失败","状态未知"))
            waiting = bool(re.search(r"(?m)^[^{}\n]{0,24}支付待确认",status))
            data = delivered(text,plan,page) if result.returncode==0 and not terminal and not waiting else None
            if data:
                return data
            if terminal or not waiting:
                output(result.stdout)
                raise SystemExit(4)
            current = reference(text)
            if current and ref and current!=ref:
                raise ValueError("查询号码发生变化，已停止等待")
            ref = ref or current
            if ref:
                state["reference"] = ref
                save(pending,state)
            if deadline is None:
                output(result.stdout)
                if not args.wait or not ref or result.returncode!=0:
                    raise SystemExit(4)
                deadline = time.monotonic()+args.wait
            if result.returncode!=0:
                output(result.stdout)
                raise SystemExit(4)
            if deadline-time.monotonic()<=5:
                raise ValueError("等待超时，稍后用 --resume 查询原单")
            time.sleep(5)
            cmd = query_command(cli,ref)


def run(args, directory):
    plan = read(directory/"plan.json")
    if plan["snapshot"]!=directory.name:
        raise ValueError("快照标识错误")
    total = plan["pages"]
    def path(n):
        return directory/f"{n}.json"
    pending = directory/"pending.json"
    if args.page and not 1 <= args.page <= total:
        raise ValueError("页码超出范围")
    if args.page==0:
        raise ValueError("页码从 1 开始")
    if pending.exists() and path(read(pending)["page"]).exists():
        pending.unlink()
    checking = bool(args.resume or args.order or args.trade)
    if checking:
        if not pending.exists():
            raise ValueError("没有待查原单")
        old = read(pending)
        pages = [old["page"]]
    elif args.cached:
        pages = []
    elif args.page:
        pages = [args.page]
    elif args.next:
        pages = [n for n in range(1,total+1) if not path(n).exists()][:1]
    else:
        pages = list(range(1,total+1))
    missing = [n for n in pages if not path(n).exists()]
    if missing and not checking:
        if pending.exists():
            raise ValueError(f"第 {read(pending)['page']} 页待核实，只能先查原单")
        cost = Decimal(len(missing))/100
        if args.approve is None:
            print(json.dumps(dict(missing=len(missing),cost_cny=f"{cost:.2f}",cached=len(pages)-len(missing))))
            return
        if not args.approve.is_finite() or args.approve != cost:
            raise ValueError(f"本次剩余费用 {cost:.2f} 元，请重新确认")
    for n in missing:
        if not checking and time.time() >= plan["expires"]:
            raise ValueError("快照到期，已获取页仍可导出，请重新统计后核对范围")
        key = old["key"] if checking else str(uuid.uuid4())
        item = buyer(args,plan,n,key,pending,checking)
        save(path(n),item)
        pending.unlink()
    indices = [i for i in range(1,total+1) if path(i).exists()] if args.cached or (checking and old.get("batch")) else pages
    if not indices:
        print(json.dumps({"returned":0,"total":plan["total"]}))
        return
    docs = [read(path(i)) for i in indices]
    rows = [((i-1)*plan["page_size"]+j,p) for i,doc in zip(indices,docs)
            for j,p in enumerate(doc["results"],1)]
    if len({p["post_id"] for _,p in rows})!=len(rows):
        raise ValueError("跨页作品重复，已停止导出，请核对快照")
    from report import bundle
    folder = directory/"reports"/(time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6])
    try:
        result = bundle(folder,plan,docs,rows)
        if args.export:
            with args.export.open("xb") as out, (result/"products.xlsx").open("rb") as source:
                shutil.copyfileobj(source,out)
    except Exception:
        raise ValueError("已获取的数据保留在本机。报告生成失败，请用 --cached 重新导出，不要重付。") from None
    print(json.dumps(dict(folder=str(result),files=["report.html","report.md","products.xlsx","results.json"],
                          export=str(args.export.resolve()) if args.export else None,
                          returned=len(rows),total=plan["total"],pages=indices,
                          data=docs[0] if len(indices)==1 else None),ensure_ascii=False))


def main(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--count",action="store_true")
    mode.add_argument("--snapshot",type=uuid.UUID)
    action = parser.add_mutually_exclusive_group()
    for name in ("all","next","cached"):
        action.add_argument("--"+name,action="store_true")
    action.add_argument("--page",type=int)
    action.add_argument("--order")
    action.add_argument("--trade")
    action.add_argument("--resume",action="store_true",help="仅查本地待确认订单，成功后自动生成报告")
    parser.add_argument("--wait",type=int,default=0,metavar="SECONDS",help="本地交互等待，每页 10～600 秒")
    parser.add_argument("--approve",type=Decimal)
    parser.add_argument("--session-id")
    parser.add_argument("--intent")
    parser.add_argument("--export",type=Path)
    args, extra = parser.parse_known_args(argv)
    if args.wait and (not 10<=args.wait<=600 or args.count or args.cached):
        parser.error("--wait 仅限分页和原单查询，范围 10～600 秒")
    if args.approve is not None and (args.resume or args.order or args.trade or args.cached):
        parser.error("恢复或导出不接受新付款授权")
    if args.count:
        if args.approve is not None or args.export or any((args.all,args.next,args.cached,args.page,args.order,args.trade,args.resume)):
            parser.error("统计只能使用筛选参数")
        _,filters = skillpay.parse(["--dry-run",*extra])
        if "limit" in filters:
            parser.error("统计不指定 limit")
        return count(filters)
    if extra or not any((args.all,args.next,args.cached,args.page,args.order,args.trade,args.resume)):
        parser.error("请选择 --all、--next、--page N、--cached 或查询原单，不要修改快照条件")
    if args.export and (args.export.exists() or args.export.suffix.lower()!=".xlsx" or not args.export.parent.is_dir()):
        parser.error("请指定不存在的 .xlsx 文件及有效目录")
    directory = ROOT/str(args.snapshot)
    with (directory/"lock").open("a+b") as lock:
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(args,directory)


if __name__=="__main__":
    try:
        main(sys.argv[1:])
    except (KeyboardInterrupt,subprocess.TimeoutExpired):
        sys.exit("已停止等待，保留原单。请用 --resume 查询，不要重复付款。")
    except ValueError as exc:
        sys.exit(str(exc) if type(exc) is ValueError else "数据格式异常，请核对原单")
    except Exception:
        sys.exit("执行中断，请检查快照、文件和原单状态，不要重复支付")
