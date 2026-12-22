import os
import json
import re
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

MSSV = os.environ.get("MSSV")
PASSWORD = os.environ.get("PASSWORD")
SCHEDULE_URL = "https://sinhvien-hcmca.digitaledu.vn/TraCuuLichHoc/Index"
ALERTS_URL = "https://sinhvien-hcmca.digitaledu.vn/CanhBao/Index"
EXAMS_URL = "https://sinhvien-hcmca.digitaledu.vn/TraCuuLichThi/Index"


def extract_date_iso(text):
    m = re.search(r"(\d{2}/\d{2}/\d{4})", text or "")
    if m:
        return datetime.strptime(m.group(1), "%d/%m/%Y").strftime("%Y-%m-%d"), m.group(1)
    return None, None


def extract_date_ranges(text):
    ranges = []
    for m in re.finditer(r"(\d{2}/\d{2}/\d{4})\s*[-–]\s*(\d{2}/\d{2}/\d{4})", text or ""):
        s_iso = datetime.strptime(m.group(1), "%d/%m/%Y").strftime("%Y-%m-%d")
        e_iso = datetime.strptime(m.group(2), "%d/%m/%Y").strftime("%Y-%m-%d")
        ranges.append((s_iso, e_iso))
    return ranges


def extract_periods(text):
    m = re.search(r"(?:Tiết:\s*)?(\d+\s*[-–]\s*\d+)", text or "", re.I)
    if m:
        return re.sub(r"\s*[-–]\s*", " - ", m.group(1).strip())
    return "1 - 5"


def parse_credits(text, default=2):
    m = re.search(r"\b([1-9]\d*)\b", text or "")
    return int(m.group(1)) if m else default


def clean_lecturer(text):
    return re.sub(r"\s*\([^)]*\)", "", text or "").strip()


def try_login_or_select_role(page):
    for step in range(4):
        page.wait_for_timeout(1500)
        url = page.url
        print(f"  [Bước {step+1}] URL: {url}")

        if "DangNhap" not in url and ("/SinhVien" in url or "TraCuuLichHoc" in url or "CanhBao" in url or "TraCuuLichThi" in url):
            print("  => Đăng nhập thành công!")
            return True

        if page.locator("input[type='password']:visible").count() > 0:
            print("  => Đang điền MSSV & PASSWORD...")
            user_input = page.locator(
                "input[type='text']:visible, input[name*='User']:visible, input[id*='User']:visible, input[name*='Ma']:visible, input[id*='Ma']:visible"
            ).first
            pass_input = page.locator("input[type='password']:visible").first
            user_input.fill(MSSV)
            pass_input.fill(PASSWORD)

            submit_btn = page.locator(
                "button[type='submit']:visible, input[type='submit']:visible, button:has-text('Đăng nhập'):visible, a:has-text('Đăng nhập'):visible"
            ).first
            submit_btn.click(force=True)
            page.wait_for_load_state("networkidle")
            continue

        if "ChonVaiTro" in url:
            print("  => Đang chọn vai trò Sinh viên...")
            role_target = page.locator("a, button, div, span").filter(
                has_text=re.compile(r"Sinh viên", re.I)
            ).last
            if role_target.count() > 0:
                role_target.click(force=True)
                page.wait_for_load_state("networkidle")
                continue
        break
    return False


def reset_all_filters(page, include_year=False):
    changed = False
    selects = page.locator("select").all()
    for sel in selects:
        try:
            options = sel.locator("option").all()
            for opt in options:
                txt = " ".join((opt.inner_text() or "").split())
                val = (opt.get_attribute("value") or "").strip()
                match_semester = re.search(r"chọn học kỳ", txt, re.I)
                match_year = include_year and re.search(r"chọn năm học", txt, re.I)
                match_empty_placeholder = include_year and (val == "" and re.search(r"học kỳ|năm học|tất cả|--", txt, re.I))

                if match_semester or match_year or match_empty_placeholder:
                    current_val = (sel.input_value() or "").strip()
                    if current_val != val:
                        if opt.get_attribute("value") is not None:
                            sel.select_option(value=opt.get_attribute("value"))
                        else:
                            sel.select_option(label=txt)
                        sel.dispatch_event("change")
                        changed = True
                        page.wait_for_timeout(900)
                    break
        except Exception:
            continue
    if changed:
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2200)
    return changed


