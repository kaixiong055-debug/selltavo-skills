"""Small dependency-free XLSX writer. Untrusted strings are always inline text."""
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED
import re

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def cell(value):
    if isinstance(value,(int,float)):
        return f"<c><v>{value}</v></c>"
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]","",str(value if value is not None else ""))[:32767]
    return '<c t="inlineStr"><is><t xml:space="preserve">'+escape(text)+'</t></is></c>'


def export(filename, rows, plan):
    with ZipFile(filename,"x",ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        for path,kind,target in [("_rels/.rels","officeDocument","xl/workbook.xml"),
                                   ("xl/_rels/workbook.xml.rels","worksheet","worksheets/sheet1.xml")]:
            z.writestr(path,f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{REL}/{kind}" Target="{target}"/></Relationships>')
        z.writestr("xl/workbook.xml",f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets><sheet name="美区带货图文" sheetId="1" r:id="rId1"/></sheets></workbook>')
        with z.open("xl/worksheets/sheet1.xml","w") as sheet:
            def put(text):
                sheet.write(text.encode("utf8"))
            def line(values):
                put("<row>"+"".join(map(cell,values))+"</row>")
            put(f'<worksheet xmlns="{NS}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                '<cols><col min="1" max="2" width="13" customWidth="1"/><col min="3" max="4" width="25" customWidth="1"/><col min="5" max="12" width="16" customWidth="1"/><col min="13" max="30" width="30" customWidth="1"/></cols><sheetData>')
            line("排名 榜单日期 作品ID 达人 粉丝 播放 点赞 日增 增长率(%) 潜力分 图片数 发布时间(毫秒) 标题 原帖 封面 PID 商品 分类 起售价 币种 佣金率(%) 商品链接 商品主图 推广达人 预计单佣 播放粉丝比 达人主页 入榜理由 原帖图片 历史播放".split())
            count = 1
            for rank,p in rows:
                for product in p.get("products") or [{}]:
                    line([rank,plan["data_date"],str(p["post_id"])]+[p.get(k) for k in
                          "creator followers views likes daily_growth growth_rate potential_score image_count posted_at caption original_url cover".split()]
                         +[str(product.get("pid") or "")]+[product.get(k) for k in
                          "name category starting_price currency commission_rate product_url product_image promotion_creators estimated_commission".split()]
                         +[round(p["views"]/p["followers"],2) if p.get("followers") and p.get("views") is not None else None,
                           p.get("creator_url")," / ".join(p.get("reasons") or [])," ".join(p.get("images") or []),
                           " / ".join(str(t["date"])+" "+str(t["views"]) for t in p.get("growth_history",[]))])
                    count += 1
            put(f'</sheetData><autoFilter ref="A1:AD{count}"/></worksheet>')
