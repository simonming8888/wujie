# 无界
使命愿景：让知识再无壁垒，AI 无国界。
集合全球 AI。用户自己填 API，无界供中转。
核心：用户在无界登录多个 AI 账号/API，一个额度用完自动切下一个，当前聊天全部保留。


## Text Wujie (Linq)

Wujie includes a Linq SMS / iMessage companion agent. You can text Wujie at **+1 (205) 503-0508**.

- **Tap-to-text:** The companion card on https://ergoumusehao.cv links directly to iMessage/SMS at +1 (205) 503-0508, so visitors can start a conversation with one tap.
- **Webhook endpoint:** Incoming Linq messages are received at `POST /linq/webhook`.
- **Signature verification:** Webhook requests are verified with HMAC signature verification before they are processed.
- **Idempotent handling:** Duplicate webhook deliveries are handled idempotently, so the same message is not processed or replied to twice.
- **Auto-replies:** The agent automatically replies to commands including `help`, `about`, and `link`.
- **Ingest reporting:** Unique users who text the companion are reported through Merry Shipmas ingest reporting, counting each unique user once.
