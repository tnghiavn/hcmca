import os
import json
import re
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

MSSV = os.environ.get("MSSV")
PASSWORD = os.environ.get("PASSWORD")
BASE_URL = "https://sinhvien-hcmca.digitaledu.vn"
SCHEDULE_URL = "https://sinhvien-hcmca.digitaledu.vn/TraCuuLichHoc/Index"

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

        print("1. Đang mở cổng sinh viên ESSOFT...")
        page.goto(BASE_URL, timeout=60000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        print("URL sau khi mở trang chủ:", page.url)

        # 2. Thực hiện đăng nhập nếu đang ở trang Đăng nhập hoặc ChonVaiTro có form
        if page.locator("input[type='password']").count() > 0:
            print("2. Phát hiện ô mật khẩu, đang điền MSSV & PASSWORD...")
            user_input = page.locator("input[type='text']:visible, input[name*='User']:visible, input[id*='User']:visible").first
            pass_input = page.locator("input[type='password']:visible").first
            user_input.fill(MSSV)
            pass_input.fill(PASSWORD)

            submit_btn = page.locator("button[type='submit']:visible, input[type='submit']:visible, button:has-text('Đăng nhập'):visible").first
            submit_btn.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(2500)
            print("URL sau khi bấm Đăng nhập:", page.url)

        # 3. Xử lý trang Chọn Vai Trò (nếu bị chuyển tới /DangNhap/ChonVaiTro)
        if "ChonVaiTro" in page.url:
            print("3. Đang ở trang ChonVaiTro, tìm nút chọn vai trò Sinh viên / Người học...")
            role_btn = page.locator("a, button, div[onclick], input[type='button'], input[type='submit']").filter(
                has_text=re.compile(r"Sinh viên|Người học|Học viên|Đăng nhập|Tiếp tục", re.I)
            ).first
            if role_btn.count() > 0:
                print("  => Bấm chọn:", role_btn.inner_text().strip())
                role_btn.click(force=True)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(2500)
            else:
                # Nếu không có nút chữ rõ ràng, in danh sách nút/link trên trang để kiểm tra
                links = [a.inner_text().strip() for a in page.locator("a, button").all() if a.inner_text().strip()]
                print("  Các nút trên trang ChonVaiTro:", links[:10])

        # 4. Chuyển sang trang Tra cứu lịch học
        print("4. Đang mở trang TraCuuLichHoc/Index...")
        page.goto(SCHEDULE_URL, timeout=60000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2000)
        print("URL hiện tại:", page.url)

        # Nếu vẫn chưa vào được TraCuuLichHoc thì thử bấm menu "Lịch học" trên giao diện
        if "TraCuuLichHoc" not in page.url:
            menu_lich = page.locator("a, span").filter(has_text=re.compile(r"Lịch học", re.I)).first
            if menu_lich.count() > 0:
                menu_lich.click(force=True)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(2000)
                print("URL sau khi bấm menu Lịch học:", page.url)

        # 5. Bấm vào tab "THÔNG BÁO LỊCH HỌC NGHỈ / BÙ / DẠY THAY"
        candidates = page.locator("a, li, button, span").filter(
            has_text=re.compile(r"THÔNG BÁO LỊCH HỌC NGHỈ", re.I)
        )
        print("Số phần tử khớp chữ THÔNG BÁO LỊCH HỌC NGHỈ:", candidates.count())

        for i in range(candidates.count()):
            el = candidates.nth(i)
            tag = el.evaluate("e => e.tagName")
            txt = el.inner_text().strip().replace("\n", " ")
            if tag in ["A", "BUTTON", "SPAN", "LI"] and len(txt) < 80:
                el.click(force=True)
                print(f"  => Đã bấm vào <{tag}>: {txt}")
                break

        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(3500)

        # 6. Quét toàn bộ bảng dữ liệu trong tab thông báo
        rows = page.locator("table tr").all()
        print(f"Tổng số dòng <tr> tìm thấy: {len(rows)}")
        for row in rows:
            cells = [c.inner_text().strip() for c in row.locator("td, th").all()]
            if len(cells) >= 3:
                raw_text = " | ".join(cells)
                dates_found = re.findall(r"(\d{2}/\d{2}/\d{4})", raw_text)
                if dates_found and not re.search(r"\d{2}/\d{2}/\d{4}\s*-\s*\d{2}/\d{2}/\d{4}", raw_text):
                    notices.append({
                        "dates": [datetime.strptime(d, "%d/%m/%Y").strftime("%Y-%m-%d") for d in dates_found],
                        "cols": cells,
                        "raw": raw_text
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
