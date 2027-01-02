"""分享会话：把一条会话经公网固定域名分享给外部访客（只读 / 审批后发送 / 直接发送 三种权限），访客入口与看板主站硬隔离。
store 存储 / public_url 公网状态 / masking 视图净化 / guest_feed 访客响应净化 / api 主人端管理 / guest_page 访客页外壳 / sandbox_proxy 子接口代理 / sandbox_http 访客请求入口。
投递一律由调用方传 deliver 回调（本包不得 import mirror_send_receipts）。"""
