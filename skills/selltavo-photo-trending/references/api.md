# 本地查询契约

只调用本机 dev 的支付宝沙箱入口，不再使用 ERP 登录。首次请求自动生成 UUID v4 标识，也可用 --request-id 指定。正常账单响应为 HTTP 402，脚本输出未付款状态和 request_id 后退出，费用 0.10 CNY。不会自动付款。

仅供受信任的钱包适配器：首次请求加 --wallet-json 将 Payment-Needed 作为程序间 JSON 数据传递给沙箱钱包，禁止记录该流。用户确认并完成沙箱付款后，使用相同请求条件、--request-id 和 --proof-stdin，由钱包将 Payment-Proof 经标准输入管道传入。不要从聊天接收凭证或使用命令行参数传递凭证。脚本不包含钱包。确认失败使用原请求和原凭证重试。

POST /openapi/v1/skills/photo-trending，JSON 请求字段由命令行参数去掉前缀、连字符换为下划线得到。市场固定为 US。

| 参数 | 含义 |
| --- | --- |
| --limit | 1～20，默认 20 |
| --min-views | 最低累计播放，默认 10000，不可更低 |
| --min-commission | 最低佣金率，10 表示 10% |
| --min-price / --max-price | 美元起售价闭区间 |
| --min-daily-growth | 最低日增播放，非负整数 |
| --min-growth-rate | 最低日增长百分比，非负 |
| --sort | potential、daily_growth、growth_rate 或 views，默认 potential |

潜力排序仅保留正增长，分数为日增乘以（1 + 增长率），增长率加权最高 100%。昨日为零时仅计日增。无相邻快照不计算日增。商品筛选要求同一 PID 满足全部商品条件。缺失字段不能匹配对应筛选。

成功输出 source 和 data。data 包含 data_date、timezone、market、sort、total、returned、results。每篇包含 post_id、creator、original_url、cover、caption、image_count、views、likes、previous_views、daily_growth、growth_rate、potential_score、products、reasons。推广达人按当日收录的同 PID 去重，编号按字符串处理。

退出码 2 表示参数错误，3 表示凭证输入异常，4 表示服务、协议或路由异常，5 表示服务要求支付且未支付。脚本不自动重试、不跟随重定向、不访问公网。--dry-run 仅展示请求体。--demo 仅读取模拟数据。
