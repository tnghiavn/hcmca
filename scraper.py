import os
import json
import re
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

MSSV = os.environ.get("MSSV")
PASSWORD = os.environ.get("PASSWORD")
URL = "https://sinhvien-hcmca.digitaledu.vn/TraCuuLichHoc/Index"

def parse_week_range(text):
    match = re.search(r"(\d{2}/\d{2}/\d{4}).*?(\d{2}/\d{2}/\d{4})", text)
    if match:
        start_dt = datetime.strptime(match.group(1), "%d/%m/%Y")
        end_dt = datetime.strptime(match.group(2), "%d/%m/%Y")
        return start_dt, end_dt
    return None, None

def run():
    if not MSSV or not PASSWORD:
        raise ValueError("Thiếu biến MSSV hoặc PASSWORD trong GitHub Secrets!")

    vn_tz = timezone(timedelta(hours=7))
    now = datetime.now(vn_tz)
    today_naive = now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)

    synced_classes = []
    synced_ranges = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        print("Đang truy cập ESSOFT...")
        page.goto(URL, timeout=60000)
        page.wait_for_load_state("networkidle")

        # Tự động đăng nhập nếu chưa có phiên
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

        # Chuyển sang tab "LỊCH HỌC ĐÃ DUYỆT THEO TUẦN"
        tab_tuan = page.locator("text=LỊCH HỌC ĐÃ DUYỆT THEO TUẦN").first
        if tab_tuan.count() > 0:
            tab_tuan.click()
            page.wait_for_timeout(1500)

        selects = page.locator("select")
        week_select = selects.nth(1) if selects.count() >= 2 else selects.first
        options = week_select.locator("option").all()

        target_weeks = []
        for opt in options:
            label = opt.inner_text().strip()
            val = opt.get_attribute("value")
            start_dt, end_dt = parse_week_range(label)
            if start_dt and end_dt and val:
                # Lấy từ tuần hiện tại đến 4 tuần tiếp theo (28 ngày)
                if end_dt >= today_naive and start_dt <= today_naive + timedelta(days=28):
                    target_weeks.append((val, label, start_dt, end_dt))

        for val, label, start_dt, end_dt in target_weeks:
            print(f"Đang quét {label}...")
            week_select.select_option(value=val)
            page.wait_for_timeout(2000)

            synced_ranges.append({
                "start": start_dt.strftime("%Y-%m-%d"),
                "end": end_dt.strftime("%Y-%m-%d")
            })

            rows = page.locator("table tbody tr").all()
            for row in rows:
                cols = [c.inner_text().strip() for c in row.locator("td").all()]
                # [0]Thứ | [1]Tiết | [2]Ký hiệu | [3]Tên môn | [4]Lớp HP | [5]Loại | [6]Phòng | [7]GV | [8]Ghi chú
                if len(cols) >= 8 and cols[0].isdigit():
                    thu = int(cols[0])
                    class_date = start_dt + timedelta(days=(thu - 2))
                    synced_classes.append({
                        "date": class_date.strftime("%Y-%m-%d"),
                        "day": thu,
                        "periods": cols[1],
                        "code": cols[4] if cols[4] else cols[2],
                        "subject": cols[3],
                        "type": cols[5],
                        "room": cols[6],
                        "lecturer": cols[7],
                        "note": cols[8] if len(cols) > 8 else ""
                    })

        browser.close()

    output = {
        "updated_at": now.strftime("%H:%M ngày %d/%m/%Y"),
        "synced_ranges": synced_ranges,
        "classes": synced_classes
    }

    with open("updates.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print("Đã xuất xong updates.json!")

if __name__ == "__main__":
    run()
