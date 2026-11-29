import os
import json
import re
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

MSSV = os.environ.get("MSSV")
PASSWORD = os.environ.get("PASSWORD")
URL = "https://sinhvien-hcmca.digitaledu.vn/TraCuuLichHoc/Index"

def run():
    if not MSSV or not PASSWORD:
        raise ValueError("Thiếu biến MSSV hoặc PASSWORD trong GitHub Secrets!")

    vn_tz = timezone(timedelta(hours=7))
    now = datetime.now(vn_tz)
    notices = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        print("1. Đang truy cập ESSOFT...")
        page.goto(URL, timeout=60000)
        page.wait_for_load_state("networkidle")

        # Đăng nhập nếu chưa có phiên
        if page.locator("input[type='password']").count() > 0:
            print("2. Đang đăng nhập...")
            user_input = page.locator("input[type='text'], input[name*='User'], input[id*='User']").first
            pass_input = page.locator("input[type='password']").first
            user_input.fill(MSSV)
            pass_input.fill(PASSWORD)

            submit_btn = page.locator("button[type='submit'], input[type='submit'], button:has-text('Đăng nhập')").first
            submit_btn.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(2500)

        if "TraCuuLichHoc" not in page.url:
            page.goto(URL, timeout=60000)
            page.wait_for_load_state("networkidle")

        print("URL hiện tại:", page.url)

        # 3. Tìm và bấm chính xác vào tab "THÔNG BÁO LỊCH HỌC NGHỈ / BÙ / DẠY THAY"
        clicked = False
        # Ưu tiên thẻ a hoặc li hoặc span bên trong thanh tab
        candidates = page.locator("a, li, button, span").filter(
            has_text=re.compile(r"THÔNG BÁO LỊCH HỌC NGHỈ", re.I)
        )
        print("Số phần tử khớp chữ THÔNG BÁO LỊCH HỌC NGHỈ:", candidates.count())

        for i in range(candidates.count()):
            el = candidates.nth(i)
            tag = el.evaluate("e => e.tagName")
            txt = el.inner_text().strip().replace("\n", " ")
            print(f"  - Phần tử [{i}] <{tag}>: {txt[:60]}")
            if tag in ["A", "BUTTON", "SPAN"] and len(txt) < 80:
                el.click(force=True)
                clicked = True
                print(f"  => Đã bấm vào <{tag}>!")
                break

        if not clicked and candidates.count() > 0:
            candidates.last.click(force=True)
            print("  => Đã bấm fallback vào phần tử cuối!")

        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(3500)

        # 4. Quét dữ liệu bảng (nếu thông báo nằm trong <table>)
        rows = page.locator("table tr").all()
        print(f"Tổng số dòng <tr> tìm thấy: {len(rows)}")
        for row in rows:
            cells = [c.inner_text().strip() for c in row.locator("td, th").all()]
            if len(cells) >= 3:
                raw_text = " | ".join(cells)
                dates_found = re.findall(r"(\d{2}/\d{2}/\d{4})", raw_text)
                # Bỏ qua các dòng khoảng thời gian học kỳ kiểu 16/11/2026-22/11/2026 nếu là bảng lịch gốc
                if dates_found and not re.search(r"\d{2}/\d{2}/\d{4}\s*-\s*\d{2}/\d{2}/\d{4}", raw_text):
                    notices.append({
                        "dates": [datetime.strptime(d, "%d/%m/%Y").strftime("%Y-%m-%d") for d in dates_found],
                        "cols": cells,
                        "raw": raw_text
                    })

        # 5. Nếu chưa bắt được dòng nào từ table, quét theo từng khối văn bản trong vùng nội dung chính
        if len(notices) == 0:
            print("Không thấy bảng chuẩn, đang quét theo khối nội dung (div/li/p)...")
            blocks = page.locator("div, li, p").all()
            seen_texts = set()
            for b in blocks:
                try:
                    txt = b.inner_text().strip()
                except Exception:
                    continue
                if 20 < len(txt) < 500 and re.search(r"\d{2}/\d{2}/\d{4}", txt):
                    if any(k in txt.lower() for k in ["nghỉ", "bù", "dạy thay", "tạm ngưng", "đổi"]):
                        clean_txt = " | ".join([line.strip() for line in txt.splitlines() if line.strip()])
                        if clean_txt not in seen_texts:
                            seen_texts.add(clean_txt)
                            dates_found = re.findall(r"(\d{2}/\d{2}/\d{4})", clean_txt)
                            notices.append({
                                "dates": [datetime.strptime(d, "%d/%m/%Y").strftime("%Y-%m-%d") for d in dates_found],
                                "raw": clean_txt
                            })

        browser.close()

    output = {
        "updated_at": now.strftime("%H:%M ngày %d/%m/%Y"),
        "notices": notices
    }

    with open("updates.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"Hoàn tất! Đã lưu {len(notices)} thông báo vào updates.json.")

if __name__ == "__main__":
    run()
