import os
import json
import re
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

MSSV = os.environ.get("MSSV")
PASSWORD = os.environ.get("PASSWORD")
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

def try_login_or_select_role(page):
    # Thực hiện tối đa 4 bước chuyển trang (Chọn vai trò -> Nhập tài khoản -> Chọn vai trò -> Vào cổng)
    for step in range(4):
        page.wait_for_timeout(1500)
        url = page.url
        print(f"  [Bước {step+1}] URL: {url}")

        if "TraCuuLichHoc" in url and page.locator("text=LỊCH HỌC").count() > 0:
            return True

        # Trường hợp 1: Có ô nhập mật khẩu trên trang
        if page.locator("input[type='password']").count() > 0:
            print("  => Phát hiện form đăng nhập, đang điền MSSV & PASSWORD...")
            user_input = page.locator("input[type='text'], input[name*='User'], input[id*='User'], input[name*='Ma'], input[id*='Ma']").first
            pass_input = page.locator("input[type='password']").first
            user_input.fill(MSSV)
            pass_input.fill(PASSWORD)

            submit_btn = page.locator("button[type='submit'], input[type='submit'], button:has-text('Đăng nhập'), a:has-text('Đăng nhập')").first
            submit_btn.click(force=True)
            page.wait_for_load_state("networkidle")
            continue

        # Trường hợp 2: Đang ở trang Chọn Vai Trò (ChonVaiTro)
        if "ChonVaiTro" in url or "DangNhap" in url:
            print("  => Đang ở trang Chọn vai trò / Đăng nhập, tìm thẻ Người học / Sinh viên...")
            # Tìm mọi phần tử có thể bấm chứa chữ Người học / Sinh viên / Học viên
            role_target = page.locator("a, button, div, span, img").filter(
                has_text=re.compile(r"Người học|Sinh viên|Học viên", re.I)
            ).last

            if role_target.count() > 0:
                print("  => Bấm vào:", role_target.inner_text().strip().replace("\n", " ")[:50])
                role_target.click(force=True)
                page.wait_for_load_state("networkidle")
                continue
            else:
                # In ra tất cả link/nút có trên trang để nhận diện chính xác
                items = []
                for el in page.locator("a, button, input[type='button'], input[type='submit']").all():
                    txt = (el.inner_text() or el.get_attribute("value") or el.get_attribute("href") or "").strip()
                    if txt:
                        items.append(txt)
                print("  => Danh sách nút/link trên trang:", items)
                # Nếu có link chứa DangNhap hoặc NguoiHoc trong href thì bấm luôn
                href_btn = page.locator("a[href*='NguoiHoc'], a[href*='SinhVien'], a[href*='Login'], a[href*='DangNhap']").first
                if href_btn.count() > 0:
                    href_btn.click(force=True)
                    page.wait_for_load_state("networkidle")
                    continue
        break
    return False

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

        print("1. Đang mở trang Tra cứu lịch học...")
        page.goto(SCHEDULE_URL, timeout=60000)
        page.wait_for_load_state("networkidle")

        # Xử lý đăng nhập & chọn vai trò
        try_login_or_select_role(page)

        # Điều hướng lại vào trang Tra cứu lịch học sau khi đã có phiên đăng nhập
        if "TraCuuLichHoc" not in page.url:
            print("2. Điều hướng lại tới TraCuuLichHoc/Index...")
            page.goto(SCHEDULE_URL, timeout=60000)
            page.wait_for_load_state("networkidle")
            try_login_or_select_role(page)

        print("3. URL cuối cùng trước khi quét:", page.url)

        # Bấm vào tab THÔNG BÁO LỊCH HỌC NGHỈ / BÙ / DẠY THAY
        candidates = page.locator("a, li, button, span").filter(
            has_text=re.compile(r"THÔNG BÁO LỊCH HỌC NGHỈ", re.I)
        )
        print("4. Số phần tử tab Thông báo tìm thấy:", candidates.count())

        for i in range(candidates.count()):
            el = candidates.nth(i)
            tag = el.evaluate("e => e.tagName")
            txt = el.inner_text().strip().replace("\n", " ")
            if tag in ["A", "BUTTON", "SPAN", "LI"] and len(txt) < 80:
                el.click(force=True)
                print(f"  => Đã bấm vào tab: {txt}")
                break

        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(3500)

        tables = page.locator("table").all()
        print(f"5. Tìm thấy {len(tables)} bảng dữ liệu.")

        for tbl in tables:
            headers = [h.inner_text().strip().lower() for h in tbl.locator("thead th, tr:first-child th").all()]
            header_str = " ".join(headers)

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
