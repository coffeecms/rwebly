---
title: RWebly tiếng Việt — thư viện automation trình duyệt async nhẹ cho Python
description: Hướng dẫn tiếng Việt cho RWebly — điều khiển Chrome/Chromium/Edge trực tiếp qua Chrome DevTools Protocol bằng asyncio, không Node.js driver, không Selenium, không inject script, navigator.webdriver luôn false. Phát triển bởi MintSource.
keywords: rwebly tiếng việt, automation trình duyệt Python, Chrome DevTools Protocol, thay thế Playwright, thay thế Selenium, headless Chrome async, MintSource
---

# RWebly — hướng dẫn tiếng Việt

**RWebly** là thư viện automation trình duyệt cho Python, giao tiếp **trực tiếp** với
Chrome / Chromium / Microsoft Edge / Brave qua **Chrome DevTools Protocol (CDP)** bằng một kết nối
WebSocket `asyncio` duy nhất.

* Không cần **Node.js driver** (không như Playwright).
* Không cần **Selenium WebDriver** hay chromedriver.
* **Không inject script** vào trang: không gọi `Page.addScriptToEvaluateOnNewDocument`, không vá
  `navigator`, Canvas hay WebGL.
* `navigator.webdriver` là **`false`** mặc định vì RWebly không truyền `--enable-automation` và bật
  cờ `--disable-blink-features=AutomationControlled` — đây là cờ khởi động trình duyệt, không phải
  patch JavaScript.
* **Tiết kiệm RAM tầng điều khiển**: theo benchmark đo trên cùng một bản Chromium, RWebly dùng
  ~36 MB cho tầng driver (Python + tiến trình phụ trợ) so với ~118 MB của Playwright — ít hơn
  khoảng **69%**. Nếu tính cả tiến trình Chromium, tổng bộ nhớ cây tiến trình thấp hơn 10–11%.
  Xem chi tiết và cách tự đo tại `docs/performance.md`.

> RWebly **không phải** công cụ chống phát hiện bot toàn diện. Nó chỉ xử lý cờ `webdriver` và giữ
> cho việc khởi động sạch sẽ. User-Agent của Chromium headless vẫn là `HeadlessChrome/...` thật
> (có thể đổi bằng `user_agent=` nếu bạn muốn).

