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

        print("Đang truy cập ESSOFT...")
        page.goto(URL, timeout=60000)
        page.wait_for_load_state("networkidle")

        # Đăng nhập nếu chưa có phiên
        if page.locator("input[type='password']").count() > 0:
            print("Đang đăng nhập...")
            user_input = page.locator("input[type='text'], input[name*='User'], input[id*='User']").first
            pass_input = page.locator("input[type='password']").first
            user_input.fill(MSSV)
            pass_input.fill(PASSWORD)

            submit_btn = page.locator("button[type='submit'], input[type='submit'], button:has-text('Đăng nhập')").first
            submit_btn.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(2000)

        if "TraCuuLichHoc" not in page.url:
            page.goto(URL, timeout=60000)
            page.wait_for_load_state("networkidle")

        # Bấm chính xác vào tab "THÔNG BÁO LỊCH HỌC NGHỈ / BÙ / DẠY THAY" (dùng regex bỏ qua số đếm 10)
        tab_thongbao = page.locator("a, button, li, span, div").filter(
            has_text=re.compile(r"THÔNG BÁO LỊCH HỌC NGHỈ", re.I)
        ).last

        if tab_thongbao.count() > 0:
            print("Đang bấm vào tab THÔNG BÁO LỊCH HỌC NGHỈ / BÙ / DẠY THAY...")
            tab_thongbao.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(3000)
        else:
            print("Không tìm thấy tab Thông báo!")

        # Quét toàn bộ các bảng / thẻ thông báo hiện ra sau khi bấm tab
        rows = page.locator("table tbody tr").all()
        print(f"Tìm thấy {len(rows)} dòng trong bảng thông báo.")

        for row in rows:
            cols = [c.inner_text().strip() for c in row.locator("td").all()]
            if not cols or len(cols) < 3:
                continue

            raw_text = " | ".join(cols)
            # Tìm tất cả ngày dạng dd/mm/yyyy xuất hiện trong dòng
            dates_found = re.findall(r"(\d{2}/\d{2}/\d{4})", raw_text)
            if dates_found:
                notices.append({
                    "dates": [datetime.strptime(d, "%d/%m/%Y").strftime("%Y-%m-%d") for d in dates_found],
                    "cols": cols,
                    "raw": raw_text
                })

        browser.close()

    output = {
        "updated_at": now.strftime("%H:%M ngày %d/%m/%Y"),
        "notices": notices
    }

    with open("updates.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"Đã xuất {len(notices)} thông báo vào updates.json!")

if __name__ == "__main__":
    run()