def scrape_base_schedule(page):
    schedule_items = []
    seen = set()
    try:
        tables = page.locator("table").all()
        for tbl in tables:
            headers = [h.inner_text().strip().lower() for h in tbl.locator("thead th, tr:first-child th").all()]
            header_str = " ".join(headers)
            if "tên học phần" not in header_str and "thời gian" not in header_str:
                continue

            rows = tbl.locator("tbody tr").all()
            if not rows:
                rows = tbl.locator("tr").all()[1:]

            last_subject = ""
            last_code = ""
            last_lecturer = ""
            last_credits = 2

            for row in rows:
                cols = [" ".join((c.inner_text() or "").split()) for c in row.locator("td").all()]
                if len(cols) < 4:
                    continue

                if len(cols) >= 10:
                    raw_subject = cols[1]
                    raw_credits = parse_credits(cols[2], last_credits)
                    raw_code = cols[3]
                    time_text = cols[6]
                    day_text = cols[7]
                    period_text = cols[8]
                    room = cols[9]
                    raw_lecturer = cols[10] if len(cols) > 10 else ""
                else:
                    time_idx = next(
                        (i for i, c in enumerate(cols) if re.search(r"\d{2}/\d{2}/\d{4}\s*[-–]\s*\d{2}/\d{2}/\d{4}", c)),
                        -1,
                    )
                    if time_idx == -1:
                        time_idx = next((i for i, c in enumerate(cols) if re.search(r"\d{2}/\d{2}/\d{4}", c)), -1)
                    if time_idx == -1:
                        continue

                    raw_subject = cols[1] if time_idx > 1 and not re.match(r"^\d+$", cols[1]) else ""
                    raw_credits = parse_credits(cols[2], last_credits) if time_idx > 2 else last_credits
                    raw_code = cols[3] if time_idx > 3 and re.match(r"^[\w-]+$", cols[3]) else ""
                    time_text = cols[time_idx]
                    day_text = cols[time_idx + 1] if len(cols) > time_idx + 1 else ""
                    period_text = cols[time_idx + 2] if len(cols) > time_idx + 2 else "1 - 5"
                    room = cols[time_idx + 3] if len(cols) > time_idx + 3 else ""
                    raw_lecturer = cols[time_idx + 4] if len(cols) > time_idx + 4 else ""

                subject = raw_subject or last_subject
                code = raw_code or last_code
                credits = raw_credits if raw_subject else last_credits
                lecturer = clean_lecturer(raw_lecturer) if raw_lecturer else last_lecturer

                if raw_subject:
                    last_subject = raw_subject
                    last_credits = raw_credits
                if raw_code:
                    last_code = raw_code
                if raw_lecturer:
                    last_lecturer = clean_lecturer(raw_lecturer)

                day_match = re.search(r"\b([2-8])\b", day_text)
                if not day_match or not subject:
                    continue
                vn_day = int(day_match.group(1))
                periods = extract_periods(period_text)
                ranges = extract_date_ranges(time_text)

                if not ranges:
                    s_iso, _ = extract_date_iso(time_text)
                    if s_iso:
                        ranges = [(s_iso, s_iso)]

                for start_iso, end_iso in ranges:
                    key = f"{code}|{subject}|{start_iso}|{end_iso}|{vn_day}|{periods}|{room}"
                    if key in seen:
                        continue
                    seen.add(key)
                    schedule_items.append({
                        "subject": subject,
                        "code": code,
                        "credits": credits,
                        "start": start_iso,
                        "end": end_iso,
                        "day": vn_day,
                        "periods": periods,
                        "room": room,
                        "lecturer": lecturer,
                    })
    except Exception as e:
        print("  [Lưu ý] Lỗi khi quét lịch học gốc:", e)

    return schedule_items


def scrape_exams(page):
    exam_items = []
    seen = set()
    try:
        print("  => Đang mở trang lịch thi TraCuuLichThi/Index...")
        page.goto(EXAMS_URL, timeout=60000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2000)

        reset_all_filters(page, include_year=True)

        tables = page.locator("table").all()
        for tbl in tables:
            headers = [" ".join((h.inner_text() or "").split()).lower() for h in tbl.locator("thead th, tr:first-child th").all()]
            header_str = " ".join(headers)
            if "ngày thi" not in header_str and "phòng thi" not in header_str and "ca thi" not in header_str:
                continue

            rows = tbl.locator("tbody tr").all()
            if not rows:
                rows = tbl.locator("tr").all()[1:]

            for row in rows:
                cols = [" ".join((c.inner_text() or "").split()) for c in row.locator("td").all()]
                if len(cols) < 5:
                    continue

                date_idx = next((i for i, c in enumerate(cols) if re.search(r"\d{2}/\d{2}/\d{4}", c)), -1)
                if date_idx == -1:
                    continue

                exam_iso, exam_vn = extract_date_iso(cols[date_idx])
                if not exam_iso:
                    continue

                code = cols[1] if date_idx >= 3 else ""
                subject = cols[date_idx - 1] if date_idx >= 1 else ""
                session = cols[date_idx + 1] if len(cols) > date_idx + 1 else ""
                time_str = cols[date_idx + 2] if len(cols) > date_idx + 2 else ""
                attempt = cols[date_idx + 3] if len(cols) > date_idx + 3 else ""
                batch = cols[date_idx + 4] if len(cols) > date_idx + 4 else ""
                seat = cols[date_idx + 5] if len(cols) > date_idx + 5 else ""
                room = cols[date_idx + 6] if len(cols) > date_idx + 6 else ""
                exam_type = cols[date_idx + 7] if len(cols) > date_idx + 7 else ""
                note = cols[date_idx + 8] if len(cols) > date_idx + 8 else ""

                key = f"{code}|{subject}|{exam_iso}|{session}|{time_str}|{room}|{attempt}|{batch}"
                if key in seen:
                    continue
                seen.add(key)

                exam_items.append({
                    "code": code,
                    "subject": subject,
                    "date": exam_iso,
                    "date_vn": exam_vn,
                    "session": session,
                    "time": time_str,
                    "attempt": attempt,
                    "batch": batch,
                    "seat": seat,
                    "room": room,
                    "type": exam_type,
                    "note": note,
                })

        exam_items.sort(key=lambda x: (x["date"], x["time"], x["subject"]))
    except Exception as e:
        print("  [Lưu ý] Lỗi khi quét TraCuuLichThi/Index:", e)

    return exam_items


