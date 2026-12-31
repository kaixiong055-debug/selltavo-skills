# 公网查询契约

新版报告在 results 每篇作品中增加以下字段。旧订单保留原快照，可能没有这些字段。

| 字段 | 含义 |
| --- | --- |
| creator_url | TikTok 达人主页 |
| followers | 最近已知粉丝数，不代表发布时粉丝数 |
| posted_at | 作品发布时间，Unix 毫秒时间戳 |
| images | 按原顺序排列的已有 HTTPS 图片链接，可能失效或不完整 |
| growth_history | 截至榜单日同一监控来源下全部已存图文日快照，按日期升序。date 为榜单日，views 为累计播放，daily_growth 仅在存在前一自然日记录时计算，缺失日期不补值 |
| products[].product_url | 由 PID 构造的 TikTok 商品页，不保证仍可购买 |
| products[].estimated_commission | 起售价 × 佣金率 ÷ 100，按商品币种四舍五入至两位小数。缺少价格或有效佣金率时为空 |
| products[].product_image | 商品主图链接 |
| products[].category | 已知的最细一级商品分类 |

旧版单次查询 POST https://369s5t7992.zicp.fun/openapi/v1/skills/photo-trending，Content-Type: application/json，Idempotency-Key 为本次 UUID v4。正式 402 报价须含 sandbox=false、currency=CNY、amount 字符串 0.01。

POST /openapi/v1/skills/photo-trending，JSON 请求字段由命令行参数去掉前缀、连字符换为下划线得到。市场固定为 US。

| 参数 | 含义 |
| --- | --- |
| --limit | 1～100，不传时使用后台上限，指定时不超过下单时上限 |
| --min-views | 最低累计播放，默认 10000，不可更低 |
| --min-commission | 最低佣金率，10 表示 10% |
| --min-price / --max-price | 美元起售价闭区间 |
| --min-daily-growth | 最低日增播放，非负整数 |
| --min-growth-rate | 最低日增长百分比，非负 |
| --sort | potential、daily_growth、growth_rate 或 views，默认 potential |
## 1.5.0 分页

同一 HTTPS 域名下，POST /openapi/v1/skills/photo-trending/count 使用上述筛选参数，不允许 limit。返回 data_date、snapshot、expires（Unix 秒）、total、page_size、pages、amount_per_page、estimated_cny。统计无支付请求，每个服务实例每分钟最多 60 次，同条件 5 分钟内可复用快照。

POST /openapi/v1/skills/photo-trending/page 使用包含 snapshot、从 1 开始的 page 和原筛选对象 filters 的 JSON。每页独立 UUID v4 作为 Idempotency-Key。只接受 0.01 CNY 正式账单。交付结果包含 page、pages、has_more、returned 和 results。410 表示快照或页码不可用，429 表示请求过多，503 可能为暂停接单。不要因错误重付。

## 1.7.0 等待与恢复

- 本地终端在渠道允许时可加 --wait 180。通过官方 402-query-payment-status 查询。未设置则不轮询。请保持进程运行，不能保证聊天界面实时转发终端输出。
- --snapshot <快照> --resume 不需要新的付款授权，仅限本机原单。--resume 不得与 --approve 同用。批量任务中途恢复会合并同快照的已获取页，余下页面用 --all 核算剩余费用。
- pending.json 只保存业务请求、幂等号、页码、批量标志和有效查询号码，不保存二维码、支付链接或付款凭证。报告生成失败仍保留已验证明细，可用 --cached 重新生成。
