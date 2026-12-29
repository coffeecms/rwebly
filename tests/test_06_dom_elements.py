"""DOM queries, ElementHandle reads/state, and Locator behaviour."""

from __future__ import annotations

import pytest

from rwebly import ElementHandle, Locator
from rwebly.errors import ElementNotFoundError, JavaScriptError, SelectorError, StaleElementError


def run(runner, coro):
    return runner.run(coro)


# ---------------------------------------------------------------------------
# query_selector / query_selector_all
# ---------------------------------------------------------------------------


def test_query_selector_returns_handle(runner, dom_page) -> None:
    handle = run(runner, dom_page.query_selector("#heading"))
    assert isinstance(handle, ElementHandle)
    assert handle.page is dom_page
    assert handle.backend_node_id > 0
    assert "ElementHandle" in repr(handle)
    assert run(runner, handle.text_content()) == "DOM Heading"


def test_query_selector_missing_returns_none(runner, dom_page) -> None:
    assert run(runner, dom_page.query_selector("#does-not-exist")) is None


def test_query_selector_all_returns_all_matches(runner, dom_page) -> None:
    handles = run(runner, dom_page.query_selector_all("#list .item"))
    assert len(handles) == 5
    assert all(isinstance(item, ElementHandle) for item in handles)
    texts = [run(runner, item.text_content()) for item in handles]
    assert texts == ["Item 0", "Item 1", "Item 2", "Item 3", "Item 4"]
    assert run(runner, dom_page.query_selector_all(".no-such-class")) == []


def test_query_selector_invalid_css_raises_selector_error(runner, dom_page) -> None:
    for bad in ("div[", "##", "a >", ">>>>"):
        with pytest.raises(SelectorError):
            run(runner, dom_page.query_selector(bad))
    with pytest.raises(SelectorError):
        run(runner, dom_page.query_selector_all("div["))
    with pytest.raises(SelectorError, match="pierce"):
        run(runner, dom_page.query_selector(">> shadow"))
    with pytest.raises(SelectorError, match="pierce"):
        run(runner, dom_page.query_selector_all(">>>>"))


def test_query_selector_argument_validation(runner, dom_page) -> None:
    with pytest.raises(ValueError):
        run(runner, dom_page.query_selector(""))
    with pytest.raises(ValueError):
        run(runner, dom_page.query_selector(None))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Text & HTML reads
# ---------------------------------------------------------------------------


def test_text_content_inner_text_inner_html_outer_html(runner, dom_page) -> None:
    para = run(runner, dom_page.query_selector("#para"))
    assert run(runner, para.text_content()) == "Hello RWebly world"
    assert run(runner, para.inner_text()) == "Hello RWebly world"
    assert run(runner, para.inner_html()) == "Hello <b>RWebly</b> world"
    assert run(runner, para.outer_html()) == "<p id=\"para\" class=\"lead\">Hello <b>RWebly</b> world</p>"
    heading = run(runner, dom_page.query_selector("#heading"))
    assert run(runner, heading.inner_text()) == "DOM Heading"


def test_page_level_read_helpers(runner, dom_page) -> None:
    assert run(runner, dom_page.text_content("#para")) == "Hello RWebly world"
    assert run(runner, dom_page.inner_text("#heading")) == "DOM Heading"
    assert run(runner, dom_page.inner_html("#para")) == "Hello <b>RWebly</b> world"
    assert run(runner, dom_page.outer_html("#heading")).startswith("<h1 id=\"heading\"")
    assert run(runner, dom_page.input_value("#text")) == "hello"
    assert run(runner, dom_page.input_value("#textarea")) == "start"


def test_get_attribute_variants(runner, dom_page) -> None:
    heading = run(runner, dom_page.query_selector("#heading"))
    assert run(runner, heading.get_attribute("data-test")) == "alpha"
    assert run(runner, heading.get_attribute("data-empty")) == ""
    assert run(runner, heading.get_attribute("class")) == "dark"
    assert run(runner, heading.get_attribute("missing")) is None
    assert run(runner, dom_page.get_attribute("#heading", "data-index")) is None
    assert run(runner, dom_page.get_attribute("#heading", "id")) == "heading"


def test_get_attribute_validation(runner, dom_page) -> None:
    heading = run(runner, dom_page.query_selector("#heading"))
    with pytest.raises(ValueError):
        run(runner, heading.get_attribute(""))
    with pytest.raises(ValueError):
        run(runner, heading.get_attribute(None))  # type: ignore[arg-type]


