"""Generate local reports without fetching media or payment data."""
import json,re
from datetime import datetime,timezone,timedelta
from pathlib import Path
from html import escape as e
from workbook import export


def v(x,s=""):
    if x is None or x=="": return "—"
    if isinstance(x,float): x=f"{x:,.2f}".rstrip("0").rstrip(".")
    elif isinstance(x,int): x=f"{x:,}"
    return str(x)+s


def url(x):
    return x if x and re.fullmatch(r'https://[a-zA-Z0-9.-]+/[^\s<>\\"]*',x) else ""


def link(x,label):
    return f'<a target="_blank" rel="noreferrer" href="{e(url(x))}">{e(label)} ↗</a>' if url(x) else e(label)


def pic(x,label):
    if not url(x): return "<small>暂无图片</small>"
    return f'<button class="pic"><img loading="lazy" referrerpolicy="no-referrer" src="{e(x)}" alt="{label}"></button>'


def chart(pts):
    if not pts: return "<small>暂无历史快照</small>"
    y=[x["views"] for x in pts]
    dates=[datetime.fromisoformat(x["date"]).toordinal() for x in pts]
    parts=['<svg viewBox="0 0 300 78"><path d="M10 12H290 M10 39H290 M10 66H290" stroke="#dbe4ed" stroke-dasharray="3 4"/>']
    for i,t in enumerate(pts):
        a=10+280*(dates[i]-dates[0])/max(1,dates[-1]-dates[0])
        b=66-54*(y[i]-min(y))/max(1,max(y)-min(y))
        if i and dates[i]-dates[i-1]==1:
            parts.append(f'<path d="M{x} {z}L{a} {b}" stroke="#00886b" stroke-width="3"/>')
        parts.append(f'<circle cx="{a}" cy="{b}" r="4" fill="#00886b"><title>{e(t["date"])} · {v(y[i])}</title></circle>')
        x,z=a,b
    return "".join(parts)+'</svg><div class="points">'+''.join(f'<div>{e(t["date"])}<b>{v(t["views"])}</b> 日增 {v(t.get("daily_growth"))}</div>' for t in pts)+'</div>'