**Phát triển và bảo trì bởi [MintSource](https://mintsource.dev/?utm_source=docs&utm_medium=vi&utm_campaign=rwebly&utm_content=intro)** ·
mã nguồn tại [github.com/coffeecms/rwebly](https://github.com/coffeecms/rwebly).

## Cài đặt

```bash
pip install rwebly
```

Yêu cầu Python 3.9+ và một trình duyệt họ Chromium đã cài sẵn. RWebly tự tìm trình duyệt (kể cả
Chromium mà Playwright đã tải). Kiểm tra bằng lệnh:

```bash
rwebly browsers
rwebly browsers --json
```

## Ví dụ nhanh

```python
import asyncio
import rwebly


async def main() -> None:
    # Tự tìm Chrome/Chromium/Edge, chạy headless, không --enable-automation
    async with await rwebly.launch() as browser:
        page = await browser.new_page()                 # mặc định viewport 1280x720
        await page.goto("https://example.com")

        print(await page.title())                       # 'Example Domain'
        print(await page.evaluate("navigator.webdriver"))  # False

        await page.set_content(
            "<h1 id='h'>Xin chào</h1>"
            "<input id='name'>"
            "<button id='go' onclick=\"document.getElementById('h').textContent='Đã bấm'\">Bấm</button>"
        )
        await page.fill("#name", "RWebly")
        await page.click("#go")
        assert await page.text_content("#h") == "Đã bấm"

        await page.screenshot("trang.png")
        await page.pdf("trang.pdf")


asyncio.run(main())
```

## Các thao tác thường dùng

### Khởi động trình duyệt

```python
# Chọn kênh cụ thể
browser = await rwebly.launch(channel="chromium", headless=True)
browser = await rwebly.launch(channel="msedge", headless=False)          # có cửa sổ
browser = await rwebly.launch("/duong/dan/chrome", args=["--lang=vi-VN"])

# Hồ sơ người dùng cố định (giữ cookie qua các lần chạy)
browser = await rwebly.launch(user_data_dir="./profile")

# Mặc định cho mọi trang
browser = await rwebly.launch(
    viewport=(1440, 900),
    locale="vi-VN",
    timezone="Asia/Ho_Chi_Minh",
    user_agent="MyBot/1.0",
    extra_headers={"X-App": "rwebly"},
)
```

Khi đóng, RWebly tự tắt tiến trình trình duyệt, dọn profile tạm và đóng WebSocket. Có thể dùng
`async with await rwebly.launch() as browser:`.

### Điều hướng và chờ đợi

```python
result = await page.goto("https://example.com", wait_until="load")
# wait_until: "load" | "domcontentloaded" | "networkidle" | "commit" | "none"
print(result.status, result.ok, page.url)

await page.wait_for_selector(".result", state="visible", timeout=10)
await page.wait_for_function("() => document.querySelectorAll('.row').length > 5")
await page.wait_for_url("**/dashboard")
await page.wait_for_load_state("networkidle")
await page.wait_for_timeout(300)

await page.reload()
await page.go_back()
await page.go_forward()

# Chờ điều hướng do click/submit
async with page.expect_navigation(timeout=15) as navigation:
    await page.click("#submit")
    await navigation
```

`page.goto("javascript:...")` và `vbscript:` bị từ chối bằng `NavigationError` để tránh thực thi
script ngoài ý muốn.

### Truy vấn DOM, Locator và ElementHandle

```python
heading = await page.query_selector("h1")            # ElementHandle hoặc None
items = await page.query_selector_all(".item")       # list[ElementHandle]

loc = page.locator(".item").first                    # lazy, tự tìm lại mỗi lần thao tác
assert await loc.text_content() == "Item 0"
assert await page.locator(".item").count() == 5
assert await page.locator(".item").nth(2).inner_text() == "Item 2"

assert await page.is_visible("#result")
assert await page.get_attribute("#link", "href") == "https://example.com"
assert await page.input_value("#email") == "dev@example.com"

# Đọc/ghi dữ liệu trên phần tử
assert await heading.evaluate("el => el.tagName") == "H1"
value = await page.evaluate("(arg) => arg.a + arg.b", {"a": 2, "b": 3})  # 5
```

### Chuột, bàn phím, biểu mẫu

```python
await page.click("#submit")
await page.dblclick("#row")
await page.click("#row", button="right")            # chuột phải
await page.hover("#menu")

await page.fill("#email", "dev@example.com")          # thay thế toàn bộ giá trị
await page.type("#search", "rwebly", delay=0.02)      # gõ từng ký tự
await page.press("#search", "Control+A")
await page.press("#search", "Backspace")
await page.press("#search", "Enter")

await page.select_option("#country", label="Vietnam")  # hoặc value="VN", index=1
await page.set_input_files("#avatar", ["a.png", "b.png"])
```

Click dùng sự kiện chuột CDP thật (`Input.dispatchMouseEvent`) và tự cuộn phần tử vào tầm nhìn.
`Locator` chờ phần tử hiển thị; `ElementHandle` báo ngay `ElementNotVisibleError` /
`StaleElementError` nếu phần tử ẩn hoặc đã bị gỡ khỏi DOM.

### Hội thoại, console và lỗi trang

```python
async def on_dialog(dialog: rwebly.Dialog) -> None:
    print(dialog.type, dialog.message)
    if dialog.type == "prompt":
        await dialog.accept("Nguyễn Văn A")
    else:
        await dialog.accept()          # hoặc await dialog.dismiss()

page.on("dialog", on_dialog)
page.on("console", lambda msg: print(f"[{msg.type}] {msg.text}", msg.args))
page.on("pageerror", lambda err: print("Lỗi JS:", err.message))

# Bất kỳ sự kiện CDP thô nào
page.on("Network.requestWillBeSent", lambda params: print(params["request"]["url"]))
```

Nếu không có handler nào xử lý, hội thoại sẽ tự động bị bỏ qua (`dismiss`) để trang không bị treo.

### Context cô lập, cookie và giả lập thiết bị

```python
context = await browser.new_context(locale="vi-VN", timezone="Asia/Ho_Chi_Minh")
page = await context.new_page(viewport=(390, 844), user_agent="Mobile/1.0")

await page.set_cookie("session", "abc", url="https://example.com/", http_only=True, same_site="lax")
await context.add_cookies([{"name": "theme", "value": "dark", "url": "https://example.com/"}])
print(await page.cookies())
assert "session" not in await page.evaluate("document.cookie")   # cookie HttpOnly

await page.set_viewport(1024, 768)
await page.set_extra_headers({"X-Trace": "123"})
await page.set_locale("ja-JP")
await page.set_timezone("Asia/Tokyo")
await page.delete_cookies("session")     # mặc định theo origin hiện tại
await page.clear_cookies()
await context.close()
```

### Ảnh chụp màn hình và PDF

```python
png = await page.screenshot(path="page.png")
await page.screenshot(format="jpeg", quality=80)
await page.screenshot(full_page=True)
await page.screenshot(clip={"x": 0, "y": 0, "width": 640, "height": 360})
await page.locator("#chart").screenshot("chart.png")

pdf = await page.pdf(
    path="report.pdf",
    format="A4",                 # A3, A4, A5, Letter, Legal, Tabloid
    landscape=True,
    margin={"top": 0.4, "bottom": 0.4, "left": 0.4, "right": 0.4},
)
```

### Kết nối tới Chrome đang chạy sẵn

Khởi động Chrome với `--remote-debugging-port=9222`, sau đó:

```python
browser = await rwebly.connect(port=9222)                      # tự đọc /json/version
browser = await rwebly.connect(port=9222, auto_attach=False)   # không gắn các tab sẵn có
browser = await rwebly.connect(ws_endpoint="ws://127.0.0.1:9222/devtools/browser/<id>")

pages = browser.pages          # các tab đang mở
await browser.close()          # chỉ ngắt kết nối, KHÔNG tắt Chrome bên ngoài
```

### Dòng lệnh

```bash
rwebly browsers
rwebly title https://example.com --channel chromium
rwebly eval https://example.com "document.title"
rwebly screenshot https://example.com shot.png --full-page
rwebly pdf https://example.com page.pdf
```

Thêm `--headed`, `--executable`, `--width`, `--height`, `--timeout` cho các lệnh trình duyệt.
Lỗi in ra `rwebly: error: ...` và trả mã thoát `2`.

## Xử lý lỗi

Mọi lỗi kế thừa từ `rwebly.RWeblyError`:

```
RWeblyError
├── BrowserNotFoundError / BrowserLaunchError
├── CDPError / CDPProtocolError / CDPTimeoutError / ConnectionClosedError
├── WaitTimeoutError ── ElementNotFoundError
├── ElementNotVisibleError / StaleElementError
├── SelectorError (cũng là ValueError)
├── NavigationError / JavaScriptError / PageClosedError
```

`CDPTimeoutError` và `WaitTimeoutError` cũng là `TimeoutError`; `SelectorError` cũng là `ValueError`.
`JavaScriptError` có `.details` chứa chi tiết ngoại lệ do CDP trả về.

## Câu hỏi thường gặp

**RWebly có thay thế hoàn toàn Playwright/Selenium không?**
Cho các tác vụ phổ biến — điều hướng, truy vấn DOM, click/gõ phím thật, biểu mẫu, cookie, context
cô lập, hội thoại, console/lỗi trang, chờ network idle, ảnh chụp và PDF — thì có. RWebly 1.0 chưa có
codegen/tracing, mock request, Firefox/WebKit, API iframe hay `get_by_*`. Xem `docs/migration.md`.

**Vì sao RAM tiết kiệm hơn Playwright?**
Vì không có tiến trình Node.js driver (~74–76 MB) và tiến trình Python nhỏ hơn. Tầng driver giảm
khoảng 69%; tổng cây tiến trình tính cả Chromium giảm 10–11% trong benchmark của chúng tôi. Tự đo
bằng `python benchmarks/benchmark.py --runs 3` trên máy bạn.

**RWebly có inject script vào trang không?**
Không. Không có `Page.addScriptToEvaluateOnNewDocument`, không đánh giá JavaScript khi tạo trang
hoặc điều hướng. `evaluate()` chỉ chạy khi bạn gọi. Các helper thao tác phần tử là lời gọi
`Runtime.callFunctionOn` tạm thời, không tạo biến toàn cục.

**Vì sao User-Agent hiện `HeadlessChrome`?**
Vì đó là UA thật của Chromium headless và RWebly không giả mạo. Hãy truyền
`user_agent="..."` cho `launch()` / `new_page()` hoặc gọi `page.set_user_agent(...)`.

**Giấy phép?**
MIT — dùng miễn phí cho cả mục đích thương mại.

## Về MintSource

RWebly được thiết kế, xây dựng và bảo trì bởi
**[MintSource](https://mintsource.dev/?utm_source=docs&utm_medium=vi&utm_campaign=rwebly&utm_content=developer)** —
studio phần mềm độc lập chuyên công cụ lập trình viên và thư viện Python tăng tốc bằng Rust.

* Website: [mintsource.dev](https://mintsource.dev/?utm_source=docs&utm_medium=vi&utm_campaign=rwebly&utm_content=website)
* Danh mục dự án Rust: [mintsource.dev/categories/rust-projects-libraries](https://mintsource.dev/categories/rust-projects-libraries?utm_source=docs&utm_medium=vi&utm_campaign=rwebly&utm_content=catalogue)
* Liên hệ hợp tác: [mintsource.dev/jobs](https://mintsource.dev/jobs?utm_source=docs&utm_medium=vi&utm_campaign=rwebly&utm_content=jobs)
* GitHub: [github.com/coffeecms](https://github.com/coffeecms)

Dự án cùng tác giả: [`ropenpyxl`](https://github.com/coffeecms/ropenpyxl) — thư viện đọc/ghi Excel
siêu nhanh bằng Rust cho Python.

## Giấy phép

MIT © 2026 MintSource.