def test_get_attribute_after_node_id_lost(runner, dom_page) -> None:
    heading = run(runner, dom_page.query_selector("#heading"))
    heading.node_id = None
    assert run(runner, heading.get_attribute("data-test")) == "alpha"


# ---------------------------------------------------------------------------
# State predicates
# ---------------------------------------------------------------------------


def test_is_visible(runner, dom_page) -> None:
    visible = ["#heading", "#para", "#text", "#button"]
    hidden = ["#hidden-box", "#hidden-attr", "#invisible", "#opacity0", "#zero"]
    for selector in visible:
        assert run(runner, dom_page.is_visible(selector)) is True, selector
    for selector in hidden:
        assert run(runner, dom_page.is_visible(selector)) is False, selector


def test_is_enabled(runner, dom_page) -> None:
    assert run(runner, dom_page.is_enabled("#button")) is True
    assert run(runner, dom_page.is_enabled("#disabled-btn")) is False
    assert run(runner, dom_page.is_enabled("#disabled")) is False
    assert run(runner, dom_page.is_enabled("#readonly")) is True
    assert run(runner, dom_page.is_enabled("#missing")) is False


def test_is_checked(runner, dom_page) -> None:
    assert run(runner, dom_page.is_checked("#checkbox")) is False
    assert run(runner, dom_page.is_checked("#checked")) is True
    assert run(runner, dom_page.is_checked("#radio")) is False
    assert run(runner, dom_page.is_checked("#missing")) is False
    assert run(runner, dom_page.locator("#checked").is_checked()) is True


def test_is_editable(runner, dom_page) -> None:
    assert run(runner, dom_page.locator("#text").is_editable()) is True
    assert run(runner, dom_page.locator("#readonly").is_editable()) is False
    assert run(runner, dom_page.locator("#disabled").is_editable()) is False
    assert run(runner, dom_page.locator("#textarea").is_editable()) is True
    assert run(runner, dom_page.locator("#editable").is_editable()) is True
    assert run(runner, dom_page.locator("#heading").is_editable()) is False
    assert run(runner, dom_page.locator("#missing").is_editable()) is False


def test_handle_is_visible_after_removal_is_false(runner, dom_page) -> None:
    para = run(runner, dom_page.query_selector("#para"))
    run(runner, dom_page.evaluate("document.getElementById('para').remove()"))
    assert run(runner, para.is_visible()) is False


# ---------------------------------------------------------------------------
# Bounding box
# ---------------------------------------------------------------------------


def test_bounding_box(runner, dom_page) -> None:
    box = run(runner, dom_page.locator("#heading").bounding_box())
    assert box is not None
    assert set(box) == {"x", "y", "width", "height"}
    assert box["width"] > 0 and box["height"] > 0
    assert box["x"] >= 0 and box["y"] >= 0
    handle = run(runner, dom_page.query_selector("#heading"))
    assert run(runner, handle.bounding_box()) == box


def test_bounding_box_zero_for_hidden_and_offscreen_scroll(runner, dom_page) -> None:
    box = run(runner, dom_page.locator("#zero").bounding_box())
    assert box is not None and box["width"] == 0 and box["height"] == 0
    deep = run(runner, dom_page.locator("#deep").bounding_box())
    assert deep is not None
    # The deep button is outside the 80px scroll box, so its layout box is below it.
    assert deep["y"] > 300


def test_scroll_into_view_if_needed_changes_box(runner, dom_page) -> None:
    before = run(runner, dom_page.locator("#deep").bounding_box())
    run(runner, dom_page.locator("#deep").scroll_into_view_if_needed())
    after = run(runner, dom_page.locator("#deep").bounding_box())
    assert before is not None and after is not None
    assert after["y"] < before["y"]
    assert 0 <= after["y"] <= 768


# ---------------------------------------------------------------------------
# Locator
# ---------------------------------------------------------------------------


def test_locator_properties_and_repr(runner, dom_page) -> None:
    locator = dom_page.locator(".item")
    assert isinstance(locator, Locator)
    assert locator.selector == ".item"
    assert "Locator" in repr(locator) and ".item" in repr(locator)
    assert "index=0" in repr(locator.first)
    assert "index=-1" in repr(locator.last)
    assert "index=2" in repr(locator.nth(2))
    assert run(runner, locator.count()) == 5
    assert run(runner, locator.first.text_content()) == "Item 0"
    assert run(runner, locator.last.text_content()) == "Item 4"
    assert run(runner, locator.nth(2).text_content()) == "Item 2"
    assert run(runner, locator.nth(-1).text_content()) == "Item 4"
    assert run(runner, locator.nth(10).is_visible()) is False


