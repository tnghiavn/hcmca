import os
import json
import re
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

MSSV = os.environ.get("MSSV")
PASSWORD = os.environ.get("PASSWORD")
BASE_URL = "https://sinhvien-hcmca.digitaledu.vn"
SCHEDULE_URL = "https://sinhvien-hcmca.digitaledu.vn/TraCuuLichHoc/Index"

def extract_date_iso(text):
    m = re.search(r"(\d{2}/\d{2}/\d{4})", text or "")
    if m:
        return datetime.strptime(m.group(1), "%d/%m/%Y").strftime("%Y-%m-%d"), m.group(1)
    return None, None

def extract_periods(text):
    m = re.search(r"Tiết:\s*([0-9\s\-]+)", text or "", re.I)
    return m.group(1).strip() if m else "1 - 5"

def clean_lecturer(text):
    return re.sub(r"\s*\([^)]*\)", "", text or "").strip()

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

        if page.locator("input[type='password']").count() > 0:
            print("2. Đang đăng nhập...")
            user_input = page.locator("input[type='text']:visible, input[name*='User']:visible, input[id*='User']:visible").first
            pass_input = page.locator("input[type='password']:visible").first
            user_input.fill(MSSV)
            pass_input.fill(PASSWORD)

            submit_btn = page.locator("button[type='submit']:visible, input[type='submit']:visible, button:has-text('Đăng nhập'):visible").first
            submit_btn.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(2500)

        if "ChonVaiTro" in page.url:
            print("3. Xử lý trang Chọn Vai Trò...")
            role_btn = page.locator("a, button, div[onclick], input[type='button'], input[type='submit']").filter(
                has_text=re.compile(r"Sinh viên|Người học|Học viên|Đăng nhập|Tiếp tục", re.I)
            ).first
            if role_btn.count() > 0:
                role_btn.click(force=True)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(2500)

        print("4. Đang mở trang TraCuuLichHoc/Index...")
        page.goto(SCHEDULE_URL, timeout=60000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2000)

        if "TraCuuLichHoc" not in page.url:
            menu_lich = page.locator("a, span").filter(has_text=re.compile(r"Lịch học", re.I)).first
            if menu_lich.count() > 0:
                menu_lich.click(force=True)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(2000)

        # Bấm vào tab THÔNG BÁO LỊCH HỌC NGHỈ / BÙ / DẠY THAY
        candidates = page.locator("a, li, button, span").filter(
            has_text=re.compile(r"THÔNG BÁO LỊCH HỌC NGHỈ", re.I)
        )
        for i in range(candidates.count()):
            el = candidates.nth(i)
            tag = el.evaluate("e => e.tagName")
            txt = el.inner_text().strip().replace("\n", " ")
            if tag in ["A", "BUTTON", "SPAN", "LI"] and len(txt) < 80:
                el.click(force=True)
                print(f"5. Đã bấm vào tab: {txt}")
                break

        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(3500)

        tables = page.locator("table").all()
        print(f"6. Tìm thấy {len(tables)} bảng dữ liệu.")

        for tbl in tables:
            headers = [h.inner_text().strip().lower() for h in tbl.locator("thead th, tr:first-child th").all()]
            header_str = " ".join(headers)

            # Phân loại chính xác dựa trên tiêu đề cột đặc trưng của từng bảng
            if "dự kiến dạy bù" in header_str:
                table_type = "makeup"
            elif "cán bộ dạy thay" in header_str:
                table_type = "sub"
            elif "thời gian học" in header_str:
                table_type = "cancel"
            else:
                continue

            rows = tbl.locator("tbody tr").all()
            if not rows:
                rows = tbl.locator("tr").all()[1:]

            for row in rows:
                cols = [c.inner_text().strip() for c in row.locator("td").all()]
                if len(cols) < 5:
                    continue

                code = cols[1]
                subject = cols[2]
                orig_iso, orig_vn = extract_date_iso(cols[3])
                orig_periods = extract_periods(cols[3])

                if not orig_iso:
                    continue

                if table_type == "cancel":
                    # Bảng Lịch học nghỉ (5 cột): STT | Mã HP | Tên môn | Thời gian học | Cán bộ giảng dạy
                    lecturer = clean_lecturer(cols[4])
                    notices.append({
                        "type": "cancel",
                        "code": code,
                        "subject": subject,
                        "orig_date": orig_iso,
                        "orig_date_vn": orig_vn,
                        "date": orig_iso,
                        "periods": orig_periods,
                        "room": "",
                        "reason": "",
                        "lecturer": lecturer
                    })

                elif table_type == "makeup" and len(cols) >= 8:
                    # Bảng Lịch học dạy bù (8 cột): STT | Mã HP | Tên môn | Thời gian học | Thời gian dự kiến dạy bù | Số phòng | Lý do | Cán bộ giảng dạy
                    makeup_iso, makeup_vn = extract_date_iso(cols[4])
                    makeup_periods = extract_periods(cols[4])
                    room = cols[5]
                    reason = cols[6]
                    lecturer = clean_lecturer(cols[7])

                    notices.append({
                        "type": "makeup",
                        "code": code,
                        "subject": subject,
                        "orig_date": orig_iso,
                        "orig_date_vn": orig_vn,
                        "date": makeup_iso or orig_iso,
                        "periods": makeup_periods,
                        "room": room,
                        "reason": reason,
                        "lecturer": lecturer
                    })

                elif table_type == "sub" and len(cols) >= 8:
                    # Bảng Lịch học dạy thay (8 cột): STT | Mã HP | Tên môn | Thời gian học | Số phòng | Lý do | Cán bộ giảng dạy | Cán bộ dạy thay
                    room = cols[4]
                    reason = cols[5]
                    sub_lecturer = clean_lecturer(cols[7]) or clean_lecturer(cols[6])

                    notices.append({
                        "type": "sub",
                        "code": code,
                        "subject": subject,
                        "orig_date": orig_iso,
                        "orig_date_vn": orig_vn,
                        "date": orig_iso,
                        "periods": orig_periods,
                        "room": room,
                        "reason": reason,
                        "lecturer": sub_lecturer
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