def scrape_qldt_notices(page):
    qldt_items = []
    try:
        print("  => Đang mở trang thông báo CanhBao/Index...")
        page.goto(ALERTS_URL, timeout=60000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2500)

        cards = page.locator("div, li, a").filter(
            has_text=re.compile(r"Phòng QLĐT|Phòng CTSV|QLĐT|thông báo", re.I)
        ).all()

        seen_texts = set()
        for el in cards:
            try:
                raw = " ".join((el.inner_text() or "").split())
            except Exception:
                continue

            if len(raw) < 25 or len(raw) > 350:
                continue
            if "THÔNG BÁO SINH VIÊN" in raw and len(raw) < 60:
                continue
            if not re.search(r"Phòng QLĐT|QLĐT|thông báo lịch|học phần|lịch thi|học phí", raw, re.I):
                continue

            cleaned = re.sub(r"\s*(Đã xem|Chưa xem)\s*$", "", raw).strip()
            norm_key = re.sub(r"\W+", "", cleaned.lower())[:100]
            if not norm_key or norm_key in seen_texts:
                continue
            if cleaned.count("Phòng ") > 1:
                continue

            seen_texts.add(norm_key)
            _, d_vn = extract_date_iso(cleaned)

            dept_match = re.search(r"(Phòng\s+[A-ZĐÀ-Ỹa-zà-ỹ\s]+?)(?=\s+thông báo|\s+-|\s*:)", cleaned)
            dept_name = dept_match.group(1).strip() if dept_match else "Phòng QLĐT"

            qldt_items.append({
                "title": cleaned,
                "date": d_vn or "",
                "dept": dept_name,
                "url": ALERTS_URL,
            })

        qldt_items.sort(key=lambda x: (0 if "QLĐT" in x["dept"].upper() else 1))
    except Exception as e:
        print("  [Lưu ý] Lỗi khi quét CanhBao/Index:", e)

    return qldt_items[:20]


def run():
    if not MSSV or not PASSWORD:
        raise ValueError("Thiếu biến MSSV hoặc PASSWORD trong GitHub Secrets!")

    vn_tz = timezone(timedelta(hours=7))
    now = datetime.now(vn_tz)
    notices = []
    qldt_notices = []
    base_schedule = []
    exams = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        print("1. Đang mở cổng sinh viên...")
        page.goto(SCHEDULE_URL, timeout=60000)
        page.wait_for_load_state("networkidle")

        try_login_or_select_role(page)

        if "TraCuuLichHoc" not in page.url:
            print("2. Đang mở trang TraCuuLichHoc/Index...")
            page.goto(SCHEDULE_URL, timeout=60000)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(2000)

        print("3. URL hiện tại:", page.url)

        print("  => Đang đặt bộ lọc Học kỳ & Năm học về mặc định chọn tất cả...")
        reset_all_filters(page, include_year=False)
        base_schedule = scrape_base_schedule(page)
        print(f"  => Tìm thấy {len(base_schedule)} dòng lịch học gốc.")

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
                        "lecturer": lecturer,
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
                        "lecturer": lecturer,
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
                        "lecturer": sub_lecturer,
                    })

        exams = scrape_exams(page)
        print(f"6. Tìm thấy {len(exams)} dòng lịch thi.")

        qldt_notices = scrape_qldt_notices(page)
        print(f"7. Tìm thấy {len(qldt_notices)} thông báo QLĐT.")

        browser.close()

    output = {
        "updated_at": now.strftime("%H:%M ngày %d/%m/%Y"),
        "notices": notices,
        "qldt_notices": qldt_notices,
        "base_schedule": base_schedule,
        "exams": exams,
    }

    with open("updates.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"Hoàn tất! Đã lưu {len(base_schedule)} dòng lịch gốc, {len(notices)} thông báo lịch, {len(exams)} lịch thi và {len(qldt_notices)} thông báo QLĐT.")


if __name__ == "__main__":
    run()