def test_locator_construction_validation(runner, dom_page) -> None:
    with pytest.raises(ValueError):
        dom_page.locator("")
    with pytest.raises(ValueError):
        Locator(dom_page, "  ")
    with pytest.raises(TypeError):
        dom_page.locator(".item").nth(True)
    with pytest.raises(TypeError):
        dom_page.locator(".item").nth("2")  # type: ignore[arg-type]


def test_locator_all_and_duplicates(runner, dom_page) -> None:
    locators = run(runner, dom_page.locator(".dup").all())
    assert len(locators) == 3
    assert [run(runner, item.text_content()) for item in locators] == ["first", "second", "third"]
    assert run(runner, dom_page.locator(".dup").nth(1).text_content()) == "second"
    assert run(runner, dom_page.locator(".dup").first.inner_text()) == "first"


def test_locator_reaquires_after_dom_change(runner, dom_page) -> None:
    locator = dom_page.locator(".item")
    run(runner, dom_page.evaluate("document.getElementById('list').appendChild(Object.assign(document.createElement('li'), {className: 'item', textContent: 'Item 5'}))"))
    assert run(runner, locator.count()) == 6
    assert run(runner, locator.nth(5).text_content()) == "Item 5"
    run(runner, dom_page.evaluate("document.getElementById('list').innerHTML = ''"))
    assert run(runner, locator.count()) == 0
    assert run(runner, locator.is_visible()) is False


def test_locator_missing_actions_raise_element_not_found(runner, dom_page) -> None:
    locator = dom_page.locator("#not-here")
    with pytest.raises(ElementNotFoundError):
        run(runner, locator.click(timeout=0.25))
    with pytest.raises(ElementNotFoundError):
        run(runner, locator.text_content(timeout=0.25))
    with pytest.raises(ElementNotFoundError):
        run(runner, locator.element_handle(timeout=0.25))
    with pytest.raises(ElementNotFoundError):
        run(runner, locator.wait_for(timeout=0.25))


def test_locator_wait_for_validation(runner, dom_page) -> None:
    with pytest.raises(ValueError):
        run(runner, dom_page.locator("#heading").wait_for(state="hidden"))


def test_locator_handle_await_and_handle_dispose(runner, dom_page) -> None:
    handle = run(runner, dom_page.locator("#heading").element_handle())
    run(runner, handle.dispose())
    assert handle.disposed is True
    with pytest.raises(StaleElementError):
        run(runner, handle.text_content())
    with pytest.raises(StaleElementError):
        run(runner, handle.click())


# ---------------------------------------------------------------------------
# Element evaluate
# ---------------------------------------------------------------------------


def test_element_evaluate_function_and_expression(runner, dom_page) -> None:
    heading = run(runner, dom_page.query_selector("#heading"))
    assert run(runner, heading.evaluate("el => el.tagName")) == "H1"
    assert run(runner, heading.evaluate("el => el.id")) == "heading"
    assert run(runner, heading.evaluate("this.textContent")) == "DOM Heading"
    assert run(runner, heading.evaluate("function (el) { return el.className; }")) == "dark"
    assert run(runner, heading.evaluate("async (el) => el.dataset.test")) == "alpha"
    assert run(runner, dom_page.locator("#para").evaluate("el => el.children.length")) == 1


def test_element_evaluate_exception_and_validation(runner, dom_page) -> None:
    heading = run(runner, dom_page.query_selector("#heading"))
    with pytest.raises(JavaScriptError, match="element boom"):
        run(runner, heading.evaluate("() => { throw new Error('element boom'); }"))
    with pytest.raises(ValueError):
        run(runner, heading.evaluate(""))


def test_stale_handle_after_navigation_or_removal(runner, dom_page, web_server) -> None:
    heading = run(runner, dom_page.query_selector("#heading"))
    run(runner, dom_page.evaluate("document.getElementById('heading').remove()"))
    with pytest.raises(StaleElementError):
        run(runner, heading.text_content())
    # Querying a missing node returns None; locator handles the race.
    assert run(runner, dom_page.query_selector("#heading")) is None
    run(runner, dom_page.goto(web_server.url("/page2.html")))
    with pytest.raises(StaleElementError):
        run(runner, heading.get_attribute("id"))


def test_page_locator_helpers_are_bound_methods(runner, dom_page) -> None:
    locator = dom_page.locator("#heading")
    assert isinstance(locator, Locator)
    assert run(runner, dom_page.locator("#heading").text_content()) == "DOM Heading"
