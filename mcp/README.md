# Meta Ads MCP Server (`pkh-ads-control`)

โฟลเดอร์นี้มี **Meta Ads MCP Server แบบรันบนเครื่อง (Local stdio)** ที่ไม่ต้องติดตั้งไลบรารีเพิ่ม (ใช้แค่ Python 3 มาตรฐาน) พร้อมตัวอย่างไฟล์ตั้งค่าสำหรับ Antigravity App / Antigravity CLI / Cursor / Claude Desktop

## ไฟล์ในโฟลเดอร์นี้และ Vercel Endpoint
- `api/mcp.py` + `vercel.json` — **Remote Meta Ads MCP Server บน Vercel** (Streamable HTTP ที่ `/api/mcp` และ `/mcp`) ใช้เชื่อมกับ Antigravity, Cursor, Claude หรือ AI Client ใดๆ ผ่าน HTTPS URL ได้เลย
- `mcp/meta_ads_mcp_server.py` — Local MCP Server (JSON-RPC 2.0 ผ่าน stdio) เชื่อม Meta Graph API `v21.0` พร้อมค่า preset ของทั้ง 2 สาขา (`sukhumvit23` และ `borom97`)
- `mcp/mcp_config.example.json` — ตัวอย่างคอนฟิกสำหรับ `~/.gemini/config/mcp_config.json` (รองรับทั้ง Vercel Remote MCP, Meta Official Remote MCP และ Local stdio)

---

## วิธี Deploy ขึ้น Vercel (ได้ทั้งแดชบอร์ด + Remote MCP URL)
1. ไปที่ [Vercel Import (`oatie1984/pkh-ads-control`)](https://vercel.com/new/import?s=https://github.com/oatie1984/pkh-ads-control)
2. ตั้งค่า **Environment Variables** ในหน้า Deploy:
   - `META_ACCESS_TOKEN` = Meta Access Token ของคุณ *(แนะนำ System User Token)*
   - `MCP_API_KEY` = รหัสลับที่ตั้งเอง (เช่น random string ยาวๆ) เพื่อป้องกันคนอื่นเรียก `/api/mcp`
   - `META_MCP_ALLOW_WRITE` = `false` *(โหมดอ่านอย่างเดียว ปลอดภัยสุด; เปลี่ยนเป็น `true` เมื่อต้องการให้แก้ไขงบ/เปิดปิดแอดได้)*
   - `META_MCP_MAX_DAILY_BUDGET_THB` = `2500`
3. กด **Deploy** แล้วทดสอบเปิด `https://<your-project>.vercel.app/api/mcp` ในเบราว์เซอร์ จะเห็น JSON `"status": "ok"`
4. นำ URL `https://<your-project>.vercel.app/api/mcp` พร้อม Header `Authorization: Bearer <MCP_API_KEY>` ไปเพิ่มใน Antigravity App (**Plugins > Installed > MCP Servers > + Custom**) หรือใส่ใน `~/.gemini/config/mcp_config.json` ตาม `mcp_config.example.json`

---

## เครื่องมือที่มีใน `pkh-meta-ads` (9 Tools)

### โหมดอ่านข้อมูล (เปิดใช้ตลอดเวลา)
1. `list_ad_accounts` — ดูรายการบัญชีโฆษณาทั้งหมดที่ Token เข้าถึงได้ พร้อม alias และเป้า CPA ของแต่ละสาขา
2. `get_account_insights` — สรุป KPI ระดับบัญชี (Spend, แชททัก, ต้นทุน/แชท, Depth-2, CTR, Link CTR, CPM, Frequency)
3. `list_campaigns` — ดึงรายการแคมเปญพร้อมงบรายวัน, พื้นที่ยิงแอด (Geo), ยอดใช้งาน และธงแจ้งเตือน (เช่น ยิงผิดพื้นที่, แอดเริ่มล้า, ตัวทำถูกพร้อมดันงบ)
4. `list_adsets` — ดึงรายการ Ad Set พร้อม Targeting (พื้นที่, อายุ, เพศ) และงบรายวัน
5. `list_ads` — ดึงรายการแอดพร้อมข้อความ/ภาพตัวอย่าง Creative และ KPI
6. `get_insights_breakdown` — ดึงรายงานย้อนหลังแบบแยกมิติ (`age`, `gender`, `publisher_platform`, `platform_position`, `region`)
7. `audit_pkh_accounts` — ตรวจสุขภาพทั้ง 2 สาขาพร้อมกัน (สุขุมวิท 23 & ปตท. บรมราชชนนี 97) เทียบวันนี้ / เมื่อวาน / 7 วัน กับเป้า CPA

### โหมดแก้ไขข้อมูล (มีระบบ Safety Lock)
8. `update_entity_status` — เปิด/ปิด (`ACTIVE` / `PAUSED`) แคมเปญ, Ad Set หรือ Ad
9. `update_daily_budget` — ปรับงบรายวัน (หน่วยเป็นบาท) พร้อมเช็คเพดานสูงสุด `META_MCP_MAX_DAILY_BUDGET_THB`

> **ความปลอดภัย:** ค่าเริ่มต้นคือ `META_MCP_ALLOW_WRITE="false"` และทุกคำสั่งแก้ไขจะมีค่าเริ่มต้น `dry_run=true` (จำลองให้ดูก่อนโดยไม่แก้จริง) หากต้องการให้แก้แอดจริง ต้องตั้ง `META_MCP_ALLOW_WRITE="true"` และส่ง `dry_run=false` เท่านั้น

---

## วิธีติดตั้งบนเครื่องของคุณ

### วิธี A: ใช้ใน Antigravity App / Antigravity CLI
1. คัดลอกคอนฟิกจาก `mcp_config.example.json` ไปใส่ใน `~/.gemini/config/mcp_config.json`
2. แก้ 2 จุดในบล็อก `pkh-meta-ads`:
   - เปลี่ยน `/ABSOLUTE/PATH/TO/pkh-ads-control/mcp/meta_ads_mcp_server.py` เป็น path จริงบนเครื่องของคุณ
   - ใส่ Meta Access Token ของคุณใน `META_ACCESS_TOKEN` *(แนะนำให้ใช้ System User Token จาก Meta Business Settings เพื่อให้ไม่หมดอายุบ่อย)*
   - *(บน Windows หากไม่มีคำสั่ง `python3` ให้เปลี่ยน `"command"` เป็น `"python"`)*
3. ใน Antigravity CLI พิมพ์ `/mcp` แล้วเลือก **Restart** (หรือใน Antigravity App ไปที่ **Plugins > Installed > MCP Servers**)
4. หากต้องการใช้ **Meta Ads MCP ทางการ** (`meta-ads-official` ที่ `https://mcp.facebook.com/ads`) ให้กด **Authenticate** เพื่อล็อกอิน Facebook OAuth เพิ่มเติม

### วิธี B: ใช้ใน Claude Desktop หรือ Cursor
- **Claude Desktop:** นำบล็อก `pkh-meta-ads` ไปใส่ใน `claude_desktop_config.json` ใต้ `"mcpServers"` แล้วรีสตาร์ทแอป
- **Cursor:** ไปที่ `Settings > MCP > Add new global MCP server` แล้ววางคอนฟิกเดียวกัน

---

## วิธีทดสอบการทำงานบนเครื่อง (Terminal)

```bash
export META_ACCESS_TOKEN="YOUR_TOKEN_HERE"
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26"}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_ad_accounts","arguments":{}}}\n' \
  | python3 mcp/meta_ads_mcp_server.py
```