def bundle(folder,plan,pages,rows):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=False,mode=0o700)
    posts=[p for _,p in rows]
    products=[g for p in posts for g in p["products"]]
    def extreme(items,key,fn=max):
        return fn((p[key] for p in items if p.get(key) is not None),default=None)
    summary=[("匹配图文",plan["total"]),("本次分析",len(posts)),("去重商品",len({g["pid"] for g in products if g.get("pid")})),
             ("最高日增",extreme(posts,"daily_growth")),("最高已知佣金",v(extreme(products,"commission_rate"),"%")),
             ("最低粉丝",extreme(posts,"followers",min))]
    date=plan.get("data_date") or "—"
    md=["# SellTavo · 美区带货图文  /  "+e(date),""," · ".join(k+" "+v(n) for k,n in summary),""]
    head=Path(__file__).with_name("report.html").read_text(encoding="utf8")
    parts=[head.replace("{{date}}",e(date)).replace("{{sort}}",e(plan.get("sort") or "—")),
           ''.join(f'<section>{k}<strong>{e(v(n))}</strong></section>' for k,n in summary),'</div></header>']
    quality=[]
    for key,name in [("starting_price","起售价"),("commission_rate","佣金"),("category","分类")]:
        n=sum(any(g.get(key) not in (None,"") for g in p["products"]) for p in posts)
        quality.append(f"{name} {n}/{len(posts)}")
    parts.append('<main><div class="bar"><input type="search" placeholder="搜索达人、商品、PID 或文案"><select id="sort"><option>原榜顺序</option><option>日增优先</option><option>佣金优先</option><option>低粉优先</option></select><label><input id="known" type="checkbox"> 仅有佣金</label><small id="count"></small></div><p>按作品统计资料覆盖　'+"　 · 　".join(quality)+'</p><div id="cards">')
    md+=["按作品统计资料覆盖　"+" · ".join(quality),""]
    def clean(x):
        return re.sub(r'([\\\x60*_\[\]#!|])',r'\\\1',e(v(x))).replace("\n"," ").replace("\r"," ")
    def ref(label,x):
        return f'[{label}](<{url(x)}>)' if url(x) else ""
    related={}
    for rank,p in rows:
        for g in p["products"]:
            if g.get("pid"): related.setdefault(g["pid"],[]).append((rank,p))
    for rank,p in rows:
        goods=p["products"]
        rate=extreme(goods,"commission_rate")
        creator="@"+str(p.get("creator") or "—")
        name=next((g["name"] for g in goods if g.get("name")),creator)
        ratio=p["views"]/p["followers"] if p.get("followers") and p.get("views") is not None else None
        posted=datetime.fromtimestamp(p["posted_at"]/1000,timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M") if p.get("posted_at") else "—"
        metrics=[("累计播放",v(p.get("views"))),("日增播放",v(p.get("daily_growth"))),("增长率",v(p.get("growth_rate"),"%")),
                 ("点赞",v(p.get("likes"))),("粉丝",v(p.get("followers"))),("播放 / 粉丝",v(ratio,"×")),("潜力评分",v(p.get("potential_score"))),("图片数",v(p.get("image_count")))]
        reasons=" · ".join(p.get("reasons") or []) or "—"
        md += [f'## {rank:02} · {clean(name)}',clean(creator)+" · "+posted+" 北京时间　"+ref("达人",p.get("creator_url"))+" "+ref("原帖",p.get("original_url"))+" "+ref("封面",p.get("cover")),"",
               " · ".join(k+" "+n for k,n in metrics),"",clean(reasons),"",clean(p.get("caption")),"",
               " ".join(ref(f"图{i}",x) for i,x in enumerate(p.get("images",[]),1)),"",
               "|日期|播放|日增|","|---|---:|---:|"]
        md += [f'|{clean(t["date"])}|{v(t["views"])}|{v(t.get("daily_growth"))}|' for t in p.get("growth_history",[])]
        def attr(n): return "" if n is None else str(float(n))
        parts.append(f'<article data-rank="{rank}" data-growth="{attr(p.get("daily_growth"))}" data-rate="{attr(rate)}" data-fans="{attr(p.get("followers"))}"><div class="grid"><div class="media"><div class="cover"><span>#{rank:02}</span>'+pic(p.get("cover"),"封面")+'</div><div class="strip">'+''.join(pic(x,f"图 {i}") for i,x in enumerate(p.get("images",[]),1))+'</div></div><div class="body"><div class="by">'+link(p.get("creator_url"),creator)+' · '+posted+' 北京时间 · '+link(p.get("original_url"),"原帖")+'</div><h2>'+e(name)+'</h2><div class="metrics">'+''.join(f'<section>{k}<b>{n}</b></section>' for k,n in metrics)+'</div><p class="reason">'+e(reasons)+'</p><p>'+e(p.get("caption") or "暂无原帖文案")+'</p></div><div class="trend">累计播放趋势'+chart(p.get("growth_history",[]))+'</div></div>')
        for g in goods:
            others=[f'#{i} @{q.get("creator")} · 播放 {v(q.get("views"))} · 日增 {v(q.get("daily_growth"))}' for i,q in related.get(g.get("pid"),[]) if q.get("creator")!=p.get("creator")]
            cur=g.get("currency") or ""
            info="　·　".join(["PID "+v(g.get("pid")),v(g.get("category")),"售价 "+(g.get("price_display") or v(g.get("starting_price"),cur)),"佣金 "+v(g.get("commission_rate"),"%"),"预估每单 "+v(g.get("estimated_commission")," "+cur),"推广达人 "+v(g.get("promotion_creators"))])
            peers="本次同款其他达人　"+" / ".join(others) if others else "本次结果无其他达人可对比"
            advice="先核实售价和佣金，再评估推广收益。" if g.get("commission_rate") is None or g.get("starting_price") is None else "按预估单佣与实际转化率核算制作成本，播放量不代表成交。"
            idea=f'原创测试方向：用「{g.get("category") or "商品"}怎么选」做首图，实拍使用场景和对比细节，末页写明适用人群。'
            parts.append('<div class="goods">'+pic(g.get("product_image"),"商品主图")+'<div>'+link(g.get("product_url"),g.get("name") or "商品")+'<p>'+e(info)+'</p><details><summary>同款对比与创作建议</summary><p>'+e(peers)+'</p><p>'+e(advice+idea)+'</p></details></div></div>')
            md+=["","**"+clean(g.get("name"))+"** "+ref("商品",g.get("product_url"))+" "+ref("主图",g.get("product_image")),"",clean(info),"",clean(peers),"",clean(advice+idea),""]
        parts.append("</article>")
    parts.append('</div><nav><button id="prev">上一页</button><b id="page"></b><button id="next">下一页</button></nav><footer>数据仅覆盖本次交付。图片使用原始链接，可能失效。创作建议为规则提示，未识别图片内容。</footer></main></body></html>')
    (folder/"report.html").write_text("".join(parts),encoding="utf8")
    (folder/"report.md").write_text("\n".join(md),encoding="utf8")
    (folder/"results.json").write_text(json.dumps(pages,ensure_ascii=False,indent=2),encoding="utf8")
    export(folder/"products.xlsx",rows,plan)
    return folder.resolve()
